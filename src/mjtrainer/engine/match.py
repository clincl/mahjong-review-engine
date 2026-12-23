"""One practice game against the Miai bots: the table, the hands and what the player is asked.

Nothing here imports the trainer, so it can run alone in the table process (tables.py).
`judge` supplies the bots and the judges' opinions; the player's choice of judges comes in as
`by`, and finished hands go out through `on_save`.
"""

from __future__ import annotations

import json
import random
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from . import grading
from .schema import SCHEMA, action_of, masked
from .table import Table, final_table, sort_key
from .table import key as hand_key
from .yaku import name_yaku

if TYPE_CHECKING:
    from .review import Reviewer

BOTS = {"human": "HHH", "ranked": "CCC", "mixed": "HCA"}
QUICK_BACKS = 3  # decisions whose bot memory is kept (about 33 MB each); older ones replay
CALLS = ("chi", "pon", "daiminkan", "ankan", "kakan", "reach")
SOUNDS = {*CALLS, "start_kyoku", "dahai", "hora", "ryukyoku"}  # what the page can hear


def with_five(consumed: list[str], hand: list[str], red: bool) -> list[str]:
    """The tiles of a call with its five taken red or plain, as far as the hand allows."""
    five = next((t for t in consumed if t[0] == "5" and t[1] in "mps"), None)
    if five is None:
        return consumed
    plain = five[:2]
    others = [t for t in consumed if t[:2] != plain]
    fives = len(consumed) - len(others)
    wanted = [f"{plain}r", *[plain] * (fives - 1)] if red else [plain] * fives
    if any(wanted.count(t) > hand.count(t) for t in wanted):
        return consumed
    return others + wanted


def kan_tile(move: dict) -> str:
    """Which tile a kan is of, a red five counting as a five."""
    return (move.get("pai") or move["consumed"][0]).removesuffix("r")


