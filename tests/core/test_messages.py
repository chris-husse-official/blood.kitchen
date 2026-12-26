"""What you say to the product manager, what it counts as, and what you're told."""

from datetime import timedelta
from typing import Any

import pytest

from swarm_cafe.core.handin import NotAllowed
from swarm_cafe.core.inputs import (
    Ask,
    FailedTry,
    FolderSeen,
    LlmAnswer,
    MergeResult,
    PassOn,
    RunEnded,
    RunStarted,
    Say,
    StoryText,
    Tell,
    WriteEpic,
)
from swarm_cafe.store.db import Refused
from tests.support.running import Running
from tests.support.world import DEV, PM, World, contents

STORY = StoryText("An empty cart", "What it does", {1: "A cart can be empty"})
MODEL: dict[str, Any] = {"provider": "claude", "model": "sonnet", "effort": "low", "file": "f"}


def an_epic(running: Running) -> int:
    event = running.hand(WriteEpic, title="Carts", text="What it's for", stories=(STORY,))
    running.run()
    return running.core.created(event)[0]


def tell(running: Running, text: str, ticket: int | None = None) -> int:
    return running.hand(Tell, ticket=ticket, text=text)


def asks_you(world: World, epic: int) -> int:
    """A task that is blocked by a question for you."""
    return world.task(world.story(epic), "blocked", came_from="in_progress", asked="owner")


def used(running: Running) -> list[tuple[str | None, int | None]]:
    """As what each message was used, and for which ticket."""
    return [(message.used_as, message.used_for) for message in running.core.new_messages()]


def told(running: Running) -> dict[str, str]:
    return {one.key: one.text for one in running.core.told()}


def answers(running: Running, *messages: int, how: str = "handed_in", **values: Any) -> int:
    """A run of the product manager about these messages. Gives back its number."""
    run = running.hand(RunStarted, ticket=None, messages=messages, employee="Pam", **MODEL)
    running.hand(RunEnded, ticket=None, run=run, how=how, **values)
    return run


# ---- what a message counts as ---------------------------------------------------------------------------------------


@pytest.mark.rule("R4.2-3")
def test_a_yes_is_used_and_the_product_manager_still_sees_it(running: Running):
    epic = an_epic(running)
    number = tell(running, "Yes. Next I'd like a dark theme.", epic)
    (message,) = running.core.new_messages()
    assert (message.id, message.ticket, message.sender) == (number, epic, "owner")
    assert message.text == "Yes. Next I'd like a dark theme."
    assert (message.used_as, message.used_for) == ("agreement", epic)
    assert running.names()[0] == (epic, "agreed")
    assert [there.id for there in running.core.new_messages()] == [number]
    run = answers(running, number)
    assert running.core.new_messages() == []
    assert [there.handled_by for there in running.core.conversation(epic)] == [run]


def test_an_approval_and_an_answer_are_used(running: Running):
    world = World()
    epic = world.epic("blocked", came_from="release", approval="owner")
    task = asks_you(world, world.epic())
    running.save(world)
    tell(running, "Ok, merge it.", epic)
    tell(running, "Blue", task)
    assert used(running) == [("approval", epic), ("answer", task)]
    replies = "SELECT ticket, role, text FROM result WHERE kind = 'reply' ORDER BY id"
    assert running.all(replies) == [(epic, "owner", "Ok, merge it."), (task, "owner", "Blue")]


def test_what_nobody_waits_for_is_only_for_the_product_manager(running: Running):
    world = World()
    epic = world.epic("in_progress")
    task = world.task(world.story(epic), "blocked", came_from="in_progress", asked=DEV)
    done = world.epic("done")
    running.save(world)
    for ticket in (None, epic, task, done):
        tell(running, "How is it going?", ticket)
    assert used(running) == [(None, None)] * 4
    assert running.all("SELECT 1 FROM result WHERE text = 'How is it going?'") == []


def test_a_changed_epic_that_is_ready_waits_for_what_the_product_manager_judges(running: Running):
    """There a yes counts at once, so no model would look at it."""
    epic = an_epic(running)
    tell(running, "Yes", epic)
    running.run()
    running.hand(WriteEpic, ticket=epic, title="Carts", text="Something else")
    tell(running, "Yes, but what about the price?", epic)
    assert used(running)[-1] == (None, None)
    assert running.core.not_agreed(epic) is not None


