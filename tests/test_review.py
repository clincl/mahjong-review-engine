import numpy as np

from mjtrainer.engine.review import Reviewer, chosen_action, masked, tile_index


def option(action, p, loss):
    return {"action": action, "p_miai": p, "loss": loss, "win": 0.5, "win_points": 4000}


def judge(mortal_riichi_tile):
    row = {"actual": "riichi:3m", "options": [option("riichi:6m", 0.98, 0.0),
                                              option("riichi:3m", 0.01, 0.6)]}
    first = np.zeros(46)
    first[37] = 1.0
    second = np.zeros(46)
    second[tile_index(mortal_riichi_tile)] = 1.0
    Reviewer._judge(row, first, np.zeros(3), 0, second)
    return row["mistake"]


def test_wrong_riichi_tile_needs_both_judges():
    assert judge("6m") is True
    assert judge("3m") is False


def test_judges_never_see_hidden_tiles():
    deal = {"type": "start_kyoku", "tehais": [["1m"] * 13, ["2m"] * 13, ["3m"] * 13, ["4m"] * 13]}
    seen = masked(deal, 2)["tehais"]
    assert seen[2] == ["3m"] * 13
    assert all(h == ["?"] * 13 for s, h in enumerate(seen) if s != 2)
    assert masked({"type": "tsumo", "actor": 0, "pai": "5m"}, 2)["pai"] == "?"
    assert masked({"type": "tsumo", "actor": 2, "pai": "5m"}, 2)["pai"] == "5m"


def test_intent_is_unknown_when_someone_else_calls_first():
    cut = {"type": "dahai", "actor": 0, "pai": "5m", "tsumogiri": False}
    pon = {"type": "pon", "actor": 1, "target": 0, "pai": "5m", "consumed": ["5m", "5m"]}
    assert chosen_action([cut, pon], 0, 2) is None
    assert chosen_action([cut, {"type": "tsumo", "actor": 1, "pai": "?"}], 0, 2) == "pass"
