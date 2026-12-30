"""What the tests saw of the machines, and what is still missing: docs/architecture/workflow.md, section 6.

A plugin in tests/conftest.py writes down every transition that was asked, taken or refused while the tests ran. Every
process of pytest-xdist leaves a file, and together they have to show the whole workflow.
"""

import itertools
import json
import re
from collections.abc import Generator, Iterable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, fields
from typing import Any
from unittest import mock

from statemachine.exceptions import TransitionNotAllowed

from checks import stamp
from checks.document import Document
from swarm_cafe.core import core, handin
from swarm_cafe.workflow import MACHINES, chart
from swarm_cafe.workflow.choose import Choice, choose
from swarm_cafe.workflow.types import FINAL, Facts, Level, Machine, State

type Machines = Mapping[Level, Machine]
type Place = tuple[str, ...]  # a level, one of its states, and a transition; of a clash, all that applied

FOLDER = stamp.ROOT / ".cache/checks/seen"  # what the tests of each part saw


# ---- while the tests run --------------------------------------------------------------------------------------------


@dataclass
class Seen:
    asked: set[Place] = field(default_factory=set[Place])
    not_applying: set[Place] = field(default_factory=set[Place])
    taken: set[Place] = field(default_factory=set[Place])
    refused: set[Place] = field(default_factory=set[Place])  # since it doesn't leave that state
    clashes: set[Place] = field(default_factory=set[Place])  # of the real machines, with all their priorities

    def add(self, other: Seen) -> None:
        for one in fields(self):
            getattr(self, one.name).update(getattr(other, one.name))

    def choice(self, machine: Machine, facts: Facts, choice: Choice) -> None:
        here = (machine.level.value, facts.ticket.state.value)
        for name, answer in choice.asked.items():
            self.asked.add((*here, name))
            if answer.applies is False:
                self.not_applying.add((*here, name))
        if choice.clash and machine is MACHINES[machine.level]:
            self.clashes.add((*here, *choice.clash))


@contextmanager
def watch(seen: Seen) -> Generator[None]:
    """Writes down everything that the core asks, takes and is refused."""
    take, move = core.take, chart.move

    def choosing(machine: Machine, facts: Facts) -> Choice:
        choice = choose(machine, facts)
        seen.choice(machine, facts, choice)
        return choice

    def taking(con: Any, event: int, machine: Machine, facts: Facts, choice: Choice, *also: Any, **more: Any) -> Any:
        step = take(con, event, machine, facts, choice, *also, **more)
        seen.taken.add((machine.level.value, facts.ticket.state.value, step.name))
        return step

    def moving(machine: Machine, state: State, name: str, came_from: State | None) -> State:
        try:
            return move(machine, state, name, came_from)
        except TransitionNotAllowed:
            if machine is MACHINES[machine.level]:
                seen.refused.add((machine.level.value, state.value, name))
            raise

    with (
        mock.patch.object(core, "choose", choosing),
        mock.patch.object(handin, "choose", choosing),
        mock.patch.object(core, "take", taking),
        mock.patch.object(handin, "take", taking),
        mock.patch.object(chart, "move", moving),
    ):
        yield


def save(seen: Seen, part: str, process: str) -> None:
    file = FOLDER / part / f"{process}.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps({one.name: sorted(getattr(seen, one.name)) for one in fields(seen)}))


def forget(part: str) -> None:
    """What an earlier run saw says nothing about this one."""
    for file in (FOLDER / part).glob("*.json"):
        file.unlink()


def joined(part: str) -> Seen:
    """What all processes of a part saw."""
    seen = Seen()
    for file in (FOLDER / part).glob("*.json"):
        saved: dict[str, list[list[str]]] = json.loads(file.read_text())
        seen.add(Seen(**{name: {tuple(place) for place in places} for name, places in saved.items()}))
    return seen


def missing(seen: Seen, machines: Machines = MACHINES) -> list[str]:
    """What section 6 asks of the tests, and they didn't show."""
    gaps: list[str] = []
    for level, machine in machines.items():
        for t in machine.transitions:
            place = (level.value, t.source.value, t.name)
            # a task's merge that is running is finished first, so none is ever cancelled from Release
            if place not in seen.taken and place != ("task", State.RELEASE.value, "cancel"):
                gaps.append(f"{level} {t.source}: `{t.name}` was never taken")
            if place not in seen.not_applying:
                gaps.append(f"{level} {t.source}: `{t.name}` was never seen not to apply")
        for state, name in elsewhere(machine):
            if (level.value, state.value, name) not in seen.refused:
                gaps.append(f"{level} {state}: `{name}` was never refused")
    for level, state, *names in sorted(seen.clashes):
        gaps.append(f"{level} {state}: {' and '.join(names)} applied at the same time, and no priority decides")
    return gaps


