"""Compares every step of the real core with the model: `python -m checks.compare small|larger`.

TLC writes out every state of a small epic with every step that leaves it. Each state is put into a database, and there
everything is tried that could move one of its tickets. What the core does then has to be a step of the model, and every
step of the model has to be done by the core.
"""

import argparse
import gc
import multiprocessing
import os
import re
import sqlite3
import sys
import tempfile
import time
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field, fields
from datetime import UTC, datetime
from functools import cache
from itertools import combinations
from pathlib import Path
from typing import override

from statemachine.exceptions import TransitionNotAllowed

from checks import document, names, shapes, tlc, translate
from checks.shapes import Shape
from checks.translate import Action, Case, ModelState
from swarm_cafe.core.core import Core
from swarm_cafe.core.handin import NotAllowed
from swarm_cafe.core.inputs import Input, LlmAnswer
from swarm_cafe.store.db import Refused, Store
from swarm_cafe.workflow import MACHINES, chart
from swarm_cafe.workflow.types import Level, Machine, State

type Machines = Mapping[Level, Machine]

SHAPES = {"small": shapes.SMALL, "larger": shapes.LARGER}
PROCESSES = os.process_cpu_count() or 1
CHUNK = 40  # states that a process compares before it says so
SHOWN = 20  # differences
AT = datetime(2026, 1, 1, tzinfo=UTC)

_NODE = re.compile(r'^(-?\d+) \[label="(.*?)"(?:,style = filled)?\];?$')
_EDGE = re.compile(r'^(-?\d+) -> (-?\d+) \[label="(\w+)"')


# ---- the model ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Graph:
    """All states of an epic, the steps that leave each of them, and those that only a limit of the model refuses."""

    states: list[ModelState]
    steps: dict[ModelState, frozenset[tuple[str, ModelState]]]
    limited: dict[ModelState, frozenset[Action]]


def graph(shape: Shape) -> Graph:
    """Both searches of the model run at the same time."""
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(1) as beside:
        dump = Path(folder) / "steps.dot"
        other = beside.submit(_limited, shape, Path(folder) / "limited.dot")
        _succeeds(shapes.search(shape, bounded=False, checks=[], dump=dump, on_line=_quiet))
        states: dict[str, ModelState] = {}
        edges: list[tuple[str, str, str]] = []
        with dump.open() as lines:
            for line in lines:
                if edge := _EDGE.match(line):
                    edges.append((edge[1], edge[2], edge[3]))
                elif node := _NODE.match(line):
                    states[node[1]] = translate.parse(node[2])
        limited = other.result()
    if set(states.values()) != set(limited):
        raise tlc.TlcError("the two searches of the model found other states")
    steps: dict[ModelState, set[tuple[str, ModelState]]] = {state: set() for state in states.values()}
    for source, target, action in edges:
        if action != "Next":  # the standstill at the end
            steps[states[source]].add((action, states[target]))
    return Graph(list(steps), {state: frozenset(there) for state, there in steps.items()}, limited)


def _limited(shape: Shape, dump: Path) -> dict[ModelState, frozenset[Action]]:
    """TLC only names the steps when `Next` stands alone, so what is limited comes from a search of its own."""
    ((_, text),) = shapes.module(shape).items()
    name = "Limits"
    more = [
        "VARIABLE limited",
        "LimitedInit == Init /\\ limited = Limited",
        "LimitedNext == Next /\\ limited' = Limited'",
    ]
    text = text.replace(f"MODULE {shapes.NAME} ", f"MODULE {name} ").replace("====\n", "\n".join([*more, "====", ""]))
    cfg = shapes.cfg(shape, bounded=False, checks=[]).replace(
        "SPECIFICATION Safe", "INIT LimitedInit\nNEXT LimitedNext"
    )
    module = dump.with_name(f"{name}.tla")
    module.write_text(text)
    model = (shapes.MODELS / "workflow.tla").read_text()
    _succeeds(tlc.run(module, cfg, dump=dump, extra={"workflow.tla": model}, on_line=_quiet))
    found: dict[ModelState, frozenset[Action]] = {}
    with dump.open() as lines:
        for line in lines:
            if node := _NODE.match(line):
                found[translate.parse(node[2])] = translate.values(node[2])["limited"]  # pyright: ignore[reportArgumentType]
    return found


def _quiet(_: str) -> None:
    pass


def _succeeds(result: tlc.TlcResult) -> None:
    if not result.ok:
        raise tlc.TlcError(f"the model has to be right before anything is compared with it:\n{result.output}")


