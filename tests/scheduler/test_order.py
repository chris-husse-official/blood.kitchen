"""What starts first, and what has to wait."""

import random
from dataclasses import replace
from datetime import timedelta

import pytest

from swarm_cafe.scheduler.plan import Busy, Group, Person, Wait, decide, order
from swarm_cafe.workflow.types import CODER, PRODUCT_MANAGER, SWARM
from tests.scheduler.conftest import NOW, TEAM, started, there, wait


@pytest.mark.rule("R4.5-1", "R6.1-1", "R6.1-6")
def test_the_order_of_the_groups():
    groups = [
        Group.HALTED,
        Group.ANSWER,
        Group.MODEL,
        Group.CI,
        Group.REVIEW,
        Group.RETURNED,
        Group.NEW,
        Group.PLAN,
        Group.START,
    ]
    assert list(Group) == groups
    # against the order of the tickets and of the epics
    waits = [wait(9 - number, group, place=9 - number) for number, group in enumerate(groups)]
    random.Random(1).shuffle(waits)
    assert [start.wait.group for start in decide(there(*waits)).starts] == groups


def test_within_a_group_the_epics_place_decides():
    """And then the number of the ticket."""
    waits = (wait(1, place=2), wait(4, place=1), wait(3, place=1))
    assert started(decide(there(*waits))) == [3, 4, 1]
    assert started(decide(there(*waits, coders=1))) == [3]
    assert order(waits[1]) == (Group.NEW, 1, 4)


@pytest.mark.rule("R6.1-7")
def test_a_worktree_has_one_at_a_time():
    waits = (wait(1, Group.REVIEW, worktree=7), wait(2, worktree=7), wait(3, worktree=8), wait(4), wait(5))
    assert started(decide(there(*waits))) == [1, 3, 4, 5]
    busy = Busy("merge", SWARM, None, 7)
    assert started(decide(there(*waits, busy=(busy,)))) == [3, 4, 5]


def test_a_halted_agent_keeps_its_worktree():
    """Only it goes on there, and it doesn't wait behind anybody."""
    halted, others = wait(3, Group.HALTED, worktree=7), (wait(1, Group.REVIEW, worktree=7), wait(2, worktree=8))
    snapshot = replace(there(*others), kept=frozenset({7}))  # its account can't be used yet
    assert started(decide(snapshot)) == [2]
    snapshot = replace(there(halted, *others, coders=1), kept=frozenset({7}))
    assert started(decide(snapshot)) == [3]


def test_nothing_starts_before_its_time():
    """And it doesn't keep the worktree from the others meanwhile."""
    first, second = wait(1, worktree=7), wait(2, worktree=7)
    later = replace(first, not_before=NOW + timedelta(seconds=1))
    assert started(decide(there(later, second))) == [2]
    assert started(decide(there(replace(first, not_before=NOW), second))) == [1]


def test_what_is_going_on_doesnt_start_again():
    answer = wait(1, Group.ANSWER)
    assert started(decide(there(answer, busy=(Busy(answer.key, PRODUCT_MANAGER, PRODUCT_MANAGER, None),)))) == []


def test_a_wake_up_call_goes_with_what_a_model_decides():
    """It needs nobody of the team, no worktree and no coder, and waits when that model can't be used."""
    call = Wait("wake", Group.MODEL, SWARM, 0, 0, None, None, None)
    waits = (wait(4, Group.CI), wait(3, Group.MODEL, place=1), call, wait(2, Group.ANSWER))
    plan = decide(there(*waits, coders=0))
    assert started(plan) == [2, 0, 3, 4] and plan.starts[1].employee is None
    assert started(decide(there(call, busy=(Busy("wake", SWARM, None, None),)))) == []
    plan = decide(replace(there(*waits), can_decide=False))
    assert started(plan) == [2, 4] and plan.held_up == (call, waits[1])


# ---- sessions of the chat --------------------------------------------------------------------------------------------

ADA, BOB = Person("Ada", CODER, True), Person("Bob", CODER, True)
BUSY = Busy("ticket-9", CODER, "Ada", 7)


def session(name: str, group: Group = Group.ANSWER) -> Wait:
    return Wait(f"session-{name}", group, CODER, 0, 0, None, None, None, person=name, counts=False)


def test_a_session_of_yours_comes_first_and_others_with_the_reviews():
    yours, among_them = session("Ada"), session("Bob", Group.REVIEW)
    waits = (wait(1, Group.CI), among_them, wait(2, Group.RETURNED), wait(3, Group.MODEL), yours)
    plan = decide(there(*waits, people=(*TEAM, ADA, BOB)))
    assert [start.wait for start in plan.starts] == [yours, waits[3], waits[0], among_them, waits[2]]


@pytest.mark.rule("R5.1-1")
def test_a_coders_session_starts_while_every_coder_is_busy():
    """And it takes no coder away from the tasks."""
    people = (*TEAM, ADA)
    plan = decide(there(session("Ada"), wait(1), busy=(BUSY,), people=people, coders=1))
    assert [(start.wait.key, start.employee) for start in plan.starts] == [("session-Ada", "Ada")]
    talks = replace(BUSY, key="session-Ada", worktree=None, counts=False)
    assert started(decide(there(wait(1), busy=(talks,), people=people, coders=1))) == [1]
    assert decide(replace(there(session("Ada"), busy=(talks,), people=people, coders=1), ready=(5,))).room == 5


def test_a_session_is_for_its_employee_and_no_other():
    """Also when another one has fewer runs. It waits when just that provider can't be used."""
    people = (*TEAM, ADA, BOB)
    (start,) = decide(there(session("Ada"), busy=(BUSY,), people=people)).starts
    assert start.employee == "Ada"
    waits = session("Ada")
    plan = decide(there(waits, people=(*TEAM, replace(ADA, usable=False), BOB)))
    assert plan.starts == () and plan.held_up == (waits,)
    assert decide(there(waits, people=(*TEAM, BOB))).starts == ()  # it has left the team
