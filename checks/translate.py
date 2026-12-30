"""Translates between the states of the workflow's model and the database, in both directions.

This is the only place that knows both. It says how a state is written down and what somebody has to hand in for a step,
but never whether a step is possible: that is what the model and the code are compared about.
"""

import re
import sqlite3
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, fields
from functools import cache
from typing import Any

from checks import names
from checks.shapes import Shape
from swarm_cafe.core import inputs as i
from swarm_cafe.workflow.types import (
    CHANGE,
    CI_AGENT,
    CODER,
    DEV_LEAD,
    MERGE,
    OWNER,
    PRODUCT_MANAGER,
    QA_LEAD,
    SWARM,
    WAIT,
)
from tests.support import world

type Value = str | int | bool | tuple[Value, ...] | frozenset[Value]
type Ways = list[list[i.Input]]  # each is one way to cause something, with all that has to be handed in
type Argument = int | frozenset[int]
type Action = tuple[str, tuple[Argument, ...]]

FINAL = ("done", "cancelled")
RELEASE_KINDS = (MERGE, WAIT, CHANGE)  # nothing led to these: a change with a finding is a follow-up
WHO = {PRODUCT_MANAGER: "pm", DEV_LEAD: "dev", QA_LEAD: "qa", "ci": "ci"}  # approvals, and their names in the model
ROLES = {name: who for who, name in WHO.items()}
SHA, MAIN, RULE = "c1", "m1", 1
APPROVED = "c0"  # what was approved: a fix in CI after that makes it another commit
PROTECTED = "docs/rules.md"
REVIEWER = "Eve"  # of the merge request
MISSING = 1_000_000  # the number of a ticket that isn't there
# Who is asked to act on an epic or a task, and could have a question
WORKER = {
    "backlog": PRODUCT_MANAGER,
    "ready": PRODUCT_MANAGER,
    "in_progress": DEV_LEAD,
    "product_review": PRODUCT_MANAGER,
    "code_review": DEV_LEAD,
    "qa_review": QA_LEAD,
    "ci": CI_AGENT,
    "release": CI_AGENT,
}
TASK_WORKER = WORKER | {"ready": CODER, "in_progress": CODER, "release": SWARM}


@dataclass(frozen=True)
class ModelState:
    """The variables of workflow.tla. Stories and tasks are numbered from 1, so the first one is at place 0."""

    e: str
    eFrom: str
    verdict: str
    passed: frozenset[str]
    manual: str
    approved: bool
    byHand: bool
    s: tuple[str, ...]
    sFrom: tuple[str, ...]
    sVerdict: tuple[str, ...]
    t: tuple[str, ...]
    tFrom: tuple[str, ...]
    tPassed: tuple[frozenset[str], ...]
    owner: tuple[int, ...]
    deps: frozenset[tuple[int, int]]
    findings: frozenset[int]
    found: int
    setbacks: int


# ---- what TLC writes ------------------------------------------------------------------------------------------------

_FIELDS = tuple(field.name for field in fields(ModelState))
_VARIABLE = re.compile(r"/\\ (\w+) = ")
_TOKEN = re.compile(r'\s*(<<|>>|[{},]|"[^"]*"|-?\d+|TRUE|FALSE)\s*')


def parse(label: str) -> ModelState:
    """The state in a label of TLC's dump."""
    there = values(label)
    return ModelState(**{name: there[name] for name in _FIELDS})  # pyright: ignore[reportArgumentType]


def values(label: str) -> dict[str, Value]:
    """Every variable in a label, also those that aren't the workflow's."""
    text = label.replace(r"\n", "\n").replace(r"\"", '"').replace("\\\\", "\\")
    parts = _VARIABLE.split(text)
    return {name: _value(value) for name, value in zip(parts[1::2], parts[2::2], strict=True)}


@cache
def _value(text: str) -> Value:
    tokens = [match[1] for match in _TOKEN.finditer(text)]
    if "".join(tokens) != re.sub(r"\s", "", text):
        raise ValueError(f"TLC wrote a value that isn't known: {text}")
    value, end = _read(tokens, 0)
    if end != len(tokens):
        raise ValueError(f"TLC wrote more than one value: {text}")
    return value


def _read(tokens: list[str], at: int) -> tuple[Value, int]:
    token = tokens[at]
    if token in ("<<", "{"):
        close = {"<<": ">>", "{": "}"}[token]
        items: list[Value] = []
        at += 1
        while tokens[at] != close:
            item, at = _read(tokens, at)
            items.append(item)
            at += tokens[at] == ","
        return (tuple(items) if token == "<<" else frozenset(items)), at + 1
    if token.startswith('"'):
        return token[1:-1], at + 1
    return (token == "TRUE" if token in ("TRUE", "FALSE") else int(token)), at + 1


# ---- which ticket is which ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Tickets:
    """The tickets of the database, by their numbers in the model."""

    epic: int
    stories: dict[int, int]
    tasks: dict[int, int]

    def of(self, level: str, number: int) -> int:
        return {"epic": {0: self.epic}, "story": self.stories, "task": self.tasks}[level][number]


def tickets(con: sqlite3.Connection, shape: Shape, epic: int | None = None) -> Tickets:
    """The first tasks of a story are the planned ones, and those for the release are found by what they are. All others
    are follow-ups, each in the order they were created."""
    if epic is None:
        ((epic,),) = con.execute("SELECT id FROM ticket WHERE level = 'epic'").fetchall()
    assert epic is not None
    rows = con.execute(
        """SELECT t.id, t.level, t.parent, m.step,
            CASE WHEN EXISTS (SELECT 1 FROM current_fixes WHERE task = t.id) THEN NULL
              ELSE (SELECT kind FROM release_task WHERE id = t.id) END
          FROM ticket t JOIN move m ON m.ticket = t.id AND m.from_state = '' WHERE t.epic = ? ORDER BY t.id""",
        (epic,),
    ).fetchall()
    stories = [row[0] for row in rows if row[1] == "story"]
    planned = {
        story: [k for k, task in enumerate(shape.tasks, 1) if task.story == n] for n, story in _numbered(stories)
    }
    release = {kind: [k for k, task in enumerate(shape.tasks, 1) if task.kind == kind] for kind in RELEASE_KINDS}
    follow_ups = list(range(len(shape.tasks) + 1, len(shape.tasks) + shape.follow_ups + 1))
    first: dict[int, int] = {}
    tasks: dict[int, int] = {}
    for ticket, level, parent, step, kind in rows:
        if level != "task":
            continue
        if kind is not None:
            free = release[kind]
        else:
            free = planned[parent] if parent != epic and first.setdefault(parent, step) == step else follow_ups
        if not free:
            raise LookupError(f"the shape has no place for task {ticket}")
        tasks[free.pop(0)] = ticket
    if len(stories) != shape.stories:
        raise LookupError(f"the epic has {len(stories)} stories, and the shape {shape.stories}")
    return Tickets(epic, dict(_numbered(stories)), tasks)


