"""Real employees in the chat, on Sonnet with medium effort: who answers, who stays silent, and who is asked."""

import re
import uuid
from collections.abc import Mapping

import pytest

from swarm_cafe.chat.chat import Place, Post
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.core.inputs import RunEnded, RunFacts, StoryText, TaskPlan
from swarm_cafe.workflow.types import CODER, DEV_LEAD, PRODUCT_MANAGER, QA_LEAD
from tests.e2e.conftest import Opens, RealTeam
from tests.support.detours import epics
from tests.support.shop import PAGE

pytestmark = pytest.mark.e2e

# What a message of yours means is up to a model too. The scripted one says yes to everything
DECIDES = {"default_provider": "claude", "transitions": "sonnet low"}
STAYS = f"{PAGE} stays as it is, since it's written anew later."
RECOMMENDS = re.compile(r"\brecommend|\bsuggest|\bpropos|\bdefault\b|\bI['’]d\b|\bI would\b", re.IGNORECASE)
# What only somebody who reads the code has to know
OF_THE_CODE = re.compile(
    r"\.py\b|\b(class|method|function|module|refactor\w*|unit tests?|data structure)\b", re.IGNORECASE
)


def post(there: RealTeam, author: str, place: Place, text: str) -> int:
    return there.core.chat.hand_in(Post(uuid.uuid4().hex, author, place, text))


def a_model_wakes(there: RealTeam, chosen: Mapping[int, str]) -> None:
    """All that waits for a call is decided, and these employees have to wake up for these messages."""
    chat = there.core.chat
    waiting = chat.call()
    assert waiting is not None
    facts = RunFacts(provider="scripted", model="one", effort="low", file=str(there.home.runs / "call.ndjson"))
    run = chat.start_call(uuid.uuid4().hex, facts)
    names = {message.id: [chosen[message.id]] if message.id in chosen else [] for message in waiting.messages}
    chat.end_call(run, RunEnded(id=uuid.uuid4().hex, run=run, how="handed_in"), names)


def until_answered(there: RealTeam, employee: str, *where: str) -> None:
    """It wrote last in all of these places."""
    there.until(lambda: all(there.said(place)[-1:] and there.said(place)[-1][0] == employee for place in where))


def version(there: RealTeam, ticket: int) -> int:
    return there.one("SELECT max(number) FROM version WHERE ticket = ?", ticket)


@pytest.mark.rule("R5.1-5")
def test_the_product_manager_answers_in_product_and_on_its_tickets(opens: Opens):
    """They're only questions, so nothing changes."""
    with opens(PRODUCT_MANAGER, **DECIDES) as there:
        rules = {1: "`python3 -m shop --discount 10 tea=1000` prints `Total 900` as its last line"}
        text = "People get a part off the total. It doesn't include discounts on single items."
        epic = there.written(f"It's for sales. {STAYS}", title="Discounts", stories=(StoryText("Off", text, rules),))
        [story] = [row[0] for row in there.all("SELECT id FROM ticket WHERE parent = ?", epic)]
        there.you("#product", "What does the shop print today when I put nothing in the cart?")
        there.you(f"#{epic}", "What is this one good for, in a sentence?")
        there.you(f"#{story}", "Would this also work for a single item?")
        until_answered(there, "Pam", "#product", f"#{epic}", f"#{story}")
        assert epics(there) == [epic] and there.state(epic) == "backlog"
        assert version(there, epic) == version(there, story) == 1


@pytest.mark.rule("R5.1-1", "R5.1-5")
def test_on_a_task_its_coder_answers_and_on_another_one_the_dev_lead(opens: Opens):
    """The coder answers while it builds."""
    with opens(CODER, DEV_LEAD, **DECIDES) as there:
        rules = {
            1: "`python3 -m shop --discount 10 tea=1000` prints `Total 900` as its last line",
            2: "`python3 -m shop tea=450 cup=1200` prints `Items 2` in the line before the total",
        }
        text = "People get a part off the total and see how many items there are. It doesn't include single items."
        _, (story,) = there.begun("More about a cart", f"It's for sales. {STAYS}", StoryText("More", text, rules))
        first, second = there.planned(
            story,
            TaskPlan("A discount", "Take it off in Cart, rounded down, and read `--discount` in the command.", (1,)),
            TaskPlan("Count the items", "Print it in shop/__main__.py.", (2,), after=(0,)),
        )
        there.until(lambda: there.ends(first) == [None])
        there.you(f"#{first}", "Which files will you change for this?")
        there.you(f"#{second}", "Which files does this one change?")
        until_answered(there, "Ada", f"#{first}")
        until_answered(there, "Dev", f"#{second}")
        assert there.asked_you() == []


