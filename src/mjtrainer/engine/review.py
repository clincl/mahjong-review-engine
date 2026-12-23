"""Review one game: every real decision, what you did, and what both judges think of it."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .convert import Game, parse
from .hand import held, shanten
from .judges import Miai, Mortal, Reader
from .schema import MIN_LOSS, REJECT_P, SCHEMA, action_of, family, masked
from .table import TILES34, Table, index34, plain, sort_key

REDS = ["5mr", "5pr", "5sr"]
TILES37 = TILES34 + REDS
OTHER = {37: "riichi", 38: "chi_low", 39: "chi_mid", 40: "chi_high", 41: "pon", 42: "kan",
         43: "win", 44: "abort", 45: "pass"}
TIERS = [1000, 2000, 4000, 8000, 12000, 18000]  # Miai's point tiers


def tile_index(pai: str) -> int:
    return 34 + REDS.index(pai) if pai in REDS else index34(pai)


def chosen_action(events: list[dict], i: int, me: int) -> str | None:
    """What the player did after events[i], or None if the log cannot tell us."""
    j = i + 1
    while events[j]["type"] in ("reach_accepted", "dora"):
        j += 1
    e = events[j]
    k = e["type"]
    if events[i].get("actor") == me:
        if k == "reach":
            return f"riichi:{events[j + 1]['pai']}"
        return action_of(e) if e.get("actor", me) == me and k != "end_kyoku" else None
    while events[j]["type"] == "hora":  # double ron: ours may be second
        if events[j]["actor"] == me:
            return "win"
        j += 1
    if e.get("actor") == me and k in ("chi", "pon", "daiminkan"):
        return action_of(e)
    if k in ("hora", "pon", "daiminkan", "chi"):
        return None  # another player's call took priority, so our intent is unknown
    return "pass"


class Reviewer:
    def __init__(self):
        self.miai, self.mortal, self.reader = Miai(), Mortal(), Reader()

    def review(self, game: Game, me: int, only: set[int] | None = None) -> list[dict]:
        """Every decision of one seat, or with `only` just those after the events so numbered."""
        from libriichi.state import PlayerState

        state, table = PlayerState(me), Table()
        session = self.miai.session(me, not game.is_hanchan)
        rows, obs, masks = [], [], []
        at: list[int] = []  # the event each row is about
        # Mortal picks its riichi tile in a second step, which needs its own look at the board
        reach: dict[int, tuple[np.ndarray, np.ndarray]] = {}
        ev = game.events
        for i, raw in enumerate(ev):
            e = masked(raw, me)
            out = session.feed(e, with_outcome=only is None or i in only)
            state.update(json.dumps({**e, "id": me} if e["type"] == "start_game" else e))
            if e["type"] in ("start_game", "end_game", "end_kyoku"):
                continue
            table.update(raw)
            if e["type"] == "reach" and e["actor"] == me and rows:
                if at[-1] >= i - 2:  # not an older row, when this turn was left out
                    reach[len(rows) - 1] = state.encode_obs(self.mortal.version, False)
                continue
            if only is not None and i not in only:
                continue
            if len(out.get("top_k", [])) < 2:
                continue
            chosen = chosen_action(ev, i, me)
            options = self._options(out)
            if chosen is None or len(options) < 2 or chosen not in {o["action"] for o in options}:
                continue
            o, m = state.encode_obs(self.mortal.version, False)
            if m.sum() < 2:
                continue
            obs.append(o)
            masks.append(m)
            at.append(i)
            rows.append({**self.spot(out, options, table, me, e), "actual": chosen})
        session.close()
        if not rows:
            return []
        x = np.stack(obs)
        probs = self.mortal.probs(x, np.stack(masks))
        tenpai = self.reader.tenpai(x.astype(np.float32))
        after = {}
        if reach:
            p2 = self.mortal.probs(np.stack([o for o, _ in reach.values()]),
                                   np.stack([m for _, m in reach.values()]))
            after = dict(zip(reach, p2, strict=True))
        for i, (row, p, t) in enumerate(zip(rows, probs, tenpai, strict=True)):
            self._judge(row, p, t, me, after.get(i))
        self._second_opinions(game, me, dict(zip(at, rows, strict=True)))
        return rows

    def spot(self, out: dict, options: list[dict], table: Table, me: int, e: dict) -> dict:
        """One decision as it stands after event `e`, before the judges' verdict."""
        own = e.get("actor") == me
        board = table.view(me)
        return {
            "kind": "turn" if own else "call",
            "trigger": None if own else {"type": e["type"], "actor": e["actor"],
                                         "pai": e.get("pai")},
            "board": board,
            "shanten": shanten(held(board)),
            "options": options,
            "value": round(self.miai.pt(float(np.dot(out["value_probs"],
                                                     self.miai.support))), 2),
            "danger": self._danger(out["tile_danger"], table, me),
            # For looking back only: no judge and no question ever sees these.
            "hands": {str(s): sorted(table.hands[s], key=sort_key)
                      for s in range(4) if s != me},
        }

    def _second_opinions(self, game: Game, me: int, rows: dict[int, dict]) -> None:
        """Ask Miai's other styles about every decision. The engine lets threads run side by side."""
        events = [masked(e, me) for e in game.events[:max(rows) + 1]]

        def ask(bot: str) -> dict[int, dict]:
            session = self.miai.session(me, not game.is_hanchan, bot)
            outs = {}
            for i, e in enumerate(events):  # the cost scale only comes with the slower full output
                out = session.feed(e, with_outcome=i in rows)
                if i in rows:
                    outs[i] = out
            session.close()
            return outs

        with ThreadPoolExecutor(len(self.miai.OTHERS)) as pool:
            for bot, outs in zip(self.miai.OTHERS, pool.map(ask, self.miai.OTHERS), strict=True):
                for i, out in outs.items():
                    self._add_opinion(rows[i], bot, out)

    def _add_opinion(self, row: dict, bot: str, out: dict) -> None:
        top = max(c["logit"] for c in out["top_k"])
        seen: dict[str, dict] = {}
        for c in out["top_k"]:
            o = seen.setdefault(action_of(c["mjai"]), {"p": 0.0, "loss": self.miai.pt(
                out["temperature"] * (top - c["logit"]), bot)})
            o["p"] += c["prob"]
        for o in row["options"]:
            if x := seen.get(o["action"]):
                o.setdefault("judges", {})[bot] = {"p": round(x["p"], 4),
                                                   "loss": round(x["loss"], 3)}

    def _options(self, out: dict) -> list[dict]:
        merged: dict[str, dict] = {}
        top = max(c["logit"] for c in out["top_k"])
        for c in out["top_k"]:  # likeliest first; hand/drawn copies of one tile are one choice
            name = action_of(c["mjai"])
            if name in merged:
                merged[name]["p_miai"] += c["prob"]
                continue
            win = np.array(c["outcome"][:18]).reshape(3, 6).sum(0)
            total = float(win.sum())
            merged[name] = {
                "action": name,
                "p_miai": c["prob"],
                "loss": self.miai.pt(out["temperature"] * (top - c["logit"])),
                "win": round(total, 4),
                "win_points": round(float(win @ TIERS) / total) if total > 1e-4 else 0,
            }
        for o in merged.values():
            o["p_miai"], o["loss"] = round(o["p_miai"], 4), round(o["loss"], 3)
        return sorted(merged.values(), key=lambda o: o["loss"])

    @staticmethod
    def _danger(d: dict, table: Table, me: int) -> dict:
        """Per tile we hold: chance of dealing in right now, its average cost, and to whom."""
        a = np.array(d["probs"]).reshape(d["physical_tiles"], d["opponents"], d["classes"])
        out = {}
        for t in sorted(set(table.hands[me]), key=sort_key):
            hit = a[TILES37.index(t)][:, 1:]  # class 0 is "safe"
            total = float(hit.sum())
            out[t] = {
                "p": round(total, 4),
                "points": round(float(hit.sum(0) @ TIERS) / total) if total > 1e-4 else 0,
                "by_seat": {str((me + 1 + k) % 4): round(float(hit[k].sum()), 4)
                            for k in range(d["opponents"])},
            }
        return out

    @staticmethod
    def _judge(row: dict, p: np.ndarray, tenpai: np.ndarray, me: int,
               after_reach: np.ndarray | None = None) -> None:
        def mortal_p(action: str) -> float:
            f = family(action)
            if f in OTHER.values():
                return float(p[next(k for k, v in OTHER.items() if v == f)])
            return float(p[tile_index(f)])

        for o in row["options"]:
            o["p_mortal"] = round(mortal_p(o["action"]), 4)
        x = int(p.argmax())
        mortal_best = OTHER.get(x) or (TILES34[x] if x < 34 else REDS[x - 34])
        best = row["options"][0]
        mine = next(o for o in row["options"] if o["action"] == row["actual"])
        row["best"] = best["action"]
        row["best_mortal"] = mortal_best
        row["judges_agree"] = plain(family(best["action"])) == plain(mortal_best)
        row["loss"] = mine["loss"]
        row["mistake"] = bool(
            row["judges_agree"] and family(mine["action"]) != family(best["action"])
            and mine["p_miai"] < REJECT_P and mine["p_mortal"] < REJECT_P
            and mine["loss"] >= MIN_LOSS)
        if (after_reach is not None and mine["action"] != best["action"]
                and family(mine["action"]) == family(best["action"]) == "riichi"):
            tile = {o["action"]: o["action"].split(":")[1] for o in (mine, best)}
            row["mistake"] = bool(
                mine["p_miai"] < REJECT_P and mine["loss"] >= MIN_LOSS
                and after_reach[tile_index(tile[mine["action"]])] < REJECT_P
                and after_reach[tile_index(tile[best["action"]])] >= after_reach.max() - 1e-6)
        row["tenpai"] = {str((me + 1 + k) % 4): round(float(tenpai[k]), 4) for k in range(3)}

    def review_file(self, path: Path, name: str) -> dict:
        game = parse(path.read_bytes())
        return self._review_seat(game, game.own_seat(name), path.stem)

    def review_seat(self, path: Path, seat: int, key: str) -> dict:
        """Another player's game, judged from `seat`. `key` names it apart from your games."""
        game = parse(path.read_bytes())
        return {**self._review_seat(game, seat, key), "study": True, "log": path.stem}

    def _review_seat(self, game, me: int, key: str) -> dict:
        rows = self.review(game, me)
        for i, row in enumerate(rows):
            row["id"] = f"{key}:{i}"
        return {"schema": SCHEMA, "game": key, "player": game.names[me], "seat": me,
                "names": game.names, "room": game.room, "hanchan": game.is_hanchan,
                "dan": game.dan[me], "rate": game.rate[me], "final_scores": game.final_scores,
                "place": game.place_of(me), "decisions": rows}
