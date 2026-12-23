"""Names the yaku of a winning hand. Shown only when its points match what the table paid."""

from __future__ import annotations

from mahjong.hand_calculating.hand import HandCalculator
from mahjong.hand_calculating.hand_config import HandConfig, OptionalRules
from mahjong.meld import Meld

from .table import Table, index34


class Tiles:
    """Hands out tile numbers 0-135, where the first copy of each five is the red one."""

    def __init__(self) -> None:
        self.used: set[int] = set()

    def __call__(self, t: str) -> int:
        base = index34(t) * 4
        copies = range(4)
        if t[0] == "5" and len(t) > 1:
            copies = [0] if t.endswith("r") else [1, 2, 3]
        n = next(base + c for c in copies if base + c not in self.used)
        self.used.add(n)
        return n


def estimate(log: list[dict], table: Table, hora: dict, last: str):
    """What the hand of `hora["actor"]` is worth if it wins on `last`: (mahjong's result, points
    without honba). None when it is no win, or has no yaku."""
    seat, tsumo = hora["actor"], hora["actor"] == hora["target"]
    number = Tiles()
    r = table.round
    concealed = list(table.hands[seat]) + ([] if tsumo else [last])
    ids = [number(t) for t in concealed]
    win = ids[max(i for i, t in enumerate(concealed) if t == last)]
    melds = []
    for m in table.melds[seat]:
        tiles = [number(t) for t in m["tiles"]]
        ids += tiles
        kind = {"chi": Meld.CHI, "pon": Meld.PON}.get(m["type"], Meld.KAN)
        melds.append(Meld(kind, sorted(tiles), opened=m["type"] != "ankan"))
    events = [e for e in log if e["type"] not in ("hora", "end_kyoku", "dora", "reach_accepted")]
    calls = [i for i, e in enumerate(events)
             if e["type"] in ("chi", "pon", "daiminkan", "ankan", "kakan")]
    reach = next((i for i, e in enumerate(events) if e["type"] == "reach" and e["actor"] == seat),
                 None)
    my_draws = [i for i, e in enumerate(events) if e["type"] == "tsumo" and e["actor"] == seat]
    first_turn = not calls and len(my_draws) == 1 and tsumo
    ippatsu = double = False
    if reach is not None:
        uninterrupted = not any(i > reach for i in calls)
        draws_since = sum(i > reach for i in my_draws)
        ippatsu = uninterrupted and (draws_since == 0 or draws_since == 1 and tsumo)
        double = len([i for i in my_draws if i < reach]) == 1 and not any(i < reach for i in calls)
    previous = events[-2]["type"] if len(events) > 1 else ""
    rinshan = tsumo and previous in ("daiminkan", "ankan", "kakan")
    dealer = r["oya"] == seat
    config = HandConfig(
        is_tsumo=tsumo, is_riichi=reach is not None and not double, is_daburu_riichi=double,
        is_ippatsu=ippatsu, is_rinshan=rinshan,
        is_chankan=not tsumo and events[-1]["type"] == "kakan",
        is_haitei=tsumo and table.wall == 0 and not rinshan,
        is_houtei=not tsumo and table.wall == 0 and events[-1]["type"] == "dahai",
        is_tenhou=first_turn and dealer, is_chiihou=first_turn and not dealer,
        player_wind=27 + (seat - r["oya"]) % 4, round_wind=index34(r["bakaze"]),
        options=OptionalRules(has_open_tanyao=True, has_aka_dora=True, has_double_yakuman=False))
    fresh = Tiles()  # indicators may be the same kind as tiles in the hand
    result = HandCalculator.estimate_hand_value(
        ids, win, melds, [fresh(t) for t in r["dora_markers"]], config,
        ura_dora_indicators=[fresh(t) for t in hora.get("ura_markers") or []])
    if result.error:
        return None
    cost = result.cost
    points = cost["main"] if not tsumo else (
        cost["main"] * 3 if dealer else cost["main"] + 2 * cost["additional"])
    return result, points


def name_yaku(log: list[dict], table: Table, hora: dict, last: str) -> dict | None:
    found = estimate(log, table, hora, last)
    if found is None:
        return None
    (result, points), honba = found, table.round["honba"]
    sticks = hora["deltas"][hora["actor"]] - points - 300 * honba
    if sticks < 0 and sticks != -300 * honba or sticks % 1000 and sticks != -300 * honba:
        return None  # the second winner of a double ron gets no honba
    return {"han": result.han, "fu": result.fu, "points": points,
            "names": [f"{y.name}" + (f" {y.han_closed or y.han_open}"
                                     if "Dora" in y.name else "") for y in result.yaku]}
