"""Puts tickets in any state into a database, with everything that belongs to them there."""

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from checks import document
from swarm_cafe.store.db import Store

WORKFLOW = Path(__file__).resolve().parents[2] / "docs/implementation/workflow.md"
FIRST = {"epic": "backlog", "story": "backlog", "task": "ready"}
AT = "2026-01-01T00:00:00+00:00"
SHA = "c1"
# with the index of the search, but without the tables that SQLite keeps its parts in
TABLES = """SELECT name FROM pragma_table_list
  WHERE schema = 'main' AND type IN ('table', 'virtual') AND name NOT LIKE 'sqlite_%'"""
MAIN = "m1"

PM, DEV, QA = "product_manager", "dev_lead", "qa_lead"
PASSED = {
    "epic": {
        "code_review": [PM],
        "qa_review": [PM, DEV],
        "ci": [PM, DEV, QA],
        "release": [PM, DEV, QA, "ci"],
        "done": [PM, DEV, QA, "ci"],
    },
    "story": {},
    "task": {"qa_review": [DEV], "ci": [DEV, QA], "release": [DEV, QA], "done": [DEV, QA]},
}


def defined_moves() -> set[tuple[str, str, str, str]]:
    """The moves of the ticket workflow, read from its document."""
    moves: set[tuple[str, str, str, str]] = set()
    for level, machine in document.read(WORKFLOW).machines.items():
        working = set(machine.states) - document.FINAL - {"blocked"}
        for (source, name), transition in machine.transitions.items():
            targets = working if transition.target is None else {transition.target}
            moves |= {(level, source, name, target) for target in targets}
    return moves


# ---- single rows ----------------------------------------------------------------------------------------------------


def insert(con: sqlite3.Connection, table: str, **values: Any) -> None:
    con.execute(
        f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})", [*values.values()]
    )


def event(con: sqlite3.Connection, number: int | None = None) -> int:
    row = con.execute("INSERT INTO event (id, at) VALUES (?, ?) RETURNING id", (number, AT)).fetchone()
    return row[0]


def result(con: sqlite3.Connection, ticket: int, kind: str, **values: Any) -> int:
    """A result of the ticket's current visit, unless `visit` says otherwise."""
    if "visit" not in values:
        values["visit"] = con.execute("SELECT visit FROM ticket WHERE id = ?", (ticket,)).fetchone()[0]
    number = event(con)
    insert(con, "result", id=number, ticket=ticket, kind=kind, **values)
    return number


def passes(con: sqlite3.Connection, ticket: int, who: str, **values: Any) -> int:
    """An approval that counts, with the result it comes from."""
    values = {"sha": SHA, "ok": 1} | values
    if who == "ci":
        number = result(con, ticket, "ci", **{"base": MAIN} | values)
    elif who == "approval":
        number = result(con, ticket, "approval", role="owner", **values)
    else:
        number = result(con, ticket, "review", role=who, changed_tests="[]", **values)
    insert(con, "passed", ticket=ticket, who=who, result=number)
    return number


def question(con: sqlite3.Connection, ticket: int, asked: str = DEV, **values: Any) -> int:
    return result(con, ticket, "question", role="coder", asked=asked, text="How?", **values)


def finding(con: sqlite3.Connection, ticket: int, source: int, **values: Any) -> int:
    said = {"what": "wrong", "place": "here", "fix": "so"}
    insert(con, "finding", event=source, ticket=ticket, **said | values)
    return con.execute("SELECT max(id) FROM finding").fetchone()[0]


def version(
    con: sqlite3.Connection,
    ticket: int,
    *,
    rules: Iterable[int] = (),
    builds_on: Iterable[int] = (),
    covers: Iterable[int] = (),
    fixes: Iterable[int] = (),
    place: tuple[str, str | None] | None = None,
    source: int | None = None,
) -> int:
    """The next version of a ticket's content, all of it from one event."""
    source = event(con) if source is None else source
    row = con.execute("SELECT coalesce(max(number), 0) + 1 FROM version WHERE ticket = ?", (ticket,)).fetchone()
    number = row[0]
    insert(con, "version", ticket=ticket, number=number, event=source, title=f"Ticket {ticket}", text="What to do")
    for rule in rules:
        insert(con, "rule", story=ticket, version=number, number=rule, text=f"Rule {rule}")
    if place is not None:
        insert(con, "task_place", task=ticket, version=number, kind=place[0], repository=place[1])
    for table, column, values in (
        ("builds_on", "other", builds_on),
        ("covers", "rule", covers),
        ("fixes", "finding", fixes),
    ):
        for value in values:
            insert(con, table, task=ticket, version=number, **{column: value})
    return number