def _numbered[T](items: Iterable[T]) -> Iterable[tuple[int, T]]:
    return enumerate(items, 1)


# ---- from the database to the model ---------------------------------------------------------------------------------


def load(con: sqlite3.Connection, shape: Shape, epic: int | None = None) -> ModelState:
    """The state of the model that the database stands for."""
    return _Loading(con, shape, tickets(con, shape, epic)).state()


class _Loading:
    def __init__(self, con: sqlite3.Connection, shape: Shape, where: Tickets):
        self.con = con
        self.shape = shape
        self.where = where
        query = "SELECT id, state, coalesce(came_from, ''), approval, parent FROM ticket WHERE epic = ?"
        self.rows = {row[0]: tuple(row) for row in con.execute(query, (where.epic,))}
        self.moves: dict[int, list[tuple[int, str, str, str]]] = {}
        query = """SELECT m.ticket, m.step, m.name, m.from_state, m.to_state
          FROM move m JOIN ticket t ON t.id = m.ticket
          WHERE t.epic = ? ORDER BY m.step"""
        for ticket, *move in con.execute(query, (where.epic,)):
            self.moves.setdefault(ticket, []).append((move[0], move[1], move[2], move[3]))
        self.passed: dict[int, set[str]] = {}
        query = "SELECT p.ticket, p.who FROM passed p JOIN ticket t ON t.id = p.ticket WHERE t.epic = ?"
        for ticket, who in con.execute(query, (where.epic,)):
            self.passed.setdefault(ticket, set()).add(who)
        self.review = self._review()

    def state(self) -> ModelState:
        shape, where = self.shape, self.where
        _, e, e_from, approval, _ = self.rows[where.epic]
        stories = [self.rows[ticket] for _, ticket in sorted(where.stories.items())]
        numbers = range(1, len(shape.tasks) + shape.follow_ups + 1)
        tasks = [self.rows[where.tasks[k]] if k in where.tasks else None for k in numbers]
        story_of = {ticket: number for number, ticket in where.stories.items()} | {where.epic: 0}
        planned = [task.story for task in shape.tasks] + [0] * shape.follow_ups
        findings, found = self._findings(story_of)
        return ModelState(
            e=e,
            eFrom=e_from,
            verdict=self._verdict(e),
            passed=self._approvals(where.epic),
            manual=approval,
            approved="approval" in self.passed.get(where.epic, ()),
            byHand=self._by_hand() is not None,
            s=tuple(row[1] for row in stories),
            sFrom=tuple(row[2] for row in stories),
            sVerdict=tuple(self._judged(row[0]) for row in stories),
            t=tuple(row[1] if row else "none" for row in tasks),
            tFrom=tuple(row[2] if row else "" for row in tasks),
            tPassed=tuple(self._approvals(row[0]) if row else frozenset() for row in tasks),
            owner=tuple(story_of[row[4]] if row else planned[place] for place, row in enumerate(tasks)),
            deps=self._deps(),
            findings=findings,
            found=found,
            setbacks=0,  # only counted when they are limited
        )

    def _approvals(self, ticket: int) -> frozenset[str]:
        return frozenset(WHO[who] for who in self.passed.get(ticket, ()) if who != "approval")

    def _cancelled(self, ticket: int) -> int | None:
        """The step that cancelled it."""
        return next((step for step, _, _, to in self.moves.get(ticket, ()) if to == "cancelled"), None)

    def _by_hand(self) -> int | None:
        """The step in which it was done because somebody else merged it."""
        return next((step for step, name, _, _ in self.moves[self.where.epic] if name == "merged-by-hand"), None)

    def _ended(self) -> int | None:
        """The step that ended the epic and left everything else as it was."""
        by_hand = self._by_hand()
        return self._cancelled(self.where.epic) if by_hand is None else by_hand

    # ---- the product manager's review ----

    def _review(self) -> tuple[int, bool] | None:
        """The last one of the epic that came in while it was being reviewed."""
        row = self.con.execute(
            """SELECT id, ok FROM result r WHERE ticket = ? AND kind = 'review' AND role = ? AND late = 0
              AND NOT EXISTS (
                SELECT 1 FROM move m WHERE m.ticket = r.ticket AND m.name NOT IN ('ask', 'answered')
                  AND m.step > r.visit AND m.step < r.id)
              ORDER BY id DESC LIMIT 1""",
            (self.where.epic, PRODUCT_MANAGER),
        ).fetchone()
        return None if row is None else (row[0], bool(row[1]))

    def _verdict(self, state: str) -> str:
        """It counts until the epic moves. Cancelling leaves it as it was, and so does a merge by somebody else."""
        moves, end = self.moves[self.where.epic], self._ended()
        if end is not None:
            state = next(source for step, _, source, _ in moves if step == end)
        last = max(step for step, _, _, _ in moves if step != end)
        if self.review is None or state != "product_review" or self.review[0] < last:
            return ""
        return "ok" if self.review[1] else "bad"

    def _judged(self, story: int) -> str:
        """What the review said about a story counts until the story moves on, or the epic's review ends without it."""
        if self.review is None:
            return ""
        review = self.review[0]
        after = [name for step, name, _, _ in self.moves[self.where.epic] if step > review]
        stays = ("ask", "clash", "answered")
        moved = [(step, to) for step, name, _, to in self.moves[story] if name not in stays and to != "cancelled"]
        cancelled = self._cancelled(story)
        there = moved[-1][1] == "product_review" and moved[-1][0] < review
        if not there or after[:1] in (["clash"], ["interfered"]) or cancelled is not None and cancelled < review:
            return ""
        query = "SELECT 1 FROM finding WHERE event = ? AND ticket = ?"
        return "bad" if self.con.execute(query, (review, story)).fetchone() else "ok"

    # ---- plans and findings ----

    def _deps(self) -> frozenset[tuple[int, int]]:
        """What isn't planned yet no longer builds on what was cancelled, planned or not."""
        number = {ticket: k for k, ticket in self.where.tasks.items()}
        query = "SELECT task, other FROM current_builds_on JOIN ticket t ON t.id = task WHERE t.epic = ?"
        deps = {(number[task], number[other]) for task, other in self.con.execute(query, (self.where.epic,))}

        def lost(k: int) -> bool:
            story = self.shape.tasks[k - 1].story
            ticket = self.where.tasks.get(k, self.where.stories.get(story, self.where.epic))
            return self.rows[ticket][1] == "cancelled"

        for k, task in enumerate(self.shape.tasks, 1):
            if k not in self.where.tasks:
                deps |= {(k, on) for on in task.depends_on if not lost(on)}
        return frozenset(deps)

    def _findings(self, story_of: dict[int, int]) -> tuple[frozenset[int], int]:
        """The epic and the stories with open findings, and how often one of them got its first open one."""
        query = """SELECT f.id, f.event, f.ticket, f.settled_by FROM finding f JOIN ticket t ON t.id = f.ticket
          WHERE t.epic = ? AND t.level <> 'task' ORDER BY f.id"""
        rows = [row for row in self.con.execute(query, (self.where.epic,)) if row[3] != row[1]]  # those came too late
        if not rows:
            return frozenset(), 0
        end = self._ended()
        fixing: dict[int, list[tuple[int, int | None]]] = {}
        query = "SELECT finding, task FROM current_fixes JOIN ticket t ON t.id = task WHERE t.epic = ?"
        for finding, task in self.con.execute(query, (self.where.epic,)):
            stopped = self._cancelled(task)
            created = self.moves[task][0][0]
            fixing.setdefault(finding, []).append((created, None if stopped == end else stopped))

        def is_open(row: sqlite3.Row, at: float) -> bool:
            """Just before this event."""
            finding, event, _, settled = row
            fixed = any(start < at and (stop is None or stop >= at) for start, stop in fixing.get(finding, ()))
            return event < at and not fixed and (settled is None or settled >= at)

        def counts(ticket: int) -> bool:
            cancelled = self._cancelled(ticket)
            return cancelled is None or cancelled == end

        there = {story_of[row[2]] for row in rows if is_open(row, float("inf")) and counts(row[2])}
        new = {(row[1], row[2]) for row in rows}
        first = [(at, of) for at, of in new if not any(row[2] == of and is_open(row, at) for row in rows)]
        return frozenset(there), len(first)


