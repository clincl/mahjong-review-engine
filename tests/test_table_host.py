"""The table host: one process, one table each, kept apart. Needs only the engine."""

import io
import json

import pytest

from mjtrainer.engine.tables import Host, serve


class Game:
    """Stands in for Match: no engines needed."""

    count = 0

    def __init__(self, judge, bots="human", east_only=False, alerts=True, casual=False,
                 position=None, source=None, real=None, by="H", on_save=None):
        Game.count += 1
        self.id, self.by, self.on_save = f"game{Game.count}", by, on_save
        self.n, self.waiting, self.over, self.rows, self.moves = 0, "move", False, [], {"1m": []}
        self.closed = self.gave_up = False
        self.source = source

    def begin(self):
        if self.source == "broken":
            raise ValueError("no such hand")

    def frame(self):
        return {"id": self.id, "n": self.n, "by": self.by, "waiting": self.waiting}

    def finished(self):
        return self.waiting == "game_end"

    def advance(self):
        self.n += 1
        self.on_save(self.id, {"hands": self.n})

    def back(self):
        return self.n > 0

    def act(self, move, drawn=False, sure=False):
        return {"mistake": True, "hands": "secret"} if move == "1m" and not sure else None

    def verdict(self, move):
        return {"actual": move, "hands": "secret"}

    def mistakes(self):
        return 3

    def snapshot(self):
        return {"id": self.id, "n": self.n}

    def give_up(self):
        self.gave_up = self.over = True
        self.on_save(self.id, {"gave_up": True})

    def close(self):
        self.closed = True


def ask(host, owner, op, **args):
    return host.handle({"owner": owner, "op": op, "by": "H", "bots": "human", "east_only": False,
                        "alerts": True, "casual": False, **args})


@pytest.fixture
def host():
    Game.count = 0
    clock = [0.0]
    made = Host(judge=object(), max_tables=2, idle=100, clock=lambda: clock[0], make=Game)
    made.now = clock
    return made


def test_two_players_have_separate_tables(host):
    a = ask(host, "alice", "new")["ok"]
    b = ask(host, "bob", "new")["ok"]
    assert a["id"] != b["id"]
    ask(host, "alice", "next")
    assert ask(host, "alice", "look")["ok"]["n"] == 1
    assert ask(host, "bob", "look")["ok"]["n"] == 0
    assert ask(host, "carol", "look")["ok"] is None


def test_the_number_of_open_tables_is_capped(host):
    ask(host, "alice", "new")
    ask(host, "bob", "new")
    refused = ask(host, "carol", "new")
    assert refused["error"]["status"] == 503 and "taken" in refused["error"]["detail"]
    assert "ok" in ask(host, "alice", "new")  # a player's own new game replaces theirs
    ask(host, "bob", "give_up")
    assert "ok" in ask(host, "carol", "new")


def test_a_table_nobody_touches_is_closed(host):
    ask(host, "alice", "new")
    old = host.seats["alice"].match
    host.now[0] = 50
    ask(host, "bob", "new")
    assert ask(host, "alice", "look")["ok"]["id"] == old.id  # still there: not idle for long
    host.now[0] = 500
    ask(host, "carol", "new")
    assert old.closed and ask(host, "alice", "look")["ok"] is None


def test_the_players_judges_apply_from_their_latest_request(host):
    ask(host, "alice", "new")
    assert ask(host, "alice", "next", by="C+Mortal")["ok"]["by"] == "C+Mortal"


def test_a_table_that_cannot_start_is_not_kept(host):
    refused = ask(host, "alice", "from", position={}, source="broken", real=None)
    assert refused["error"]["status"] == 422 and "cannot be rebuilt" in refused["error"]["detail"]
    assert "alice" not in host.seats and ask(host, "alice", "look")["ok"] is None


def test_a_playout_gives_up_the_game_it_replaces(host):
    ask(host, "alice", "new")
    old = host.seats["alice"].match
    ask(host, "alice", "from", position={}, source="game1:0", real=None)
    assert old.gave_up and old.closed


def test_refusals_say_why(host):
    assert ask(host, "alice", "next")["error"]["status"] == 409
    ask(host, "alice", "new")
    assert ask(host, "alice", "move", n=5, move="1m")["error"]["status"] == 409
    assert ask(host, "alice", "move", n=0, move="9z")["error"]["status"] == 422
    assert ask(host, "alice", "back")["error"]["detail"].startswith("There is no move")
    assert ask(host, "alice", "dance")["error"]["status"] == 400


