"""A real hand, rebuilt so the practice table can play on from one of its decisions.

The log tells us every starting hand, every tile drawn and every dora indicator shown. Those go
back into the wall in the order they came, so the hand runs on the way it really did. Only the
tiles nobody saw (never drawn, unrevealed indicators) are shuffled.
"""

from __future__ import annotations

import random
from collections import Counter

from .table import TILES34, Table

WINDS = "ESWN"
ACTIONS = ("dahai", "reach", "chi", "pon", "daiminkan", "ankan", "kakan")  # what a player chooses
KANS = ("ankan", "daiminkan", "kakan")
QUIET = ("dora", "reach_accepted")  # the table's own news, between a kan and its draw


def every_tile() -> Counter:
    """The 136 tiles by mjai name: one red five per suit."""
    tiles = Counter({t: 4 for t in TILES34})
    for suit in "mps":
        tiles[f"5{suit}"], tiles[f"5{suit}r"] = 3, 1
    return tiles


def draws(events: list[dict]) -> tuple[list[str], list[str]]:
    """(tiles drawn from the wall, tiles drawn from the dead wall after a kan), in order."""
    wall, dead, last = [], [], None
    for e in events:
        if e["type"] == "tsumo":
            (dead if last in KANS else wall).append(e["pai"])
        if e["type"] not in QUIET:
            last = e["type"]
    return wall, dead


def decision_at(events: list[dict], board: dict) -> int:
    """The event a decision was asked after: the first one where the table looks like `board`."""
    table = Table()
    for i, e in enumerate(events):
        if e["type"] in ("hora", "ryukyoku", "end_kyoku"):
            break
        table.update(e)
        if table.view(board["seat"]) == board:
            return i
    raise ValueError("this decision is not in the hand's log")


def build(events: list[dict], board: dict, rng: random.Random | None = None,
          fresh: bool = False) -> dict:
    """Everything the table needs to deal this hand again and replay it up to the decision.

    `events` is one hand from start_kyoku on, with every tile visible. Returns the arguments
    for libriichi's Hand.from_board, the seat that decides, and `steps`: the moves to replay,
    as the table's reactions (one list of four per step).

    `fresh` also shuffles everything not yet drawn or shown at the decision, so the hand can run
    on another way while every hand stays as it was.
    """
    rng = rng or random.Random()
    start = events[0]
    if start["type"] != "start_kyoku":
        raise ValueError("a hand starts with start_kyoku")
    at = decision_at(events, board)
    seen = events[:at + 1] if fresh else events
    wall, dead = draws(seen)
    markers = [start["dora_marker"], *(e["dora_marker"] for e in seen if e["type"] == "dora")]
    unseen = every_tile()
    unseen.subtract(t for hand in start["tehais"] for t in hand)
    unseen.subtract([*wall, *dead, *markers])
    if any(n < 0 for n in unseen.values()):
        raise ValueError("the log shows more copies of a tile than exist")
    rest = list(unseen.elements())
    rng.shuffle(rest)
    sizes = {"yama": 70 - len(wall), "rinshan": 4 - len(dead), "dora": 5 - len(markers)}
    if min(sizes.values()) < 0:
        raise ValueError("more draws or kans than one hand allows")
    taken = iter(rest)
    fill = lambda n: [next(taken) for _ in range(n)]
    yama = fill(sizes["yama"]) + wall[::-1]  # taken from the end: the first draw goes last
    rinshan = fill(sizes["rinshan"]) + dead[::-1]
    dora = fill(sizes["dora"]) + markers[::-1]
    ura = fill(5)

    moves, told = [], 0  # each move with how much the table has said before it
    for e in events[:at + 1]:
        if e["type"] in ACTIONS:
            moves.append({"after": told, "move": {"type": "reach", "actor": e["actor"]}
                          if e["type"] == "reach" else e})
        told += e["type"] not in QUIET
    return {
        "kyoku": WINDS.index(start["bakaze"]) * 4 + start["kyoku"] - 1,
        "honba": start["honba"], "kyotaku": start["kyotaku"], "scores": list(start["scores"]),
        "haipai": [list(h) for h in start["tehais"]],
        "yama": yama, "rinshan": rinshan, "dora": dora, "ura": ura,
        "seat": board["seat"], "moves": moves, "told": told,
    }


def deal(p: dict):
    """libriichi's Hand for a position from build()."""
    from libriichi.arena import Hand

    return Hand.from_board(p["kyoku"], p["honba"], p["kyotaku"], tuple(p["scores"]),
                           p["haipai"], p["yama"], p["rinshan"], p["dora"], p["ura"])


def steps(p: dict) -> list[list[dict | None]]:
    """The real moves as the table's steps (four reactions each), found on a scratch hand.

    The table waits for everyone who could act, so a move is played only once the table has
    said what came before it in the log; until then whoever could call passes (an empty step).
    """
    import json

    hand, out, todo = deal(p), [], list(p["moves"])
    reactions: list[dict | None] = [None] * 4  # the first step deals and draws
    while True:
        out.append(reactions)
        if hand.step([r and json.dumps(r) for r in reactions]):
            raise ValueError("the hand ended before the decision")
        told = sum(e["type"] not in (*QUIET, "start_game") for e in json.loads(hand.log()))
        if not todo and told >= p["told"]:
            break
        if told > (todo[0]["after"] if todo else p["told"]):
            raise ValueError("the replay left the real game")
        reactions = [None] * 4
        if todo and told == todo[0]["after"]:
            move = todo.pop(0)["move"]
            reactions[move["actor"]] = move
    if not hand.can_act()[p["seat"]]:
        raise ValueError("the replay did not reach the decision")
    return out
