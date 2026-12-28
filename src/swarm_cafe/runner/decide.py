"""A model decides whether what was said means yes: what it's asked, and how its answer is read."""

import json
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, cast

from swarm_cafe.core.waiting import LlmQuestion
from swarm_cafe.runner.commands import NAMES

TEXTS = Path(__file__).with_name("texts")
DEFINITIONS = TEXTS / "transitions.toml"


@dataclass(frozen=True)
class Definition:
    """What the ticket workflow says about a transition that a model decides."""

    applies: str
    doesnt: str
    example_applies: str
    example_not: str


@cache
def definitions() -> Mapping[str, Definition]:
    there = tomllib.loads(DEFINITIONS.read_text(encoding="utf-8"))
    return {name: Definition(*(one[key] for key in KEYS)) for name, one in there.items()}


ASKS = "asks"  # beside the transitions, for a comment on the merge request
_ASKS = Definition(
    "the last comment on the merge request wants to know something about the epic or its code, whatever else it says.",
    "it only asks for a change, praises, thanks or agrees, or its question expects no answer.",
    '"Why did you choose a queue here?"',
    '"Can you rename this, please?"',
)

KEYS = ("applies", "not", "example_applies", "example_not")  # in the file, in the order of `Definition`


def names(question: LlmQuestion) -> tuple[str, ...]:
    """What the answer has a yes or a no for."""
    return question.transitions if question.comment is None else (*question.transitions, ASKS)


def request(question: LlmQuestion, definitions: Mapping[str, Definition]) -> str:
    """All that is open about a ticket at this moment, in one request."""
    parts = [(TEXTS / "decide.md").read_text(encoding="utf-8")]
    for name in names(question):
        one = _ASKS if name == ASKS else definitions[name]
        parts.append(
            f"## `{name}`\n\n- Yes when {one.applies}\n- No when {one.doesnt}\n"
            f"- An example of a yes: {one.example_applies}\n- An example of a no: {one.example_not}"
        )
    parts.append("## What was said\n\nThe last thing counts most, since it can take back what came before.")
    given = question.given
    if given["question"]:
        parts.append(f"The question was:\n\n{block(given['question'])}")
    parts += [f"The owner said about the ticket:\n\n{block(text)}" for text in given["said"]]
    parts += [f"The {_who(one['from'])} replied:\n\n{block(one['text'])}" for one in given["replies"]]
    parts += [f"On the merge request:\n\n{block(text)}" for text in given["merge_request"]]
    if given["findings"]:
        found = "\n".join(f"- {' '.join(text.split())}" for text in given["findings"])
        parts.append(f"These findings are still open:\n\n{found}")
    form = json.dumps(dict.fromkeys(names(question), False))
    parts.append(
        "## Your answer\n\nAnswer with nothing but a JSON object that has exactly these names, each with true for yes "
        f"or false for no:\n\n{form}"
    )
    return "\n\n".join(part.strip() for part in parts) + "\n"


def _who(role: str) -> str:
    return NAMES.get(role, role.replace("_", " "))


def block(text: str) -> str:
    """Indented, since the text can look like a part of the request."""
    return "\n".join(f"    {line}" for line in text.splitlines())


def answers(text: str, transitions: tuple[str, ...]) -> dict[str, bool] | None:
    """Yes or no for each of them. None: it's anything else than what was asked for, so nobody guesses what it means."""
    there = object_in(text)
    if there is None or set(there) != set(transitions) or not all(isinstance(value, bool) for value in there.values()):
        return None
    return cast(dict[str, bool], there)


def object_in(text: str) -> dict[str, object] | None:
    """The JSON object that an answer is, alone or in one block. None: it's anything else, or has a name twice."""
    fenced = re.fullmatch(r"```(?:json)?[ \t]*\n(.*)\n```", text.strip(), re.DOTALL)
    try:
        found: object = json.loads(fenced[1] if fenced else text, object_pairs_hook=_once)
    except ValueError, RecursionError:
        return None
    return cast(dict[str, object], found) if isinstance(found, dict) else None


def _once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    there = dict(pairs)
    if len(there) != len(pairs):
        raise ValueError("a name is there twice")
    return there
