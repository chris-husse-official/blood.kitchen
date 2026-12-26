"""Stuck work: somebody is asked after exactly so many tries, and an answer starts the count again."""

from collections.abc import Callable

import pytest

from swarm_cafe.core.inputs import (
    Cancel,
    CheckResult,
    CiResult,
    Commit,
    FailedTry,
    MainBroughtIn,
    MergeResult,
    Plan,
    Problem,
    Reply,
    Review,
    TakeWork,
    TaskPlan,
)
from tests.support.running import Running
from tests.support.world import DEV, MAIN, PM, QA, SHA, World

WRONG = Problem("wrong", "here", "so")


def a_task(running: Running, state: str = "in_progress") -> int:
    world = World()
    task = world.task(world.story(world.epic()), state)
    running.save(world)
    return task


def asked(running: Running, ticket: int) -> tuple[str, str] | None:
    """Who is asked, and what."""
    question = running.facts(ticket).question
    return None if question is None else (str(question.asked), str(question.text))


def asks_after(running: Running, ticket: int, times: int, again: Callable[[], None], who: str, why: str) -> None:
    """`again` leads to the question after exactly so many times, also when the core restarts in between."""
    for number in range(1, times + 1):
        assert asked(running, ticket) is None, f"already after {number - 1}"
        again()
        running.restart()
        running.run()
    there = asked(running, ticket)
    assert there is not None and there[0] == who and why in there[1]
    assert running.state(ticket) == "blocked"


def answer(running: Running, ticket: int, role: str = DEV) -> None:
    running.hand(Reply, ticket, role=role, text="Go on like this")
    running.run()
    assert running.state(ticket) != "blocked"


@pytest.mark.parametrize(("state", "role"), [("in_progress", "coder"), ("code_review", DEV), ("qa_review", QA)])
@pytest.mark.rule("R6.6-1")
def test_the_question_comes_after_three_failed_tries(running: Running, state: str, role: str):
    task = a_task(running, state)

    def fails() -> None:
        running.hand(FailedTry, task, role=role, text="Lost the connection")

    asks_after(running, task, 3, fails, DEV, "3 tries failed")
    answer(running, task)
    assert running.state(task) == state
    asks_after(running, task, 3, fails, DEV, "3 tries failed")


def test_three_failed_tries_also_count_for_a_story_and_an_epic(running: Running):
    world = World()
    epic = world.epic("product_review")
    planning = world.story(world.epic())
    running.save(world)
    for ticket, role in ((epic, PM), (planning, DEV)):

        def fails(ticket: int = ticket, role: str = role) -> None:
            running.hand(FailedTry, ticket, role=role, text="Lost the connection")

        asks_after(running, ticket, 3, fails, DEV, "3 tries")


def test_an_epic_that_cannot_be_started_is_a_question_for_you(running: Running):
    world = World()
    epic = world.epic("ready")
    running.save(world)

    def fails() -> None:
        running.hand(FailedTry, epic, role=PM, text="Lost the connection")

    asks_after(running, epic, 3, fails, "owner", "3 tries to start it failed")
    answer(running, epic, "owner")
    assert running.state(epic) == "ready"
    asks_after(running, epic, 3, fails, "owner", "3 tries to start it failed")


@pytest.mark.rule("R6.6-1")
def test_the_question_comes_after_ten_failed_checks_in_a_row(running: Running):
    task = a_task(running)
    running.hand(Commit, task, sha=SHA, branch="b", tests={1: ("test_1",)})

    def fails() -> None:
        running.hand(CheckResult, task, sha=SHA, ok=False)

    asks_after(running, task, 10, fails, DEV, "10 times in a row")
    answer(running, task)
    asks_after(running, task, 10, fails, DEV, "10 times in a row")


def test_a_check_that_passes_starts_the_count_again(running: Running):
    task = a_task(running)
    running.hand(Commit, task, sha=SHA, branch="b", tests={1: ("test_1",)})
    for _ in range(9):
        running.hand(CheckResult, task, sha=SHA, ok=False)
    running.hand(CheckResult, task, sha=SHA, ok=True)
    assert running.names() == [(task, "built")]
    running.hand(Review, task, role=DEV, sha=SHA, findings=(WRONG,))
    running.run()
    running.hand(Commit, task, sha=SHA, branch="b")

    def fails() -> None:
        running.hand(CheckResult, task, sha=SHA, ok=False)

    asks_after(running, task, 10, fails, DEV, "10 times in a row")


def build(running: Running, task: int) -> None:
    running.hand(Commit, task, sha=SHA, branch="b", tests={rule: ("t",) for rule in running.facts(task).ticket.covers})
    running.hand(CheckResult, task, sha=SHA, ok=True)
    running.run()