def agree(con: sqlite3.Connection, ticket: int, number: int = 1) -> None:
    source = con.execute("SELECT max(id) FROM event").fetchone()[0]
    insert(con, "agreement", ticket=ticket, version=number, event=source)


# ---- steps ----------------------------------------------------------------------------------------------------------


def begin_step(con: sqlite3.Connection) -> int:
    return event(con)


def move(con: sqlite3.Connection, step: int, ticket: int, name: str, to: str, **columns: Any) -> None:
    """Writes the line of the history and the new state. `columns` are what else changes on the ticket."""
    state = con.execute("SELECT state FROM ticket WHERE id = ?", (ticket,)).fetchone()[0]
    insert(con, "move", step=step, ticket=ticket, name=name, from_state=state, to_state=to)
    values = {"state": to, "came_from": None, "question": None, "step": step} | columns
    if to != "blocked":
        values.setdefault("visit", step)
    if to not in document.FINAL:
        values = {"waits_for": "somebody", "waits_since": step} | values
    con.execute(
        f"UPDATE ticket SET {', '.join(f'{name} = ?' for name in values)} WHERE id = ?", [*values.values(), ticket]
    )


def end_step(con: sqlite3.Connection, step: int, ticket: int, name: str) -> None:
    epic = con.execute("SELECT epic FROM ticket WHERE id = ?", (ticket,)).fetchone()[0]
    insert(con, "step", id=step, epic=epic, ticket=ticket, name=name, asked="{}")


def take(con: sqlite3.Connection, ticket: int, name: str, to: str, **columns: Any) -> int:
    """A whole step that moves one ticket."""
    step = begin_step(con)
    move(con, step, ticket, name, to, **columns)
    end_step(con, step, ticket, name)
    return step


def ask(con: sqlite3.Connection, ticket: int, asked: str = DEV) -> int:
    state = con.execute("SELECT state FROM ticket WHERE id = ?", (ticket,)).fetchone()[0]
    return take(con, ticket, "ask", "blocked", came_from=state, question=question(con, ticket, asked))


def create(con: sqlite3.Connection, level: str, parent: int, *, plan: bool = True, **content: Any) -> int:
    """A whole step that creates a story or a task. Without `plan` it says nothing yet."""
    step = begin_step(con)
    epic = con.execute("SELECT epic FROM ticket WHERE id = ?", (parent,)).fetchone()[0]
    ticket = con.execute("SELECT max(id) + 1 FROM ticket").fetchone()[0]
    create_in(con, step, ticket, level, parent, epic)
    if plan:
        version(con, ticket, source=step, **content)
    end_step(con, step, parent, "created")
    return ticket


def create_in(
    con: sqlite3.Connection, step: int, ticket: int, level: str, parent: int | None, epic: int, **columns: Any
) -> None:
    first = FIRST[level]
    insert(con, "move", step=step, ticket=ticket, name="created", from_state="", to_state=first)
    values = {"waits_for": "somebody", "waits_since": step, "step": step, "visit": step} | columns
    insert(con, "ticket", id=ticket, level=level, parent=parent, epic=epic, state=first, **values)


# ---- a whole world --------------------------------------------------------------------------------------------------


@dataclass
class _Ticket:
    id: int
    level: str
    parent: int | None
    epic: int
    state: str
    came_from: str | None
    passed: list[str]
    asked: str
    columns: dict[str, Any] = field(default_factory=dict[str, Any])
    content: dict[str, Any] = field(default_factory=dict[str, Any])
    agreed: bool = True
    tested: bool = True
    place: tuple[str, str | None] | None = None  # the kind of a task and its repository; None: nobody said it

    @property
    def counts_as(self) -> str:
        return self.came_from or self.state


