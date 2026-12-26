"""Moves the tickets: asks their transitions, takes one at a time, and asks again until nothing moves.

It never asks a model. What one has to decide is saved as a question, and the answer is handed in like all other work.
"""

import json
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from statemachine.exceptions import TransitionNotAllowed

from swarm_cafe.core import handin, runs, shown
from swarm_cafe.core.inputs import Input, MainMoved, ProviderReady, Reorder
from swarm_cafe.core.runs import ProviderWait, Run, Work
from swarm_cafe.core.shown import Shown, Task
from swarm_cafe.core.steps import Step, insert, new_event, take
from swarm_cafe.store import facts as stored
from swarm_cafe.store.db import Refused, Store
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.choose import Choice, choose
from swarm_cafe.workflow.shared import has_to_act
from swarm_cafe.workflow.types import FINAL, Facts, Level, Machine, State


@dataclass(frozen=True)
class LlmQuestion:
    """All transitions of a ticket that a model has to decide at this moment."""

    id: int
    ticket: int
    visit: int
    about: int  # the newest thing it's about. Once there is a newer one, the answer comes too late
    transitions: tuple[str, ...]
    given: Mapping[str, Any]  # what the model gets to read
    since: datetime


@dataclass(frozen=True)
class Waiting:
    ticket: int
    role: str | None  # who has to act; None: it waits for other tickets, or for a model
    reason: str
    since: datetime
    not_before: datetime | None = None  # after a failed try: when the next one may start


class Core:
    """The only one that moves tickets. A new one asks every open ticket again."""

    def __init__(
        self,
        store: Store,
        clock: Callable[[], datetime],
        machines: Mapping[Level, Machine] = MACHINES,
    ):
        self._store = store
        self._clock = clock
        self._machines = machines
        self._refused: set[int] = set()  # tickets whose step the database refused; only changed code can help
        self._quiet: set[int] = set()  # epics where nothing moves until something new comes in
        store.allow(move for machine in machines.values() for move in machine.moves())

    # ---- what comes in ----------------------------------------------------------------------------------------------

    def hand_in(self, given: Input) -> int:
        """Saves it and gives back its number. It moves nothing yet. `NotAllowed` says why something isn't taken."""
        ticket = None if isinstance(given, MainMoved | Reorder | ProviderReady) else given.ticket
        try:
            with self._store.transaction() as con:
                known = con.execute("SELECT id FROM event WHERE input = ?", (given.id,)).fetchone()
                if known is not None:
                    return known[0]
                event = new_event(con, self._now(), given.id)
                handin.save(con, event, given, self._machines)
        except (Refused, sqlite3.IntegrityError) as error:
            if ticket is not None:
                with self._store.transaction() as con:
                    if con.execute("SELECT 1 FROM ticket WHERE id = ?", (ticket,)).fetchone():
                        self._record(con, ticket, error, type(given).__name__, asdict(given))
            raise
        self._quiet.clear()
        return event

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
            return self._open_questions(con)

    def _open_questions(self, con: sqlite3.Connection) -> list[LlmQuestion]:
        rows = con.execute(
            """SELECT q.*, v.at FROM llm_question q JOIN event v ON v.id = q.id
              JOIN ticket t ON t.id = q.ticket AND t.visit = q.visit JOIN ticket e ON e.id = t.epic
              WHERE t.state NOT IN ('done', 'cancelled') AND NOT EXISTS (SELECT 1 FROM llm_answer WHERE question = q.id)
              ORDER BY e.priority, e.id, t.id, q.id"""
        ).fetchall()
        found: list[LlmQuestion] = []
        for row in rows:
            if row["ticket"] in self._refused:
                continue
            facts = stored.load(con, row["ticket"])
            transitions = tuple(json.loads(row["transitions"]))
            still_open = choose(self._machines[facts.ticket.level], facts).open
            if (row["about"], transitions) == (facts.about, still_open):
                there = (row["id"], row["ticket"], row["visit"], row["about"], transitions, json.loads(row["given"]))
                found.append(LlmQuestion(*there, datetime.fromisoformat(row["at"])))
        return found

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
        what = {"about": facts.about, "transitions": names, "given": json.dumps(given)}
        insert(con, "llm_question", id=new_event(con, self._now()), ticket=me.id, visit=me.visit, **what)

    # ---- refusals ---------------------------------------------------------------------------------------------------

    def _refuse(self, ticket: int, error: Exception, choice: Choice, facts: Facts) -> None:
        """A step that isn't possible is a bug in the core. The ticket stays where it is, and says so."""
        name = choice.taken.name if choice.taken is not None else "clash"
        with self._store.transaction() as con:
            event = self._record(con, ticket, error, name, asdict(facts))
            reason = f"swarm.cafe has a bug: {name} would break {_broken(error)}"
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
        found: list[Waiting] = []
        with self._store.transaction() as con:
            asked = {question.ticket: question for question in self._open_questions(con)}
            rows = con.execute(
                """SELECT t.id, t.waits_for, v.at, p.until FROM ticket t LEFT JOIN pause p ON p.ticket = t.id
                  JOIN ticket e ON e.id = t.epic JOIN event v ON v.id = t.waits_since
                  WHERE t.state NOT IN ('done', 'cancelled')
                    AND NOT EXISTS (SELECT 1 FROM work WHERE ticket = t.id AND ended IS NULL)
                  ORDER BY e.priority, e.id, t.id"""
            ).fetchall()
            for ticket, reason, at, until in rows:
                not_before = None if until is None else datetime.fromisoformat(until)
                if ticket in asked:
                    names = " and ".join(asked[ticket].transitions)
                    found.append(Waiting(ticket, None, f"a model to decide {names}", asked[ticket].since, not_before))
                    continue
                facts = stored.load(con, ticket)
                role = None if ticket in self._refused else has_to_act(facts)
                if ticket not in self._refused:
                    choice = choose(self._machines[facts.ticket.level], facts)
                    if facts.ticket.state != State.BLOCKED:
                        reason = choice.waits_for or reason
                    elif ticket in facts.answered:
                        reason = choice.asked["answered"].reason
                found.append(Waiting(ticket, role, reason, datetime.fromisoformat(at), not_before))
        return found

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

    # ---- what is saved about a ticket --------------------------------------------------------------------------------

    def task(self, ticket: int) -> Task | None:
        """None: it's no task."""
        with self._store.transaction() as con:
            return shown.task(con, ticket)

    def is_final(self, ticket: int) -> bool:
        with self._store.transaction() as con:
            return shown.is_final(con, ticket)

    def shown(self, ticket: int) -> Shown | None:
        """All that somebody who works on it gets to see. None: there is no such ticket."""
        with self._store.transaction() as con:
            return shown.shown(con, ticket)

    def wrong_tests(self, ticket: int, tests: Mapping[int, tuple[str, ...]]) -> str | None:
        """Why a commit that names these tests, by their rules, would be refused."""
        with self._store.transaction() as con:
            return handin.wrong_tests(con, stored.load(con, ticket), tests)

    def _now(self) -> str:
        return self._clock().isoformat()


def _broken(error: Exception) -> str:
    """The assumption that a refused step would have broken."""
    return error.assumption if isinstance(error, Refused) else str(error)


def _plain(value: object) -> object:
    if isinstance(value, frozenset | set):
        return sorted(value)  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"{value!r} can't be saved")
