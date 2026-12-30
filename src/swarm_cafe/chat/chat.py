"""The chat's way in, and what the loop asks. All that is saved is numbered in one row with what the core saves."""

import sqlite3
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from functools import partial

from swarm_cafe.chat import questions, reading, saving, search, settling, waking
from swarm_cafe.chat.reading import Message, Place
from swarm_cafe.chat.saving import Post, React, Seen
from swarm_cafe.chat.search import Found
from swarm_cafe.chat.team import GENERAL, HUMAN, MANAGER, Member, Team
from swarm_cafe.chat.waking import Call, Newer, SessionWait
from swarm_cafe.core.inputs import RunEnded, RunFacts, need
from swarm_cafe.core.steps import insert, known, new_event
from swarm_cafe.core.told import TOLD, Told
from swarm_cafe.core.waiting import LlmQuestion
from swarm_cafe.store.db import Store

__all__ = ["Call", "Chat", "Newer", "Place", "Post", "React", "RunFacts", "Seen", "SessionWait"]

type _Saved = Post | React | Seen | Told
type _About = Callable[[sqlite3.Connection], int | None]  # its ticket


class Chat:
    def __init__(
        self,
        store: Store,
        clock: Callable[[], datetime],
        team: Team,
        changed: Callable[[], None],
        deciding: Callable[[sqlite3.Connection], list[LlmQuestion]],
        recorded: Callable[[_Saved, _About], AbstractContextManager[None]],
    ):
        """`changed` is called after something was saved. `deciding`: what a model has to decide about tickets.
        `recorded`: around what is saved, so that a refusal of the database is saved with the ticket it was about.

        A new one tries again what was given up.
        """
        self.team = team
        self._store = store
        self._clock = clock
        self._changed = changed
        self._deciding = deciding
        self._recorded = recorded
        with store.transaction() as con:
            last = con.execute("SELECT coalesce(max(id), 0) FROM event").fetchone()[0]
        self._pauses = waking.Pauses(since=last)

    def hand_in(self, given: Post | React | Seen) -> int:
        """Saves it and gives back its number, the first one when it's known already. `NotAllowed` says why not.

        `Newer` when a session doesn't know yet what others wrote there. It counts as shown to it from then on.
        """
        unseen: list[Message] = []
        with self._recorded(given, partial(_about, given=given)), self._store.transaction() as con:
            event = known(con, given.id)
            if event is not None:
                return event
            tagged = () if isinstance(given, Seen) else saving.check(con, self.team, given)
            if isinstance(given, Post):
                if given.run is not None and waking.is_session(con, given.run):
                    unseen = self._newer(con, given.run, given.place)
            if not unseen:
                event = new_event(con, self._clock().isoformat(), given.id)
                saving.save(con, event, self.team, given, tagged)
        if event is None:
            raise Newer(unseen)
        self._changed()
        return event

    def tell(self, one: Told) -> None:
        """Writes what you have to know where it belongs, once. It wakes nobody but who it says."""
        assert one.place is not None
        place = one.place
        if place.channel is not None and place.channel not in self.team.channels:  # nobody can write there any more
            place = Place(GENERAL)
        # until there is an employee who is that, the engineering manager is only a name
        author = next((member.name for member in self.team.members if member.role == one.author), MANAGER)
        add = partial(saving.add, author=author, place=place, text=one.text, told=one.key)
        with self._recorded(one, lambda _: place.ticket):

            def save(con: sqlite3.Connection, event: int) -> None:
                add(con, event)
                member = None if one.wakes is None else waking.with_fewest_runs(con, self.team, one.wakes)
                if member is not None:
                    insert(con, "chat_wake", message=event, employee=member.name, why="always")

            self._once(f"{TOLD}{one.key}", save)

    def asked(self, ticket: int) -> str | None:
        """Who was tagged to answer the question of this ticket. None: anybody with the role that is asked."""
        with self._store.transaction() as con:
            return questions.asked(con, self.team, ticket)

    # ---- calls: a model says who has to wake up ---------------------------------------------------------------------

    def call(self) -> Call | None:
        """What the next one would be about. None: there is no reason for one now."""
        with self._store.transaction() as con:
            return waking.next_call(con, self.team, self._pauses, self._clock())

    def start_call(self, id: str, run: RunFacts) -> int:
        """About everything that waits. Gives back the number of the run."""
        return self._once(id, lambda con, event: waking.start_call(con, event, self.team, run))

    def end_call(self, run: int, ending: RunEnded, chosen: Mapping[int, Sequence[str]] | None) -> None:
        """`chosen`: the names for each message it was about. None when it failed or broke off."""
        need(ending.run == run, f"this is the end of another run, {ending.run}")
        self._once(ending.id, lambda con, event: waking.end_call(con, event, self.team, ending, chosen))

    def pass_over(self, id: str, messages: Sequence[int]) -> None:
        """Instead of a call: nobody could wake up for these messages, so they wait no longer."""
        self._once(id, lambda con, _: waking.pass_over(con, self.team, messages))

    def followers(self, place: Place) -> list[Member]:
        with self._store.transaction() as con:
            return waking.followers(con, self.team, place)

    def messages(self, place: Place) -> list[Message]:
        """All that was written there, the first one first."""
        with self._store.transaction() as con:
            return reading.messages(con, place)

    def written_on(self, ticket: int, after: int, reader: str) -> list[Message]:
        """What others have written on a ticket since this event."""
        with self._store.transaction() as con:
            return reading.written_on(con, ticket, after, reader)

    def linked_epics(self, place: Place) -> list[int]:
        """The epics that come from there."""
        with self._store.transaction() as con:
            return reading.linked_epics(con, place)

    def outcome(self, message: Message) -> str | None:
        """What it settled, in words. None: there is nothing to say about it."""
        with self._store.transaction() as con:
            return settling.outcome(con, message)

    def instructions(self) -> list[str]:
        """What you want from every employee."""
        with self._store.transaction() as con:
            return reading.instructions(con)

    def place_of(self, message: int) -> Place | None:
        """The thread or the ticket it's in. None: there is no such message."""
        with self._store.transaction() as con:
            return reading.place_of(con, message)

    def find(self, words: str, last: int) -> list[Found]:
        """The messages and tickets that have all these words, the newest first."""
        with self._store.transaction() as con:
            return search.find(con, words, last)

    # ---- sessions: an employee was woken up -------------------------------------------------------------------------

    def sessions(self) -> list[SessionWait]:
        """Who has a reason to wake up now, or at `not_before`. Nobody does for what a model still has to decide."""
        with self._store.transaction() as con:
            questions = self._deciding(con)
            waking.wake_who_answers(con, self.team, questions, self._pauses)
            return waking.sessions(con, self.team, questions, self._pauses, self._clock())

    def start_session(
        self, id: str, run: RunFacts, employee: str, messages: Sequence[int], *, continues: int | None = None
    ) -> int:
        """`messages`: those of its `SessionWait`. `continues`: the halted session that goes on in this one, with all
        that was shown to it. Gives back the number of the run."""
        there = (self.team, run, employee, messages, continues)
        return self._once(id, lambda con, event: waking.start_session(con, event, *there))

    def by_number(self, messages: Sequence[int]) -> tuple[Message, ...]:
        """These messages, in this order."""
        with self._store.transaction() as con:
            there = reading.by_number(con, [*messages])
        return tuple(there[number] for number in messages)

    def newer(self, run: int, place: Place) -> list[Message]:
        """What others wrote there and this session doesn't know yet. It counts as shown to it from now on.

        What a model still has to decide isn't among it. That is for the next session.
        """
        with self._store.transaction() as con:
            return self._newer(con, run, place)

    def _newer(self, con: sqlite3.Connection, run: int, place: Place) -> list[Message]:
        return waking.newer(con, run, place, self._deciding(con), self._pauses.since)

    def read(self, run: int, place: Place) -> list[Message]:
        """All that was written there, but for what `newer` leaves out. It counts as shown to it from now on."""
        with self._store.transaction() as con:
            return waking.read(con, run, place, self._deciding(con), self._pauses.since)

    def unanswered(self, run: int) -> list[Message]:
        """What this session has seen and has to answer, and its employee hasn't answered in any session."""
        with self._store.transaction() as con:
            return waking.unanswered(con, run)

    def begun(self, run: int) -> list[str]:
        """What was done about the messages of this session in others that failed or broke off."""
        with self._store.transaction() as con:
            return waking.begun(con, run)

    def end_session(self, run: int, ending: RunEnded) -> None:
        need(ending.run == run, f"this is the end of another run, {ending.run}")
        self._once(ending.id, lambda con, event: waking.end_session(con, event, ending))

    def _once(self, id: str, save: Callable[[sqlite3.Connection, int], None]) -> int:
        """Like `hand_in`, for what the loop saves."""
        with self._store.transaction() as con:
            event = known(con, id)
            if event is not None:
                return event
            event = new_event(con, self._clock().isoformat(), id)
            save(con, event)
        self._changed()
        return event


def _about(con: sqlite3.Connection, given: Post | React | Seen) -> int | None:
    """The ticket it's on, or the one that it settles something for."""
    if isinstance(given, Post) and given.author == HUMAN:
        return settling.about(con, given.place)
    place = reading.place_of(con, given.message) if isinstance(given, React) else given.place
    return None if place is None else place.ticket
