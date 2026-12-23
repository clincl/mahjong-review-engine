"""Board arithmetic from one seat's view: ukeire, safe tiles, dora and score gaps.

Everything here uses only the `board` of a decision, so it never sees hidden tiles.
"""

from __future__ import annotations

from functools import lru_cache

from mahjong.shanten import Shanten

from .table import TILES34, index34, plain

WINDS = "ESWN"


# --- counting -------------------------------------------------------------------------------

def counts(tiles: list[str]) -> list[int]:
    c = [0] * 34
    for t in tiles:
        c[index34(t)] += 1
    return c


def held(board: dict) -> list[str]:
    """Our concealed tiles, with the drawn one."""
    return [*board["hand"], *([board["drawn"]] if board["drawn"] else [])]


def without(tiles: list[str], *gone: str) -> list[str]:
    """Tiles minus `gone`; a red five and a normal five may stand in for each other."""
    left = list(tiles)
    for t in gone:
        left.remove(t if t in left else next(x for x in left if plain(x) == plain(t)))
    return left


def seen(board: dict) -> list[int]:
    """Copies of each tile we can see. A called tile is counted in the meld, not the river."""
    tiles = held(board) + list(board["dora_markers"])
    for p in board["players"]:
        tiles += [r["pai"] for r in p["river"] if not r["called"]]
        tiles += [t for m in p["melds"] for t in m["tiles"]]
    return counts(tiles)


# --- speed ----------------------------------------------------------------------------------

@lru_cache(maxsize=400_000)
def _shanten(have: tuple[int, ...]) -> int:
    """Remembered, so the page stays quick when one more game joins the reviewed ones."""
    return Shanten.calculate_shanten(list(have))


def shanten(tiles: list[str]) -> int:
    """Shape only (0 = tenpai, -1 = complete). Pass concealed tiles; missing sets are melds."""
    return _shanten(tuple(counts(tiles)))


def ukeire(board: dict, tiles: list[str]) -> tuple[int, dict[str, int]]:
    """Shanten of a hand waiting to draw, and the unseen copies of each tile that improves it."""
    now, have, visible = shanten(tiles), counts(tiles), seen(board)
    out = {}
    for i, t in enumerate(TILES34):
        left = 4 - visible[i]
        if left <= 0 or have[i] >= 4:
            continue
        have[i] += 1
        if _shanten(tuple(have)) < now:
            out[t] = left
        have[i] -= 1
    return now, out


def after_discard(board: dict, tile: str) -> tuple[int, int]:
    """(shanten, number of useful unseen tiles) once `tile` is discarded."""
    n, waits = ukeire(board, without(held(board), tile))
    return n, sum(waits.values())


def waits(board: dict, tile: str) -> dict:
    """What the hand waits on once `tile` is discarded, by tiles we can see.

    Tenpai: every winning tile with its unseen copies (0 if all four are in sight), and whether
    one of them is in our own river (furiten: a win only by tsumo). Otherwise shanten and the
    number of unseen tiles that bring the hand closer.
    """
    rest = without(held(board), tile)
    n = shanten(rest)
    if n != 0:
        _, useful = ukeire(board, rest)
        return {"shanten": n, "total": sum(useful.values())}
    have, visible = counts(rest), seen(board)
    mine = next(p for p in board["players"] if p["seat"] == board["seat"])
    river = {plain(r["pai"]) for r in mine["river"]} | {plain(tile)}
    tiles = []
    for i, t in enumerate(TILES34):
        if have[i] >= 4:
            continue  # a fifth copy does not exist
        have[i] += 1
        if _shanten(tuple(have)) < 0:
            tiles.append({"tile": t, "left": max(0, 4 - visible[i])})
        have[i] -= 1
    return {"shanten": 0, "total": sum(w["left"] for w in tiles), "tiles": tiles,
            "furiten": any(w["tile"] in river for w in tiles)}


def after_call(board: dict, action: str, pai: str) -> int:
    """Best shanten after calling `pai` and discarding."""
    if action == "pon":
        used = [pai, pai]
    else:
        n, s = int(pai[0]), pai[1]
        used = [f"{n + d}{s}" for d in
                {"chi_low": (1, 2), "chi_mid": (-1, 1), "chi_high": (-2, -1)}[action]]
    rest = without(board["hand"], *used)
    return min(shanten(without(rest, t)) for t in set(rest))


# --- safety ---------------------------------------------------------------------------------

