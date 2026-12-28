"""Moves the tickets: asks their transitions, takes one at a time, and asks again until nothing moves.

It never asks a model. What one has to decide is saved as a question, and the answer is handed in like all other work.
"""

import json
import sqlite3
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import datetime
from functools import partial
from typing import Any

from statemachine.exceptions import TransitionNotAllowed

from swarm_cafe.chat import questions, waking
from swarm_cafe.chat.chat import Chat, Post, React, Seen
from swarm_cafe.chat.team import NOBODY, Team
from swarm_cafe.core import handin, runs, shown, told, waiting
from swarm_cafe.core.inputs import FolderSeen, Input, MainMoved, NotAllowed, ProviderReady, Reorder
from swarm_cafe.core.runs import NextTry, ProviderWait, Run, Work
from swarm_cafe.core.shown import (
    Conflict,
    FailedGate,
    InTheWay,
    MainToBring,
    OpenEpic,
    Place,
    Release,
    Sending,
    Shown,
    Task,
)
from swarm_cafe.core.steps import Step, insert, known, new_event, take
from swarm_cafe.core.told import BUG, Told
from swarm_cafe.core.waiting import LlmQuestion, Waiting
from swarm_cafe.store import facts as stored
from swarm_cafe.store.db import Refused, Store
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.choose import Choice, choose
from swarm_cafe.workflow.epic import not_agreed
from swarm_cafe.workflow.shared import unbuilt
from swarm_cafe.workflow.types import FINAL, Facts, Level, Machine, State

# Comments that can be answered, and no model has said yet whether they ask something. One that is asked alone already
# stays so, whatever its ticket does
_UNDECIDED = """r.kind = 'comment' AND r.news IS NOT NULL AND r.asks IS NULL
  AND NOT EXISTS (SELECT 1 FROM llm_question q WHERE q.comment = r.id AND q.transitions = '[]')"""


class _OnlyAsked(Exception):
    """Takes back what was only tried."""


