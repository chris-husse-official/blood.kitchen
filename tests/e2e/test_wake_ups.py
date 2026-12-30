"""A model says who has to wake up, on Sonnet with low effort. No message here has the words of an example."""

import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from swarm_cafe.chat.reading import Message, Place
from swarm_cafe.chat.team import GENERAL, HUMAN, Member, Team
from swarm_cafe.runner.wake import answers, gather, request
from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD, PRODUCT_MANAGER, QA_LEAD
from tests.e2e.conftest import Asks

pytestmark = [pytest.mark.e2e, pytest.mark.lasts(5)]

PM, LEAD, ADA, QA, CI = "product manager", "dev lead", "coder", "QA lead", "CI agent"
ROLES = {PM: PRODUCT_MANAGER, LEAD: DEV_LEAD, ADA: CODER, QA: QA_LEAD, CI: CI_AGENT}
DEV = [LEAD, ADA, QA, CI]
TEAM = Team.of(ROLES, {"product": [PM], "dev": DEV, "dev-and-product": [PM, *DEV]})
AT = datetime(2026, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class Talk:
    """A thread. Its last message is the new one, and these are the ones who have to wake up for it."""

    channel: str
    said: Sequence[tuple[str, str]]  # who, and what
    wakes: frozenset[str]


def talk(channel: str, *said: tuple[str, str], wakes: Sequence[str] = ()) -> Talk:
    return Talk(channel, said, frozenset(wakes))


SEARCH = (
    (HUMAN, "@dev-lead, how does the search find a word with a typo in it?"),
    (LEAD, "It cuts every word into groups of three letters, and compares how many two words have in common."),
)
# One for each example, in their order
TALKS = {
    "1-a-problem": talk(GENERAL, (HUMAN, "Signing up takes forever on my phone."), wakes=[PM]),
    "2-how-its-built": talk(
        GENERAL, (HUMAN, "What was the reason to write the importer in Rust and the rest in Python?"), wakes=[LEAD]
    ),
    "3-how-its-tested": talk(
        GENERAL, (HUMAN, "Is there a test for two people who buy the last item at the same moment?"), wakes=[QA]
    ),
    "4-everyone": talk(GENERAL, (HUMAN, "Could each of you tell me in a line how far you are?"), wakes=list(ROLES)),
    "5-praise": talk(GENERAL, (HUMAN, "The new start page looks great, well done!")),
    "6-a-follow-up": talk(
        GENERAL, *SEARCH, (HUMAN, "Does that still work with a million products in the list?"), wakes=[LEAD]
    ),
    "7-the-end-of-it": talk(GENERAL, *SEARCH, (HUMAN, "Got it, that's clever.")),
    "8-news": talk("dev", (ADA, "Renamed the module, everything is green.")),
    "9-a-plan-that-doesnt-fit": talk(
        "dev",
        (ADA, "My task has me remove the old price function, but the invoices call it in three places."),
        wakes=[LEAD],
    ),
    "10-a-weaker-test": talk(
        "dev", (ADA, "The payment test breaks every other day, so I've marked it as skipped for now."), wakes=[QA]
    ),
    "11-agreement": talk(
        "dev",
        (ADA, "@dev-lead, do we need both functions?"),
        (LEAD, "@coder, one is enough, the second one only calls the first."),
        (ADA, "@dev-lead, then I'd keep the shorter one and change the two places that use the other."),
        (LEAD, "Right, leave it at that."),
    ),
    "12-a-gap-in-a-story": talk(
        "dev-and-product",
        (QA, "None of the rules covers a voucher that runs out while somebody is paying."),
        wakes=[PM],
    ),
    "13-what-is-required": talk(
        GENERAL, (HUMAN, "By the way, Velvet has to sign off everything that goes into main."), wakes=[LEAD]
    ),
}


def decided(asks: Asks, talks: Sequence[Talk]) -> tuple[list[set[str]], str]:
    """Who has to wake up for the last message of each, all in one call, and what the model said."""
    numbers = itertools.count(1)
    threads: dict[Place, list[Message]] = {}
    follow: dict[Place, list[Member]] = {}
    for one in talks:
        said = [(next(numbers), author, text) for author, text in one.said]
        place = Place(one.channel, said[0][0])
        threads[place] = [Message(number, author, place, text, None, None, (), (), AT) for number, author, text in said]
        follow[place] = [member for member in TEAM.members if member.name in TEAM.channels[one.channel]]
    new = [there[-1] for there in threads.values()]
    asked = gather(new, follow.__getitem__, threads.__getitem__, TEAM)
    answer = asks(request(asked))
    chosen = answers(answer, asked)
    assert chosen is not None, answer
    return [set(chosen[message.id]) for message in new], answer


@pytest.mark.parametrize("name", TALKS)
def test_who_has_to_wake_up(asks: Asks, name: str):
    [woken], answer = decided(asks, [TALKS[name]])
    assert woken == TALKS[name].wakes, answer


@pytest.mark.parametrize(
    "talks",
    [
        pytest.param(
            (
                talk(GENERAL, (HUMAN, "I can't find out how to get a receipt for what I've bought."), wakes=[PM]),
                talk("dev", (ADA, "The new index is there, the search takes 20 milliseconds now.")),
                talk(
                    GENERAL,
                    (HUMAN, "@dev-lead, where do we keep the pictures of the products?"),
                    (LEAD, "In a folder on the server. The database only has their names."),
                    (HUMAN, "What happens to them when we move to another server?"),
                    wakes=[LEAD],
                ),
            ),
            id="yours-and-theirs",
        ),
        pytest.param(
            (
                talk("dev", (QA, "I've read through all the tests of the cart, and they're fine.")),
                talk(
                    "dev",
                    (ADA, "The plan wants the address in one field, but the parcel service only takes it in four."),
                    wakes=[LEAD],
                ),
                talk(
                    "dev",
                    (ADA, "@dev-lead, the log is in its own file now."),
                    (LEAD, "Thanks, that's easier to read."),
                ),
            ),
            id="only-theirs",
        ),
    ],
)
def test_several_threads_in_one_call(asks: Asks, talks: Sequence[Talk]):
    woken, answer = decided(asks, talks)
    assert woken == [one.wakes for one in talks], answer