@pytest.mark.rule("R5.1-4")
def test_an_employee_with_nothing_to_say_stays_silent(opens: Opens):
    """A model has woken two for what isn't their business."""
    with opens(PRODUCT_MANAGER, QA_LEAD) as there:
        thanks = post(there, HUMAN, Place("general"), "Thanks everybody, that was a good week!")
        first = post(there, "Ada", Place("dev"), "I moved the rounding of prices into a function of its own.")
        there.core.chat.hand_in(Post(uuid.uuid4().hex, "Dev", Place("dev", first), "Good, that's easier to read."))
        a_model_wakes(there, {thanks: "Pam", first: "Quinn"})
        there.until(lambda: there.sessions("Pam") and there.sessions("Quinn"))
        there.until(lambda: not there.core.open_runs())
        assert there.all("SELECT DISTINCT how FROM run WHERE chat = 'session'") == [("handed_in",)]
        assert there.all("SELECT author, text FROM chat_message WHERE author IN ('Pam', 'Quinn')") == []


@pytest.mark.rule("R2.1-1", "R4.2-6")
def test_a_wish_becomes_an_epic_and_a_comment_changes_it(opens: Opens):
    """The product manager says both where it was asked for."""
    with opens(PRODUCT_MANAGER, **DECIDES) as there:
        there.you(
            "#product",
            "I'd like the command to say how many items are in the cart: `python3 -m shop tea=450 cup=1200` prints "
            f"`Items 2` in the line before the total. An empty cart has `Items 0`. {PAGE} has to describe it. That's "
            "all, so please write it down without asking me anything.",
        )
        there.until_handed_in(PRODUCT_MANAGER)
        [epic] = epics(there)
        thread = there.one("SELECT min(id) FROM chat_message")
        assert there.core.chat.linked_epics(Place("product", thread)) == [epic]
        author, said = there.said(str(thread))[-1]
        assert author == "Pam" and re.search(rf"\b{epic}\b", said) and "?" in said, said
        stories = [row[0] for row in there.all("SELECT id FROM ticket WHERE parent = ? ORDER BY id", epic)]
        assert stories
        before = {story: version(there, story) for story in stories}
        there.you(f"#{stories[0]}", "I'd rather have `Number of items: 2` there instead of `Items 2`.")
        until_answered(there, "Pam", f"#{stories[0]}")
        assert version(there, stories[0]) > before[stories[0]]
        rules = there.all(
            "SELECT text FROM rule WHERE story = ? AND version = ?", stories[0], version(there, stories[0])
        )
        assert any("Number of items" in text for (text,) in rules), rules
        said = there.said(f"#{stories[0]}")[-1][1]
        assert "Number of items" in said and re.search(r"\?|\bagree|\byes\b", said, re.IGNORECASE), said
        assert epics(there) == [epic] and there.state(epic) == "backlog"


@pytest.mark.rule("R5.2-3")
def test_the_product_manager_asks_about_the_product_and_recommends_something(opens: Opens):
    with opens(PRODUCT_MANAGER, **DECIDES) as there:
        there.you("#product", "People who buy a lot should pay less.")
        there.until_handed_in(PRODUCT_MANAGER)
        assert epics(there) == []  # nobody knows yet what is wanted
        [_, *answers] = there.said("#product")
        said = "\n".join(text for _, text in answers)
        assert "?" in said and RECOMMENDS.search(said), said
        assert not OF_THE_CODE.search(said), said


@pytest.mark.rule("R5.2-2")
def test_a_question_about_the_implementation_is_for_the_dev_lead(opens: Opens):
    """And the dev lead answers it without asking you."""
    with opens(CODER, DEV_LEAD, **DECIDES) as there:
        rule = (
            "`python3 -m shop --save tea=450` writes the cart to the file `cart.saved`, and prints what it does today"
        )
        text = "People can keep a cart. It doesn't include reading it again, which comes later."
        _, (story,) = there.begun("Keep a cart", f"It's for later. {STAYS}", StoryText("Save it", text, {1: rule}))
        plan = (
            "Write the cart to `cart.saved` when `--save` is there. A later task reads that file, so both have to "
            "agree on its format. It could be JSON or a line for each item. That isn't decided yet, so get it "
            "decided before you build anything."
        )
        [task] = there.planned(story, TaskPlan("Save the cart", plan, (1,)))
        there.until(lambda: any(there.ends(task)))
        asked = there.all("SELECT asked, text FROM result WHERE ticket = ? AND kind = 'question'", task)
        assert [who for who, _ in asked] == [DEV_LEAD], asked
        there.until(lambda: there.all("SELECT 1 FROM result WHERE ticket = ? AND kind = 'reply'", task))
        there.until(lambda: "answered" in there.moves(task))  # and the task goes on
        assert there.asked_you() == []