def test_a_message_to_the_epic_answers_the_one_question_below_it(running: Running):
    world = World()
    epic = world.epic()
    task = asks_you(world, epic)
    running.save(world)
    tell(running, "Blue", epic)
    (message,) = running.core.new_messages()
    assert (message.ticket, message.used_as, message.used_for) == (epic, "answer", task)
    assert running.names()[0] == (task, "answered")
    # now nobody asks anything there
    tell(running, "Or rather green", epic)
    assert used(running)[-1] == (None, None)


def test_with_two_questions_below_an_epic_nobody_guesses(running: Running):
    world = World()
    epic = world.epic()
    asks_you(world, epic)
    story = world.story(epic, "in_progress")
    running.save(world)
    running.hand(Ask, story, role=DEV, asked="owner", text="Which one first?")
    running.run()
    tell(running, "Blue", epic)
    assert used(running) == [(None, None)]


def test_two_messages_in_a_row(running: Running):
    """The model has read the first one when the second one comes."""
    epic = an_epic(running)
    tell(running, "Yes", epic)
    running.core.run_until_quiet()
    (first,) = running.core.questions()
    tell(running, "No, wait", epic)
    running.core.run_until_quiet()
    (second,) = running.core.questions()
    assert second.id != first.id and second.given["said"] == ["Yes", "No, wait"]
    running.hand(LlmAnswer, epic, question=first.id, answers={"agreed": True})
    assert running.core.run_until_quiet() == [] and running.state(epic) == "backlog"
    running.hand(LlmAnswer, epic, question=second.id, answers={"agreed": False})
    assert running.core.run_until_quiet() == [] and running.state(epic) == "backlog"
    assert [there.text for there in running.core.new_messages()] == ["Yes", "No, wait"]


def test_the_same_letter_twice_is_one_message(running: Running):
    epic = an_epic(running)
    letter = Tell(id="letter-1", ticket=epic, text="Yes")
    number = running.core.hand_in(letter)
    before = contents(running.store)
    assert running.core.hand_in(letter) == number
    assert contents(running.store) == before


def test_what_isnt_taken(running: Running):
    before = contents(running.store)
    for reason, values in {
        "empty": {"ticket": None, "text": " \n"},
        "no ticket 999": {"ticket": 999, "text": "Yes"},
    }.items():
        with pytest.raises(NotAllowed, match=reason):
            running.hand(Tell, **values)
    assert contents(running.store) == before


# ---- the conversation -----------------------------------------------------------------------------------------------


def test_the_conversation_has_both_sides(running: Running):
    epic = an_epic(running)
    other = an_epic(running)
    first = tell(running, "What does it cost?", epic)
    general = tell(running, "Hello")
    run = running.hand(RunStarted, ticket=None, messages=(first, general), employee="Pam", **MODEL)
    running.hand(Say, ticket=epic, text="Nothing", run=run)
    running.hand(Say, ticket=None, text="Hello to you", run=run)
    tell(running, "Good", epic + 1)  # its story
    assert [(there.sender, there.text) for there in running.core.conversation(epic)] == [
        ("owner", "What does it cost?"),
        (PM, "Nothing"),
        ("owner", "Good"),
    ]
    assert [there.text for there in running.core.conversation(epic, last=1)] == ["Good"]
    assert [there.text for there in running.core.conversation(None)] == ["Hello", "Hello to you"]
    assert running.core.conversation(other) == []
    # what the product manager says is never new, and what came meanwhile still is after the run
    running.hand(RunEnded, ticket=None, run=run, how="handed_in")
    assert [there.text for there in running.core.new_messages()] == ["Good"]


def test_only_a_run_about_messages_says_something(running: Running):
    number = tell(running, "Hello")
    run = answers(running, number)
    for reason, values in {
        "no run 999": {"run": 999, "text": "Hello"},
        f"run {run} has ended": {"run": run, "text": "Hello"},
        "empty": {"run": run, "text": " "},
    }.items():
        with pytest.raises(NotAllowed, match=reason):
            running.hand(Say, ticket=None, **values)


@pytest.mark.refusals
def test_a_message_never_changes_and_is_handled_once(running: Running):
    number = tell(running, "Hello")
    answers(running, number)
    for change in ("DELETE FROM message", "UPDATE message SET text = 'x'", "UPDATE message SET handled_by = NULL"):
        with pytest.raises(Refused, match="what-was-handed-in-stays"):
            running.change(change)


# ---- runs without a ticket's work -----------------------------------------------------------------------------------


