"""Tracks what is on the table, so a decision can be shown exactly as the player saw it."""

from __future__ import annotations

import copy

SUIT_ORDER = {"m": 0, "p": 1, "s": 2}
HONOR_ORDER = "ESWNPFC"
TILES34 = [f"{n}{s}" for s in "mps" for n in range(1, 10)] + list(HONOR_ORDER)


def plain(t: str) -> str:
    return t[:2] if t.endswith("r") else t


def index34(t: str) -> int:
    return TILES34.index(plain(t))


def sort_key(t: str) -> tuple:
    return (index34(t), not t.endswith("r"))


class Table:
    def __init__(self) -> None:
        self.round: dict = {}

    def update(self, e: dict) -> None:
        k = e["type"]
        if k == "start_kyoku":
            self.round = {
                "bakaze": e["bakaze"], "kyoku": e["kyoku"], "honba": e["honba"],
                "kyotaku": e["kyotaku"], "oya": e["oya"], "scores": list(e["scores"]),
                "dora_markers": [e["dora_marker"]],
            }
            self.hands = [list(h) for h in e["tehais"]]
            self.drawn: list[str | None] = [None] * 4
            self.melds: list[list[dict]] = [[] for _ in range(4)]
            self.rivers: list[list[dict]] = [[] for _ in range(4)]
            self.riichi = [False] * 4
            self._declaring = [False] * 4
            self.wall = 70
            return
        a = e.get("actor")
        if k == "tsumo":
            self.hands[a].append(e["pai"])
            self.drawn[a] = e["pai"]
            self.wall -= 1
        elif k == "dahai":
            self.hands[a].remove(e["pai"])
            self.drawn[a] = None
            self.rivers[a].append({"pai": e["pai"], "tsumogiri": e["tsumogiri"],
                                   "riichi": self._declaring[a], "called": False})
            self._declaring[a] = False
        elif k == "reach":
            self._declaring[a] = True
            self.riichi[a] = True
        elif k == "reach_accepted":
            self.round["scores"][a] -= 1000
            self.round["kyotaku"] += 1
        elif k in ("chi", "pon", "daiminkan"):
            for t in e["consumed"]:
                self.hands[a].remove(t)
            self.rivers[e["target"]][-1]["called"] = True
            self.melds[a].append({"type": k, "tiles": [e["pai"], *e["consumed"]],
                                  "called": e["pai"], "from": e["target"]})
        elif k == "ankan":
            for t in e["consumed"]:
                self.hands[a].remove(t)
            self.drawn[a] = None
            self.melds[a].append({"type": k, "tiles": list(e["consumed"]), "called": None,
                                  "from": a})
        elif k == "kakan":
            self.hands[a].remove(e["pai"])
            self.drawn[a] = None
            for m in self.melds[a]:
                if m["type"] == "pon" and plain(m["called"]) == plain(e["pai"]):
                    m["type"] = "kakan"
                    m["tiles"].append(e["pai"])
        elif k == "dora":
            self.round["dora_markers"].append(e["dora_marker"])

    def view(self, seat: int) -> dict:
        """Only what this seat can legally see. Opponents' hands are never included."""
        hand = list(self.hands[seat])
        drawn = self.drawn[seat]
        if drawn:
            hand.remove(drawn)
        return copy.deepcopy({
            **self.round,
            "seat": seat,
            "tiles_left": self.wall,
            "turn": len(self.rivers[seat]) + 1,
            "hand": sorted(hand, key=sort_key),
            "drawn": drawn,
            "players": [{"seat": s, "melds": self.melds[s], "river": self.rivers[s],
                         "riichi": self.riichi[s]} for s in range(4)],
        })


def key(r: dict) -> str:
    """One hand of a game, from its round or a decision's board."""
    return f"{r['bakaze']}{r['kyoku']}-{r['honba']}"


def final_table(table: Table, seat: int, scores: list[int], won: bool) -> dict:
    """The table as the hand ended, every hand open, with the points already paid."""
    board = table.view(seat)
    board.update(scores=list(scores), turn=len(table.rivers[seat]))
    if won:
        board["kyotaku"] = 0  # the winner took the sticks
    return {"board": board, "hands": {str(s): {"tiles": sorted(table.hands[s], key=sort_key)}
                                      for s in range(4) if s != seat}}
