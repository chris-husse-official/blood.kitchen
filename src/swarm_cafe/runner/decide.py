"""A model decides whether what was said means yes: what it's asked, and how its answer is read."""

import json
import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any, cast

from swarm_cafe.core.inputs import Size
from swarm_cafe.core.waiting import LlmQuestion
from swarm_cafe.runner.commands import NAMES
from swarm_cafe.workflow.types import ON_MERGE_REQUEST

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
    "the last comment on the merge request wants to know something about the epic or its code, or says what the "
    "project always requires of a merge or a release, whatever else it says.",
    "it only asks for a change, praises, thanks or agrees, or its question expects no answer.",
    '"Why did you choose a queue here?" Or: "The security team has to approve every merge here."',
    '"Can you rename this, please?"',
)

SIZE = "size"  # how much is wanted on the merge request. It's a word, not a yes or a no
UNCLEAR: Size = "unclear"
NO_CHANGE = "none"  # a comment that wants none has no size
_SIZES: dict[Size, str] = {
    "small": "it's clear what is meant, and little work. For example a name, a missing test or a clear mistake.",
    UNCLEAR: "it can be meant in two ways, or it contradicts another change that somebody wants, or the epic.",
    "large": "it needs much rework, or it changes the direction: the epic or a story would have to say something else.",
}


@dataclass(frozen=True)
class Decided:
    """What a model said."""

    answers: dict[str, bool]  # yes or no for each name
    size: Size | None = None  # how much a review wants changed, or each comment that isn't in `sizes`
    sizes: Mapping[int, Size | None] = field(default_factory=dict[int, Size | None])  # as in `LlmAnswer`


KEYS = ("applies", "not", "example_applies", "example_not")  # in the file, in the order of `Definition`


def names(question: LlmQuestion) -> tuple[str, ...]:
    """What the answer has a yes or a no for."""
    asks = question.comment is not None and not question.review
    return (*question.transitions, ASKS) if asks else question.transitions


def is_sized(question: LlmQuestion) -> bool:
    """Whether the answer also says how much is wanted on the merge request."""
    return question.review or bool(set(question.transitions) & set(ON_MERGE_REQUEST))


def _comments(question: LlmQuestion) -> Sequence[int]:
    """The IDs of the comments that each get a size. In the request and in the answer, they're counted from 1."""
    return () if question.review else question.given.get("comments", ())  # a question from an older version has none


def request(question: LlmQuestion, definitions: Mapping[str, Definition]) -> str:
    """All that is open about a ticket at this moment, in one request."""
    parts = [(TEXTS / "decide.md").read_text(encoding="utf-8")]
    for name in names(question):
        one = _ASKS if name == ASKS else definitions[name]
        parts.append(
            f"## `{name}`\n\n- Yes when {one.applies}\n- No when {one.doesnt}\n"
            f"- An example of a yes: {one.example_applies}\n- An example of a no: {one.example_not}"
        )
    if is_sized(question):
        words = "\n".join(f'- `"{size}"`: {when}' for size, when in _SIZES.items())
        if _comments(question):
            words += (
                f'\n- `"{NO_CHANGE}"`: it wants no change. It only asks something, or praises, or that is in already.'
            )
            how_much = (
                "How much changes with what each comment on the merge request wants? Decide it for each one alone, by "
                "its number. Compare it with what the epic says and with the other comments. Each one gets a word"
            )
        else:
            how_much = (
                "How much changes with what is wanted on the merge request? Compare it with what the epic says. This "
                "one is a word"
            )
        parts.append(f"## `{SIZE}`\n\n{how_much}:\n\n{words}\n\nWhen you aren't sure, it isn't small.")
    parts.append("## What was said\n\nThe last thing counts most, since it can take back what came before.")
    given = question.given
    if given["question"]:
        parts.append(f"The question was:\n\n{block(given['question'])}")
    parts += [f"The owner said about the ticket:\n\n{block(text)}" for text in given["said"]]
    parts += [f"The {_who(one['from'])} replied:\n\n{block(one['text'])}" for one in given["replies"]]
    numbered = bool(_comments(question))
    for number, text in enumerate(given["merge_request"], 1):
        which = f", comment {number}" if numbered else ""
        parts.append(f"On the merge request{which}:\n\n{block(text)}")
    if small := given.get("small"):  # one that contradicts them isn't small
        said = "\n\n".join(map(block, small))
        parts.append(f"This is wanted there too, and will be changed. It's decided, so it gets no answer:\n\n{said}")
    if given["findings"]:
        found = "\n".join(f"- {' '.join(text.split())}" for text in given["findings"])
        parts.append(f"These findings are still open:\n\n{found}")
    if given.get("epic"):
        parts.append(f"## What the epic says\n\n{block(given['epic'])}")
    form: dict[str, bool | str | dict[str, str]] = dict.fromkeys(names(question), False)
    how = ["each with true for yes or false for no"] if form else []
    if numbered and is_sized(question):
        form[SIZE] = {str(number): UNCLEAR for number, _ in enumerate(_comments(question), 1)}
        how.append(f"`{SIZE}` with one of its four words for each comment")
    elif is_sized(question):
        form[SIZE] = UNCLEAR
        how.append(f"`{SIZE}` with one of its three words")
    parts.append(
        "## Your answer\n\nAnswer with nothing but a JSON object that has exactly these names, "
        f"{', and '.join(how)}:\n\n{json.dumps(form)}"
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


def read(text: str, question: LlmQuestion) -> Decided | None:
    """None: nobody can read it.

    A size that nobody can read is unclear, so you're asked, and nothing is changed or merged on a guess."""
    if not is_sized(question):
        said = answers(text, names(question))
        return None if said is None else Decided(said)
    there = object_in(text)
    if there is None:
        return Decided({}, UNCLEAR) if question.review else None
    size = there.pop(SIZE, None)
    said = answers(json.dumps(there), names(question))
    if said is None and not question.review:
        return None
    if question.review or not _comments(question):
        return Decided(said or {}, _size(size))
    each = cast(dict[str, object], size) if isinstance(size, dict) else {}
    sizes: dict[int, Size | None] = {}
    for number, comment in enumerate(_comments(question), 1):
        word = each.get(str(number))
        sizes[comment] = None if word == NO_CHANGE else _size(word)
    if not any(sizes.values()):  # when somebody wants a change all the same, nobody knows who
        sizes = dict.fromkeys(sizes, UNCLEAR)
    return Decided(said or {}, UNCLEAR, sizes)


def _size(said: object) -> Size:
    return said if isinstance(said, str) and said in _SIZES else UNCLEAR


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
