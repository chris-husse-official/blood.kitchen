"""Who answers a message of yours that tags nobody, without a model that says so."""

import pytest

from swarm_cafe.core.inputs import Ask, RunEnded, RunStarted, TakeWork
from swarm_cafe.workflow.types import CODER, DEV_LEAD, PRODUCT_MANAGER, QA_LEAD
from tests.chat.conftest import CHANNELS, FACTS, LEAD, PM, QA, THE_CODER, Timed
from tests.support.running import Running
from tests.support.world import World

TEAM = {PM: PRODUCT_MANAGER, LEAD: DEV_LEAD, THE_CODER: CODER, QA: QA_LEAD}
MODEL = {"provider": "claude", "model": "sonnet", "effort": "low", "file": "f"}


def answers(chat: Timed, where: str | int) -> list[str]:
    """Who has to answer what you write there. No model is asked."""
    number = chat.you(where, "How is it going?")
    assert chat.call() is None
    there = [one for one in chat.chat.sessions() if number in one.must]
    assert all(one.by_you and one.not_before is None for one in there)
    return [one.employee for one in there]


@pytest.mark.rule("R5.1-5", "R5.2-1")
def test_in_product_and_on_epics_and_stories_the_product_manager(chat: Timed):
    thread = chat.you("#product", "I'd like carts")
    assert chat.awake() == [PM]
    for where in ("#product", thread, f"#{chat.epic}", f"#{chat.story}"):
        assert answers(chat, where) == [PM]


@pytest.mark.rule("R5.1-5")
def test_on_a_task_its_coder_or_else_the_dev_lead(chat: Timed):
    chat.team({**TEAM, "Ada": CODER}, CHANNELS)
    assert answers(chat, f"#{chat.task}") == [LEAD]
    chat.running.hand(TakeWork, chat.task, role=CODER, employee="Ada")
    chat.running.run()
    assert answers(chat, f"#{chat.task}") == ["Ada"]


@pytest.mark.parametrize("state", ["ready", "code_review", "blocked", "done"])
def test_on_a_task_that_no_coder_works_on_the_dev_lead(running: Running, state: str):
    world = World()
    task = world.task(world.story(world.epic()), state, came_from="in_progress" if state == "blocked" else None)
    assert answers(Timed(running, world=world), f"#{task}") == [LEAD]


def test_elsewhere_a_model_says_who(chat: Timed):
    for where in ("#general", "#dev"):
        chat.you(where, "How is it going?")
    assert chat.awake() == []
    there = chat.call()
    assert there is not None and len(there.messages) == 2


def test_of_two_with_that_role_the_one_with_fewer_runs(chat: Timed):
    chat.team({**TEAM, "Pam": PRODUCT_MANAGER}, CHANNELS)
    assert answers(chat, "#product") == [PM]
    run = chat.session(PM)
    assert answers(chat, "#product") == ["Pam"]
    chat.session("Pam")
    assert answers(chat, f"#{chat.epic}") == [PM]  # both have one
    chat.ends(run)
    assert answers(chat, f"#{chat.story}") == [PM]


def test_with_a_tag_only_the_tagged(chat: Timed):
    for where in ("#product", f"#{chat.epic}", f"#{chat.task}"):
        chat.you(where, "@qa-lead, what do you say?")
    assert chat.awake() == [QA] and chat.call() is None
    chat.you("#product", "I told @human already")  # which is a tag too
    assert chat.awake() == [QA] and chat.call() is None


def test_what_an_employee_writes_there_waits_for_a_model(chat: Timed):
    for where in ("#general", f"#{chat.epic}", f"#{chat.task}"):
        chat.says(QA, where, "How is it going?")
    assert chat.awake() == []
    there = chat.call()
    assert there is not None and len(there.messages) == 3