# ---- from the model to the database ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Case:
    """One database that a state of the model stands for."""

    state: ModelState
    shape: Shape
    tickets: Tickets
    name: str
    from_improvement: bool
    blocked: dict[int, str]  # what blocked each ticket that is Blocked
    lost: bool  # the findings stand for work that was lost with a cancelled task
    conflict: bool  # the finding on the epic is a conflict in a protected file


CLOSED = "closed"  # its merge request, and not `interfered` by commits
STUCK = "stuck"  # after too many follow-ups or tries to start it, which `ask` turns into a question for you


def cases(state: ModelState, shape: Shape) -> list[Case]:
    """What the model doesn't tell apart, where a transition of this state looks at it. Each choice is in one."""
    where = Tickets(
        1,
        {number: 1 + number for number in range(1, shape.stories + 1)},
        {k: 1 + shape.stories + k for k, there in enumerate(state.t, 1) if there != "none"},
    )
    at = state.eFrom or state.e
    written = [False, True] if at == "backlog" else [False]
    blocked: dict[int, list[str]] = {}
    lost = [False]
    conflicts = [False, True] if state.e == "in_progress" and 0 in state.findings else [False]
    if state.e == "blocked":
        blocked[where.epic] = ["needs-approval"] if at == "release" else ["ask", "clash"]
        if at == "ci":
            blocked[where.epic].append("needs-explanation")
        if at == "ready":
            blocked[where.epic] = ["ask", "clash", STUCK]
        if at == "in_progress":
            blocked[where.epic] = ["ask", "clash", STUCK]
            along = {of for of, there in zip(state.owner, state.t, strict=True) if there == "cancelled" and of}
            if state.findings & along and not any(state.sVerdict):
                blocked[where.epic].append(STUCK)
                lost = [False, False, False, True]
        if at not in ("backlog", "ready", "release"):
            blocked[where.epic] += ["interfered", CLOSED]
    for number, there in _numbered(state.s):
        if there == "blocked":
            blocked[where.stories[number]] = ["ask", "clash"]
    for number, there in _numbered(state.t):
        if there == "blocked":
            more = ["qa-findings-to-lead"] if state.tFrom[number - 1] == "in_progress" else []
            more += ["interfered", CLOSED] if state.tFrom[number - 1] == "ci" else []
            blocked[where.tasks[number]] = ["ask", "clash", *more]
    found: list[Case] = []
    for n in range(max(len(choices) for choices in (written, lost, conflicts, *blocked.values()))):
        by = {ticket: choices[n % len(choices)] for ticket, choices in blocked.items()}
        improvement, is_lost = written[n % len(written)], lost[n % len(lost)]
        conflict = conflicts[n % len(conflicts)]
        said = [f"ticket {ticket} blocked by {name}" for ticket, name in by.items()]
        said += ["from an improvement"] * improvement
        said += ["findings from lost work"] * is_lost + ["a conflict in a protected file"] * conflict
        found.append(Case(state, shape, where, ", ".join(said), improvement, by, is_lost, conflict))
    return found


def save(state: ModelState, shape: Shape, con: sqlite3.Connection) -> Iterator[Case]:
    """One database after the other, inside a transaction that is open. Each is gone when the next one is asked for."""
    for case in cases(state, shape):
        con.execute("SAVEPOINT one_case")
        try:
            con.execute("PRAGMA defer_foreign_keys = ON")  # results are written before the tickets they are about
            _Saving(con, case).write()
            con.execute("PRAGMA defer_foreign_keys = OFF")
            yield case
        finally:
            con.execute("ROLLBACK TO one_case")
            con.execute("RELEASE one_case")


