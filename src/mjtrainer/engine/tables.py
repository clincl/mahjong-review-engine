"""The table host: practice games for several players in one process.

The web app never loads the game engine. It starts this process and sends one JSON object per
line on its input: {"id", "owner", "op", "by", ...}, and gets {"id", "ok", "saves"} or
{"id", "error": {"status", "detail"}} back. `owner` says whose table it is: each owner has one
table, at most MAX_TABLES are open at once, and one left alone for IDLE seconds is closed (what
was played is already saved: a hand is saved as it ends). `by` is the player's choice of
judges and of the rule between them, as one string (see grading.parse).

The `bots_*` ops are self-play, apart from those tables: one run at a time, whoever asks. The asker
starts it, then has it deal a game, play it hand by hand and review turns, and stops it. A run left
alone for IDLE seconds is given to the next one who asks.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from .bots import BUSY, Seats
from .convert import Game
from .match import Match

MAX_TABLES = int(os.environ.get("MJ_TABLES", "4"))
IDLE = 30 * 60  # seconds
NO_GAME = "No game is running. Start a new one."


class Refused(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


class Seat:
    def __init__(self, now: float) -> None:
        self.lock = threading.RLock()
        self.match: Match | None = None
        self.last = now
        self.saves: list[dict] = []


class Run:
    """The self-play run: whose it is, and the game its bots are playing."""

    def __init__(self, owner: str, now: float) -> None:
        self.owner, self.last = owner, now
        self.lock = threading.RLock()
        self.table: Seats | None = None

    def close(self) -> None:
        with self.lock:
            if self.table:
                self.table.close()
                self.table = None


class Host:
    def __init__(self, judge=None, max_tables: int = MAX_TABLES, idle: float = IDLE,
                 clock: Callable[[], float] = time.monotonic, make=Match, restore=Match.restore) -> None:
        self._judge, self.max_tables, self.idle, self.clock = judge, max_tables, idle, clock
        self.make, self.restore = make, restore  # the game to play: a test puts a stand-in here
        self.seats: dict[str, Seat] = {}
        self.bots: Run | None = None
        self._guard = threading.Lock()
        self._loading = threading.Lock()

    def judge(self):
        """The bots and judges, loaded once for every table."""
        with self._loading:
            if self._judge is None:
                from .review import Reviewer

                self._judge = Reviewer()
            return self._judge

    def handle(self, request: dict) -> dict:
        owner, op = request["owner"], request["op"]
        seat: Seat | None = None
        try:
            if op.startswith("bots_"):
                return {"ok": self._bots(owner, op, request), "saves": []}
            if op in ("new", "from", "resume"):
                seat = self._sit(owner)
                with seat.lock:
                    self._start(seat, owner, op, request)
                    return self._answer(seat, seat.match.frame(), seat.match)
            seat = self.seats.get(owner)
            if op == "look":
                if seat is None or seat.match is None:
                    return {"ok": None, "saves": []}
                with seat.lock:
                    return self._answer(seat, seat.match.frame())
            if seat is None or seat.match is None:
                if op in ("leave", "suspend"):
                    return {"ok": None, "saves": []}
                raise Refused(409, NO_GAME)
            with seat.lock:
                seat.last = self.clock()
                if (request.get("at") not in (None, seat.match.id)
                        or request.get("at_n") not in (None, seat.match.n)):
                    raise Refused(409, "The table has moved on. Reload the page.")
                seat.match.by = request.get("by", seat.match.by)
                match = seat.match
                return self._answer(seat, self._play(seat, owner, op, request), match)
        except Refused as e:
            saves = []
            if seat:
                saves, seat.saves = seat.saves, []
            return {"error": {"status": e.status, "detail": e.detail}, "saves": saves}

    def _bots(self, owner: str, op: str, request: dict):
        with self._guard:
            now, run = self.clock(), self.bots
            if op == "bots_start":
                if run and now - run.last <= self.idle:
                    raise Refused(409, BUSY)
                if run:
                    run.close()
                self.bots = Run(owner, now)
                return None
            if run is None or run.owner != owner:
                if op == "bots_stop":
                    return None
                raise Refused(409, "This self-play run has ended.")
            run.last = now
            if op == "bots_stop":
                self.bots = None
        with run.lock:
            if op == "bots_stop":
                run.close()
                return None
            if op == "bots_game":
                run.close()
                run.table = Seats(self.judge(), request["seed"])
                return None
            if op == "bots_hand" and run.table:
                table = run.table
                log = table.play_hand()
                hand = {"log": log, "found": table.found, "scores": list(table.scores)}
                table.next_hand()
                return {**hand, "over": table.over}
            if op == "bots_review":
                game = Game([""] * 4, [0] * 4, [0.0] * 4, 0x08, request["scores"],
                            request["events"])
                return self.judge().review(game, request["seat"], set(request["only"]))
            raise Refused(400, "Unknown request.")

    def _answer(self, seat: Seat, result, match=None) -> dict:
        """With `match`, also how to come back to it: its snapshot, or that it is finished."""
        saves, seat.saves = seat.saves, []
        reply = {"ok": result, "saves": saves}
        if match is not None:
            done = match.gave_up or match.finished()
            reply["table"] = {"id": match.id, "done": True} if done else match.snapshot()
        return reply

    def _sit(self, owner: str) -> Seat:
        """A place for this owner's new table, or Refused when all are taken."""
        with self._guard:
            self._reap()
            if owner not in self.seats and len(self.seats) >= self.max_tables:
                raise Refused(503, "All the practice tables are taken. Try again shortly.")
            seat = self.seats.setdefault(owner, Seat(self.clock()))
            seat.last = self.clock()
            return seat

    def _reap(self) -> None:
        """Close the tables nobody has touched for a long time."""
        now = self.clock()
        for owner, seat in list(self.seats.items()):
            if now - seat.last > self.idle and seat.lock.acquire(blocking=False):
                try:
                    del self.seats[owner]
                    if seat.match:
                        seat.match.close()
                finally:
                    seat.lock.release()

    def _start(self, seat: Seat, owner: str, op: str, request: dict) -> None:
        old, seat.match = seat.match, None
        if old is not None:
            if op == "from" and not old.over:  # a play-out gives up the game in progress
                old.give_up()
            old.close()

        def kept(game: str, record: dict) -> None:
            seat.saves.append({"owner": owner, "id": game, "record": record})

        by = request["by"]
        try:
            if op == "resume":
                match = self.restore(self.judge(), request["game"], by=by, on_save=kept)
            elif op == "new":
                match = self.make(self.judge(), request["bots"], request["east_only"],
                              request["alerts"], casual=request["casual"], by=by, on_save=kept)
            else:
                match = self.make(self.judge(), request["bots"], request.get("east_only", False),
                              alerts=request["alerts"], casual=request["casual"],
                              position=request["position"],
                              source=request["source"], real=request["real"], by=by,
                              on_save=kept)
            if op != "resume":
                match.begin()
        except ValueError as e:
            self._leave(seat, owner)
            raise Refused(422, f"This hand cannot be rebuilt: {e}.") from None
        except BaseException:
            self._leave(seat, owner)
            raise
        seat.match = match

    def _leave(self, seat: Seat, owner: str) -> None:
        with self._guard:
            if self.seats.get(owner) is seat:
                del self.seats[owner]

    def _play(self, seat: Seat, owner: str, op: str, request: dict):
        match = seat.match
        if op == "suspend":
            match.close()
            self._leave(seat, owner)
            return None
        if op == "next":
            match.advance()
            return match.frame()
        if op == "back":
            if not match.back():
                raise Refused(409, "There is no move to go back to in this hand.")
            return match.frame()
        if op == "move":
            return self._move(match, request)
        if op in ("give_up", "leave"):
            summary = None
            if op == "give_up" or match.waiting != "game_end":
                match.give_up()
                summary = {"id": match.id, "decisions": len(match.rows),
                           "mistakes": match.mistakes()}
            self._leave(seat, owner)
            return summary
        raise Refused(400, "Unknown request.")

    def _move(self, match: Match, request: dict):
        if match.waiting != "move" or request["n"] != match.n:
            raise Refused(409, "The table has moved on. Reload the page.")
        move = request["move"]
        if move not in match.moves:
            raise Refused(422, "That move is not legal here.")
        which = {k: request[k] for k in ("red", "kan") if request.get(k) is not None}
        row = match.act(move, request.get("drawn", False), request.get("sure", False), **which)
        if row:  # the hidden hands stay hidden while the hand is still being played
            seen, raw = ({k: v for k, v in x.items() if k != "hands"}
                         for x in (row, match.verdict(move)))
            return {"alert": {"row": seen, "raw": raw}}
        match.advance()
        return match.frame()


def serve(host: Host, lines, out) -> None:
    """Answer every request line, each on its own thread so one slow table holds up no other."""
    writing = threading.Lock()

    def answer(line: str) -> None:
        request = {}
        try:
            request = json.loads(line)
            reply = host.handle(request)
        except Exception:  # noqa: BLE001 - one bad request must not stop the others
            traceback.print_exc()
            reply = {"error": {"status": 500, "detail": "The practice table failed."}}
        reply["id"] = request.get("id")
        with writing:
            out.write(json.dumps(reply, ensure_ascii=False) + "\n")
            out.flush()

    with ThreadPoolExecutor(16) as pool:
        for line in lines:
            if line.strip():
                pool.submit(answer, line)


def main() -> None:
    out, sys.stdout = sys.stdout, sys.stderr  # only replies go to the app; anything else is a log
    serve(Host(), sys.stdin, out)


if __name__ == "__main__":
    main()
