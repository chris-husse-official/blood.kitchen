"""A question is passed on to somebody else, or to you."""

import json

import pytest

from swarm_cafe.chat import reading, settling
from swarm_cafe.core.handin import NotAllowed
from swarm_cafe.core.inputs import Ask, FailedTry, LlmAnswer, PassOn, Reply, TakeWork, TaskPlan
from swarm_cafe.core.shown import PassedOn
from tests.chat.conftest import LEAD, THE_CODER, Timed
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


# ---- you pass it on, by a tag ---------------------------------------------------------------------------------------


@pytest.fixture
def yours(running: Running) -> tuple[Timed, int]:
    """A task whose coder asked you something."""
    world = World()
    task = world.task(world.story(world.epic()), "in_progress")
    chat = Timed(running, world=world)
    running.hand(Ask, task, role="coder", employee=THE_CODER, asked="owner", text="Which table?")
    running.run()
    return chat, task


def handed_on(chat: Timed) -> list[tuple[str, str, str]]:
    return chat.running.all("SELECT by_role, to_role, text FROM passed_on ORDER BY id")


@pytest.mark.rule("R5.5-3")
def test_you_pass_it_on_with_a_tag(yours: tuple[Timed, int]):
    chat, task = yours
    running = chat.running
    running.script.says["answered"] = False
    text = "@dev-lead decide that"
    message = chat.you(f"#{task}", text)
    running.core.run_until_quiet()
    assert chat.awake() == [] and handed_on(chat) == []  # a model decides first whether it's an answer
    running.run()
    assert handed_on(chat) == [("owner", DEV, text)] and who(running, task) == DEV
    answered = running.one("SELECT max(id) FROM llm_answer")
    assert running.one("SELECT id FROM passed_on") == answered  # in the same transaction
    assert running.all("SELECT employee, dropped FROM chat_wake WHERE message = ?", message) == [(LEAD, answered)]
    assert chat.awake() == [] and chat.call() is None and chat.chat.asked(task) == LEAD
    with chat.con() as con:
        outcome = settling.outcome(con, reading.by_number(con, [message])[message])
    assert outcome is not None and "passed on to the dev lead, who is tagged" in outcome
    running.script.says["answered"] = True
    running.hand(Reply, task, role=DEV, employee=LEAD, text="The existing one")
    assert running.names() == [(task, "answered")]


def test_you_give_it_back_to_who_passed_it_to_you(running: Running):
    """Only an employee can't do that."""
    world = World()
    task = world.task(world.story(world.epic()), "in_progress")
    chat = Timed(running, world=world)
    running.script.says["answered"] = False
    running.hand(Ask, task, role="coder", employee=THE_CODER, asked=DEV, text="Which table?")
    running.run()
    running.hand(PassOn, task, role=DEV, employee=LEAD, to="owner", text="Only you know")
    first = [one.key for one in running.core.told()]
    chat.you(f"#{task}", "@dev-lead no, decide that")
    running.run()
    assert who(running, task) == DEV and chat.awake() == [] and running.core.told() == []
    running.hand(PassOn, task, role=DEV, employee=LEAD, to=PM, text="Not mine")
    refused(running, "the dev_lead has passed this question on", task, role=PM, to=DEV, text="Nor mine")
    running.hand(PassOn, task, role=PM, to="owner", text="Nobody knows")
    second = [one.key for one in running.core.told()]
    assert len(first) == len(second) == 1 and first != second  # you're asked again
    chat.you(f"#{task}", "I don't know either")  # the tag from before was for the other time
    running.run()
    assert who(running, task) == "owner"


def test_an_answer_with_a_tag_is_an_answer(yours: tuple[Timed, int]):
    """Whoever is tagged is woken up as always."""
    chat, task = yours
    message = chat.you(f"#{task}", "The existing one. @dev-lead, for you to know")
    chat.running.run()
    assert handed_on(chat) == [] and chat.running.state(task) == "in_progress"
    there = chat.waits(LEAD)
    assert there is not None and there.must == {message} and chat.awake() == [LEAD]


def test_a_question_back_passes_nothing_on(yours: tuple[Timed, int]):
    chat, task = yours
    chat.running.script.says["answered"] = False
    for text in ("@coder what do you mean?", "@dev-lead and @coder, what is it about?"):
        message = chat.you(f"#{task}", text)
        chat.running.run()
        assert handed_on(chat) == [] and who(chat.running, task) == "owner"
        there = chat.waits(THE_CODER)
        assert there is not None and message in there.must
    assert chat.running.state(task) == "blocked"


def test_the_first_one_you_tag_gets_it_and_the_others_a_session(yours: tuple[Timed, int]):
    chat, task = yours
    chat.running.script.says["answered"] = False
    chat.you(f"#{task}", "@qa-lead decide that, @dev-lead knows more")
    chat.you(f"#{task}", "It isn't urgent")  # both are decided together
    chat.running.run()
    assert who(chat.running, task) == QA and chat.chat.asked(task) == "QA lead"
    assert chat.awake() == [LEAD]


def test_whoever_gets_it_has_no_session_for_any_message_decided_with_it(yours: tuple[Timed, int]):
    chat, task = yours
    chat.running.script.says["answered"] = False
    first = chat.you(f"#{task}", "@dev-lead and @qa-lead, one of you knows that")
    second = chat.you(f"#{task}", "@dev-lead decide it")
    chat.running.run()
    assert who(chat.running, task) == DEV and chat.chat.asked(task) == LEAD
    dropped = chat.running.all("SELECT message FROM chat_wake WHERE employee = ? AND dropped IS NOT NULL", LEAD)
    assert dropped == [(first,), (second,)]
    assert chat.awake() == ["QA lead"]


def test_a_message_whose_answer_came_too_late_is_decided_with_the_next(yours: tuple[Timed, int]):
    chat, task = yours
    running = chat.running
    running.script.says["answered"] = False
    chat.you(f"#{task}", "@dev-lead do you know that?")
    running.core.run_until_quiet()
    (question,) = running.core.questions()
    chat.you(f"#{task}", "@dev-lead decide it")
    running.hand(LlmAnswer, task, question=question.id, answers={"answered": False})
    assert handed_on(chat) == []
    running.run()
    assert who(running, task) == DEV and chat.awake() == []


def test_what_was_decided_before_still_wakes_whoever_gets_the_question(yours: tuple[Timed, int]):
    chat, task = yours
    chat.running.script.says["answered"] = False
    first = chat.you(f"#{task}", "@coder and @dev-lead, what is it about?")
    chat.running.run()
    chat.you(f"#{task}", "@dev-lead decide it")
    chat.running.run()
    assert who(chat.running, task) == DEV
    there = chat.waits(LEAD)
    assert there is not None and there.must == {first}


def test_a_tag_on_the_epic_passes_on_the_question_below_it(yours: tuple[Timed, int]):
    chat, task = yours
    chat.running.script.says["answered"] = False
    epic = chat.running.one("SELECT epic FROM ticket WHERE id = ?", task)
    chat.you(f"#{epic}", "@dev-lead decide that")
    chat.running.run()
    assert who(chat.running, task) == DEV and chat.awake() == []


def test_a_tag_of_yours_on_somebody_elses_question_passes_nothing_on(running: Running):
    world = World()
    task = world.task(world.story(world.epic()), "in_progress")
    chat = Timed(running, world=world)
    running.hand(Ask, task, role="coder", employee=THE_CODER, asked=DEV, text="Which table?")
    running.run()
    chat.you(f"#{task}", "@qa-lead do you know?")
    running.run()
    assert handed_on(chat) == [] and who(running, task) == DEV and chat.awake() == ["QA lead"]