class _Saving:
    """Writes a history that leads to the state: planned, reviewed if that review still counts, and then on."""

    def __init__(self, con: sqlite3.Connection, case: Case):
        self.con = con
        self.case = case
        self.state = case.state
        self.where = case.tickets
        self.at = {self.where.epic: "backlog"} | dict.fromkeys(self.where.stories.values(), "backlog")
        self.judged = bool(self.state.verdict) or any(self.state.sVerdict)
        self.step = 0
        self.left = set[tuple[int, str]]()  # what moved in the open step, and from where
        self.last = ""
        self.results: dict[tuple[int, str], int] = {}
        self.fixes: dict[int, int] = {}

    def write(self) -> None:
        state, where = self.state, self.where
        con = self.con
        places = [(level, a, "world", b) for level, a, b in _MOVES]
        con.executemany("INSERT INTO defined_move VALUES (?, ?, ?, ?)", places)
        self._create_epic()
        found = self._findings()
        self._results()
        planned = [k for k in where.tasks if k <= len(self.case.shape.tasks)]
        others = [k for k in where.tasks if k > len(self.case.shape.tasks)]
        late = [k for k in others if self.judged and state.t[k - 1] not in FINAL]
        early = [k for k in others if k not in late]

        self._begin()
        if planned or early:
            self._move(where.epic, "in_progress")
            for story in {self._parent(k) for k in (*planned, *early)} - {where.epic}:
                self._move(story, "in_progress")
            self._create_tasks(planned)
            if early:
                self._end("created" if planned else self.last)
                self._begin()
                self._create_tasks(early)
        if self.judged:
            self._reviewed(found, [*planned, *early])
        self._create_tasks(late)
        self._finish(late if self.judged else [*planned, *early])
        if self.case.lost:
            for of in found:
                world.finding(con, self._of(of), self.step)
        if self.left:
            self._end("cancel" if self.case.lost else self.last)
        con.execute("DELETE FROM defined_move WHERE name = 'world'")

    # ---- steps ----

    def _begin(self) -> None:
        self.step = world.event(self.con)
        self.left.clear()

    def _end(self, name: str) -> None:
        by_hand = self.at[self.where.epic] == "done" and self.state.byHand
        world.end_step(self.con, self.step, self.where.epic, "merged-by-hand" if by_hand else name)

    def _next(self) -> None:
        self._end(self.last)
        self._begin()

    def _move(self, ticket: int, to: str, name: str = "world", **columns: Any) -> None:
        source = self.at[ticket]
        if source == to:
            return
        if {(ticket, source), (ticket, to)} & self.left:  # one step can't lead back to where it started
            self._next()
        if to == "cancelled":
            name = "cancel"
        if ticket == self.where.epic and to == "done" and self.state.byHand:
            name = "merged-by-hand"
            row = {"id": world.event(self.con), "epic": ticket, "who": "Ben", "sha": SHA, "passed_ci": 0}
            world.insert(self.con, "merged_by_hand", **row)
        if ticket == self.where.epic:
            columns["turn"] = int(to in ("ci", "release"))
        world.move(self.con, self.step, ticket, name, to, **columns)
        self.left.add((ticket, source))
        self.at[ticket] = to
        self.last = name

    def _parent(self, k: int) -> int:
        return self._of(self.state.owner[k - 1])

    def _of(self, number: int) -> int:
        return self.where.stories.get(number, self.where.epic)

    # ---- what was there before ----

    def _create_epic(self) -> None:
        con, case, where = self.con, self.case, self.where
        self._begin()
        columns = {"priority": 1, "approval": case.state.manual, "from_improvement": int(case.from_improvement)}
        world.create_in(con, self.step, where.epic, "epic", None, where.epic, **columns)
        for story in where.stories.values():
            world.create_in(con, self.step, story, "story", where.epic, where.epic)
        agreed = case.from_improvement or (self.state.eFrom or self.state.e) != "backlog"
        for ticket in (where.epic, *where.stories.values()):
            world.version(con, ticket, rules=() if ticket == where.epic else (RULE,), source=self.step)
            if agreed:
                world.agree(con, ticket)
        self._end("created")
        world.insert(con, "main_version", id=world.event(con), sha=MAIN)

    def _findings(self) -> list[int]:
        """Those that are fixed or settled. What is left open and isn't part of the review that counts, too."""
        state = self.state
        bad = {n for n, said in _numbered(state.sVerdict) if said == "bad"}
        in_review = (state.findings if state.verdict == "bad" else frozenset[int]()) | bad
        before = [] if self.case.lost else sorted(state.findings - in_review)
        for of in before:
            self._found_before(of, conflict=self.case.conflict and of == 0)
        closed = state.found - len(state.findings) - len(bad - state.findings)
        assert closed >= 0, f"more findings than were found: {state}"
        fixing = [k for k in self.where.tasks if k > len(self.case.shape.tasks) and state.t[k - 1] != "cancelled"]
        for k in fixing[:closed]:
            self.fixes[k] = self._found_before(state.owner[k - 1])
        for _ in range(closed - len(fixing)):
            self._settle(self._found_before(0))
        return sorted(state.findings) if self.case.lost else sorted(in_review)

    def _found_before(self, of: int, *, conflict: bool = False) -> int:
        if conflict:
            files = {"conflicts": f'["{PROTECTED}"]', "protected": f'["{PROTECTED}"]'}
            came_in = self._result(self.where.epic, "main_in", role=SWARM, ok=0, base=MAIN)
            return world.finding(self.con, self.where.epic, came_in, **files)
        review = {"role": PRODUCT_MANAGER, "ok": 0, "sha": SHA, "changed_tests": "[]"}
        return world.finding(self.con, self._of(of), self._result(self.where.epic, "review", **review))

    def _settle(self, finding: int) -> None:
        values = (world.event(self.con), finding)
        self.con.execute("UPDATE finding SET settled = 'accepted', settled_by = ? WHERE id = ?", values)

    def _result(self, ticket: int, kind: str, **values: Any) -> int:
        return world.result(self.con, ticket, kind, **{"visit": 1} | values)

    def _results(self) -> None:
        """Everything that the approvals, the merges and the questions stand on, each from an old visit."""
        state, where = self.state, self.where
        approvals = {where.epic: set(state.passed)}
        approvals |= {ticket: set(state.tPassed[k - 1]) for k, ticket in where.tasks.items()}
        for ticket, passed in approvals.items():
            for name in passed:
                values: dict[str, Any] = {"sha": SHA, "ok": 1}
                if name == "ci":
                    kind = "ci"
                    values["base"] = MAIN
                else:
                    kind = "review"
                    values |= {"role": ROLES[name], "changed_tests": "[]"}
                self.results[ticket, ROLES[name]] = self._result(ticket, kind, **values)
        if state.approved:
            place = "chat" if state.manual == "owner" else "merge_request"
            self.results[where.epic, "approval"] = self._result(where.epic, "approval", ok=1, sha=APPROVED, place=place)
        done = [ticket for k, ticket in where.tasks.items() if state.t[k - 1] == "done"]
        for ticket in done + ([where.epic] if state.e == "done" and not state.byHand else []):
            self._result(ticket, "merge", ok=1, sha=SHA, base=MAIN)
        for k, ticket in where.tasks.items():
            if state.t[k - 1] == "done" and state.owner[k - 1]:
                commit = self._result(ticket, "commit", sha=SHA, branch=f"task-{ticket}")
                there = {"result": commit, "story": self._parent(k), "rule": RULE, "test": "test_it"}
                world.insert(self.con, "rule_test", **there)
        for ticket, name in self.case.blocked.items():
            role = {"ask": CODER}.get(name, SWARM)
            asked = OWNER if name in (STUCK, "interfered", CLOSED) else DEV_LEAD
            if name == "needs-explanation":
                asked = "colleagues"
                row = {"epic": ticket, "kind": "review", "author": REVIEWER, "text": ""}
                world.insert(self.con, "change_request", id=world.event(self.con), **row)
            if name == "needs-approval":
                asked = OWNER if state.manual == "owner" else "colleagues"
            self.results[ticket, "question"] = self._result(ticket, "question", role=role, asked=asked, text="How?")
            if name in ("interfered", CLOSED):
                what = (
                    {"what": "closed", "commits": "[]"} if name == CLOSED else {"what": "commits", "commits": '["Fix"]'}
                )
                row = {"ticket": ticket, "who": "Ben", "sha": SHA, "question": self.results[ticket, "question"]}
                world.insert(self.con, "interference", id=world.event(self.con), **row, **what)

    def _create_tasks(self, numbers: Iterable[int]) -> None:
        con, where, shape = self.con, self.where, self.case.shape
        for k in numbers:
            requires_ci = k <= len(shape.tasks) and shape.tasks[k - 1].requires_ci
            place = (where.tasks[k], "task", self._parent(k), where.epic)
            world.create_in(con, self.step, *place, requires_ci=int(requires_ci))
            self.at[where.tasks[k]] = "ready"
            self.left.add((where.tasks[k], ""))
            self.last = "created"
        for k in numbers:
            builds_on = [where.tasks[on] for task, on in self.state.deps if task == k]
            content: dict[str, Any] = {"builds_on": builds_on, "covers": (RULE,) if self.state.owner[k - 1] else ()}
            fixes = [self.fixes[k]] if k in self.fixes else []
            world.version(con, where.tasks[k], source=self.step, fixes=fixes, **content)

    # ---- the review, and where everything is now ----

    def _reviewed(self, found: list[int], tasks: list[int]) -> None:
        """The product manager's review, with everything built. What it said about a ticket that has moved is over."""
        state, where, con = self.state, self.where, self.con
        self._move(where.epic, "product_review")
        for number, story in where.stories.items():
            there = state.s[number - 1]
            settled = there in FINAL and not state.sVerdict[number - 1] and number not in state.findings
            self._move(story, there if settled else "product_review")
        self._finish_tasks(tasks)
        self._end(self.last)
        values = {"role": PRODUCT_MANAGER, "ok": int(not found), "sha": SHA, "changed_tests": "[]"}
        review = world.result(con, where.epic, "review", **values)
        settle = [
            finding
            for finding, of in [(world.finding(con, self._of(of), review), of) for of in found]
            if of not in state.findings
        ]
        for finding in settle:
            self._settle(finding)
        self._begin()
        for number, story in where.stories.items():
            if self.at[story] == "product_review" and not state.sVerdict[number - 1]:
                self._move(story, "in_progress")
        on = state.eFrom or state.e
        if not state.verdict and (on in ("in_progress", "product_review", "cancelled") or state.byHand):
            self._move(where.epic, "in_progress")

    def _finish(self, tasks: list[int]) -> None:
        state, where = self.state, self.where
        if not state.byHand:
            self._epic_goes_on()
        for number, story in where.stories.items():
            self._move(story, state.sFrom[number - 1] or state.s[number - 1])
        self._finish_tasks(tasks)
        if state.byHand:  # after everything below it, so that all of it can be one step
            self._epic_goes_on()
        for ticket in (*where.stories.values(), where.epic):
            self._block(ticket)

    def _epic_goes_on(self) -> None:
        state, epic = self.state, self.where.epic
        self._move(epic, state.eFrom or state.e)
        for who in (*(ROLES[name] for name in state.passed), *(["approval"] if state.approved else [])):
            self._pass(epic, who)

    def _finish_tasks(self, numbers: list[int]) -> None:
        state = self.state
        # blocked ones first: they had the worktree, and gave it up
        for k in sorted(numbers, key=lambda k: state.t[k - 1] != "blocked"):
            ticket = self.where.tasks[k]
            self._move(ticket, state.tFrom[k - 1] or state.t[k - 1])
            for name in state.tPassed[k - 1]:
                self._pass(ticket, ROLES[name])
            self._block(ticket)

    def _pass(self, ticket: int, who: str) -> None:
        world.insert(self.con, "passed", ticket=ticket, who=who, result=self.results[ticket, who])

    def _block(self, ticket: int) -> None:
        name = self.case.blocked.get(ticket)
        if name is None:
            return
        came_from = self.at[ticket]
        if name == "qa-findings-to-lead":
            self._move(ticket, "qa_review")
        if ticket == self.where.epic and self.judged and self.left:
            self._next()  # a clash right after the review would drop what it said
        question = self.results[ticket, "question"]
        name = {STUCK: "ask", CLOSED: "interfered"}.get(name, name)
        self._move(ticket, "blocked", name, came_from=came_from, question=question)


