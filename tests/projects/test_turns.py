"""Projects take turns for what they share: coders, and the slots of the gates."""

import random
from dataclasses import dataclass, field, replace

import pytest

from swarm_cafe.projects.turns import Turns
from swarm_cafe.runner.gates import Turnstile
from swarm_cafe.scheduler.plan import Busy, Group, Plan, Snapshot, Wait, decide
from swarm_cafe.workflow.types import CODER
from tests.scheduler.conftest import TEAM, there, wait


def plays(turns: Turns, work: dict[str, int], rounds: int = 20) -> list[str]:
    """Who gets a coder, one after the other. `work`: how many could start in each project. None of them ends."""
    left, busy, got = dict(work), dict.fromkeys(work, 0), list[str]()
    for _ in range(rounds):
        for project in work:
            starts = min(turns.coders(project), left[project])
            left[project] -= starts
            busy[project] += starts
            got += [project] * starts
            turns.looked(project, busy=busy[project], waits=left[project] > 0, took=starts > 0)
    return got


@pytest.mark.rule("R8.3-1", "R8.3-2")
def test_round_robin():
    turns = Turns(5, ["api", "shop", "web"])
    assert plays(turns, {"api": 9, "shop": 9, "web": 9}) == ["api", "shop", "web", "api", "shop"]
    assert turns.coders("web") == 0  # the maximum counts for all of them together
    # one ends, and it's still the turn of whoever comes after the last one, whoever had it
    turns.looked("shop", busy=1, waits=True, took=False)
    assert [turns.coders(project) for project in ("api", "shop", "web")] == [0, 0, 1]
    assert [turns.next(["api", "shop", "web"]), turns.next(["api", "shop"]), turns.next([])] == ["web", "api", None]


@pytest.mark.rule("R8.3-2")
def test_one_alone_gets_everything():
    assert plays(Turns(3, ["shop"]), {"shop": 9}, rounds=1) == ["shop"] * 3
    turns = Turns(3, ["api", "shop"])
    turns.gone("api")  # such as one that is archived
    assert turns.coders("shop") == 3


@pytest.mark.rule("R8.3-2")
def test_a_project_without_work_is_passed_over():
    turns = Turns(4, ["api", "shop", "web"])
    assert plays(turns, {"api": 1, "shop": 0, "web": 9}) == ["api", "web", "web", "web"]
    turns.looked("shop", busy=0, waits=True, took=False)
    turns.looked("web", busy=2, waits=True, took=False)
    assert (turns.coders("web"), turns.coders("shop")) == (0, 1)


@pytest.mark.rule("R8.3-1", "R8.3-2")
def test_slots_of_the_gates_too():
    there = Turnstile({"check": 2, "verify": 1})
    for number in range(3):
        there.enter("check", f"shop {number}", (Group.CI, 0, number), "shop")
    there.enter("check", "web 1", (Group.NEW, 5, 1), "web")
    there.enter("verify", "web 2", (Group.CI, 0, 1), "web")

    def first() -> list[str]:
        return [key for key in ("shop 0", "shop 1", "shop 2", "web 1") if there.may_compete("check", key)]

    assert first() == ["shop 0", "web 1"] and there.may_compete("verify", "web 2")
    there.has_slot("check", "shop 0")
    assert first() == ["shop 0", "web 1"]  # the one that is left isn't for shop again
    there.has_slot("check", "web 1")
    there.leave("check", "shop 0")
    assert first() == ["shop 1", "web 1"]
    there.leave("check", "web 1")
    assert first() == ["shop 1", "shop 2"]  # alone, it gets both


@pytest.mark.rule("R8.3-2", "R12.2-3")
def test_the_order_within_a_project_stays():
    """Its turn only says how many start."""
    waits = (wait(3), wait(4, Group.RETURNED), wait(2, place=1))
    plan = decide(there(*waits, coders=1))
    assert [start.wait.ticket for start in plan.starts] == [4] and plan.wants_more
    gates = Turnstile({"check": 1})
    for number, key in enumerate(("late", "first", "last")):
        gates.enter("check", key, (Group.NEW, 0, (2, 1, 3)[number]), "shop")
    assert [key for key in ("late", "first", "last") if gates.may_compete("check", key)] == ["first"]
    # the epic that gets room is the first one in the order of its project
    ready = replace(there(coders=1), ready=(8, 5))
    assert decide(ready).room == 8 and not decide(ready).wants_more
    assert decide(replace(ready, coders=0)).room is None and decide(replace(ready, coders=0)).wants_more


