"""When the next epic gets room, and which one."""

from dataclasses import replace
from datetime import timedelta

import pytest

from swarm_cafe.scheduler.plan import Busy, Group, Person, decide
from swarm_cafe.workflow.types import CODER
from tests.scheduler.conftest import NOW, there, wait

TASK = wait(1, worktree=7)
ROOM = replace(there(TASK, coders=2), ready=(5, 6))


@pytest.mark.rule("R4.6-1", "R12.2-1", "R12.2-3")
def test_room_when_coders_lack_work():
    assert decide(ROOM).room == 5
    assert decide(replace(ROOM, waits=())).room == 5


@pytest.mark.parametrize("why", ["enough tasks", "all coders are busy", "starting", "in the way", "none is ready"])
def test_no_room(why: str):
    changed = {
        "enough tasks": replace(ROOM, waits=(TASK, wait(2, worktree=8))),
        "all coders are busy": replace(ROOM, waits=(), busy=tuple(Busy(key, CODER, CODER, None) for key in "ab")),
        "starting": replace(ROOM, starting=True),
        "in the way": replace(ROOM, in_the_way=True),
        "none is ready": replace(ROOM, ready=()),
    }
    assert decide(changed[why]).room is None


@pytest.mark.parametrize("why", ["the same epic", "its worktree is busy", "it's too early", "it isn't for a coder"])
def test_a_task_that_cant_start_is_no_work_for_a_coder(why: str):
    changed = {
        "the same epic": wait(2, worktree=7),
        "its worktree is busy": wait(2, worktree=8),
        "it's too early": replace(wait(2, worktree=9), not_before=NOW + timedelta(minutes=1)),
        "it isn't for a coder": wait(2, Group.REVIEW, worktree=9),
    }
    merging = Busy("merge", "swarm", None, 8)
    assert decide(replace(ROOM, waits=(TASK, changed[why]), busy=(merging,))).room == 5


def test_tasks_that_wait_for_a_provider_are_enough_work():
    """More epics wouldn't bring anybody more to do."""
    nobody = (Person(CODER, CODER, False),)
    assert decide(replace(ROOM, people=nobody, waits=(TASK, wait(2, worktree=8)))).room is None