_STATES = {
    "epic": ("backlog", "ready", "in_progress", "product_review", "code_review", "qa_review", "ci", "release", *FINAL),
    "story": ("backlog", "ready", "in_progress", "product_review", *FINAL),
    "task": ("ready", "in_progress", "code_review", "qa_review", "ci", "release", *FINAL),
}
_MOVES = [(level, a, b) for level, states in _STATES.items() for a in states for b in states if a != b]


# ---- what causes a step ---------------------------------------------------------------------------------------------

WRONG = i.Problem("wrong", "here", "so")
NEEDS_PLAN = i.Problem("wrong", "here", "so", needs_plan=True)


def transition(action: str) -> tuple[str, str] | None:
    """The level and the name of the transition an action stands for. None: it's work that is handed in."""
    words = re.findall(r"[A-Z][a-z]*", action)
    return None if words[0] == "Work" else (words[0].lower(), "-".join(words[1:]).lower())


def mover(case: Case, action: Action) -> int:
    """The ticket whose transition it is."""
    name, arguments = action
    found = transition(name)
    if found is None or found[0] == "epic":
        return case.tickets.epic
    assert isinstance(arguments[0], int)
    return case.tickets.of(found[0], arguments[0])


def causes(case: Case, action: Action, con: sqlite3.Connection) -> Ways:
    """What has to be handed in so that the core takes this action, as one or several ways to bring it about."""
    to = _Causing(case, con)
    match (action[0], *action[1]):
        case ("EpicAgreed",):
            return to.epic_agreed()
        case ("EpicReadyAtOnce",):
            return [[i.ReadyFromImport(id="1", ticket=to.epic)]]
        case ("EpicStarted",):
            return to.epic_started()
        case ("EpicBuilt",):
            return to.epic_built()
        case ("EpicCodeApproved",):
            return to.review(DEV_LEAD)
        case ("EpicCodeFindings",):
            return to.review(DEV_LEAD, WRONG)
        case ("EpicQaApproved",):
            return to.review(QA_LEAD)
        case ("EpicQaFindings",):
            return to.review(QA_LEAD, WRONG)
        case ("EpicCiPassed" | "EpicCiPassedHalfWay",):
            return to.epic_ci_passed()
        case ("EpicCiFailed" | "EpicCiFailedHalfWay",):
            return to.epic_ci_failed()
        case ("EpicMrFindings" | "EpicMrFindingsHalfWay",):
            return to.mr_comment()
        case ("EpicMrChangesRequested" | "EpicMrChangesRequestedWhileWaiting" | "EpicMrChangesRequestedHalfWay",):
            return to.changes_requested("Please change this")
        case ("EpicNeedsExplanation",):
            return to.changes_requested("")
        case ("EpicReviewWithdrawn",):
            return to.review_withdrawn()
        case ("EpicInterfered",):
            return to.interfered(to.epic)
        case ("TaskInterfered", int(k)):
            return to.interfered(to.tasks[k])
        case ("TaskImportWanted" | "TaskDropWanted" | "TaskReopenWanted", int(k)):
            return to.reply(to.tasks[k])
        case ("EpicImportWanted" | "EpicImportWantedHalfWay" | "EpicDropWanted" | "EpicReopenWanted",):
            return to.reply(to.epic)
        case ("EpicMergedByHand",):
            return to.merged_by_hand()
        case ("WorkApprovalsNeeded",):
            return to.approvals_needed()
        case ("EpicMainMoved",):
            return to.main_moved()
        case ("WorkMainMovesHalfWay",):
            return [[i.MainMoved(id="1", sha="m2")]]
        case ("EpicMerged",):
            return to.epic_merged()
        case ("EpicApproved" | "EpicApprovedHalfWay",):
            return to.approval()
        case ("EpicMrApproved" | "EpicMrApprovedHalfWay",):
            return to.mr_approved()
        case ("EpicChangesWanted" | "EpicChangesWantedHalfWay",):
            return to.approval()
        case ("EpicMrFindingsWhileWaiting",):
            return to.mr_comment()
        case ("EpicFindingsAccepted",):
            return to.reply(to.epic)
        case ("EpicAsk",):
            return to.ask(to.epic, WORKER.get(to.state.e, PRODUCT_MANAGER))
        case ("EpicAnswered",):
            return to.reply(to.epic)
        case ("EpicCancel",):
            return to.cancel(to.epic)
        case ("WorkMainConflict",):
            return to.main_conflict()
        case ("WorkConflictSolved",):
            return to.conflict_solved()
        case ("WorkProductOk",):
            return to.review(PRODUCT_MANAGER)
        case ("WorkProductFinds", frozenset() as where):
            return to.product_finds(where)
        case ("WorkPlan", int(story)):
            return to.plan(story)
        case ("WorkPlanFollowUp", int(of)):
            return to.plan_follow_up(of)
        case ("WorkPlanRelease",):
            return to.plan_release()
        case ("StoryAsk", int(n)):
            return to.ask(to.stories[n], WORKER.get(to.state.s[n - 1], PRODUCT_MANAGER))
        case ("StoryAnswered", int(n)):
            return to.reply(to.stories[n])
        case ("StoryCancel", int(n)):
            return to.cancel(to.stories[n])
        case ("TaskTake", int(k)):
            return to.take(k)
        case ("TaskBuilt", int(k)):
            return to.task_built(k)
        case ("TaskCodeApproved", int(k)):
            return to.task_review(k, DEV_LEAD)
        case ("TaskCodeFindings", int(k)):
            return to.task_review(k, DEV_LEAD, WRONG)
        case ("TaskQaApproved", int(k)):
            return to.task_review(k, QA_LEAD)
        case ("TaskQaApprovedToCi", int(k)):
            return to.task_review(k, QA_LEAD)
        case ("TaskQaFindings", int(k)):
            return to.task_review(k, QA_LEAD, WRONG)
        case ("TaskQaFindingsToLead", int(k)):
            return to.task_review(k, QA_LEAD, WRONG, NEEDS_PLAN)
        case ("TaskCiPassed", int(k)):
            return to.task_ci(k, True)
        case ("TaskCiFailed", int(k)):
            return to.task_ci(k, False)
        case ("TaskMerged", int(k)):
            return to.task_merge(k, True)
        case ("TaskMergeFailed", int(k)):
            return to.task_merge(k, False)
        case ("TaskRepositoryMerged", int()):
            # never played: the core refuses a merge that names no repository, and `plan_release` has only one
            return [[i.RepositoryMerged(id="1", ticket=to.epic, repository="", sha="m2", by_hand=False)]]
        case ("TaskWaitOver", int(k)):
            return [[i.WaitOver(id="1", ticket=to.tasks[k])]]
        case ("TaskSaidOver", int(k)):
            return [[i.WaitOver(id="1", ticket=to.tasks[k], role=OWNER, text="It's there")]]
        case ("TaskAsk", int(k)):
            return to.ask(to.tasks[k], TASK_WORKER.get(to.state.t[k - 1], CODER))
        case ("TaskAnswered", int(k)):
            return to.reply(to.tasks[k])
        case ("TaskCancel", int(k), int(by)):
            return to.replace(k, by)
        case (
            "EpicProposalApproved"
            | "EpicProductApproved"
            | "EpicProductFindings"
            | "EpicNeedsApproval"
            | "StoryAgreed"
            | "StoryStarted"
            | "StoryBuilt"
            | "StoryProductApproved"
            | "StoryProductFindings",
            *_,
        ):
            return [[]]  # they follow from what is there already, such as a review, which is work of its own
        case _:
            raise LookupError(f"nothing causes {_named(action)}")


