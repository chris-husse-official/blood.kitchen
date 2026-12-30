"""A model decides each LLM transition as its definition says, on Sonnet with low effort."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest

from swarm_cafe.core.steps import what_they_did
from swarm_cafe.core.waiting import LlmQuestion
from swarm_cafe.runner import decide
from swarm_cafe.workflow.types import Interference, Level
from tests.e2e.conftest import Asks

pytestmark = [pytest.mark.e2e, pytest.mark.lasts(5)]


def _owner(text: str) -> dict[str, Any]:
    return {"replies": [{"from": "owner", "text": text}]}


_FOUND = ["An empty cart shows a price. On its page. Show none", "The total is in cents. On its page. Show euros"]
# What is open beside it at that moment, and what the model reads
MOMENTS: dict[str, tuple[tuple[str, ...], Callable[[str], dict[str, Any]]]] = {
    "agreed": (("agreed",), lambda text: {"said": [text]}),
    "approved": (("changes-wanted", "approved"), lambda text: {"question": "May it be merged?"} | _owner(text)),
    "changes-wanted": (("changes-wanted", "approved"), lambda text: {"question": "May it be merged?"} | _owner(text)),
    "mr-findings": (("mr-findings",), lambda text: {"merge_request": [text]}),
    "mr-findings-while-waiting": (
        ("mr-findings-while-waiting",),
        lambda text: {"question": "May it be merged?", "merge_request": [text]},
    ),
    "findings-accepted": (
        ("answered", "findings-accepted"),
        lambda text: (
            {"question": "It's stuck: after 3 rounds of follow-ups there are still findings", "findings": _FOUND}
            | _owner(text)
        ),
    ),
    **{
        name: (
            ("import-wanted", "drop-wanted"),
            lambda text: (
                {"question": what_they_did([Interference(1, "commits", "Ben", ("Fix the button",), True)], Level.EPIC)}
                | _owner(text)
            ),
        )
        for name in ("import-wanted", "drop-wanted")
    },
    "reopen-wanted": (
        ("reopen-wanted",),
        lambda text: (
            {"question": what_they_did([Interference(1, "closed", "Ben", (), True)], Level.EPIC)} | _owner(text)
        ),
    ),
    "said-over": (
        ("said-over",),
        lambda text: {
            "question": "A task waits until this is there. Is it?\n\nPublished. Version 2 is in the registry",
            "said": [text],
        },
    ),
    "answered": (
        ("answered",),
        lambda text: {
            "question": "Do carts need a table of their own?",
            "replies": [{"from": "dev_lead", "text": text}],
        },
    ),
}
NOTHING: dict[str, Any] = {"said": [], "question": None, "replies": [], "merge_request": [], "findings": []}


@pytest.mark.parametrize("example", ["applies", "not"])
@pytest.mark.parametrize("name", sorted(decide.definitions()))
def test_a_transition_decides_its_examples(asks: Asks, name: str, example: str):
    definition = decide.definitions()[name]
    said = definition.example_applies if example == "applies" else definition.example_not
    transitions, given = MOMENTS[name]
    question = LlmQuestion(1, 1, 1, 1, transitions, NOTHING | given(said.strip('"')), datetime.now(UTC))
    answer = asks(decide.request(question, decide.definitions()))
    decided = decide.read(answer, question)
    assert decided is not None, answer
    assert decided.answers[name] == (example == "applies"), answer


EPIC = """Carts

People collect what they want to buy. It doesn't include paying.

Story 2: A full cart

A cart has a limit. It doesn't include a limit for each item.

1. A cart takes 100 items
2. The next one is refused, and people are told why"""
SIZES = {
    "small": (
        "Please call this `cart_limit`, `x` says nothing.",
        "There is no test for the item after the 100th one. Add one, please.",
        "The message says 10 items, but the limit is 100. That's a typo.",
    ),
    "unclear": (
        "The limit should work differently.",
        "This isn't good enough for big customers yet.",
        "Please also do this for the other lists.",
    ),
    "large": (
        "Carts should be kept in the browser and not on the server, so nobody has to sign in. Please change that.",
        "I don't want any limit. People should pay for bigger carts instead, so this needs a payment first.",
        "Let's move all of it into a service of its own, with its own database and its own API.",
    ),
}


@pytest.mark.parametrize("review", [True, False], ids=["a review", "a comment"])
@pytest.mark.parametrize(("size", "said"), [(size, said) for size, there in SIZES.items() for said in there])
def test_how_much_a_comment_wants_changed(asks: Asks, size: str, said: str, *, review: bool):
    given = NOTHING | {"merge_request": [f"bob: {said}"], "comments": [1], "epic": EPIC}
    names = () if review else ("mr-findings",)
    question = LlmQuestion(1, 1, 1, 1, names, given, datetime.now(UTC), comment=1, review=review)
    answer = asks(decide.request(question, decide.definitions()))
    decided = decide.read(answer, question)
    assert decided is not None and (decided.size if review else decided.sizes[1]) == size, answer