class Core:
    """The only one that moves tickets. A new one asks every open ticket again."""

    def __init__(
        self,
        store: Store,
        clock: Callable[[], datetime],
        machines: Mapping[Level, Machine] = MACHINES,
        team: Team = NOBODY,
    ):
        self._store = store
        self._clock = clock
        self._machines = machines
        self._refused: set[int] = set()  # tickets whose step the database refused; only changed code can help
        self._quiet: set[int] = set()  # epics where nothing moves until something new comes in
        # what a model still has to decide holds up whoever answers the message that it's about
        deciding = partial(waiting.questions, machines=machines, refused=self._refused)
        self.chat = Chat(store, clock, team, self._quiet.clear, deciding, self._recorded)
        store.allow(move for machine in machines.values() for move in machine.moves())
        self._began_after = self.last_event()  # what failed before that is tried again

    # ---- what comes in ----------------------------------------------------------------------------------------------

    def hand_in(self, given: Input) -> int:
        """Saves it and gives back its number. It moves nothing yet. `NotAllowed` says why something isn't taken."""
        with self._recorded(given, lambda _: _ticket_of(given)), self._store.transaction() as con:
            event = self._save(con, given)
        self._quiet.clear()
        return event

    def take_news(self, connector: str, number: int, given: Input | None) -> None:
        """Saves what a connector's news with this number led to, and that it was read, or neither.

        `NotAllowed` says why it isn't taken. It was read all the same, so it never counts later.
        """
        refused: NotAllowed | None = None
        with self._recorded(given, lambda _: _ticket_of(given)), self._store.transaction() as con:
            if given is not None:
                con.execute("SAVEPOINT news")
                try:
                    self._save(con, given)
                except NotAllowed as error:
                    con.execute("ROLLBACK TO news")
                    refused = error
                con.execute("RELEASE news")
            query = "INSERT INTO connector_position VALUES (?, ?) ON CONFLICT DO UPDATE SET number = excluded.number"
            con.execute(query, (connector, number))
        self._quiet.clear()
        if refused is not None:
            raise refused

    def read_until(self, connector: str) -> int:
        """The number of the last news of this connector that was dealt with. 0: there was none yet."""
        with self._store.transaction() as con:
            row = con.execute("SELECT number FROM connector_position WHERE connector = ?", (connector,)).fetchone()
        return 0 if row is None else row[0]

    def _save(self, con: sqlite3.Connection, given: Input) -> int:
        """Gives back its number, the first one when it's known already."""
        if (first := known(con, given.id)) is not None:
            return first
        event = new_event(con, self._now(), given.id)
        handin.save(con, event, given, self._machines)
        questions.write(con, event, self.chat.team, given)
        return event

    @contextmanager
    def _recorded(
        self, given: Input | Post | React | Seen | Told | None, about: Callable[[sqlite3.Connection], int | None]
    ) -> Generator[None]:
        """What the database refuses is a bug, and is saved with the ticket it was about, if there is one."""
        try:
            yield
        except (Refused, sqlite3.IntegrityError) as error:
            if given is not None:
                with self._store.transaction() as con:
                    ticket = about(con)
                    if con.execute("SELECT 1 FROM ticket WHERE id = ?", (ticket,)).fetchone():
                        assert ticket is not None
                        self._record(con, ticket, error, type(given).__name__, asdict(given))
            raise

    def refusals(self, given: Input) -> tuple[str, ...]:
        """Everything that `hand_in` wouldn't take this for. Nothing is saved."""
        try:
            with self._store.transaction() as con:
                handin.save(con, new_event(con, self._now(), given.id), given, self._machines)
                raise _OnlyAsked
        except NotAllowed as error:
            return error.problems
        except _OnlyAsked, Refused, sqlite3.IntegrityError:  # what the database refuses is said by `hand_in`
            return ()

    def created(self, event: int) -> list[int]:
        """The tickets that were created with what was handed in, in the order it named them."""
        with self._store.transaction() as con:
            query = "SELECT ticket FROM move WHERE step = ? AND name = 'created' ORDER BY ticket"
            return [row[0] for row in con.execute(query, (event,))]

    # ---- moving -----------------------------------------------------------------------------------------------------

    def step_once(self, ticket: int) -> Step | None:
        """Takes one step with this ticket, if one is possible. What a model has to decide is saved as a question."""
        if ticket in self._refused:
            return None
        facts: Facts | None = None
        choice: Choice | None = None
        try:
            with self._store.transaction() as con:
                self._give_turn(con, ticket)
                facts = stored.load(con, ticket)
                if facts.ticket.state in FINAL:
                    return None
                machine = self._machines[facts.ticket.level]
                choice = choose(machine, facts)
                if choice.taken is None:
                    if choice.clash:
                        raise Refused("a-clash-has-a-way-out")
                    if choice.open:
                        self._save_question(con, facts, choice)
                    return None
                step = take(con, new_event(con, self._now()), machine, facts, choice)
        except (Refused, sqlite3.IntegrityError, TransitionNotAllowed) as error:
            if facts is None or choice is None:
                raise
            self._refuse(ticket, error, choice, facts)
            return None
        self._quiet.discard(step.epic)
        if step.ticket == step.epic:  # it may have given up its turn
            self._quiet.clear()
        return step

    def run_until_quiet(self) -> list[Step]:
        """Asks all open tickets until nothing moves any more."""
        steps: list[Step] = []
        while (step := self._next()) is not None:
            steps.append(step)
        self._ask_about_comments()
        return steps

    def _next(self) -> Step | None:
        with self._store.transaction() as con:
            order = [(ticket, epic) for ticket, epic in self._order(con) if epic not in self._quiet]
        for ticket, _ in order:
            step = self.step_once(ticket)
            if step is not None:
                return step
        self._quiet |= {epic for _, epic in order}
        return None

    def _order(self, con: sqlite3.Connection) -> list[tuple[int, int]]:
        """The open tickets in the order they are asked, each with its epic.

        First the ticket where something happened last, then its parent, its children, the tasks that build on it, the
        other tasks of its epic, the other epics in CI, and then all others. It only depends on what is saved, so it's
        the same after a crash.
        """
        last = con.execute(
            "SELECT id, ticket FROM step UNION ALL SELECT id, ticket FROM result ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if last is None:
            return []
        rows = con.execute(
            """SELECT t.id, t.epic FROM ticket t JOIN ticket e ON e.id = t.epic JOIN ticket l ON l.id = :last
              WHERE t.state NOT IN ('done', 'cancelled')
              ORDER BY CASE
                WHEN t.id = l.id THEN 0
                WHEN t.id = l.parent THEN 1
                WHEN t.parent = l.id THEN 2
                WHEN EXISTS (SELECT 1 FROM current_builds_on WHERE task = t.id AND other = l.id) THEN 3
                WHEN t.epic = l.epic AND t.level = 'task' THEN 4
                WHEN t.level = 'epic' AND t.state = 'ci' THEN 5
                ELSE 6
              END, e.priority, e.id, t.id""",
            {"last": last["ticket"]},
        )
        return [(row[0], row[1]) for row in rows]

    def _give_turn(self, con: sqlite3.Connection, ticket: int) -> None:
        """When it's no epic's turn, the first one in CI gets it."""
        first = con.execute(
            """SELECT id FROM ticket WHERE level = 'epic' AND state = 'ci'
              AND NOT EXISTS (SELECT 1 FROM ticket WHERE turn = 1) ORDER BY priority, id LIMIT 1"""
        ).fetchone()
        if first is not None and first[0] == ticket:
            insert(con, "turn", id=new_event(con, self._now()), epic=ticket)
            con.execute("UPDATE ticket SET turn = 1 WHERE id = ?", (ticket,))

    # ---- models -----------------------------------------------------------------------------------------------------

    def questions(self) -> list[LlmQuestion]:
        """What a model has to decide now, in the order of the epics. `LlmAnswer` hands in what it says.

        A question whose ticket has moved on, or that something newer was said about, isn't there any more.
        """
        with self._store.transaction() as con:
            return waiting.questions(con, self._machines, self._refused)

    def _save_question(self, con: sqlite3.Connection, facts: Facts, choice: Choice) -> None:
        """Saves what a model has to decide, unless the same question is open already."""
        me = facts.ticket
        names = json.dumps(choice.open)
        there = con.execute(
            """SELECT 1 FROM llm_question q WHERE ticket = ? AND visit = ? AND about = ? AND transitions = ?
              AND NOT EXISTS (SELECT 1 FROM llm_answer WHERE question = q.id)""",
            (me.id, me.visit, facts.about, names),
        ).fetchone()
        if there is not None:
            return
        given = {
            "said": [result.text for result in facts.results if result.kind == "agreement"],
            "question": facts.question.text if facts.question else None,
            "replies": [{"from": reply.role, "text": reply.text} for reply in facts.replies],
            "merge_request": [text for _, text in facts.requests],
            "findings": [finding.text for finding in facts.findings],
        }
        what: dict[str, int | str | None] = {"about": facts.about, "transitions": names, "given": json.dumps(given)}
        what["comment"] = self._comment_to_ask_about(con, facts, choice.open)
        insert(con, "llm_question", id=new_event(con, self._now()), ticket=me.id, visit=me.visit, **what)

    def _comment_to_ask_about(self, con: sqlite3.Connection, facts: Facts, names: Sequence[str]) -> int | None:
        """The last comment on the merge request, when it's asked now whether it wants a change. So the model also says
        whether it asks something, unless it was asked that before."""
        if not facts.requests or not set(names) & set(handin.ON_MERGE_REQUEST):
            return None
        query = f"SELECT id FROM change_request r WHERE id = ? AND {_UNDECIDED}"
        row = con.execute(query, (facts.requests[-1][0],)).fetchone()
        return None if row is None else row[0]

    def _ask_about_comments(self) -> None:
        """Whether each comment on a merge request asks something, where that isn't asked together with other things."""
        with self._store.transaction() as con:
            query = f"""SELECT r.id, r.epic, r.author || ': ' || r.text AS text, t.visit FROM change_request r
                JOIN ticket t ON t.id = r.epic WHERE {_UNDECIDED} ORDER BY r.id"""
            there = con.execute(query).fetchall()
            if not there:
                return
            asked = {one.comment for one in waiting.questions(con, self._machines, self._refused)}
            for row in there:
                if row["id"] in asked:
                    continue
                given = {"said": [], "question": None, "replies": [], "merge_request": [row["text"]], "findings": []}
                what = {"about": row["id"], "transitions": "[]", "given": json.dumps(given), "comment": row["id"]}
                who = {"ticket": row["epic"], "visit": row["visit"]}
                insert(con, "llm_question", id=new_event(con, self._now()), **who, **what)

    # ---- refusals ---------------------------------------------------------------------------------------------------

    def _refuse(self, ticket: int, error: Exception, choice: Choice, facts: Facts) -> None:
        """A step that isn't possible is a bug in the core. The ticket stays where it is, and says so."""
        name = choice.taken.name if choice.taken is not None else "clash"
        with self._store.transaction() as con:
            event = self._record(con, ticket, error, name, asdict(facts))
            reason = f"{BUG}: {name} would break {_broken(error)}"
            con.execute("UPDATE ticket SET waits_for = ?, waits_since = ? WHERE id = ?", (reason, event, ticket))
        self._refused.add(ticket)

    def _record(self, con: sqlite3.Connection, ticket: int, error: Exception, name: str, facts: Any) -> int:
        event = new_event(con, self._now())
        written = json.dumps(facts, default=_plain)
        insert(con, "refusal", id=event, ticket=ticket, assumption=_broken(error), transition=name, facts=written)
        return event

    # ---- waiting ----------------------------------------------------------------------------------------------------

    def waiting(self) -> list[Waiting]:
        """What each open ticket waits for that nobody is working on, in the order of the epics."""
        with self._store.transaction() as con:
            return waiting.waiting(con, self._machines, self._refused)

    # ---- what you have to know --------------------------------------------------------------------------------------

    def told(self, option: str = "") -> list[Told]:
        """What you have to know now. `option`: what a command needs to be about this namespace."""
        with self._store.transaction() as con:
            stopped = waking.stopped(con, self.chat.team)
            return told.told(con, self._machines, self._refused, self._clock(), option, self.chat.team, stopped)

    def outage(self, begins: str) -> str | None:
        """The key of the one that you were told about, and that isn't over as far as you know. `begins`: its kind."""
        with self._store.transaction() as con:
            return told.outage(con, begins)

    def next_try(self, *, question: int) -> NextTry:
        """Of a model that has to decide this, after runs that failed."""
        with self._store.transaction() as con:
            return runs.next_try(runs.failed(con, question, since=self._began_after))

    def last_event(self) -> int:
        """While it's the same, nothing has changed."""
        with self._store.transaction() as con:
            return con.execute("SELECT coalesce(max(id), 0) FROM event").fetchone()[0]

    # ---- work and runs ----------------------------------------------------------------------------------------------

    def work(self, ticket: int) -> Work | None:
        """The work on this ticket that hasn't ended. `take` ends that of a Ready task, and starts the next one."""
        with self._store.transaction() as con:
            return runs.open_work(con, ticket)

    def open_work(self) -> list[Work]:
        with self._store.transaction() as con:
            return runs.all_open_work(con)

    def open_runs(self) -> list[Run]:
        with self._store.transaction() as con:
            return runs.open_runs(con)

    def passed(self, gate: str, command: str, tree: str) -> bool:
        """Whether this gate, with this command, has passed on exactly this content before."""
        with self._store.transaction() as con:
            return runs.passed(con, gate, command, tree)

    def providers_waiting(self) -> dict[str, ProviderWait]:
        """The providers that can't be used now, by their names."""
        with self._store.transaction() as con:
            return runs.providers_waiting(con, self._clock())

    def trouble(self, provider: str, wait: ProviderWait) -> str:
        """The same for as long as it's the same reason why this provider can't be used."""
        with self._store.transaction() as con:
            return runs.trouble(con, provider, wait)

    # ---- what is saved about a ticket --------------------------------------------------------------------------------

    def task(self, ticket: int) -> Task | None:
        """None: it's no task."""
        with self._store.transaction() as con:
            return shown.task(con, ticket)

    def open_epics(self) -> list[OpenEpic]:
        """In their order, with what the scheduler has to know about them."""
        with self._store.transaction() as con:
            return shown.open_epics(con)

    def blocked_by(self, ticket: int) -> str | None:
        """The transition that blocked it. None: it isn't Blocked."""
        with self._store.transaction() as con:
            return stored.load(con, ticket).ticket.blocked_by

    def counts_as(self, ticket: int) -> State:
        """Its state, or the one that it was in before it was blocked."""
        with self._store.transaction() as con:
            return stored.load(con, ticket).ticket.counts_as

    def is_final(self, ticket: int) -> bool:
        with self._store.transaction() as con:
            return shown.is_final(con, ticket)

    def shown(self, ticket: int) -> Shown | None:
        """All that somebody who works on it gets to see. None: there is no such ticket."""
        with self._store.transaction() as con:
            return shown.shown(con, ticket)

    def place(self, ticket: int) -> Place | None:
        """Where a ticket is. None: there is no such ticket."""
        with self._store.transaction() as con:
            return shown.place(con, ticket)

    def not_agreed(self, epic: int) -> str | None:
        """What you haven't said yes to in this epic. It doesn't start before that."""
        with self._store.transaction() as con:
            return not_agreed(stored.load(con, epic))

    def conflict(self, epic: int) -> Conflict | None:
        """The one with main that the product manager has to solve now."""
        with self._store.transaction() as con:
            return shown.conflict(con, epic)

    def main_to_bring(self, task: int) -> MainToBring | None:
        """The version of main that comes in with this task. None: it's not for a conflict with main."""
        with self._store.transaction() as con:
            return shown.main_to_bring(con, task)

    def main(self) -> str | None:
        """The latest version of main that was handed in. None: there was none yet."""
        with self._store.transaction() as con:
            return shown.main(con)

    def main_can_come_in(self, epic: int, conflict: Conflict) -> bool:
        """Whether this conflict is all that is left, once its protected files are solved."""
        with self._store.transaction() as con:
            facts = stored.load(con, epic)
        others = tuple(finding for finding in facts.findings if finding.id != conflict.finding)
        return set(conflict.files) == set(conflict.protected) and unbuilt(replace(facts, findings=others)) is None

    def epic_commit(self, epic: int) -> str | None:
        """The commit that an epic is now. None: nothing is on its branch yet."""
        with self._store.transaction() as con:
            return shown.epic_commit(con, epic)

    def release(self, epic: int) -> Release | None:
        """What may be merged of an epic in Release. None: it isn't there."""
        with self._store.transaction() as con:
            return shown.release(con, epic)

    def visit(self, ticket: int) -> int:
        """Since when it's in its state. The number is another one each time that it comes there."""
        with self._store.transaction() as con:
            return con.execute("SELECT visit FROM ticket WHERE id = ?", (ticket,)).fetchone()[0]

    def built_since(self, epic: int) -> int:
        """The step that brought it to In Progress last. The number is another one each time that it goes back there."""
        with self._store.transaction() as con:
            query = "SELECT coalesce(max(step), 0) FROM move WHERE ticket = ? AND to_state = 'in_progress'"
            return con.execute(query, (epic,)).fetchone()[0]

    def waits_for_colleagues(self, epic: int) -> bool:
        """Whether it isn't merged without an approval on its merge request."""
        with self._store.transaction() as con:
            return con.execute("SELECT approval FROM ticket WHERE id = ?", (epic,)).fetchone()[0] == "merge_request"

    def contents(self, epic: int) -> tuple[str, tuple[str, ...]]:
        """The epic's title, and those of its tasks that were built."""
        with self._store.transaction() as con:
            return shown.contents(con, epic)

    def listed_fixes(self, epic: int) -> list[str]:
        """What CI fixed itself in this epic, as far as a result says so."""
        with self._store.transaction() as con:
            return shown.listed_fixes(con, epic)

    def passed_ci(self, epic: int, commit: str) -> bool:
        """Whether this commit has ever passed CI for the epic."""
        with self._store.transaction() as con:
            query = "SELECT 1 FROM result WHERE ticket = ? AND kind = 'ci' AND ok = 1 AND sha = ?"
            return con.execute(query, (epic, commit)).fetchone() is not None

    def failed_suite(self, epic: int, tree: str) -> FailedGate | None:
        """What failed last in this visit of CI, if it was on exactly this content."""
        with self._store.transaction() as con:
            return shown.failed_suite(con, epic, tree)

    def failures_there(self, epic: int) -> int:
        """How often the project's CI has failed in this visit."""
        with self._store.transaction() as con:
            return shown.failures_there(con, epic)

    def in_the_way(self) -> InTheWay:
        """What is in the way in the project's folder. Meanwhile no epic starts or is merged."""
        with self._store.transaction() as con:
            return shown.in_the_way(con)

    def wrong_tests(self, ticket: int, tests: Mapping[int, tuple[str, ...]]) -> list[str]:
        """Why a commit that names these tests, by their rules, would be refused."""
        with self._store.transaction() as con:
            return handin.wrong_tests(con, stored.load(con, ticket), tests)

    # ---- what is sent to other services -----------------------------------------------------------------------------

    def send(self, id: str, kind: str, ticket: int, *, again: bool = False, **values: Any) -> Mapping[str, Any]:
        """Saves what is about to be sent, and gives it back. `sent` follows once it has arrived.

        What was saved with this ID before counts, so that it's the same after a crash. With `again` the new values do.
        """
        with self._store.transaction() as con:
            row = con.execute("SELECT payload FROM outbox WHERE id = ?", (id,)).fetchone()
            payload = {"ticket": ticket, **values}
            if row is None:
                event = new_event(con, self._now())
                insert(con, "outbox", id=id, event=event, kind=kind, payload=json.dumps(payload))
            elif not again:
                return json.loads(row["payload"])
            else:
                con.execute("UPDATE outbox SET payload = ?, sent_at = NULL WHERE id = ?", (json.dumps(payload), id))
            return payload

    def saved(self, id: str) -> Mapping[str, Any] | None:
        """What was saved with this ID, whether it has arrived or not."""
        with self._store.transaction() as con:
            row = con.execute("SELECT payload FROM outbox WHERE id = ?", (id,)).fetchone()
        return None if row is None else json.loads(row["payload"])

    def sent(self, id: str) -> None:
        """It has arrived, even if it was given up meanwhile."""
        with self._store.transaction() as con:
            query = "UPDATE outbox SET sent_at = ?, given_up = NULL WHERE id = ? AND sent_at IS NULL"
            con.execute(query, (self._now(), id))

    def sending(self, kind: str) -> list[Sending]:
        """What was saved, wasn't given up, and hasn't arrived as far as anybody knows."""
        with self._store.transaction() as con:
            return shown.sending(con, kind)

    def _now(self) -> str:
        return self._clock().isoformat()


def _ticket_of(given: Input | None) -> int | None:
    if given is None or isinstance(given, MainMoved | Reorder | ProviderReady | FolderSeen):
        return None
    return given.ticket


def _broken(error: Exception) -> str:
    """The assumption that a refused step would have broken."""
    return error.assumption if isinstance(error, Refused) else str(error)


def _plain(value: object) -> object:
    if isinstance(value, frozenset | set):
        return sorted(value)  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"{value!r} can't be saved")
