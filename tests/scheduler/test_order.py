"""What starts first, and what has to wait."""

import random
from dataclasses import replace
from datetime import timedelta

import pytest

from swarm_cafe.scheduler.plan import Busy, Group, decide, order
from swarm_cafe.workflow.types import PRODUCT_MANAGER, SWARM
from tests.scheduler.conftest import NOW, started, there, wait


@pytest.mark.rule("R4.5-1", "R6.1-1", "R6.1-6")
def test_the_order_of_the_groups():
    groups = [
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


def test_nothing_starts_before_its_time():
    """And it doesn't keep the worktree from the others meanwhile."""
    first, second = wait(1, worktree=7), wait(2, worktree=7)
    later = replace(first, not_before=NOW + timedelta(seconds=1))
    assert started(decide(there(later, second))) == [2]
    assert started(decide(there(replace(first, not_before=NOW), second))) == [1]


def test_what_is_going_on_doesnt_start_again():
    answer = wait(1, Group.ANSWER)
    assert started(decide(there(answer, busy=(Busy(answer.key, PRODUCT_MANAGER, PRODUCT_MANAGER, None),)))) == []


@pytest.mark.rule("R7.4-8")
def test_no_merge_into_main_while_something_is_in_the_way():
    """The rest of CI and Release goes on."""
    waits = (replace(wait(1, Group.CI), into_main=True), wait(2, Group.CI))
    assert started(decide(there(*waits))) == [1, 2]
    plan = decide(replace(there(*waits), in_the_way=True))
    assert started(plan) == [2] and plan.held_up == ()