# ---- the machines themselves ----------------------------------------------------------------------------------------


def elsewhere(machine: Machine) -> list[tuple[State, str]]:
    """Each state with each transition that doesn't leave it."""
    every = sorted({t.name for t in machine.transitions})
    leaving = {(t.source, t.name) for t in machine.transitions}
    return [(state, name) for state in machine.states for name in every if (state, name) not in leaving]


def not_refused(machine: Machine, impossible: Iterable[tuple[State, str]] | None = None) -> list[str]:
    """Transitions that the machine takes in a state they don't leave."""
    wrong: list[str] = []
    for state, name in elsewhere(machine) if impossible is None else impossible:
        for came_from in (None, *machine.states):
            try:
                to = chart.move(machine, state, name, came_from)
            except TransitionNotAllowed:
                continue
            wrong.append(f"{machine.level} {state}: `{name}` isn't possible there, but leads to {to}")
            break
    return wrong


def undecided(machine: Machine, combinations: Iterable[Facts]) -> list[str]:
    """Transitions that apply at the same time in one of these, without a priority between them."""
    found: dict[str, None] = {}
    for facts in combinations:
        state = facts.ticket.state
        pairs = machine.priorities.get(state, ())
        applying = [t.name for t in machine.leaving(state) if t.applies(facts).applies]
        for one, other in itertools.combinations(applying, 2):
            if (one, other) not in pairs and (other, one) not in pairs:
                here = f"{machine.level} {state}: {one} and {other}"
                found[f"{here} apply at the same time, and no priority decides"] = None
    return list(found)


def unreachable(machine: Machine) -> list[str]:
    """States that a ticket never comes into, and those from which it can't get to Done."""

    def reached(start: State) -> set[State]:
        there, found = {start}, set[State]()
        while there:
            state = there.pop()
            found.add(state)
            # Blocked only leads back to where the ticket came from, so that counts as no way of its own
            there |= {t.target for t in machine.leaving(state) if t.target is not None} - found
        return found

    started = reached(machine.states[0])
    wrong = [f"{machine.level} {state} can't be reached" for state in machine.states if state not in started]
    for state in machine.states:
        if state in FINAL:
            wrong += [f"{machine.level} {state} is the end, but `{t.name}` leaves it" for t in machine.leaving(state)]
        elif state == State.BLOCKED:
            if all(t.target is not None for t in machine.leaving(state)):
                wrong.append(f"{machine.level} {state} has no way back")
        elif State.DONE not in reached(state):
            wrong.append(f"{machine.level} {state} never leads to done")
    return wrong


def untested(machines: Machines, tests: str) -> list[str]:
    """Transitions without a test for each answer. `tests` is the text of the file they are in."""
    names = set(re.findall(r"^def (test_\w+)", tests, re.MULTILINE))
    wanted = [
        f"test_{level}_{name.replace('-', '_')}_{answer}"
        for level, machine in machines.items()
        for name in dict.fromkeys(t.name for t in machine.transitions)
        for answer in ("applies", "does_not_apply")
    ]
    return [f"there is no {name}" for name in wanted if name not in names]


def undocumented(document: Document, machines: Machines = MACHINES) -> list[str]:
    """What the ticket workflow and the machines don't have in common, in both directions."""
    wrong: list[str] = []
    for level, machine in machines.items():
        written = document.machines[level.value]
        kinds = {
            "state": (set(written.states), {state.value for state in machine.states}),
            "transition": (
                {f"{t.source} `{t.name}` to {t.target}, {t.kind}" for t in written.transitions.values()},
                {f"{t.source} `{t.name}` to {t.target}, {t.kind}" for t in machine.transitions},
            ),
            "priority": (
                {f"{state} `{a}` before `{b}`" for state, pairs in written.priorities.items() for a, b in pairs},
                {f"{state} `{a}` before `{b}`" for state, pairs in machine.priorities.items() for a, b in pairs},
            ),
        }
        for kind, (in_document, in_code) in kinds.items():
            wrong += [
                f"{level}: the {kind} {one} is only in the ticket workflow" for one in sorted(in_document - in_code)
            ]
            wrong += [f"{level}: the {kind} {one} is only in the code" for one in sorted(in_code - in_document)]
    return wrong