def test_an_alert_holds_the_move_back_and_never_shows_hidden_hands(host):
    ask(host, "alice", "new")
    alert = ask(host, "alice", "move", n=0, move="1m")["ok"]["alert"]
    assert alert["row"] == {"mistake": True} and alert["raw"] == {"actual": "1m"}
    assert ask(host, "alice", "move", n=0, move="1m", sure=True)["ok"]["n"] == 1


def test_finished_hands_are_reported_once_and_with_their_owner(host):
    ask(host, "alice", "new")
    answer = ask(host, "alice", "next")
    assert answer["saves"] == [{"owner": "alice", "id": "game1", "record": {"hands": 1}}]
    assert ask(host, "alice", "look")["saves"] == []
    left = ask(host, "alice", "give_up")
    assert left["ok"] == {"id": "game1", "decisions": 0, "mistakes": 3}
    assert left["saves"][0]["record"] == {"gave_up": True}
    assert ask(host, "alice", "leave")["ok"] is None


def test_leaving_saves_a_game_in_progress_and_frees_the_table(host):
    ask(host, "alice", "new")
    answer = ask(host, "alice", "leave")
    assert answer["saves"][0]["record"] == {"gave_up": True} and "alice" not in host.seats


def test_the_process_speaks_one_json_line_each_way(host):
    lines = [json.dumps({"id": i, "owner": "alice", "op": op, "by": "H", "bots": "human",
                         "east_only": False, "alerts": True, "casual": False})
             for i, op in enumerate(["new", "next"])]
    out = io.StringIO()
    serve(host, iter([*lines, "not json\n", "\n"]), out)
    replies = [json.loads(line) for line in out.getvalue().splitlines()]
    by_id = {r["id"]: r for r in replies}
    assert len(replies) == 3 and by_id[None]["error"]["status"] == 500
    assert {by_id[0].get("ok") and "new", by_id[1].get("ok") and "next"} <= {"new", "next", None}


def test_one_self_play_run_at_a_time():
    now = [0.0]
    host = Host(judge=object(), idle=60, clock=lambda: now[0])
    assert ask(host, "a", "bots_start") == {"ok": None, "saves": []}
    for who in ("b", "a"):
        refused = ask(host, who, "bots_start")["error"]
        assert refused["status"] == 409 and "one self-play run at a time" in refused["detail"]
    assert ask(host, "b", "bots_stop") == {"ok": None, "saves": []}  # not theirs to stop
    assert ask(host, "b", "bots_hand")["error"]["status"] == 409
    ask(host, "a", "bots_stop")
    assert "ok" in ask(host, "b", "bots_start")
    now[0] = 61  # left alone: the next one who asks gets it
    assert "ok" in ask(host, "a", "bots_start")


def test_a_game_is_kept_put_aside_and_taken_up_again(host):
    host.restore = lambda judge, kept, by, on_save: Game(judge, by=by, on_save=on_save)
    assert ask(host, "a", "new")["table"]["n"] == 0
    assert ask(host, "a", "next")["table"]["n"] == 1
    assert ask(host, "a", "suspend")["ok"] is None and not host.seats
    assert ask(host, "a", "suspend")["ok"] is None  # nothing to put aside
    assert ask(host, "a", "next")["error"]["status"] == 409
    assert ask(host, "a", "resume", game={})["ok"]["waiting"] == "move"
    assert ask(host, "a", "give_up")["table"]["done"]


def test_a_tab_left_behind_changes_nothing(host):
    old = ask(host, "alice", "new")["ok"]["id"]
    new = ask(host, "alice", "new")["ok"]["id"]
    for op in ("next", "back", "give_up", "suspend", "move"):
        refused = ask(host, "alice", op, at=old, n=0, move="9z")
        assert refused["error"]["status"] == 409 and refused["saves"] == []
    assert ask(host, "alice", "next", at=new, at_n=7)["error"]["status"] == 409
    assert ask(host, "alice", "look")["ok"] == {"id": new, "n": 0, "by": "H", "waiting": "move"}
    assert ask(host, "alice", "next", at=new, at_n=0)["ok"]["n"] == 1
