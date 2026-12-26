"""A result belongs to the piece of work it was started for. Once that has ended, it's kept and moves nothing."""

from collections.abc import Callable
from typing import Any

import pytest

from swarm_cafe.core.handin import NotAllowed
from swarm_cafe.core.inputs import (
    Ask,
    Checked,
    CheckResult,
    Commit,
    FailedTry,
    Interrupted,
    MergeResult,
    Plan,
    Problem,
    Reply,
    Review,
    TakeWork,
    TaskPlan,
)
from tests.support.running import Running
from tests.support.world import DEV, QA, SHA, World, contents

TESTS = {1: ("test_1",)}
CHECKED = Checked(tree="t1")


def a_task(running: Running, state: str = "in_progress", **values: Any) -> int:
    world = World()
    task = world.task(world.story(world.epic()), state, **values)
    running.save(world)
    return task


def takes(running: Running, ticket: int, role: str = "coder", employee: str = "Ada") -> int:
    """Somebody takes the ticket. Gives back the id of the work."""
    running.hand(TakeWork, ticket, role=role, employee=employee)
    running.run()
    work = running.core.work(ticket)
    assert work is not None and (work.ticket, work.role, work.employee) == (ticket, role, employee)
    return work.id


def fails(running: Running, ticket: int, work: int, role: str = "coder") -> None:
    running.hand(FailedTry, ticket, role=role, work=work, text="Lost the connection")
    running.run()


def refused(running: Running, reason: str, kind: Callable[..., Any], ticket: int, **values: Any) -> None:
    before = contents(running.store)
    with pytest.raises(NotAllowed, match=reason):
        running.hand(kind, ticket, **values)
    assert contents(running.store) == before


def test_a_result_of_ended_work_moves_nothing_in_the_same_visit(running: Running):
    # Ada's run failed, Ada took the task again, and then her first run hands in after all
    task = a_task(running)
    visit = running.facts(task).ticket.visit
    first = takes(running, task)
    fails(running, task, first)
    second = takes(running, task)
    given: dict[str, Any] = {"branch": "b", "tests": TESTS, "check": CHECKED}
    running.hand(Commit, task, role="coder", employee="Ada", work=first, sha="c1", **given)
    running.run()
    assert running.state(task) == "in_progress"
    assert running.one("SELECT late FROM result WHERE sha = 'c1' AND kind = 'commit'") == 1
    assert running.all("SELECT visit, version, late FROM result WHERE sha = 'c1'") == [(visit, 1, 1)] * 2
    there = running.core.work(task)
    assert there is not None and there.id == second
    refused(running, "no test is named for rule 1", Commit, task, work=second, sha="c2", branch="b")
    running.hand(Commit, task, work=second, sha="c2", **given)
    assert running.names() == [(task, "built")]


def test_the_work_after_take_is_the_one_a_run_belongs_to(running: Running):
    task = a_task(running, "ready")
    assert running.core.work(task) is None
    before = running.hand(TakeWork, task, role="coder", employee="Ada")
    work = running.core.work(task)
    assert work is not None and work.id == before
    running.run()
    after = running.core.work(task)
    assert after is not None and after.id != before
    fails(running, task, before)  # that one ended with `take`
    assert running.facts(task).counts.tries == 0
    assert running.core.work(task) == after


def test_work_that_never_existed_is_refused(running: Running):
    world = World()
    story = world.story(world.epic())
    task, other = world.task(story, "in_progress"), world.task(story)
    running.save(world)
    work = takes(running, task)
    refused(running, f"there is no work 999 on task {task}", FailedTry, task, role="coder", work=999, text="Lost")
    refused(running, f"there is no work {work} on task {other}", FailedTry, other, role="coder", work=work, text="Lost")


def test_a_late_failed_try_isnt_counted(running: Running):
    task = a_task(running)
    first = takes(running, task)
    running.hand(Interrupted, task, role="coder", work=first, reason="stopped")
    second = takes(running, task)
    fails(running, task, first)
    assert running.facts(task).counts.tries == 0
    assert running.all("SELECT * FROM pause") == []
    fails(running, task, second)
    assert running.facts(task).counts.tries == 1


def test_a_late_question_and_a_late_failed_check_change_nothing(running: Running):
    task = a_task(running)
    first = takes(running, task)
    fails(running, task, first)
    takes(running, task)
    running.hand(Ask, task, role="coder", work=first, asked=DEV, text="Which table?")
    running.hand(CheckResult, task, work=first, ok=False, tree="t1")
    assert running.run() == []
    assert (running.facts(task).results[-1].kind, running.facts(task).counts.checks) == ("failure", 0)


def test_a_late_interruption_leaves_the_new_work_alone(running: Running):
    task = a_task(running)
    first = takes(running, task)
    fails(running, task, first)
    second = takes(running, task)
    running.hand(Interrupted, task, role="coder", work=first, reason="crashed")
    work = running.core.work(task)
    assert work is not None and work.id == second


def test_a_late_review_in_the_same_visit_drops_its_findings(running: Running):
    task = a_task(running, "code_review")
    first = takes(running, task, DEV)
    fails(running, task, first, DEV)
    second = takes(running, task, DEV)
    late = running.hand(Review, task, role=DEV, work=first, sha=SHA, findings=(Problem("wrong", "here", "so"),))
    assert running.run() == []
    assert running.all("SELECT settled FROM finding WHERE event = ?", late) == [("dropped",)]
    refused(running, "but for the dev_lead or the swarm", Review, task, role=QA, work=first, sha=SHA)
    running.hand(Review, task, role=DEV, work=second, sha=SHA)
    assert running.names() == [(task, "code-approved")]


def test_a_late_merge_is_kept_and_merges_nothing(running: Running):
    task = a_task(running, "release")
    first = takes(running, task, "swarm", "swarm")
    fails(running, task, first, "swarm")
    refused(running, "what it became", MergeResult, task, role="swarm", work=first, ok=True, sha="c9")
    running.hand(MergeResult, task, role="swarm", work=first, ok=True, sha="c9", merged="m9")
    assert running.run() == []
    running.hand(MergeResult, task, role="swarm", ok=True, sha=SHA, merged="m1")
    assert running.names()[0] == (task, "merged")


def test_a_late_plan_in_the_same_visit_creates_nothing(running: Running):
    world = World()
    story = world.story(world.epic())
    running.save(world)
    first = takes(running, story, DEV)
    fails(running, story, first, DEV)
    plan = (TaskPlan("More", "", (1,)),)
    refused(running, "has moved on since this was planned", Plan, story, work=first, tasks=plan)


def test_a_late_result_names_the_version_its_work_was_for(running: Running):
    task = a_task(running)
    first = takes(running, task)
    running.hand(Ask, task, role="coder", work=first, asked=DEV, text="Which table?")
    running.run()
    running.hand(Reply, task, role=DEV, text="So", plan=TaskPlan("Better", "In another way", covers=(1,)))
    running.run()  # the same visit goes on with the new plan
    assert running.facts(task).ticket.version == 2
    late = running.hand(Commit, task, work=first, sha="c1", branch="b", tests=TESTS)
    assert running.all("SELECT version, late FROM result WHERE id = ?", late) == [(1, 1)]


def test_a_late_result_for_an_old_visit_is_marked_too(running: Running):
    task = a_task(running, "code_review")
    old = running.facts(task).ticket.visit
    running.hand(Review, task, role=DEV, sha=SHA)
    running.run()
    late = running.hand(Review, task, role=DEV, sha=SHA, visit=old)
    assert running.one("SELECT late FROM result WHERE id = ?", late) == 1