def test_when_nobody_has_that_role_a_model_says_who(chat: Timed):
    chat.team({THE_CODER: CODER, QA: QA_LEAD}, {"dev": [THE_CODER, QA]})
    chat.you(f"#{chat.epic}", "How is it going?")
    chat.you(f"#{chat.task}", "And here?")
    assert chat.awake() == []
    there = chat.call()
    assert there is not None and len(there.messages) == 2


# ---- when it settled something --------------------------------------------------------------------------------------


@pytest.fixture
def asked(running: Running) -> tuple[Timed, int]:
    """A task whose coder asked you something."""
    world = World()
    task = world.task(world.story(world.epic()), "blocked", came_from="in_progress", asked="owner")
    return Timed(running, world=world), task


@pytest.mark.rule("R5.1-5")
def test_an_answer_gets_a_reply_from_who_has_the_ticket_then(asked: tuple[Timed, int]):
    chat, task = asked
    number = chat.you(f"#{task}", "Blue")
    chat.running.core.run_until_quiet()
    assert chat.awake() == [] and chat.call() is None
    chat.running.run()
    assert chat.running.state(task) == "in_progress"
    chat.running.hand(TakeWork, task, role=CODER, employee=THE_CODER)
    there = chat.waits(THE_CODER)
    assert there is not None and there.must == {number} and chat.awake() == [THE_CODER]
    assert chat.call() is None


@pytest.mark.rule("R5.1-5")
def test_until_a_coder_takes_it_up_again_the_dev_lead_replies(asked: tuple[Timed, int]):
    """Also when a coder had it before. The reply doesn't wait for one, and stays with who was chosen."""
    chat, task = asked
    chat.team({**TEAM, "Ada": CODER, "Bob": CODER}, CHANNELS)
    first = chat.you(f"#{task}", "Blue")
    chat.running.run()
    assert chat.awake() == [LEAD]  # nobody has had it
    chat.ends(chat.session(LEAD))
    work = chat.running.hand(TakeWork, task, role=CODER, employee="Ada")
    who = {"role": CODER, "employee": "Ada", "work": work}
    chat.running.hand(Ask, task, **who, asked="owner", text="Which blue?")
    chat.running.run()
    number = chat.you(f"#{task}", "Dark blue")
    chat.running.run()
    assert chat.running.state(task) == "in_progress" and chat.awake() == [LEAD]
    chat.running.hand(TakeWork, task, role=CODER, employee="Bob")
    there = chat.waits(LEAD)
    assert there is not None and there.must == {number} and first < number and chat.awake() == [LEAD]
    assert answers(chat, f"#{task}") == ["Bob"]


def test_when_it_was_no_answer_the_dev_lead_replies(asked: tuple[Timed, int]):
    chat, task = asked
    chat.running.script.says["answered"] = False
    chat.you(f"#{task}", "What do you mean?")
    chat.running.run()
    assert chat.running.state(task) == "blocked" and chat.awake() == [LEAD]


@pytest.mark.rule("R5.1-5")
def test_a_reply_that_fails_blocks_nothing(asked: tuple[Timed, int]):
    chat, task = asked
    chat.you(f"#{task}", "Blue")
    chat.running.run()
    work = chat.running.hand(TakeWork, task, role=CODER, employee=THE_CODER)
    run = chat.running.hand(RunStarted, task, work=work, **MODEL)
    for _ in range(3):
        there = chat.waits(THE_CODER)
        assert there is not None
        chat.ends(chat.chat.start_session(chat.id(), FACTS, THE_CODER, [one.id for one in there.messages]), "failed")
        chat.later(minutes=6)
    assert chat.awake() == []
    chat.running.run()
    assert chat.running.state(task) == "in_progress"
    assert [one.id for one in chat.running.core.open_runs()] == [run]
    ((key, text),) = {one.key: one.text for one in chat.running.core.told()}.items()
    assert key.startswith("nobody-answered-") and THE_CODER in text and "Blue" in text
    chat.running.hand(RunEnded, task, run=run, how="handed_in")