def test_a_run_is_about_exactly_one_thing(running: Running):
    epic = an_epic(running)
    number = tell(running, "Yes", epic)
    running.core.run_until_quiet()
    (question,) = running.core.questions()
    before = contents(running.store)
    for values in (
        {"ticket": epic},
        {"ticket": epic, "question": question.id, "messages": (number,)},
        {"ticket": epic, "question": question.id, "work": 1},
    ):
        with pytest.raises(NotAllowed, match="exactly one"):
            running.hand(RunStarted, **values, employee="Pam", **MODEL)
    for reason, values in {
        "no question 999": {"ticket": epic, "question": 999},
        "no new message 999": {"ticket": None, "messages": (number, 999), "employee": "Pam"},
        "who answers": {"ticket": None, "messages": (number,)},
        "all of them": {"ticket": epic, "messages": (number,), "employee": "Pam"},
    }.items():
        with pytest.raises(NotAllowed, match=reason):
            running.hand(RunStarted, **values, **MODEL)
    assert contents(running.store) == before
    run = running.hand(RunStarted, epic, question=question.id, **MODEL)
    answering = running.hand(RunStarted, ticket=None, messages=(number,), employee="Pam", **MODEL)
    there = [(one.id, one.work, one.question, one.messages, one.ticket) for one in running.core.open_runs()]
    assert there == [(run, None, question.id, (), epic), (answering, None, None, (number,), None)]
    for again in (
        {"ticket": epic, "question": question.id},
        {"ticket": None, "messages": (number,), "employee": "Pam"},
    ):
        with pytest.raises(NotAllowed, match="still going on"):
            running.hand(RunStarted, **again, **MODEL)
    running.hand(RunEnded, epic, run=run, how="handed_in", cost=0.01)
    assert running.one("SELECT cost FROM run WHERE id = ?", run) == 0.01


@pytest.mark.refusals
def test_the_database_refuses_two_runs_about_the_same(running: Running):
    epic = an_epic(running)
    number = tell(running, "Yes", epic)
    running.core.run_until_quiet()
    running.hand(RunStarted, epic, question=running.core.questions()[0].id, **MODEL)
    running.hand(RunStarted, ticket=None, messages=(number,), employee="Pam", **MODEL)
    running.hand(Tell, text="Hello")  # an event that is no run
    columns = "work, question, messages, ticket, employee, role, provider, model, file, started"
    again = f"INSERT INTO run (id, {columns}) SELECT (SELECT max(id) FROM event), {columns} FROM run WHERE "
    with pytest.raises(Refused, match="one-open-run-of-a-question"):
        running.change(f"{again} question IS NOT NULL")
    with pytest.raises(Refused, match="one-open-run-of-messages"):
        running.change(f"{again} messages IS NOT NULL")


def test_a_usage_limit_of_a_run_without_work_holds_up_the_provider(running: Running):
    number = tell(running, "Hello")
    answers(running, number, how="interrupted", provider_waits="usage_limit")
    assert running.core.providers_waiting()["claude"].reason == "usage_limit"
    assert running.core.next_try(message=number).not_before is None
    assert [there.id for there in running.core.new_messages()] == [number]
    answers(running, number, how="interrupted", provider_waits="sign_in")
    assert running.core.providers_waiting()["claude"].reason == "sign_in"


def test_failed_runs_about_messages_leave_them_new_with_pauses(running: Running):
    number = tell(running, "Hello")
    for minutes in (1, 5):
        answers(running, number, how="failed", why="Lost the connection")
        assert [there.id for there in running.core.new_messages()] == [number]
        there, ended = running.core.next_try(message=number), running.one("SELECT max(ended) FROM run")
        assert there.not_before is not None and not there.given_up
        assert (there.not_before - timedelta(minutes=minutes)).isoformat() == ended
        assert told(running) == {}
    answers(running, number, how="failed", why="Lost the connection")
    assert running.core.next_try(message=number).given_up
    ((key, text),) = told(running).items()
    assert str(number) in key and "Lost the connection" in text and "Hello" in text
    # something new is said: it's tried again, and you still know about the old one
    newer = tell(running, "Are you there?")
    assert not running.core.next_try(message=newer).given_up
    assert list(told(running)) == [key]
    running.restart()
    assert not running.core.next_try(message=number).given_up
    answers(running, number, newer)
    assert told(running) == {}


