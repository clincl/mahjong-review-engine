"""Bot self-play at the table: a bot in every seat, noting each turn where riichi is legal."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from .match import Match
from .schema import action_of

if TYPE_CHECKING:
    from .review import Reviewer

BOT = "H"  # tuned on human games, so its tenpai hands look like the ones you meet
BUSY = ("The bots are already playing. Only one self-play run at a time: "
        "try again when it has finished.")


class Seats(Match):
    """The practice table with a bot in every seat."""

    def __init__(self, judge: Reviewer, seed: int | None = None) -> None:
        # no advisers: nobody sits behind a chair here
        players = SimpleNamespace(miai=SimpleNamespace(session=judge.miai.session, OTHERS=()))
        super().__init__(players, seat=0, seed=seed)

    def _deal(self) -> None:
        self.bots = dict.fromkeys(range(4), BOT)
        super()._deal()
        self.found: list[tuple[int, int, dict]] = []  # (seat, event number, the spot's gist)

    def save(self) -> None:
        pass  # whoever asked for the game keeps the spots, not the game

    def play_hand(self) -> list[dict]:
        """Play one hand to its end and return its log."""
        while True:
            if self._step():
                self._finish_hand()
                return json.loads(self.hand.log())
            acting = self.hand.can_act()
            outs = list(self.pool.map(
                lambda s: self._feed(self.sessions[s], s, False), range(4)))
            for seat in range(4):
                if acting[seat]:
                    self._note(seat, outs[seat])
                    self.reactions[seat] = self._bot_move(seat, outs[seat])

    def next_hand(self) -> None:
        self._next_hand()

    def close(self) -> None:
        self._close()
        self.pool.shutdown(wait=False)

    def _note(self, seat: int, out: dict) -> None:
        moves = [action_of(c["mjai"]) for c in out.get("top_k", [])]
        if any(m.startswith("riichi:") for m in moves):
            gist = {"board": self.table.view(seat), "options": [{"action": a} for a in moves]}
            # the event's number counts the start_game put before the hand's log
            self.found.append((seat, self.seen, gist))
