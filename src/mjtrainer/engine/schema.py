"""What the trainer needs to know about a review without loading an engine."""

from __future__ import annotations

SCHEMA = 4
READABLE = (3, 4)  # 3 has no extra judges and no opponents' hands, but still works
# A mistake needs both judges to reject the move AND a real cost, so style choices stay out.
REJECT_P = 0.05
MIN_LOSS = 0.15


def family(action: str) -> str:
    """Mortal picks "riichi" first and the discard second; Miai picks both at once."""
    return action.split(":")[0]


def chi_kind(pai: str, consumed: list[str]) -> str:
    n = int(pai[0])
    return ["chi_low", "chi_mid", "chi_high"][sum(int(c[0]) < n for c in consumed)]


def action_of(e: dict) -> str:
    k = e["type"]
    if k == "dahai":
        return e["pai"]
    if k == "reach_dahai":
        return f"riichi:{e['pai']}"
    if k == "chi":
        return chi_kind(e["pai"], e["consumed"])
    return {"pon": "pon", "daiminkan": "kan", "ankan": "kan", "kakan": "kan", "hora": "win",
            "ryukyoku": "abort", "none": "pass"}[k]


def masked(e: dict, me: int) -> dict:
    """The event as our seat saw it, so a judge never gets hidden information."""
    e = {k: v for k, v in e.items() if k != "reason"}
    if e["type"] == "start_kyoku":
        e["tehais"] = [h if s == me else ["?"] * 13 for s, h in enumerate(e["tehais"])]
    elif e["type"] == "tsumo" and e["actor"] != me:
        e["pai"] = "?"
    return e