# ---- what is tried --------------------------------------------------------------------------------------------------


@cache
def _document() -> document.Document:
    return document.read(shapes.MODELS / "workflow.md")


def attempts(case: Case) -> Iterator[Action]:
    """Every transition that leaves the current state of a ticket, and all work, with everything it can be about."""
    state, shape = case.state, case.shape
    levels = [("epic", 0, state.e)]
    levels += [("story", number, there) for number, there in enumerate(state.s, 1)]
    levels += [("task", k, there) for k, there in enumerate(state.t, 1) if there != "none"]
    follow_ups = range(len(shape.tasks) + 1, len(shape.tasks) + shape.follow_ups + 1)
    for level, number, there in levels:
        for name in _leaving(level, there):
            action = names.action(level, name)
            if (level, name) == ("task", "cancel"):
                yield from ((action, (number, by)) for by in (0, *follow_ups))
            else:
                yield action, (number,) if number else ()
    everywhere = range(shape.stories + 1)
    yield "WorkMainConflict", ()
    yield "WorkConflictSolved", ()
    yield "WorkProductOk", ()
    yield "WorkApprovalsNeeded", ()
    for size in range(1, len(everywhere) + 1):
        yield from (("WorkProductFinds", (frozenset(where),)) for where in combinations(everywhere, size))
    yield from (("WorkPlan", (story,)) for story in everywhere[1:])
    yield from (("WorkPlanFollowUp", (of,)) for of in everywhere)


@cache
def _leaving(level: document.Level, state: str) -> tuple[str, ...]:
    """The transitions out of a state, as the document has them. Nothing causes a clash while no priority is missing."""
    transitions = _document().machines[level].transitions
    return tuple(name for source, name in transitions if source == state and name != "clash")


# ---- one state ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Difference:
    state: ModelState
    case: str  # which of the databases that the state stands for
    action: str
    expected: str
    actual: str

    def __str__(self) -> str:
        there = "\n".join(
            f"    {field.name} = {_text(getattr(self.state, field.name))}" for field in fields(self.state)
        )
        case = f" ({self.case})" if self.case else ""
        return f"{self.action}{case}\n  expected: {self.expected}\n  actual: {self.actual}\n  in the state\n{there}"


@dataclass
class Report:
    states: int = 0
    steps: int = 0  # of the model, without clashes
    attempts: int = 0
    seconds: float = 0.0
    differences: list[Difference] = field(default_factory=list[Difference])

    def __str__(self) -> str:
        return (
            f"{len(self.differences)} differences in {self.states:,} states with {self.steps:,} steps, "
            f"{self.attempts:,} attempts in {self.seconds:.0f} s"
        )

    def add(self, other: Report) -> None:
        self.states += other.states
        self.steps += other.steps
        self.attempts += other.attempts
        self.differences += other.differences


class Kept(Store):
    """A database in which nothing is ever saved: every transaction is a part of one that is rolled back in the end."""

    @contextmanager
    @override
    def transaction(self) -> Generator[sqlite3.Connection]:
        con = self._con
        if not con.in_transaction:
            with super().transaction() as con:
                yield con
            return
        con.execute("SAVEPOINT part")
        try:
            yield con
        except BaseException as error:
            con.execute("ROLLBACK TO part")
            con.execute("RELEASE part")
            name = self._refused_by(error)
            if name is None:
                raise
            raise Refused(name) from error
        con.execute("RELEASE part")

    @contextmanager
    def nothing_stays(self) -> Generator[sqlite3.Connection]:
        self._con.execute("BEGIN")
        try:
            yield self._con
        finally:
            self._con.execute("ROLLBACK")


@dataclass(frozen=True)
class Seen:
    """What the core did in one attempt."""

    actions: tuple[Action, ...]
    state: ModelState
    refused: str | None  # why the database, or the core itself, didn't let it finish
    error: str | None = None  # what went wrong in the core, or when its database was read