class World:
    """Collects tickets, then writes them. What isn't said is what a ticket in that state has when all went well."""

    def __init__(self, first: int = 1):
        self._tickets: list[_Ticket] = []
        self._findings: list[tuple[int, int, list[int]]] = []  # its number, its ticket, the tasks that fix it
        self._next = first

    def epic(
        self,
        state: str = "in_progress",
        *,
        came_from: str | None = None,
        approval: str = "none",
        approved: bool = False,
        turn: bool | None = None,
        passed: list[str] | None = None,
        agreed: bool = True,
        asked: str = "owner",
    ) -> int:
        """`turn` is left out: it has the turn when it's in Release."""
        has_turn = state == "release" if turn is None else turn
        ticket = self._add("epic", None, self._next, state, came_from, passed, asked)
        ticket.columns = {"priority": ticket.id, "approval": approval, "turn": int(has_turn)}
        ticket.passed += ["approval"] if approved else []
        ticket.agreed = agreed
        return ticket.id

    def story(
        self,
        epic: int,
        state: str = "in_progress",
        *,
        came_from: str | None = None,
        rules: int = 1,
        agreed: bool = True,
        asked: str = "owner",
    ) -> int:
        ticket = self._add("story", epic, epic, state, came_from, None, asked)
        ticket.content = {"rules": list(range(1, rules + 1))}
        ticket.agreed = agreed
        return ticket.id

    def task(
        self,
        parent: int,
        state: str = "ready",
        *,
        came_from: str | None = None,
        builds_on: Iterable[int] = (),
        covers: Iterable[int] | None = None,
        requires_ci: bool = False,
        passed: list[str] | None = None,
        tested: bool = True,
        asked: str = DEV,
        kind: str = "work",
        repository: str | None = None,
    ) -> int:
        """`covers` is left out: all rules of its story. `tested`: from Release on, each of them has a test."""
        above = next(ticket for ticket in self._tickets if ticket.id == parent)
        ticket = self._add("task", parent, above.epic, state, came_from, passed, asked)
        if passed is None and requires_ci and ticket.counts_as in {"release", "done"}:
            ticket.passed.append("ci")
        rules = above.content.get("rules", []) if covers is None else covers
        ticket.columns = {"requires_ci": int(requires_ci)}
        ticket.content = {"builds_on": list(builds_on), "covers": list(rules)}
        ticket.tested = tested
        if kind != "work" or repository is not None:
            ticket.place = (kind, repository)
        if kind in ("merge", "wait"):  # nobody reviews those
            ticket.passed = []
        return ticket.id

    def finding(self, ticket: int, fixed_by: Iterable[int] = ()) -> None:
        """A finding of an earlier review, on an epic or a story, and the tasks that fix it."""
        self._findings.append((len(self._findings) + 1, ticket, list(fixed_by)))

    def save(self, store: Store) -> None:
        with store.transaction() as con:
            self.write(con)

    def write(self, con: sqlite3.Connection) -> None:
        """Writes everything inside a transaction that is already open."""
        con.execute("PRAGMA defer_foreign_keys = ON")  # only until the end of the transaction
        places = {(ticket.level, FIRST[ticket.level], "world", ticket.counts_as) for ticket in self._tickets}
        places |= {("story", "backlog", "world", "product_review"), ("story", "product_review", "world", "done")}
        con.executemany("INSERT INTO defined_move VALUES (?, ?, ?, ?)", places)
        epics = [ticket for ticket in self._tickets if ticket.level == "epic"]
        for epic in sorted(epics, key=lambda epic: epic.state != "blocked"):  # those give up the turn again
            self._write_epic(con, epic.id, [ticket for ticket in self._tickets if ticket.epic == epic.id])
        con.execute("DELETE FROM defined_move WHERE name = 'world'")

    def _add(
        self,
        level: str,
        parent: int | None,
        epic: int,
        state: str,
        came_from: str | None,
        passed: list[str] | None,
        asked: str,
    ) -> _Ticket:
        there = PASSED[level].get(came_from or state, []) if passed is None else passed
        ticket = _Ticket(self._next, level, parent, epic, state, came_from, list(there), asked)
        self._tickets.append(ticket)
        self._next += 1
        return ticket

    def _write_epic(self, con: sqlite3.Connection, epic: int, tickets: list[_Ticket]) -> None:
        # What was handed in before belongs to an old visit. Its step is written while the epic is still empty.
        past = event(con)
        columns = next(
            {name: value for name, value in t.columns.items() if name != "turn"} for t in tickets if t.id == epic
        )
        create_in(con, past, epic, "epic", None, epic, **columns)
        end_step(con, past, epic, "created")
        ids = {ticket.id for ticket in tickets}
        fixes: dict[int, list[int]] = {}
        for _, ticket, tasks in [found for found in self._findings if found[1] in ids]:
            values = {"role": PM, "ok": 0, "sha": SHA, "changed_tests": "[]"}
            number = finding(con, ticket, result(con, epic, "review", visit=past, **values))
            for task in tasks:
                fixes.setdefault(task, []).append(number)
        written = event(con)
        now = written + 1000  # the step that brings them where they are; what it needs is written before it
        for ticket in tickets:
            if ticket.level != "epic":
                create_in(con, now, ticket.id, ticket.level, ticket.parent, epic, **ticket.columns)
        for ticket in tickets:
            if ticket.level != "task":
                version(con, ticket.id, source=written, **ticket.content)
                if ticket.agreed:
                    agree(con, ticket.id)
        for ticket in tickets:
            for who in ticket.passed:
                passes(con, ticket.id, who, visit=past)
            kind, _ = ticket.place or ("work", None)
            if ticket.state == "done" and kind == "wait":
                result(con, ticket.id, "waited", visit=past)
            elif ticket.state == "done" and ticket.level != "story" and kind != "merge":
                result(con, ticket.id, "merge", visit=past, ok=1, sha=SHA, base=MAIN)
            built = ticket.level == "task" and kind in ("work", "change")
            if ticket.state in ("release", "done") and built and ticket.tested:
                proof = result(con, ticket.id, "commit", visit=past, sha=SHA, branch=f"task-{ticket.id}")
                for rule in ticket.content["covers"]:
                    insert(con, "rule_test", result=proof, story=ticket.parent, rule=rule, test=f"test_{rule}")
            if ticket.state == "blocked":
                ticket.columns["question"] = question(con, ticket.id, ticket.asked)
        event(con, now)
        for ticket in tickets:
            if ticket.level == "task":
                there = {"fixes": fixes.get(ticket.id, []), "place": ticket.place}
                version(con, ticket.id, source=now, **there, **ticket.content)
        for ticket in sorted(tickets, key=lambda ticket: ticket.state != "blocked"):  # those give up the worktree again
            columns = {name: ticket.columns[name] for name in ("turn", "question") if name in ticket.columns}
            if ticket.state == "blocked":
                self._block(con, now, ticket, columns)
                continue
            if ticket.level == "story" and ticket.state == "done":  # it was built before it was done
                move(con, now, ticket.id, "world", "product_review")
            if ticket.state != FIRST[ticket.level]:
                move(con, now, ticket.id, "world", ticket.state, visit=now, **columns)
        for ticket in tickets:  # after what was built in it
            if ticket.state == "done" and ticket.place is not None and ticket.place[0] == "merge":
                there = {"repository": ticket.place[1], "sha": SHA, "by_hand": 1}
                insert(con, "repository_merged", id=event(con), epic=epic, **there)
        moved = con.execute("SELECT name FROM move WHERE step = ? ORDER BY name DESC", (now,)).fetchone()
        if moved is not None:  # an epic in Backlog without stories is there already
            end_step(con, now, epic, moved[0])

    def _block(self, con: sqlite3.Connection, now: int, ticket: _Ticket, columns: dict[str, Any]) -> None:
        """It was in the state it came from, and left it the way tickets do."""
        if ticket.counts_as != FIRST[ticket.level]:
            turn = {"turn": 1} if ticket.level == "epic" and ticket.counts_as == "release" else {}
            move(con, now, ticket.id, "world", ticket.counts_as, visit=now, **turn)
        name = "needs-approval" if ticket.counts_as == "release" else "ask"
        move(con, now, ticket.id, name, "blocked", came_from=ticket.came_from, visit=now, **columns)


def contents(store: Store) -> str:
    """Everything that is saved."""
    with store.transaction() as con:
        tables = [row[0] for row in con.execute(f"{TABLES} ORDER BY name")]
        return json.dumps({table: [list(row) for row in con.execute(f"SELECT * FROM {table}")] for table in tables})
