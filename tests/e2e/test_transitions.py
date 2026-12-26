"""A model decides each LLM transition as its definition says, on Sonnet with low effort."""

import secrets
import threading
from collections.abc import Callable, Generator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.core.waiting import LlmQuestion
from swarm_cafe.home import Home
from swarm_cafe.providers import REAL
from swarm_cafe.runner import decide
from swarm_cafe.runner.ask_model import ask_model
from swarm_cafe.settings import Tools
from tests.docker.conftest import own_namespace
from tests.e2e.conftest import VARIABLE, Hidden

pytestmark = pytest.mark.e2e

TOOLS = Tools("debian:trixie-slim", (), {})
type Asks = Callable[[str], str]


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
    "answered": (
        ("answered",),
        lambda text: {
            "question": "Do carts need a table of their own?",
            "replies": [{"from": "dev_lead", "text": text}],
        },
    ),
}
NOTHING: dict[str, Any] = {"said": [], "question": None, "replies": [], "merge_request": [], "findings": []}


@pytest.fixture(scope="module")
def asks(tmp_path_factory: pytest.TempPathFactory, sign_in: Hidden) -> Generator[Asks]:
    """Gives back what the model answers."""
    folder = tmp_path_factory.mktemp("transitions")
    provider = REAL["claude"]
    with own_namespace() as (containers, name):
        home = Home(folder, name)
        home.create()
        containers.build(TOOLS)

        def ask(request: str) -> str:
            number = f"asked-{secrets.token_hex(4)}"
            who = (provider.cheapest, provider, sign_in[VARIABLE])
            where = (home, TOOLS, containers, Path(folder, f"{number}.ndjson"))
            said = ask_model(request, number, *who, *where, lambda: datetime.now(UTC), threading.Event())
            assert isinstance(said, str), said
            return said

        yield ask


@pytest.mark.parametrize("example", ["applies", "not"])
@pytest.mark.parametrize("name", sorted(decide.definitions()))
def test_a_transition_decides_its_examples(asks: Asks, name: str, example: str):
    definition = decide.definitions()[name]
    said = definition.example_applies if example == "applies" else definition.example_not
    transitions, given = MOMENTS[name]
    question = LlmQuestion(1, 1, 1, 1, transitions, NOTHING | given(said.strip('"')), datetime.now(UTC))
    answer = asks(decide.request(question, decide.definitions()))
    decided = decide.answers(answer, transitions)
    assert decided is not None, answer
    assert decided[name] == (example == "applies"), answer
