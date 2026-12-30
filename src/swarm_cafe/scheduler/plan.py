"""Decides what starts now, when the next epic gets room, and who may compete for a slot of a gate.

It reads no clock, no database and no file: docs/architecture/scheduling.md §4 and §5 with plain values.
"""

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum
from itertools import islice

from swarm_cafe.workflow.types import CODER, SWARM


class Group(IntEnum):
    """What goes first. What is close to its end comes before what is new."""

    HALTED = 0  # an agent goes on where it was
    ANSWER = 1  # to you, also in the chat
    MODEL = 2  # LLM transitions, and who has to wake up
    CI = 3  # and Release, and bringing main into an epic
    REVIEW = 4  # and what employees have to say to each other
    RETURNED = 5  # a task that somebody has worked on before, or a conflict in protected files
    NEW = 6
    PLAN = 7
    START = 8  # of an epic


@dataclass(frozen=True)
class Wait:
    """Work that somebody could do."""

    key: str
    group: Group
    role: str  # the swarm itself needs no employee
    place: int  # of its epic in the order
    ticket: int
    epic: int | None
    worktree: int | None  # the epic whose worktree it needs; -1: CI's
    not_before: datetime | None
    person: str | None = None  # only this employee can do it
    counts: bool = True  # towards the maximum number of coders, when it's for one


@dataclass(frozen=True)
class Busy:
    """Work that is going on."""

    key: str
    role: str
    employee: str | None
    worktree: int | None
    counts: bool = True  # as in `Wait`


@dataclass(frozen=True)
class Person:
    name: str
    role: str
    usable: bool  # its provider can be used now


@dataclass(frozen=True)
class Snapshot:
    now: datetime
    waits: tuple[Wait, ...]
    busy: tuple[Busy, ...]
    people: tuple[Person, ...]
    coders: int  # how many may work at once, with those that do already
    ready: tuple[int, ...]  # the epics that need room, the first one in the order first
    starting: bool  # an epic has room and hasn't started, or it has and still waits for a plan
    can_decide: bool  # the provider of the model for what is in `Group.MODEL` can be used now
    kept: frozenset[int] = frozenset()  # worktrees of halted agents, which nobody else gets


@dataclass(frozen=True)
class Start:
    wait: Wait
    employee: str | None  # None: the swarm itself does it


@dataclass(frozen=True)
class Plan:
    starts: tuple[Start, ...]  # in this order
    room: int | None  # the epic that gets it
    held_up: tuple[Wait, ...]  # what could start if a provider could be used
    wants_more: bool = False  # one more coder would have something to do, or an epic would start for it


def decide(there: Snapshot) -> Plan:
    going_on = {busy.key for busy in there.busy}
    taken = {busy.worktree for busy in there.busy if busy.worktree is not None}
    runs = Counter(busy.employee for busy in there.busy if busy.employee is not None)
    free = there.coders - sum(busy.role == CODER and busy.counts for busy in there.busy)
    could = [
        wait
        for wait in sorted(there.waits, key=order)
        if wait.key not in going_on
        and wait.worktree not in taken
        and (wait.group == Group.HALTED or wait.worktree not in there.kept)
        and (wait.not_before is None or wait.not_before <= there.now)
    ]
    room = there.ready[0] if there.ready and _has_room(there, could, free) else None
    wants_more = False
    left = 0  # tasks that one more coder would find
    starts: list[Start] = []
    held_up: list[Wait] = []
    for wait in could:
        if wait.worktree in taken:
            continue
        if _is_coding(wait) and free <= 0:
            left += 1
            wants_more = wants_more or any(person.usable and _can_do(person, wait) for person in there.people)
            continue
        if wait.group == Group.MODEL and not there.can_decide:
            held_up.append(wait)
            continue
        employee = None
        if wait.role != SWARM:
            team = [person for person in there.people if _can_do(person, wait)]
            usable = [person.name for person in team if person.usable]
            if not usable:
                if team:
                    held_up.append(wait)
                left += _is_coding(wait)
                continue
            employee = min(usable, key=runs.__getitem__)
            runs[employee] += 1
        starts.append(Start(wait, employee))
        if wait.worktree is not None:
            taken.add(wait.worktree)
        if _is_coding(wait):
            free -= 1
    # with one more coder, an epic only gets room when there is no task, also when nobody can take that
    wants_more = wants_more or room is None and bool(there.ready) and not there.starting and left == 0
    return Plan(tuple(starts), room, tuple(held_up), wants_more)


def _can_do(person: Person, wait: Wait) -> bool:
    return person.role == wait.role if wait.person is None else person.name == wait.person


def _has_room(there: Snapshot, could: Sequence[Wait], free: int) -> bool:
    """Whether coders would have nothing to do. The tasks of an epic take turns, so it has work for one of them."""
    tasks = [wait for wait in could if _is_coding(wait)]
    alone = sum(wait.worktree is None for wait in tasks)
    work = alone + len({wait.worktree for wait in tasks if wait.worktree is not None})
    return work < free and not there.starting


def _is_coding(wait: Wait) -> bool:
    """Whether it takes one of the places that there are for coders."""
    return wait.role == CODER and wait.counts


def order(wait: Wait) -> tuple[int, int, int]:
    return wait.group, wait.place, wait.ticket


def in_turn(projects: Collection[str], last: str | None) -> list[str]:
    """In the order in which they take turns: from the one after the last."""
    names = sorted(projects)
    return [name for name in names if last is not None and name > last] + [
        name for name in names if last is None or name <= last
    ]


def compete(
    waiting: Sequence[tuple[tuple[int, int, int], str]],
    holding: int,
    slots: int,
    of: Mapping[str, str] | None = None,
    last: str | None = None,
) -> frozenset[str]:
    """Which of the waiting runs of a gate, by their keys, may try to get a slot now: no more than are left.

    `of`: the project of each. They take turns, from the one after `last`, which got a slot last."""
    left = max(slots - holding, 0)
    each: dict[str, list[str]] = {}
    for _, key in sorted(waiting):
        each.setdefault("" if of is None else of[key], []).append(key)
    turns = [each[project] for project in in_turn(each, last)]
    rounds = (keys[number] for number in range(left) for keys in turns if number < len(keys))
    return frozenset(islice(rounds, left))