def discard_orders(board: dict) -> list[list[tuple[int, str, bool]]]:
    """Every order of the discards, as (seat, tile, riichi), that the rivers and calls allow.

    Usually one. Two calls of the same tile from the same player can fit either way round.
    """
    rivers = [p["river"] for p in board["players"]]
    total = sum(map(len, rivers))
    calls = [(p["seat"], m["from"], m["called"]) for p in board["players"]
             for m in p["melds"] if m["called"]]  # each player's in the order made
    found: list[tuple[int, list]] = []  # (who is next, the order)

    def walk(seat: int, ptr: tuple, used: frozenset, done: list) -> None:
        if len(done) == total:
            found.append((seat, done))
            return
        if ptr[seat] >= len(rivers[seat]):
            return
        r = rivers[seat][ptr[seat]]
        ptr = tuple(n + (i == seat) for i, n in enumerate(ptr))
        done = [*done, (seat, r["pai"], r["riichi"])]
        if not r["called"]:
            walk((seat + 1) % 4, ptr, used, done)
            return
        for k, (caller, source, tile) in enumerate(calls):
            if (k in used or source != seat or tile != r["pai"]
                    or any(j not in used and c[0] == caller for j, c in enumerate(calls[:k]))
                    or any(x["riichi"] for x in rivers[caller][:ptr[caller]])):  # no calls then
                continue
            walk(caller, ptr, used | {k}, done)

    walk(board["oya"], (0, 0, 0, 0), frozenset(), [])
    if len(held(board)) % 3 == 2:  # our turn: the order has to end with us
        found = [f for f in found if f[0] == board["seat"]] or found
    return [order for _, order in found]


def discard_order(board: dict) -> list[tuple[int, str, bool]] | None:
    """All discards in time order (see discard_orders: the first, where there are several)."""
    return next(iter(discard_orders(board)), None)


def safe_tiles(board: dict, seat: int) -> tuple[set[str], set[str]]:
    """(genbutsu, passed) against one opponent.

    genbutsu: in their river, or discarded by anyone since they declared riichi.
    passed: let go since their last turn, so only safe until they draw again.
    Where the calls leave the order open, only what holds in every order counts.
    """
    river = board["players"][seat]["river"]
    own = {plain(r["pai"]) for r in river}
    orders = discard_orders(board)
    if not orders or not river:
        return own, set()
    genbutsu, passed = [], []
    for order in orders:
        if len(held(board)) % 3 == 1:  # a call decision: someone may still win on the last tile
            order = order[:-1]
        mine = [i for i, (who, _, _) in enumerate(order) if who == seat]
        declared = [i for i in mine if order[i][2]]
        since = declared[0] if declared else mine[-1] if mine else len(order)
        later = own | {plain(t) for _, t, _ in order[since:]}
        genbutsu.append(later if declared else own)
        passed.append(later)
    sure = set.intersection(*genbutsu)
    return sure, set.intersection(*passed) - sure


def tile_safety(board: dict, seat: int, tile: str) -> str:
    """genbutsu | passed | honor | no_chance | suji | one_chance | half_suji | no_suji.

    The last five are about two-sided waits: no_chance and one_chance come from tiles we can see
    (0 or 1 copy left of a tile the wait needs), suji from the opponent's genbutsu.
    """
    t = plain(tile)
    genbutsu, passed = safe_tiles(board, seat)
    if t in genbutsu:
        return "genbutsu"
    if t in passed:
        return "passed"
    if len(t) == 1:
        return "honor"
    n, s = int(t[0]), t[1]
    visible = seen(board)
    # Each two-sided wait on n: the two tiles held, and the other end of the wait.
    sides = [(n + d, n + 2 * d, n + 3 * d) for d in (-1, 1) if 1 <= n + 3 * d <= 9]
    state = []
    for a, b, end in sides:
        left = min(4 - visible[index34(f"{x}{s}")] for x in (a, b))
        state.append("no_chance" if left <= 0 else "suji" if f"{end}{s}" in genbutsu
                     else "one_chance" if left == 1 else "open")
    if "open" not in state:
        return max(state, key=["no_chance", "suji", "one_chance"].index)
    return "half_suji" if {"no_chance", "suji"} & set(state) else "no_suji"


# --- value and score ------------------------------------------------------------------------

def dora_of(marker: str) -> str:
    m = plain(marker)
    if len(m) == 2:
        return f"{int(m[0]) % 9 + 1}{m[1]}"
    ring = "ESWN" if m in "ESWN" else "PFC"
    return ring[(ring.index(m) + 1) % len(ring)]


def dora_value(board: dict, tile: str) -> int:
    """Han this one tile adds as dora or red five."""
    return tile.endswith("r") + sum(dora_of(m) == plain(tile) for m in board["dora_markers"])


def places(board: dict) -> list[int]:
    """Place (1-4) of each seat now. Ties go to the earlier starting seat, as on Tenhou."""
    order = sorted(range(4), key=lambda s: (-board["scores"][s], s))
    return [order.index(s) + 1 for s in range(4)]


def seat_wind(board: dict, seat: int) -> str:
    return WINDS[(seat - board["oya"]) % 4]