@pytest.mark.rule("R6.6-1")
def test_the_question_comes_after_ten_rounds_of_review(running: Running):
    task = a_task(running)
    rounds = iter(range(100))

    def goes_back() -> None:
        build(running, task)
        if next(rounds) % 2:  # findings of both reviewers count
            running.hand(Review, task, role=DEV, sha=SHA)
            running.run()
            running.hand(Review, task, role=QA, sha=SHA, findings=(WRONG,))
        else:
            running.hand(Review, task, role=DEV, sha=SHA, findings=(WRONG,))

    asks_after(running, task, 10, goes_back, DEV, "10 rounds of review")
    # it went back with its findings first, and is asked in In Progress
    assert running.facts(task).ticket.came_from == "in_progress"
    assert [name for (name,) in running.all("SELECT name FROM step ORDER BY id DESC LIMIT 2")] == ["ask", "qa-findings"]
    answer(running, task)
    asks_after(running, task, 10, goes_back, DEV, "10 rounds of review")


def test_three_failed_tries_to_merge_lead_to_in_progress_and_the_question_is_asked_there(running: Running):
    task = a_task(running, "release")
    for _ in range(2):
        running.hand(FailedTry, task, role="swarm", text="No connection")
        assert running.run() == []
    running.hand(FailedTry, task, role="swarm", text="No connection")
    assert running.names() == [(task, "merge-failed"), (task, "ask")]
    assert running.facts(task).ticket.came_from == "in_progress"
    assert "merge failed 3 times" in str(asked(running, task))
    answer(running, task)
    assert running.run() == []  # it isn't asked again


def test_a_conflict_after_failed_tries_is_no_reason_to_ask(running: Running):
    task = a_task(running, "release")
    running.hand(FailedTry, task, role="swarm", text="No connection")
    running.hand(MergeResult, task, role="swarm", ok=False, text="A conflict")
    assert running.names() == [(task, "merge-failed")]


def follow_up(running: Running, epic: int, parent: int | None = None) -> None:
    """One round: follow-ups for the open findings, from the plan to the merge, and `main` again."""
    found = tuple(finding.id for finding in running.facts(epic).findings)
    (task,) = running.core.created(running.hand(Plan, parent or epic, tasks=(TaskPlan("Fix it", "", fixes=found),)))
    running.hand(TakeWork, task, role="coder", employee="Ada")
    running.run()
    build(running, task)
    for role in (DEV, QA):
        running.hand(Review, task, role=role, sha=SHA)
        running.run()
    running.hand(MergeResult, task, role="swarm", ok=True, sha=SHA, merged="m1")
    running.run()
    running.hand(MainBroughtIn, epic, ok=True, base=MAIN, sha=SHA)
    running.run()
    assert running.state(epic) == "product_review"


@pytest.mark.rule("R7.5-1")
def test_the_question_comes_after_three_rounds_of_follow_ups(running: Running):
    world = World()
    epic = world.epic("product_review")
    running.save(world)

    def finds() -> None:
        running.hand(Review, epic, role=PM, sha=SHA, findings=(WRONG,))
        running.run()

    finds()

    def another_round() -> None:
        follow_up(running, epic)
        finds()

    asks_after(running, epic, 3, another_round, "owner", "3 rounds of follow-ups")
    assert running.facts(epic).ticket.came_from == "in_progress"
    answer(running, epic, "owner")
    assert running.facts(epic).findings  # you want them fixed
    asks_after(running, epic, 3, another_round, "owner", "3 rounds of follow-ups")

    running.script.says["answered"] = False
    running.hand(Reply, epic, role="owner", text="Leave them, they don't matter")
    assert running.names() == [(epic, "findings-accepted")]
    assert running.facts(epic).findings == ()
    running.hand(MainBroughtIn, epic, ok=True, base=MAIN, sha=SHA)
    assert running.names() == [(epic, "built")]  # and every review runs again


def test_planning_lost_work_again_is_no_round_of_follow_ups(running: Running):
    world = World()
    epic = world.epic()
    dropped, story = world.story(epic), world.story(epic)
    world.task(story, "done")
    world.task(story, builds_on=[world.task(dropped)])
    running.save(world)
    running.hand(Cancel, dropped)
    running.run()
    assert [(finding.ticket, finding.lost) for finding in running.facts(epic).findings] == [(story, True)]
    follow_up(running, epic, story)

    def finds() -> None:
        running.hand(Review, epic, role=PM, sha=SHA, findings=(WRONG,))
        running.run()

    finds()

    def another_round() -> None:
        follow_up(running, epic)
        finds()

    asks_after(running, epic, 3, another_round, "owner", "3 rounds of follow-ups")


def test_a_merge_that_fails_three_times_sends_an_epic_back_to_ci(running: Running):
    world = World()
    epic = world.epic("release")
    running.save(world)
    for _ in range(3):
        running.hand(FailedTry, epic, role="ci_agent", text="No connection")
    assert running.names() == [(epic, "main-moved")]
    running.hand(CiResult, epic, ok=True, sha=SHA, base=MAIN)
    assert running.names() == [(epic, "ci-passed")]