class Comparing:
    """Compares one state after the other, with a core on a database of its own."""

    def __init__(self, model: Graph, shape: Shape, folder: Path, machines: Machines = MACHINES):
        self.model = model
        self.shape = shape
        self.machines = machines
        self.store = Kept.open(folder / "compare.db")
        self.core = self._new_core()
        self.impossible: dict[tuple[Level, State, State | None], list[tuple[str, State]]] = {}

    def _new_core(self) -> Core:
        return Core(self.store, lambda: AT, self.machines)

    def compare_all(self, places: range) -> Report:
        report = Report()
        for state in self.model.states[places.start : places.stop]:
            report.add(self.compare(state))
        return report

    def compare(self, state: ModelState) -> Report:
        steps = {step for step in self.model.steps[state] if not step[0].endswith("Clash")}
        report = Report(states=1, steps=len(steps))
        done: set[tuple[str, ModelState]] = set()
        limited = self.model.limited[state]
        with self.store.nothing_stays() as con:
            for case in translate.save(state, self.shape, con):
                there = translate.load(con, self.shape)
                if there != state:  # nothing that is compared here would mean anything
                    wrong = Difference(state, case.name, "save", "the same state", _changes(state, there))
                    report.differences.append(wrong)
                    continue
                for action in attempts(case):
                    if action in limited:
                        continue
                    for given in translate.causes(case, action, con):
                        report.attempts += 1
                        seen = self.attempt(con, case, action, given)
                        wrong = self._wrong(case, action, seen, steps)
                        if wrong is None:
                            done |= {(name, seen.state) for name, _ in seen.actions}
                        else:
                            report.differences.append(wrong)
        for name, target in sorted(steps - done, key=str):
            report.differences.append(
                Difference(state, "", name, _changes(state, target), "the core never does it, whatever is handed in")
            )
        self._refuses_the_rest(state, report)
        return report

    def attempt(self, con: sqlite3.Connection, case: Case, action: Action, given: list[Input]) -> Seen:
        """Hands it in, lets the core take one step with the ticket, and looks at what is there then."""
        found = translate.transition(action[0])
        before = self._last_event(con)
        con.execute("SAVEPOINT attempt")
        refused: str | None = None
        try:
            try:
                for one in given:
                    self.core.hand_in(one)
                if found and not self._stepped(con, before):  # a task's new plan is a step of its own
                    self._step(translate.mover(case, action), found[1])
            except NotAllowed:
                pass
            except (Refused, sqlite3.IntegrityError) as error:
                refused = str(error)
            row = con.execute("SELECT transition, assumption FROM refusal").fetchone()
            if row is not None:
                refused = f"{row[0]} would break {row[1]}"
                self.core = self._new_core()  # one that was refused isn't tried again by the same core
            if self._last_event(con) == before:  # nothing is ever saved without one
                return Seen((), case.state, refused)
            where = translate.tickets(con, self.shape)
            events = [translate.event(con, where, number) for number in translate.events(con, before)]
            return Seen(tuple(e for e in events if e is not None), translate.load(con, self.shape), refused)
        except Exception as error:  # the others are still compared, and the report names the state
            self.core = self._new_core()
            return Seen((), case.state, None, f"{type(error).__name__}: {error}")
        finally:
            con.execute("ROLLBACK TO attempt")
            con.execute("RELEASE attempt")

    def _step(self, ticket: int, yes: str) -> None:
        """One step. When a model has to decide first, it says yes to one transition and no to all others."""
        if self.core.step_once(ticket) is not None:
            return
        for asked in self.core.questions():
            if asked.ticket == ticket:
                answers = {name: name == yes for name in asked.transitions}
                self.core.hand_in(LlmAnswer(id="answer", ticket=ticket, question=asked.id, answers=answers))
                self.core.step_once(ticket)

    def _last_event(self, con: sqlite3.Connection) -> int:
        return con.execute("SELECT max(id) FROM event").fetchone()[0]

    def _stepped(self, con: sqlite3.Connection, before: int) -> bool:
        return con.execute("SELECT 1 FROM step WHERE id > ?", (before,)).fetchone() is not None

    def _wrong(self, case: Case, action: Action, seen: Seen, steps: set[tuple[str, ModelState]]) -> Difference | None:
        state = case.state
        possible = [target for name, target in steps if name == action[0]]
        expected = " or ".join(_changes(state, target) for target in possible) or "it isn't possible"

        def wrong(actual: str) -> Difference:
            return Difference(state, case.name, _name(action), expected, actual)

        if seen.error is not None:
            return wrong(seen.error)
        if seen.refused is not None:
            return wrong(f"refused: {seen.refused}")
        if not seen.actions:
            return None if seen.state == state else wrong(f"no action, but {_changes(state, seen.state)}")
        did = ", ".join(_name(one) for one in seen.actions)
        if len(seen.actions) == 1 and (seen.actions[0][0], seen.state) in steps:
            return None
        return wrong(f"{did}: {_changes(state, seen.state)}")

    def _refuses_the_rest(self, state: ModelState, report: Report) -> None:
        """No machine takes a transition that leaves another state. That only depends on the ticket's own state."""
        places = [(Level.EPIC, state.e, state.eFrom)]
        places += [(Level.STORY, *there) for there in zip(state.s, state.sFrom, strict=True)]
        places += [(Level.TASK, *there) for there in zip(state.t, state.tFrom, strict=True) if there[0] != "none"]
        for level, now, came_from in dict.fromkeys(places):
            key = (level, State(now), State(came_from) if came_from else None)
            if key not in self.impossible:
                self.impossible[key] = self._taken_from_elsewhere(*key)
            for name, target in self.impossible[key]:
                action = names.action(level, name)
                report.differences.append(
                    Difference(state, "", action, f"a {level} in {now} can't do it", f"it goes to {target}")
                )

    def _taken_from_elsewhere(self, level: Level, state: State, came_from: State | None) -> list[tuple[str, State]]:
        """Those that the machine takes all the same."""
        transitions = _document().machines[level.value].transitions
        elsewhere = {name for _, name in transitions} - {name for source, name in transitions if source == state}
        taken: list[tuple[str, State]] = []
        for name in sorted(elsewhere):
            try:
                taken.append((name, chart.move(self.machines[level], state, name, came_from)))
            except TransitionNotAllowed:
                continue
        return taken