def _named(action: Action) -> str:
    return f"{action[0]}({', '.join(map(str, action[1]))})"


class _Causing:
    def __init__(self, case: Case, con: sqlite3.Connection):
        self.case = case
        self.con = con
        self.state = case.state
        self.epic = case.tickets.epic
        self.stories = case.tickets.stories
        self.tasks = case.tickets.tasks

    # ---- epic ----

    def epic_agreed(self) -> Ways:
        return [[i.Agree(id="1", ticket=self.epic, text="Yes, build it")]]

    def epic_started(self) -> Ways:
        return [[i.RoomForEpic(id="1", ticket=self.epic), i.CheckedAgainstMain(id="2", ticket=self.epic)]]

    def epic_built(self) -> Ways:
        return [[i.MainBroughtIn(id="1", ticket=self.epic, ok=True, base=MAIN, sha=SHA)]]

    def review(self, role: str, *found: i.Problem) -> Ways:
        return [[i.Review(id="1", ticket=self.epic, role=role, sha=SHA, findings=found)]]

    def epic_ci_passed(self) -> Ways:
        def ran(*fixes: str) -> list[i.Input]:
            return [i.CiResult(id="1", ticket=self.epic, ok=True, sha=SHA, base=MAIN, small_fixes=fixes)]

        return [ran(), ran("a typo")]

    def epic_ci_failed(self) -> Ways:
        return [[i.CiResult(id="1", ticket=self.epic, ok=False, sha=SHA, base=MAIN, findings=(WRONG,))]]

    def mr_comment(self) -> Ways:
        return [[i.MrComment(id="1", ticket=self.epic, author="Ben", text="Please change this")]]

    def changes_requested(self, text: str) -> Ways:
        return [[i.MrChangesRequested(id="1", ticket=self.epic, author=REVIEWER, text=text, size="small")]]

    def review_withdrawn(self) -> Ways:
        return [[i.MrReviewWithdrawn(id="1", ticket=self.epic, author=REVIEWER)]]

    def interfered(self, ticket: int) -> Ways:
        pushed = i.MrInterfered(id="1", ticket=ticket, what="commits", by="Ben", commit="b1", commits=("Fix",))
        closed = i.MrInterfered(id="1", ticket=ticket, what="closed", by="Ben", commit=None, commits=())
        return [[pushed], [closed]]

    def merged_by_hand(self) -> Ways:
        return [[i.MrMergedByHand(id="1", ticket=self.epic, by="Ben", commit="b1", passed_ci=False)]]

    def approvals_needed(self) -> Ways:
        return [[i.MrApprovals(id="1", ticket=self.epic, sha=SHA, ok=False)]]

    def main_moved(self) -> Ways:
        blocked = i.MergeResult(id="1", ticket=self.epic, ok=False, text="It's blocked")
        return [[i.MainMoved(id="1", sha="m2")], [blocked]]

    def epic_merged(self) -> Ways:
        return [[i.MergeResult(id="1", ticket=self.epic, ok=True, sha=SHA, base=MAIN)]]

    def approval(self) -> Ways:
        return [[i.Approval(id="1", ticket=self.epic, text="What I think of it")]]

    def mr_approved(self) -> Ways:
        return [[i.MrApprovals(id="1", ticket=self.epic, sha=SHA, needed=False)]]

    def reply(self, ticket: int) -> Ways:
        row = self.con.execute(
            "SELECT q.asked FROM ticket t JOIN result q ON q.id = t.question WHERE t.id = ?", (ticket,)
        ).fetchone()
        role = OWNER if row is None or row[0] not in (OWNER, DEV_LEAD) else row[0]
        return [[i.Reply(id="1", ticket=ticket, role=role, text="Like this")]]

    def ask(self, ticket: int, role: str) -> Ways:
        return [[i.Ask(id="1", ticket=ticket, role=role, asked=DEV_LEAD, text="How?")]]

    def cancel(self, ticket: int) -> Ways:
        return [[i.Cancel(id="1", ticket=ticket)]]

    # ---- work ----

    def main_conflict(self) -> Ways:
        """The code doesn't fit, or it does and check fails with it."""
        red = i.MainBroughtIn(id="1", ticket=self.epic, ok=True, base=MAIN, sha=SHA, check_failed="A test is red")
        return [[i.MainBroughtIn(id="1", ticket=self.epic, ok=False, base=MAIN)], [red]]

    def conflict_solved(self) -> Ways:
        query = "SELECT id FROM open_finding WHERE ticket = ? AND protected <> '[]'"
        finding = next(iter(self._findings(query, self.epic)), MISSING)
        return [[i.ConflictSolved(id="1", ticket=self.epic, finding=finding, solution=SHA, main_is_in=True)]]

    def product_finds(self, where: frozenset[int]) -> Ways:
        """As findings, or by changing what they are about, with your yes."""
        problems = [i.Problem("wrong", "here", "so", self.stories.get(of)) for of in sorted(where)]
        texts = [
            i.StoryText(f"Ticket {self.stories[of]}", "Changed", {RULE: "Rule"}, self.stories[of]) for of in where if of
        ]
        text = "Changed" if 0 in where else "What to do"
        change = i.WriteEpic(id="1", ticket=self.epic, title=f"Ticket {self.epic}", text=text, stories=tuple(texts))
        yes = i.Agree(id="2", ticket=self.epic, text="Yes")
        review = i.Review(id="3", ticket=self.epic, role=PRODUCT_MANAGER, sha=SHA)
        return [*self.review(PRODUCT_MANAGER, *problems), [change, yes, review]]

    def plan(self, story: int) -> Ways:
        numbers = [k for k, task in enumerate(self.case.shape.tasks, 1) if task.story == story]
        plans: list[i.TaskPlan] = []
        for k in numbers:
            on = sorted(on for task, on in self.state.deps if task == k)
            before = tuple(numbers.index(other) for other in on if other in numbers)
            there = tuple(self.tasks.get(other, MISSING) for other in on if other not in numbers)
            requires_ci = self.case.shape.tasks[k - 1].requires_ci
            plans.append(i.TaskPlan(f"Task {k}", "", (RULE,), (), there, before, requires_ci))
        return [[i.Plan(id="1", ticket=self.stories[story], tasks=tuple(plans))]]

    def plan_follow_up(self, of: int) -> Ways:
        ticket = self.stories.get(of, self.epic)
        fixes = self._findings("SELECT id FROM open_finding WHERE ticket = ?", ticket) or (MISSING,)
        task = i.TaskPlan("Follow-up", "", (RULE,) if of else (), fixes)
        return [[i.Plan(id="1", ticket=ticket, tasks=(task,))]]

    def plan_release(self) -> Ways:
        """One merge does: a release with several isn't compared step by step."""
        return [[i.Plan(id="1", ticket=self.epic, tasks=(i.TaskPlan("Merge", "", kind="merge"),))]]

    def _findings(self, query: str, ticket: int) -> tuple[int, ...]:
        return tuple(row[0] for row in self.con.execute(query, (ticket,)))

    # ---- task ----

    def take(self, k: int) -> Ways:
        return [[i.TakeWork(id="1", ticket=self.tasks[k], role=CODER, employee="Ada")]]

    def task_built(self, k: int) -> Ways:
        ticket = self.tasks[k]
        tests = {RULE: ("test_it",)} if self.state.owner[k - 1] else {}
        commit = i.Commit(id="1", ticket=ticket, sha="c2", branch="b", tests=tests)
        return [[commit, i.CheckResult(id="2", ticket=ticket, ok=True, sha="c2")]]

    def task_review(self, k: int, role: str, *found: i.Problem) -> Ways:
        return [[i.Review(id="1", ticket=self.tasks[k], role=role, sha=SHA, findings=found)]]

    def task_ci(self, k: int, ok: bool) -> Ways:
        return [[i.CiResult(id="1", ticket=self.tasks[k], ok=ok, sha=SHA)]]

    def task_merge(self, k: int, ok: bool) -> Ways:
        merged = "m1" if ok else None
        return [
            [i.MergeResult(id="1", ticket=self.tasks[k], role=SWARM, ok=ok, sha=SHA if ok else None, merged=merged)]
        ]

    def replace(self, k: int, by: int) -> Ways:
        """By a new task, or by one that is finished."""
        ticket = self.tasks[k]
        fixes = self._findings("SELECT finding FROM current_fixes WHERE task = ?", ticket)
        rules = (RULE,) if self.state.owner[k - 1] else ()
        if by:
            new = i.TaskPlan("Instead", "", rules, fixes)
            return [[i.ReplaceTask(id="1", ticket=ticket, text="Planned wrongly", tasks=(new,))]]
        done = [self.tasks[other] for other, there in _numbered(self.state.t) if there == "done"]
        settled = dict.fromkeys(fixes, done[0] if done else MISSING)
        return [[i.ReplaceTask(id="1", ticket=ticket, text="It's there already", settled=settled)]]