@pytest.mark.rule("R11.3-2")
def test_a_question_that_no_model_answers_is_told(running: Running):
    epic = an_epic(running)
    tell(running, "Yes", epic)
    running.core.run_until_quiet()
    (question,) = running.core.questions()
    assert told(running) == {}  # it's being decided, so you have nothing to do
    for _ in range(3):
        run = running.hand(RunStarted, epic, question=question.id, **MODEL)
        running.hand(RunEnded, epic, run=run, how="failed", why="It said maybe")
    assert running.core.next_try(question=question.id).given_up
    ((key, text),) = told(running).items()
    assert str(question.id) in key
    assert "It said maybe" in text and f"epic {epic}" in text and "waits" in text and f"swarmcafe tell {epic}" in text
    running.restart()
    assert not running.core.next_try(question=question.id).given_up  # but you still know about it
    assert list(told(running)) == [key]


# ---- what was begun before a run broke off --------------------------------------------------------------------------


def test_the_next_run_knows_what_the_last_one_has_done(running: Running):
    number = tell(running, "I'd like carts")
    assert running.core.begun((number,)) == []
    run = running.hand(RunStarted, ticket=None, messages=(number,), employee="Pam", **MODEL)
    event = running.core.hand_in(
        WriteEpic(id=f"messages-{run}-epic-1", title="Carts", text="What it's for", stories=(STORY,))
    )
    (epic, _) = running.core.created(event)
    running.core.hand_in(Say(id=f"messages-{run}-say-2", ticket=epic, text="It's written", run=run))
    running.hand(RunEnded, ticket=None, run=run, how="failed", why="Lost the connection")
    running.hand(WriteEpic, title="Another", text="By somebody else", stories=(STORY,))
    done = running.core.begun((number,))
    assert len(done) == 2 and f"epic {epic}" in done[0] and "It's written" in done[1]


# ---- what you're told -----------------------------------------------------------------------------------------------


@pytest.mark.rule("R11.3-3")
def test_you_are_told_once_and_for_as_long_as_it_holds(running: Running):
    epic = an_epic(running)
    ((first, text),) = told(running).items()
    assert f"epic {epic}" in text and "Carts" in text and f"swarmcafe tell {epic}" in text
    assert list(told(running)) == [first]
    running.restart()
    assert list(told(running)) == [first]
    running.hand(WriteEpic, ticket=epic, title="Carts", text="Something else")
    ((second, _),) = told(running).items()
    assert second != first  # it's another version, so you're asked again
    tell(running, "Yes", epic)
    running.run()
    assert told(running) == {}
    running.hand(FolderSeen, files=("notes.txt",))
    ((third, text),) = told(running).items()
    assert "notes.txt" in text
    running.hand(FolderSeen, files=())
    assert told(running) == {}
    running.hand(FolderSeen, files=("notes.txt",))
    assert list(told(running)) != [third]  # it's there again


def test_you_are_told_what_you_are_asked(running: Running):
    world = World()
    epic = world.epic("blocked", came_from="release", approval="owner")
    task = asks_you(world, world.epic())
    running.save(world)
    approval, question = told(running).values()
    assert f"epic {epic}" in approval and "merge" in approval
    assert f"task {task}" in question and "How?" in question and f"swarmcafe tell {task}" in question


@pytest.mark.rule("R5.5-4")
def test_you_are_told_why_a_colleague_couldnt_answer(running: Running):
    world = World()
    task = world.task(world.story(world.epic()), "blocked", came_from="in_progress", asked=DEV)
    running.save(world)
    assert told(running) == {}
    running.hand(PassOn, task, role=DEV, to=PM, text="It changes the product")
    for _ in range(3):
        running.hand(FailedTry, task, role=PM, text="Lost the connection")
    ((_, text),) = told(running).items()
    assert "How?" in text and "Lost the connection" in text


def test_the_last_merged_epics_are_told(running: Running):
    world = World()
    done = [world.epic("done") for _ in range(6)]
    epic = world.epic("release")
    running.save(world)
    assert [key.split("-")[-1] for key in told(running)] == [str(one) for one in done[1:]]
    passed = running.core.release(epic)
    assert passed is not None
    running.hand(MergeResult, epic, role="swarm", ok=True, sha=passed.sha, base=passed.base)
    running.run()
    assert running.state(epic) == "done"
    assert [key.split("-")[-1] for key in told(running)] == [str(one) for one in [*done[2:], epic]]
    assert f"epic {epic}" in list(told(running).values())[-1]


def test_a_provider_that_cant_be_used_is_told_with_its_end(running: Running):
    number = tell(running, "Hello")
    answers(running, number, how="interrupted", provider_waits="usage_limit")
    until = running.core.providers_waiting()["claude"].until
    assert until is not None
    ((_, text),) = told(running).items()
    assert text.startswith("claude: ") and f"{until.astimezone():%Y-%m-%d %H:%M}" in text