def test_what_doesnt_wait_for_a_coder_isnt_a_turn():
    """Else it would be the turn of a project that can't take it."""
    busy = Busy("merge", "swarm", None, 7)
    assert not decide(there(wait(1, worktree=7), busy=(busy,), coders=0)).wants_more
    nobody = tuple(replace(person, usable=person.role != CODER) for person in there().people)
    assert not decide(there(wait(1), people=nobody, coders=0)).wants_more
    ready = replace(there(wait(1), people=nobody, coders=0), ready=(5,))  # with a task that nobody can take
    for coders in (0, 1):
        plan = decide(replace(ready, coders=coders))
        assert (plan.starts, plan.room, plan.wants_more) == ((), None, False)
    assert decide(replace(ready, waits=())).wants_more  # the epic itself still starts, and is planned
    assert not decide(there(wait(1), coders=1)).wants_more
    assert not decide(replace(there(wait(1, Group.PLAN), coders=0), ready=(5,), starting=True)).wants_more


@dataclass
class Played:
    """A project that is only what the scheduler sees of it. Its epics are planned at once."""

    random: random.Random
    usable: bool
    starting: bool
    ready: list[int]
    waits: list[Wait]
    busy: list[Busy] = field(default_factory=list[Busy])

    @classmethod
    def any(cls, dice: random.Random) -> Played:
        worktrees = [None, 1, 2, 3]
        groups = [Group.NEW, Group.RETURNED, Group.PLAN, Group.REVIEW]
        waits = [
            wait(ticket, dice.choice(groups), worktree=dice.choice(worktrees)) for ticket in range(dice.randrange(5))
        ]
        ready = list(range(100, 100 + dice.randrange(3)))
        merging = [Busy("merge", "swarm", None, 1)] if dice.random() < 0.3 else []
        return cls(dice, dice.random() < 0.6, dice.random() < 0.2, ready, waits, merging)

    def sees(self, coders: int) -> Snapshot:
        """`coders`: how many it may still start."""
        people = tuple(replace(person, usable=self.usable or person.role != CODER) for person in TEAM)
        now = there(*self.waits, busy=tuple(self.busy), people=people, coders=self.coders + coders)
        return replace(now, ready=tuple(self.ready), starting=self.starting)

    @property
    def coders(self) -> int:
        return sum(one.role == CODER for one in self.busy)

    def carry_out(self, plan: Plan) -> bool:
        """Whether it took its turn."""
        for start in plan.starts:
            self.waits.remove(start.wait)
            if start.wait.role == CODER:  # everybody else has ended by the next look
                self.busy.append(Busy(start.wait.key, CODER, CODER, start.wait.worktree))
        if plan.room is not None:
            self.ready.remove(plan.room)
            self.waits.append(wait(plan.room, worktree=plan.room))
        return _takes(plan)

    def ends_one(self) -> None:
        if self.coders and self.random.random() < 0.3:
            self.busy.remove(self.random.choice([one for one in self.busy if one.role == CODER]))


def _takes(plan: Plan) -> bool:
    return plan.room is not None or any(start.wait.role == CODER for start in plan.starts)


@pytest.mark.rule("R8.3-2")
@pytest.mark.parametrize("seed", range(300))
def test_nobody_waits_behind_one_that_cant_start_anything(seed: int):
    """Whatever the projects' states are: once nothing starts any more, no project could use a coder that is free."""
    dice = random.Random(seed)
    projects = {name: Played.any(dice) for name in ("api", "shop", "web", "zoo")[: dice.randrange(2, 5)]}
    most = dice.randrange(1, 5)
    turns = Turns(most, projects)

    def round_of_all() -> bool:
        took = False
        for name, one in projects.items():
            plan = decide(one.sees(turns.coders(name)))
            its = one.carry_out(plan)
            turns.looked(name, busy=one.coders, waits=plan.wants_more, took=its)
            took |= its
        assert sum(one.coders for one in projects.values()) <= most
        return took

    for _ in range(dice.randrange(20)):
        round_of_all()
        for one in projects.values():
            one.ends_one()
    quiet = 0
    for _ in range(200):
        quiet = 0 if round_of_all() else quiet + 1
        if quiet > len(projects):
            break
    assert quiet > len(projects)
    if sum(one.coders for one in projects.values()) < most:
        assert [name for name, one in projects.items() if _takes(decide(one.sees(1)))] == []