def _name(action: Action) -> str:
    return action[0] + (f"({', '.join(_text(one) for one in action[1])})" if action[1] else "")


def _text(value: object) -> str:
    if isinstance(value, frozenset):
        return "{" + ", ".join(sorted(map(_text, value))) + "}"  # pyright: ignore[reportUnknownArgumentType]
    if isinstance(value, tuple):
        return "(" + ", ".join(map(_text, value)) + ")"  # pyright: ignore[reportUnknownArgumentType]
    return str(value) if value != "" else "-"


def _changes(before: ModelState, after: ModelState) -> str:
    changed = [name.name for name in fields(before) if getattr(before, name.name) != getattr(after, name.name)]
    return ", ".join(f"{name} becomes {_text(getattr(after, name))}" for name in changed) or "nothing changes"


# ---- all states -----------------------------------------------------------------------------------------------------

_worker: list[Comparing] = []  # the one of this process


def run(
    shape: Shape,
    processes: int = PROCESSES,
    *,
    model: Graph | None = None,
    machines: Machines = MACHINES,
    on_line: Callable[[str], None] = lambda _: None,
) -> Report:
    """Compares every state of the shape, or only those of `model`."""
    start = time.monotonic()
    model = graph(shape) if model is None else model
    total = len(model.states)
    on_line(f"{total:,} states in the model, after {time.monotonic() - start:.0f} s")
    report = Report()
    places = [range(first, min(first + CHUNK, total)) for first in range(0, total, CHUNK)]
    with (
        tempfile.TemporaryDirectory() as folder,
        _comparing(model, shape, Path(folder), machines, processes) as compared,
    ):
        for part in compared(places):
            report.add(part)
            on_line(f"{report.states:,} of {total:,} states, {len(report.differences)} differences")
    report.seconds = time.monotonic() - start
    return report


@contextmanager
def _comparing(
    model: Graph, shape: Shape, folder: Path, machines: Machines, processes: int
) -> Generator[Callable[[list[range]], Iterable[Report]]]:
    """Compares groups of states, one after the other when there is only one process."""
    if processes == 1:
        comparing = Comparing(model, shape, folder, machines)
        yield lambda places: (comparing.compare_all(place) for place in places)
        return
    # forked, so that every process has the model and the machines without a copy that is sent to it
    context = multiprocessing.get_context("fork")
    with context.Pool(processes, _start, (model, shape, folder, machines)) as pool:
        yield lambda places: pool.imap_unordered(_compare, places)


def _start(model: Graph, shape: Shape, folder: Path, machines: Machines) -> None:
    gc.freeze()  # the model stays, so nobody has to look through it again and again
    own = Path(tempfile.mkdtemp(dir=folder))
    _worker[:] = [Comparing(model, shape, own, machines)]


def _compare(places: range) -> Report:
    (comparing,) = _worker
    return comparing.compare_all(places)


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m checks.compare")
    parser.add_argument("shape", choices=SHAPES)
    parser.add_argument("--processes", type=int, default=PROCESSES)
    options = parser.parse_args(arguments)
    report = run(SHAPES[options.shape], options.processes, on_line=lambda line: print(line, flush=True))
    for difference in report.differences[:SHOWN]:
        print(difference)
    if len(report.differences) > SHOWN:
        print(f"… and {len(report.differences) - SHOWN} more")
    print(report)
    return 1 if report.differences else 0


if __name__ == "__main__":
    sys.exit(main())
