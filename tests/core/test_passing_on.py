"""A question is passed on to somebody else, or to you."""

import json

import pytest

from swarm_cafe.core.handin import NotAllowed
from swarm_cafe.core.inputs import Ask, FailedTry, PassOn, Reply, TakeWork, TaskPlan
from swarm_cafe.core.shown import PassedOn
from tests.support.running import Running
from tests.support.world import DEV, PM, QA, World, contents


def refused(running: Running, reason: str, ticket: int, **values: object) -> None:
    before = contents(running.store)
    with pytest.raises(NotAllowed, match=reason):
        running.hand(PassOn, ticket, **values)
    assert contents(running.store) == before


def asked(running: Running) -> int:
    """A task that is blocked by a question for the dev lead."""
    world = World()
    task = world.task(world.story(world.epic()), "in_progress")
    running.save(world)
    running.hand(Ask, task, role="coder", asked=DEV, text="Which table?")
    running.run()
    return task


def who(running: Running, task: int) -> str | None:
    question = running.facts(task).question
    assert question is not None
    (waiting,) = [there for there in running.core.waiting() if there.ticket == task]
    assert waiting.role == question.asked and f"an answer from the {question.asked}" in waiting.reason
    return question.asked


def test_the_question_goes_to_the_new_one(running: Running):
    task = asked(running)
    work = running.hand(TakeWork, task, role=DEV, employee="Lea")
    event = running.hand(PassOn, task, role=DEV, to=PM, text="It changes what you see", work=work)
    assert running.run() == [] and running.state(task) == "blocked"
    assert who(running, task) == PM
    assert running.core.work(task) is None
    assert running.all("SELECT id, by_role, to_role, text FROM passed_on") == [
        (event, DEV, PM, "It changes what you see")
    ]
    sent = [json.loads(row[0])["asked"] for row in running.all("SELECT payload FROM outbox WHERE kind = 'question'")]
    assert sorted(sent) == [DEV, PM]
    with pytest.raises(NotAllowed, match="for the product_manager"):
        running.hand(Reply, task, role=DEV, text="The existing one")
    running.hand(Reply, task, role=PM, text="The existing one")
    assert running.names() == [(task, "answered")]


def test_it_doesnt_go_back_to_who_passed_it_on(running: Running):
    task = asked(running)
    refused(running, "for the dev_lead", task, role=QA, to=PM, text="Not mine")
    refused(running, "say why", task, role=DEV, to=PM, text=" ")
    refused(running, "nobody is a boss", task, role=DEV, to="boss", text="Not mine")
    refused(running, "is asked already", task, role=DEV, to=DEV, text="Not mine")
    running.hand(PassOn, task, role=DEV, to=PM, text="Not mine")
    refused(running, "the dev_lead has passed this question on", task, role=PM, to=DEV, text="Nor mine")
    running.hand(PassOn, task, role=PM, to="owner", text="Only you know")
    assert who(running, task) == "owner"


def test_the_ticket_shows_who_passed_it_on_and_why(running: Running):
    task = asked(running)
    running.hand(PassOn, task, role=DEV, to=PM, text="It changes what you see")
    for _ in range(3):
        running.hand(FailedTry, task, role=PM, text="No connection")
    shown = running.core.shown(task)
    assert shown is not None
    (question,) = shown.questions
    assert (question.by, question.role, question.text) == ("coder", "owner", "Which table?")
    assert question.passed_on == (
        PassedOn(DEV, PM, "It changes what you see"),
        PassedOn("swarm", "owner", "No connection"),
    )


def test_only_an_open_question_is_passed_on(running: Running):
    world = World()
    task, epic = world.task(world.story(world.epic()), "in_progress"), world.epic("release", approval="owner")
    running.save(world)
    running.run()
    refused(running, "doesn't wait for an answer", task, role="coder", to=DEV, text="Not mine")
    refused(running, "waits for an approval", epic, role="owner", to=PM, text="Not mine")


def test_work_that_has_ended_passes_nothing_on(running: Running):
    task = asked(running)
    work = running.hand(TakeWork, task, role=DEV, employee="Lea")
    running.hand(FailedTry, task, role=DEV, work=work, text="No connection")
    refused(running, "has ended", task, role=DEV, to=PM, text="Not mine", work=work)


def test_after_three_failures_you_are_asked(running: Running):
    task = asked(running)
    running.hand(FailedTry, task, role=DEV, text="No connection")
    running.hand(PassOn, task, role=DEV, to=PM, text="Not mine")  # whose tries are counted anew
    for number in range(3):
        assert who(running, task) == PM
        running.hand(FailedTry, task, role=PM, text=f"No connection, {number + 1}")
    assert who(running, task) == "owner"
    assert running.all("SELECT by_role, text FROM passed_on WHERE to_role = 'owner'") == [("swarm", "No connection, 3")]
    assert running.all("SELECT * FROM pause") == []
    running.hand(Reply, task, role="owner", text="The existing one")
    assert running.names() == [(task, "answered")]


def test_the_dev_lead_changes_the_plan_also_when_somebody_else_was_asked_first(running: Running):
    world = World()
    task = world.task(world.story(world.epic()), "in_progress")
    running.save(world)
    running.hand(Ask, task, role="coder", asked=PM, text="Which table?")
    running.run()
    running.hand(PassOn, task, role=PM, to=DEV, text="It's about the plan")
    running.hand(Reply, task, role=DEV, text="Another one", plan=TaskPlan("Better", "", (1,)))
    assert running.names() == [(task, "answered")]
    assert running.facts(task).ticket.version == 2


def test_a_question_you_only_got_passed_on_doesnt_accept_findings(running: Running):
    world = World()
    epic = world.epic()
    world.task(world.story(epic, "product_review"), "done")
    world.finding(epic)
    running.save(world)
    for _ in range(3):
        running.hand(FailedTry, epic, role=DEV, text="No connection")
    running.run()
    running.hand(PassOn, epic, role=DEV, to="owner", text="I can't tell")
    running.hand(Reply, epic, role="owner", text="Try again")
    assert not running.applies(epic, "findings-accepted")