class Match:
    def __init__(self, judge: Reviewer, bots: str = "human", east_only: bool = False,
                 alerts: bool = True, seat: int | None = None, seed: int | None = None,
                 casual: bool = False, position: dict | None = None,
                 source: str | None = None, real: dict | None = None,
                 by: str = grading.DEFAULT, on_save=None) -> None:
        self.judge, self.alerts, self.east_only, self.casual = judge, alerts, east_only, casual
        # `by`: the judges that decide what is a mistake, set by whoever plays. `on_save(id,
        # record)` is told of the game as a reviewed-game record, after every hand.
        self.by, self.on_save = by, on_save
        # A play-out: one real hand, dealt as it was and replayed up to the decision `source`
        self.position, self.source, self.real = position, source, real
        if position:
            seat = position["seat"]
        self.me = random.randrange(4) if seat is None else seat
        letters = iter(BOTS[bots])
        self.bots = {s: next(letters) for s in range(4) if s != self.me}
        self.seed = secrets.randbits(64) if seed is None else seed
        self.started = int(datetime.now(UTC).timestamp())  # to the minute, for the page
        japan = datetime.now(UTC) + timedelta(hours=9)  # Tenhou ids start with Japan time
        self.id = f"{japan:%Y%m%d%H}gm-practice-{self.seed & 0xffffffff:08x}"
        self.kyoku = self.honba = self.kyotaku = 0
        self.scores = [25000] * 4
        if position:
            self.kyoku, self.honba, self.kyotaku = (position[k] for k in ("kyoku", "honba", "kyotaku"))
            self.scores = list(position["scores"])
        self.renchan = False
        self.rows: list[dict] = []
        self.endings: dict[str, dict] = {}  # how each finished hand ended, kept with the game
        self.firsts: dict[str, dict] = {}  # first choice per decision, kept when you go back
        self.n = 0  # counts frames, so a late or doubled click can be told apart
        self.pool = ThreadPoolExecutor(7)  # four seats and three more opinions
        self.over = self.gave_up = False
        self._shut = False  # sessions closed and the pool stopped, for good
        self._deal()

    # ---- kept while it is played, so it can be put aside or survive a restart

    def snapshot(self) -> dict:
        """All it takes to deal this game again and come back to here, as plain JSON."""
        return {"id": self.id, "started": self.started, "seat": self.me, "seed": self.seed,
                "bots": {str(s): b for s, b in self.bots.items()}, "east_only": self.east_only,
                "alerts": self.alerts, "casual": self.casual, "position": self.position,
                "source": self.source, "real": self.real, "start": list(self.start), "n": self.n,
                "place": self.place(), "mistakes": self.mistakes(), "rows": self.rows,
                "firsts": self.firsts, "endings": self.endings,
                "marks": [list(m[:2]) for m in self.marks],
                "trail": [[reactions, {str(s): t for s, t in riichi.items()}]
                          for reactions, riichi in self.trail]}

    @classmethod
    def restore(cls, judge: Reviewer, kept: dict, by: str = grading.DEFAULT, on_save=None) -> Match:
        """The game a snapshot was taken of. The hand is dealt from the same seed and its steps
        replayed, the bots thinking through each one again."""
        match = cls(judge, alerts=kept["alerts"], east_only=kept["east_only"], seat=kept["seat"],
                    seed=kept["seed"], casual=kept["casual"], position=kept["position"],
                    source=kept["source"], real=kept["real"], by=by, on_save=on_save)
        match._close()
        match.id, match.started = kept["id"], kept["started"]
        match.bots = {int(s): b for s, b in kept["bots"].items()}
        match.kyoku, match.honba, match.kyotaku, scores = kept["start"]
        match.scores = list(scores)
        match._deal()
        match.rows, match.firsts = list(kept["rows"]), dict(kept["firsts"])
        match.endings = dict(kept["endings"])
        match.marks = [tuple(m) for m in kept["marks"]]
        match._replay([(reactions, {int(s): t for s, t in riichi.items()})
                       for reactions, riichi in kept["trail"]])
        match.n = kept["n"]
        return match

    # ---- one hand

    def _deal(self) -> None:
        from libriichi.arena import Hand

        self.start = self.kyoku, self.honba, self.kyotaku, list(self.scores)
        self.trail: list[tuple[list, dict]] = []  # what went into each step of this hand
        self.marks: list[tuple] = []  # your decisions: (step, rows before it, saved state)
        self.saved: dict | None = None  # the bots' memory when you were last asked
        if self.position:
            p = self.position
            self.hand = Hand.from_board(self.kyoku, self.honba, self.kyotaku, tuple(self.scores),
                                        p["haipai"], p["yama"], p["rinshan"], p["dora"], p["ura"])
        else:
            self.hand = Hand(self.kyoku, self.honba, self.kyotaku, tuple(self.scores),
                             (self.seed, 0))
        self.table = Table()
        self.sessions = {s: self.judge.miai.session(s, self.east_only, self.bots.get(s, "C"))
                         for s in range(4)}
        start = {"type": "start_game", "names": ["", "", "", ""]}
        for seat, session in self.sessions.items():
            session.feed(masked(start, seat))
        self.advisers = {b: self.judge.miai.session(self.me, self.east_only, b)
                         for b in self.judge.miai.OTHERS}
        for session in self.advisers.values():
            session.feed(masked(start, self.me))
        self.seen = 0
        self.reactions: list[dict | None] = [None] * 4
        self.spot: dict | None = None  # the decision waiting for you
        self.asked = 0  # the step of this hand that asked it
        self.first: dict | None = None  # its verdict on your first choice
        self.moves: dict[str, list[dict]] = {}
        self.riichi: dict[int, str] = {}  # the tile to discard right after declaring
        self.waiting: str | None = None
        self.news: list[dict] = []
        self.ending: dict | None = None

    def begin(self) -> None:
        """Deal, and for a play-out replay the real moves up to the decision."""
        if self.position:
            from .position import steps

            self._replay([(reactions, {}) for reactions in steps(self.position)])
        else:
            self.advance()

    def finished(self) -> bool:
        """Nothing is left to play. A play-out is one hand, so it ends with that."""
        return self.waiting == "game_end" or bool(self.position) and self.waiting == "hand_end"

    def advance(self) -> None:
        """Play the chosen moves, then run on until somebody has to think again."""
        if self.waiting == "hand_end" and self.position:
            return
        if self.waiting == "hand_end":
            self._next_hand()
            if self.over:
                self.waiting = "game_end"
                return
        if self.waiting:
            return
        ended = self._step()
        self.n += 1
        if ended:
            self._finish_hand()
            return
        acting = self.hand.can_act()
        mine = acting[self.me]
        opinions = {b: self.pool.submit(self._feed, s, self.me, mine)
                    for b, s in self.advisers.items()}
        outs = list(self.pool.map(
            lambda s: self._feed(self.sessions[s], s, mine and s == self.me), range(4)))
        self.opinions = {b: f.result() for b, f in opinions.items()}
        for seat in range(4):
            if acting[seat]:
                if seat == self.me:
                    self._my_turn(outs[seat])
                else:
                    self.reactions[seat] = self._bot_move(seat, outs[seat])
        if self.casual and self.waiting == "move":
            self.saved = self._save_state()

    def _save_state(self) -> dict:
        """What Back needs to return here: each bot's memory, and everything decided already."""
        import copy

        return {"memory": {key: s.export_cache() for key, s in self._all_sessions()},
                "reactions": list(self.reactions), "riichi": dict(self.riichi),
                "spot": copy.deepcopy(self.spot), "moves": copy.deepcopy(self.moves),
                "opinions": self.opinions, "asked": self.asked}

    def _all_sessions(self):
        """Every bot with the seat it sees the table from: the four players, then the advisers."""
        yield from (((seat, seat), s) for seat, s in self.sessions.items())
        yield from ((("adviser", b), s) for b, s in self.advisers.items())

    def _step(self) -> bool:
        self.trail.append((list(self.reactions), dict(self.riichi)))
        ended = self.hand.step([r and json.dumps(r) for r in self.reactions])
        self.reactions = [None] * 4
        events = json.loads(self.hand.log())
        self.news, self.seen = events[self.seen:], len(events)
        for e in self.news:
            if e["type"] != "end_kyoku":
                self.table.update(e)
        return ended

    def back(self) -> bool:
        """Casual games: undo your last decision of this hand.

        The hand is dealt again from the same seed and every recorded step before that decision
        is replayed. The bots only take note of those moves, without thinking, then get back the
        memory saved when you were asked, so this is quick. Your first choice stays recorded.
        """
        if not self.casual or not self.marks or self.over or self.finished():
            return False
        *earlier, mark = self.marks
        step, rows, saved = (*mark, None)[:3]
        kept = self.trail[:step + 1]
        self.endings.pop(hand_key(self.table.round), None)  # back from a finished hand
        self._close()
        self.kyoku, self.honba, self.kyotaku, scores = self.start
        self.scores = list(scores)
        self._deal()
        self.marks = earlier
        del self.rows[rows:]
        for key in [k for k in self.firsts if int(k.rsplit(":", 1)[1]) > rows]:
            del self.firsts[key]
        if saved and self._restore(kept, saved):
            return True
        self._replay(kept)
        return True

    def _restore(self, kept: list, saved: dict) -> bool:
        """Replay without thinking, then hand back the saved memory. False if it does not fit."""
        for reactions, riichi in kept:
            self.reactions, self.riichi = list(reactions), dict(riichi)
            self._step()
            for (kind, _), session in self._all_sessions():
                seat = self.me if kind == "adviser" else kind
                for e in self.news:
                    session.apply_event_only(masked(e, seat))
        if not all(session.import_cache(saved["memory"][key])
                   for key, session in self._all_sessions()):
            self._close()  # start over the slow way
            self.kyoku, self.honba, self.kyotaku, scores = self.start
            self.scores = list(scores)
            self._deal()
            return False
        import copy

        self.reactions, self.riichi = list(saved["reactions"]), dict(saved["riichi"])
        self.spot, self.moves = copy.deepcopy(saved["spot"]), copy.deepcopy(saved["moves"])
        self.opinions, self.asked = saved["opinions"], saved["asked"]
        self.player = self.hand.player(self.me)
        self.first, self.saved, self.waiting = None, saved, "move"
        self.n += 1
        return True

    def _replay(self, kept: list) -> None:
        """The slow way: every bot thinks through every step again."""
        for reactions, riichi in kept[:-1]:  # the bots only listen: their moves are recorded
            self.reactions, self.riichi = list(reactions), dict(riichi)
            self._step()
            news = self.news
            list(self.pool.map(lambda s, news=news: [self.sessions[s].feed(masked(e, s)) for e in news],
                               range(4)))
            for session in self.advisers.values():
                for e in news:
                    session.feed(masked(e, self.me))
        self.reactions, self.riichi = list(kept[-1][0]), dict(kept[-1][1])
        self.advance()  # the step that asked you, played for real so you are asked again

    def _feed(self, session, seat: int, full: bool) -> dict:
        """Show the news to one bot. Costs need the slower full output, on the last event only."""
        out: dict = {}
        for e in self.news:
            out = session.feed(masked(e, seat), with_outcome=full and e is self.news[-1])
        return out

    def _bot_move(self, seat: int, out: dict) -> dict | None:
        if seat in self.riichi:
            return self._discard(seat, self.riichi.pop(seat))
        top = out.get("top_k")
        return self._play(seat, top[0]["mjai"]) if top else self._forced(seat)

    def _play(self, seat: int, move: dict) -> dict | None:
        """A judge's move as the table expects it. Riichi is declared first, then discarded."""
        if move["type"] == "none":
            return None
        if move["type"] == "reach_dahai":
            self.riichi[seat] = move["pai"]
            return {"type": "reach", "actor": seat}
        return {**move, "actor": seat}

    def _discard(self, seat: int, pai: str) -> dict:
        return {"type": "dahai", "actor": seat, "pai": pai,
                "tsumogiri": self.table.drawn[seat] == pai}

    def _forced(self, seat: int) -> dict | None:
        """Only one thing to do: discard the drawn tile, or pass."""
        drawn = self.table.drawn[seat]
        return self._discard(seat, drawn) if drawn else None

    def _my_turn(self, out: dict) -> None:
        if self.me in self.riichi:
            self.reactions[self.me] = self._discard(self.me, self.riichi.pop(self.me))
            return
        top = out.get("top_k", [])
        options = self.judge._options(out) if len(top) > 1 else []
        if len(options) < 2:
            self.reactions[self.me] = (self._play(self.me, top[0]["mjai"]) if top
                                       else self._forced(self.me))
            return
        self.moves = {}
        for c in top:
            self.moves.setdefault(action_of(c["mjai"]), []).append(c["mjai"])
        self.asked = len(self.trail) - 1
        self.spot = self.judge.spot(out, options, self.table, self.me, self.news[-1])
        self.spot["id"] = f"{self.id}:{len(self.rows)}"
        if self.east_only:  # a practice id does not say, as a Tenhou one does
            self.spot["east_only"] = True
        for bot, opinion in self.opinions.items():
            self.judge._add_opinion(self.spot, bot, opinion)
        self.player = self.hand.player(self.me)
        self.first = None
        self.waiting = "move"

    # ---- your move

    def verdict(self, move: str) -> dict:
        """The waiting decision, judged as if you had played `move`."""
        row = {**self.spot, "options": [dict(o) for o in self.spot["options"]], "actual": move}
        version = self.judge.mortal.version
        obs, mask = self.player.encode_obs(version, False)
        after = None
        if move.startswith("riichi:") and row["options"][0]["action"].startswith("riichi:"):
            declared = self.hand.player(self.me)
            declared.update(json.dumps({"type": "reach", "actor": self.me}))
            o, m = declared.encode_obs(version, False)
            after = self.judge.mortal.probs(o[None], m[None])[0]
        self.judge._judge(row, self.judge.mortal.probs(obs[None], mask[None])[0],
                          self.judge.reader.tenpai(obs[None].astype("float32"))[0], self.me, after)
        return row

    def act(self, move: str, drawn: bool = False, sure: bool = False,
            red: bool | None = None, kan: str | None = None) -> dict | None:
        """Play a move. `red` says whether a chii or pon takes the red five, where either could. Returns its row instead, without playing it, when it is a clear mistake."""
        row = self.verdict(move)
        if self.first is None:  # what you would have done alone is what counts
            self.first = self.firsts.setdefault(self.spot["id"], row)
        seen = grading.regrade(row, self.by)
        if self.alerts and seen["mistake"] and not grading.debatable(seen) and not sure:
            return seen
        self.marks.append((self.asked, len(self.rows), self.saved))
        self.marks[:-QUICK_BACKS] = [m[:2] for m in self.marks[:-QUICK_BACKS]]
        self.rows.append({**self.first, "fixed": self.first["actual"] != move})
        ways = self.moves[move]
        if kan is not None and move == "kan":
            ways = [m for m in ways if kan_tile(m) == kan] or ways
        pick = next((m for m in ways if m.get("tsumogiri", drawn) == drawn), ways[0])
        if red is not None and pick["type"] in ("chi", "pon"):
            pick = {**pick, "consumed": with_five(pick["consumed"], self.table.hands[self.me], red)}
        self.reactions[self.me] = self._play(self.me, pick)
        self.spot = self.first = self.waiting = None
        self.n += 1
        return None

    # ---- between hands

    def _finish_hand(self) -> None:
        self.spot = None
        self.waiting = "hand_end"
        repeat, won, aborted, self.kyotaku, scores = self.hand.result()
        self.ending = {"wins": [], "draw": None, "before": list(self.table.round["scores"]),
                       "scores": list(scores)}
        for e in self.news:
            if e["type"] == "hora":
                self.ending["wins"].append(self._win(e))
            elif e["type"] == "ryukyoku":
                self.ending["draw"] = "abort" if aborted else "exhaustive"
        self.scores = list(scores)
        self.endings[hand_key(self.table.round)] = {
            "draw": self.ending["draw"], "scores": self.ending["scores"],
            "before": self.start[3],  # before anyone paid for a riichi
            "events": json.loads(self.hand.log()),
            "table": final_table(self.table, self.me, scores, bool(self.ending["wins"])),
            "wins": [{k: w[k] for k in ("seat", "from", "gain", "tile", "yaku")}
                     for w in self.ending["wins"]]}
        self._after = repeat, won, aborted
        self.save()

    def _win(self, e: dict) -> dict:
        seat, tsumo = e["actor"], e["actor"] == e["target"]
        last = next(x["pai"] for x in reversed(json.loads(self.hand.log()))
                    if x["type"] in ("dahai", "tsumo", "kakan", "ankan"))
        return {"seat": seat, "from": None if tsumo else e["target"], "gain": e["deltas"][seat],
                "tile": last, "ura": e.get("ura_markers") or [],
                "yaku": name_yaku(json.loads(self.hand.log()), self.table, e, last)}

    def _next_hand(self) -> None:
        """Tenhou's rules for who deals next and when the game stops."""
        repeat, won, aborted = self._after
        self._close()
        length = 4 if self.east_only else 8
        dealer = self.kyoku % 4
        self.over = min(self.scores) < 0
        if not self.over and aborted:
            self.honba += 1
        elif not self.over and repeat:
            top = max(range(4), key=lambda s: (self.scores[s], -s))
            self.over = (self.kyoku >= length - 1 and top == dealer
                         and self.scores[dealer] >= 30000)
            self.honba += 1
        elif not self.over:
            self.kyoku += 1
            self.honba = 0 if won else self.honba + 1
            self.over = (self.kyoku >= length + 4
                         or self.kyoku >= length and max(self.scores) >= 30000)
        if self.over:
            self.scores[max(range(4), key=lambda s: (self.scores[s], -s))] += 1000 * self.kyotaku
            self._shut = True
            self.save()
            self.pool.shutdown(wait=False)
        else:
            self._deal()

    def give_up(self) -> None:
        """Stop for good. What you played so far is kept, without a final place."""
        if self.position and self.waiting == "hand_end":
            self.over = True  # a play-out ends with its hand: leaving then is not giving up
        else:
            self.gave_up = True
        self.save()
        self.close()

    def close(self) -> None:
        """Let go of the bots. Once is enough."""
        if not self._shut:
            self._shut = True
            self._close()
            self.pool.shutdown(wait=False)

    def _close(self) -> None:
        for s in (*self.sessions.values(), *self.advisers.values()):
            s.close()

    def mistakes(self) -> int:
        return sum(grading.regrade(r, self.by)["mistake"] for r in self.rows)

    def place(self) -> int:
        order = sorted(range(4), key=lambda s: (-self.scores[s], s))
        return order.index(self.me) + 1

    def save(self) -> None:
        """Keep it like a reviewed game, so its mistakes can be read and quizzed. Saved per hand."""
        if not self.rows or not self.on_save:
            return
        self.on_save(self.id, {
            "schema": SCHEMA, "game": self.id, "practice": True, "player": "", "seat": self.me,
            "names": ["", "", "", ""], "room": "practice", "hanchan": not self.east_only,
            "dan": 0, "rate": 0, "final_scores": self.scores, "place": self.place(),
            "finished": self.over or bool(self.position and self.ending),
            "gave_up": self.gave_up, "casual": self.casual, "started": self.started,
            **({"from": self.source} if self.source else {}),
            "endings": self.endings, "decisions": self.rows})

    # ---- what the page may see

    def frame(self) -> dict:
        """The table as the page may see it. The waiting decision comes raw, as `spot`: whoever
        serves the page decides how to show it."""
        out = {"id": self.id, "n": self.n, "waiting": self.waiting, "alerts": self.alerts,
               "casual": self.casual, "can_back": self.casual and bool(self.marks)
               and not self.finished(),
               "bots": {str(s): f"Miai {b}" for s, b in self.bots.items()}, "seat": self.me,
               "place": self.place(), "scores": self.scores, "hands": None, "ending": None,
               "said": [{"actor": e["actor"], "type": e["type"]} for e in self.news
                        if e["type"] in CALLS],
               "events": [{"actor": e.get("actor"), "type": e["type"],
                           "tsumo": e["type"] == "hora" and e["actor"] == e["target"]}
                          for e in self.news if e["type"] in SOUNDS],
               "mistakes": self.mistakes(), "decisions": len(self.rows),
               "from": self.source}
        if not self.table.round:
            return {**out, "card": None}
        if self.waiting == "move":
            kans = list(dict.fromkeys(kan_tile(m) for m in self.moves.get("kan", [])))
            return {**out, "card": None, "spot": self.spot, "kans": kans}
        out["card"] = {"id": None, "kind": "turn", "trigger": None, "actions": [],
                       "board": self.table.view(self.me)}
        if self.waiting in ("hand_end", "game_end"):
            out["ending"] = self.ending
            out["real"] = self.real
            out["hands"] = {str(s): {"tiles": sorted(self.table.hands[s], key=sort_key)}
                            for s in range(4) if s != self.me}
        return out
