"""Which judges decide what counts as a mistake: the rules that re-read a saved decision.

Pure functions of a decision and a choice of judges, so the table engine can use them alone.
"""

from __future__ import annotations

from .schema import MIN_LOSS, REJECT_P, family
from .table import plain

TOLERANCE = 0.05  # pt. A move this close to the best one counts as right.

JUDGES = {  # in the order a combination names them; the first one's costs are shown
    "H": ("Miai H", ("Avoids 4th like C, but its weights were tuned on human games, so it expects "
                    "opponents who play like people. The closest match to Tenhou ranked play.")),
    "A": ("Miai A", ("Chases 1st: takes more risk for the top spot and accepts more 4ths.")),
    "B": ("Miai B", ("Balanced: values every place step about the same.")),
    "C": ("Miai C", ("Avoids 4th, scoring places the way Tenhou's Houou ranking pays them "
                    "(+30/+15/0/-45). Trained against other bots.")),
    "Mortal": ("Mortal", ("A separate AI built by other people, so a truly independent second "
                         "opinion. The strictest. It gives no cost, so costs come from Miai C.")),
}
DEFAULT = "H"
LEGACY = "agreed"  # the old default: Miai C and Mortal reject it AND name the same better move
LIKED = 0.25  # Mortal gives no cost, so a move it picks this often counts as right too


def parse(key: str) -> tuple[str, ...] | None:
    """"H+C+Mortal" -> ("H", "C", "Mortal"): every judge chosen must reject a move."""
    parts = key.split("+")
    if not parts or len(set(parts)) != len(parts) or not all(p in JUDGES for p in parts):
        return None
    return tuple(j for j in JUDGES if j in parts)


def key_of(judges) -> str:
    return "+".join(j for j in JUDGES if j in judges)


def valid(key: str) -> bool:
    return key == LEGACY or parse(key) is not None


def name(key: str) -> str:
    if key == LEGACY:
        return "Miai C and Mortal, agreeing on the better move"
    judges = parse(key) or ()
    if len(judges) == len(JUDGES):
        return "All five judges"
    names = [JUDGES[j][0] for j in judges]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def mortal_pick(d: dict) -> dict | None:
    """Mortal only says "riichi", so take the riichi tile Miai C likes most."""
    pick = d["best_mortal"]
    return next((o for o in d["options"]
                 if plain(family(o["action"])) == plain(pick)), None)


def regrade(d: dict, grader: str) -> dict:
    """The decision as `grader` sees it, best move first. Unchanged when it was never asked.

    With several judges a move is a mistake only when every one of them rejects it. They may
    still name different better moves: all of those count as right, the smallest cost is shown,
    and `bests` keeps each judge's pick. A judge with no opinion on this spot is left out.
    """
    judges = parse(grader)
    if grader == LEGACY or not judges:
        return d
    if len(judges) == 1:
        return _one(d, judges[0])
    seen = {j: r for j in judges if (r := _one(d, j)).get("grader") == j}
    if not seen:
        return d
    if len(seen) == 1:
        return {**next(iter(seen.values())), "grader": grader}
    base = next(iter(seen.values()))
    right = list(dict.fromkeys(a for r in seen.values() for a in accepted(r)))
    return {**base, "grader": grader, "accepted": right,
            "mistake": all(r["mistake"] for r in seen.values()),
            "loss": min(r["loss"] for r in seen.values()),
            "bests": {JUDGES[j][0]: r["best"] for j, r in seen.items()}}


def _one(d: dict, grader: str) -> dict:
    if grader == "Mortal":
        best = mortal_pick(d)
        if best is None:
            return d
        options = [{**o, "loss": round(max(0.0, o["loss"] - best["loss"]), 3)}
                   for o in d["options"] if o is not best]
        options = [{**best, "loss": 0.0}, *options]
        right = [o["action"] for o in options if o["action"] == best["action"]
                 or o["p_mortal"] >= LIKED and family(o["action"]) != family(best["action"])]
        mine = next(o for o in options if o["action"] == d["actual"])
        wrong = (plain(family(mine["action"])) != plain(d["best_mortal"])
                 and mine["p_mortal"] < REJECT_P)
        return {**d, "options": options, "best": best["action"], "accepted": right,
                "loss": mine["loss"], "mistake": wrong, "judges_agree": True, "grader": grader,
                "best_miai": d["best"], "cost_by": "Miai C"}
    views = {o["action"]: {"p": o["p_miai"], "loss": o["loss"]} if grader == "C"
             else o.get("judges", {}).get(grader) for o in d["options"]}
    if not all(views.values()):
        return d
    options = sorted(({**o, "loss": views[o["action"]]["loss"]} for o in d["options"]),
                     key=lambda o: o["loss"])
    mine = views[d["actual"]]
    return {**d, "options": options, "best": options[0]["action"], "loss": mine["loss"],
            "mistake": mine["p"] < REJECT_P and mine["loss"] >= MIN_LOSS, "judges_agree": True,
            "grader": grader, "best_miai": d["best"], "cost_by": JUDGES[grader][0]}


def regrade_review(r: dict, grader: str) -> dict:
    if grader == LEGACY or "decisions" not in r:
        return r
    return {**r, "grader": grader, "decisions": [regrade(d, grader) for d in r["decisions"]]}


def accepted(d: dict) -> list[str]:
    return d.get("accepted") or [o["action"] for o in d["options"] if o["loss"] <= TOLERANCE]


def debatable(d: dict) -> bool:
    """Miai H has the same goal but knows human opponents. If it likes a mistake, do not ask it.

    Only for the default grading: when you choose one AI yourself, its word is final.
    """
    if "grader" in d:
        return False
    mine = next(o for o in d["options"] if o["action"] == d["actual"])
    h = mine.get("judges", {}).get("H")
    return bool(d["mistake"] and h and h["loss"] <= TOLERANCE)
