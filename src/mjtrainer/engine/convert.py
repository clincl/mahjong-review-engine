"""Convert a Tenhou mjlog (XML) into mjai events, the format Mortal reads."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from urllib.parse import unquote

HONORS = ["E", "S", "W", "N", "P", "F", "C"]
RED = {16: "5mr", 52: "5pr", 88: "5sr"}
WINDS = ["E", "S", "W", "N"]
# A real game has well under half as many. The cost of a review grows with them, and its price does not.
MAX_EVENTS = 5000
MAX_KAN_DORA = 4  # a hand has no fifth kan; libriichi panics on more


class UnsupportedGame(ValueError):
    """Three-player, or a log that is not a finished four-player game."""


@dataclass
class Game:
    names: list[str]
    dan: list[int]
    rate: list[float]
    type_bits: int
    final_scores: list[int]  # points, by seat
    events: list[dict]

    @property
    def room(self) -> str:
        hi, lo = self.type_bits & 0x80, self.type_bits & 0x20
        return {(0, 0): "ippan", (1, 0): "joukyuu", (0, 1): "tokujou", (1, 1): "houou"}[
            (int(bool(hi)), int(bool(lo)))
        ]

    @property
    def is_hanchan(self) -> bool:
        return bool(self.type_bits & 0x08)

    def seat_of(self, name: str) -> int:
        return self.names.index(name)

    def own_seat(self, name: str) -> int:
        """The seat of the log's owner, now called `name`. A log kept without opponents' names
        (ingest.kept_log) names only its owner, perhaps as they were called before."""
        if name in self.names:
            return self.seat_of(name)
        named = [s for s, n in enumerate(self.names) if not n.startswith("Opponent (")]
        if len(named) != 1:
            raise ValueError(f"cannot tell which seat is yours: “{name}” is not in this log")
        return named[0]

    def place_of(self, seat: int) -> int:
        order = sorted(range(4), key=lambda s: (-self.final_scores[s], s))
        return order.index(seat) + 1


def tile(tid: int) -> str:
    """Tenhou tile id 0..135 to mjai name (red fives are 5mr/5pr/5sr)."""
    if tid in RED:
        return RED[tid]
    kind = tid // 4
    if kind >= 27:
        return HONORS[kind - 27]
    return f"{kind % 9 + 1}{'mps'[kind // 9]}"


def _ints(s: str) -> list[int]:
    return [int(x) for x in s.split(",") if x != ""]


def decode_meld(who: int, m: int) -> dict:
    target = (who + (m & 3)) % 4
    if m & 4:  # chi
        t = m >> 10
        called, t = t % 3, t // 3
        base = ((t // 7) * 9 + t % 7) * 4
        tiles = [base + 4 * i + ((m >> (3 + 2 * i)) & 3) for i in range(3)]
        pai = tiles.pop(called)
        return {"type": "chi", "actor": who, "target": target, "pai": tile(pai),
                    "consumed": [tile(x) for x in tiles]}
    if m & 0x18:  # pon, or a pon upgraded to a kan
        spare = (m >> 5) & 3
        t = m >> 9
        called, t = t % 3, t // 3
        tiles = [t * 4 + i for i in range(4) if i != spare]
        if m & 8:
            pai = tiles.pop(called)
            return {"type": "pon", "actor": who, "target": target, "pai": tile(pai),
                        "consumed": [tile(x) for x in tiles]}
        return {"type": "kakan", "actor": who, "pai": tile(t * 4 + spare),
                    "consumed": [tile(x) for x in tiles]}
    if m & 0x20:
        raise UnsupportedGame("three-player game")
    pai = m >> 8
    tiles = [pai // 4 * 4 + i for i in range(4)]
    if m & 3 == 0:
        return {"type": "ankan", "actor": who, "consumed": [tile(x) for x in tiles]}
    tiles.remove(pai)
    return {"type": "daiminkan", "actor": who, "target": target, "pai": tile(pai),
                "consumed": [tile(x) for x in tiles]}


_DRAW = re.compile(r"^([TUVW])(\d+)$")
_DISCARD = re.compile(r"^([DEFG])(\d+)$")


def parse(xml: str | bytes) -> Game:
    root = ET.fromstring(xml)
    names: list[str] = []
    dan: list[int] = []
    rate: list[float] = []
    final: list[int] = []
    type_bits = 0
    ev: list[dict] = []
    last_draw: dict[int, int] = {}
    in_round = False
    doras = 0

    def end_round():
        nonlocal in_round
        if in_round:
            ev.append({"type": "end_kyoku"})
            in_round = False

    if len(root) > MAX_EVENTS:
        raise UnsupportedGame("far longer than a real game")
    for el in root:
        a = el.attrib
        if el.tag == "GO":
            type_bits = int(a["type"])
            if type_bits & 0x10:
                raise UnsupportedGame("three-player game")
        elif el.tag == "UN" and "dan" in a:
            names = [unquote(a[f"n{i}"]) for i in range(4)]
            dan = _ints(a["dan"])
            rate = [float(x) for x in a["rate"].split(",")]
            ev.append({"type": "start_game", "names": names})
        elif el.tag == "INIT":
            end_round()
            in_round = True
            last_draw = {}
            doras = 0
            kyoku, honba, sticks, _, _, dora = _ints(a["seed"])
            ev.append({
                "type": "start_kyoku",
                "bakaze": WINDS[kyoku // 4],
                "dora_marker": tile(dora),
                "kyoku": kyoku % 4 + 1,
                "honba": honba,
                "kyotaku": sticks,
                "oya": int(a["oya"]),
                "scores": [x * 100 for x in _ints(a["ten"])],
                "tehais": [[tile(x) for x in sorted(_ints(a[f"hai{i}"]))] for i in range(4)],
            })
        elif mt := _DRAW.match(el.tag):
            who, tid = "TUVW".index(mt[1]), int(mt[2])
            last_draw[who] = tid
            ev.append({"type": "tsumo", "actor": who, "pai": tile(tid)})
        elif mt := _DISCARD.match(el.tag):
            who, tid = "DEFG".index(mt[1]), int(mt[2])
            ev.append({"type": "dahai", "actor": who, "pai": tile(tid),
                       "tsumogiri": last_draw.pop(who, None) == tid})
        elif el.tag == "N":
            who = int(a["who"])
            ev.append(decode_meld(who, int(a["m"])))
            last_draw.pop(who, None)
        elif el.tag == "REACH":
            kind = "reach" if a["step"] == "1" else "reach_accepted"
            ev.append({"type": kind, "actor": int(a["who"])})
        elif el.tag == "DORA":
            doras += 1
            if doras > MAX_KAN_DORA:
                raise UnsupportedGame("more dora indicators than a hand can have")
            ev.append({"type": "dora", "dora_marker": tile(int(a["hai"]))})
        elif el.tag in ("AGARI", "RYUUKYOKU"):
            sc = _ints(a["sc"])
            deltas = [x * 100 for x in sc[1::2]]
            if el.tag == "AGARI":
                ev.append({
                    "type": "hora", "actor": int(a["who"]), "target": int(a["fromWho"]),
                    "deltas": deltas,
                    "ura_markers": [tile(x) for x in _ints(a.get("doraHaiUra", ""))],
                })
            else:
                ev.append({"type": "ryukyoku", "deltas": deltas, "reason": a.get("type", "")})
            if "owari" in a:
                final = [int(float(x)) * 100 for x in a["owari"].split(",")[0::2]]
    end_round()
    if not names or not final:
        raise UnsupportedGame("log has no players or no final result")
    ev.append({"type": "end_game"})
    return Game(names, dan, rate, type_bits, final, ev)
