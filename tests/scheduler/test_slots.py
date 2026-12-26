"""How many work at once, who takes the work, and who may compete for a slot of a gate."""

from dataclasses import replace

import pytest

from swarm_cafe.scheduler.plan import Busy, Group, Person, compete, decide
from swarm_cafe.workflow.types import CODER, QA_LEAD
from tests.scheduler.conftest import TEAM, started, there, wait

BUSY = Busy("busy", CODER, CODER, None)


@pytest.mark.rule("R12.2-2")
def test_only_coders_count():
    waits = (wait(1, Group.REVIEW), wait(2), wait(3, Group.PLAN))
    assert started(decide(there(*waits, busy=(BUSY,), coders=1))) == [1, 3]
    reviewing = Busy("review", QA_LEAD, QA_LEAD, None)
    assert started(decide(there(*waits, busy=(reviewing,), coders=1))) == [1, 2, 3]


@pytest.mark.rule("R2.1-7")
def test_one_employee_does_everything_of_its_role():
    plan = decide(there(*(wait(ticket, Group.REVIEW) for ticket in range(5))))
    assert [start.employee for start in plan.starts] == [QA_LEAD] * 5


def test_the_one_with_the_fewest_runs_is_taken():
    ann, bob, cleo = Person("Ann", QA_LEAD, True), Person("Bob", QA_LEAD, True), Person("Cleo", QA_LEAD, False)
    busy = (Busy("busy", QA_LEAD, "Ann", None),)
    reviews = [wait(ticket, Group.REVIEW) for ticket in range(1, 4)]
    plan = decide(there(*reviews, busy=busy, people=(cleo, ann, bob)))
    assert [start.employee for start in plan.starts] == ["Bob", "Ann", "Bob"]
    assert plan.held_up == ()


def test_what_only_waits_for_a_provider_is_held_up():
    """Others go on, also in the same worktree. What couldn't start anyway isn't named."""
    people = tuple(Person(person.name, person.role, person.role != CODER) for person in TEAM)
    waits = (wait(1, worktree=7), wait(2, worktree=8), wait(3, Group.PLAN, worktree=7))
    plan = decide(there(*waits, busy=(Busy("merge", "swarm", None, 8),), people=people))
    assert (started(plan), [one.ticket for one in plan.held_up]) == ([3], [1])
    assert decide(there(*waits, busy=(BUSY,), people=people, coders=1)).held_up == ()


def test_a_decision_is_held_up_while_its_provider_cant_be_used():
    """It needs no employee, and what else the swarm does goes on."""
    waits = (wait(1, Group.MODEL), wait(2, Group.CI))
    assert started(decide(there(*waits))) == [1, 2]
    plan = decide(replace(there(*waits), can_decide=False))
    assert (started(plan), [one.ticket for one in plan.held_up]) == ([2], [1])


def test_the_swarm_itself_needs_no_employee():
    plan = decide(there(wait(1, Group.CI), people=()))
    assert [start.employee for start in plan.starts] == [None]


def test_only_the_first_ones_compete():
    waiting = [((Group.NEW, 1, 5), "c"), ((Group.CI, 9, 9), "a"), ((Group.NEW, 1, 4), "b")]
    assert compete(waiting, holding=1, slots=2) == {"a"}
    assert compete(waiting, holding=0, slots=2) == {"a", "b"}
    assert compete(waiting, holding=2, slots=2) == compete(waiting, holding=3, slots=2) == frozenset()
    assert compete([], holding=0, slots=2) == frozenset()