# ---- what happened --------------------------------------------------------------------------------------------------


def events(con: sqlite3.Connection, after: int) -> list[int]:
    """The steps and results since then, and whether approvals are needed now, in their order.

    Nothing else can be an action of the model.
    """
    query = """SELECT id FROM step WHERE id > :after UNION SELECT id FROM result WHERE id > :after
      UNION SELECT id FROM approval_needed WHERE id > :after ORDER BY id"""
    return [row[0] for row in con.execute(query, {"after": after})]


def event(con: sqlite3.Connection, where: Tickets, number: int) -> Action | None:
    """The action that a step or a result is in the model. None: it has nothing for it, such as a commit."""
    step = con.execute("SELECT ticket, name FROM step WHERE id = ?", (number,)).fetchone()
    if step is None:
        needed = con.execute("SELECT 1 FROM approval_needed WHERE id = ?", (number,)).fetchone()
        return ("WorkApprovalsNeeded", ()) if needed is not None else _work(con, where, number)
    ticket, name = step
    story = next((n for n, there in where.stories.items() if there == ticket), 0)
    if name == "created":
        query = """SELECT m.step FROM move m JOIN ticket t ON t.id = m.ticket
          WHERE t.parent = ? AND t.level = 'task' AND m.from_state = ''"""
        steps = [row[0] for row in con.execute(query, (ticket,))]
        if number not in steps:
            return None  # an epic or a story was written
        planned = "SELECT 1 FROM move m JOIN release_task r ON r.id = m.ticket WHERE m.step = ? AND m.from_state = ''"
        if con.execute(planned, (number,)).fetchone() is not None:
            return "WorkPlanRelease", ()
        first = story and min(steps) == number
        return ("WorkPlan" if first else "WorkPlanFollowUp"), (story,)
    if ticket == where.epic:
        return names.action("epic", name), ()
    if story:
        return names.action("story", name), (story,)
    task = next(k for k, there in where.tasks.items() if there == ticket)
    if name != "cancel":
        return names.action("task", name), (task,)
    query = "SELECT ticket FROM move WHERE step = ? AND from_state = ''"
    new = [k for (created,) in con.execute(query, (number,)) for k, there in where.tasks.items() if there == created]
    return names.action("task", name), (task, new[0] if new else 0)


def _work(con: sqlite3.Connection, where: Tickets, number: int) -> Action | None:
    row = con.execute("SELECT ticket, kind, role, ok FROM result WHERE id = ? AND late = 0", (number,)).fetchone()
    if row is None or row[0] != where.epic:
        return None
    if row[1] == "main_in":
        found = con.execute("SELECT 1 FROM finding WHERE event = ?", (number,)).fetchone() is not None
        if row[2] == PRODUCT_MANAGER:  # with a check that fails, one finding takes the place of the other
            return None if found else ("WorkConflictSolved", ())
        return ("WorkMainConflict", ()) if found else None
    if row[1] != "review" or row[2] != PRODUCT_MANAGER:
        return None
    if row[3]:
        return "WorkProductOk", ()
    found = {ticket for (ticket,) in con.execute("SELECT ticket FROM finding WHERE event = ?", (number,))}
    stories = {n for n, there in where.stories.items() if there in found}
    return "WorkProductFinds", (frozenset(stories | ({0} if where.epic in found else set())),)
