import pytest

from mjtrainer.engine.convert import decode_meld, tile


def test_tiles():
    assert tile(0) == "1m"
    assert tile(16) == "5mr"
    assert tile(17) == "5m"
    assert tile(88) == "5sr"
    assert [tile(108 + 4 * i) for i in range(7)] == list("ESWNPFC")


@pytest.mark.parametrize("m,kind", [(42539, "pon"), (51817, "pon"), (52399, "chi")])
def test_meld_kinds(m, kind):
    e = decode_meld(0, m)
    assert e["type"] == kind
    assert len(e["consumed"]) == 2
