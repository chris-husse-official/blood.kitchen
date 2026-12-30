"""The instructions of the roles: what they say about commands and files is what the swarm takes."""

import json
import re
from collections.abc import Callable
from pathlib import Path

import pytest

from swarm_cafe.providers import REAL
from swarm_cafe.runner.commands import ASKED, CHAT, EVERYONE, OWN
from swarm_cafe.runner.request import TEXTS
from swarm_cafe.runner.roles import forms
from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD, PRODUCT_MANAGER, QA_LEAD
from tests.support.stories import LEAVES_OUT

ROLES = tuple(OWN)
# What each kind of file is read with, and the keys that an example of it has somewhere
FORMS: dict[str, tuple[Callable[[str], object], set[str]]] = {
    "epic": (forms.epic, {"ticket", "title", "text", "stories", "rules"}),
    "plan": (forms.plan, {"tasks", "title", "text", "covers", "fixes", "builds_on", "after", "requires_ci"}),
    "release": (forms.plan, {"tasks", "title", "text", "kind", "repository", "command", "after"}),
    "replacement": (forms.replacement, {"text", "tasks", "settled", "title", "covers"}),
    "findings": (forms.findings, {"findings", "what", "place", "fix"}),
    "problems": (forms.problems, {"problems", "what", "tests", "place", "fix", "check"}),
}
# What each role hands in, with the keys that are only for it
HANDS_IN = {
    PRODUCT_MANAGER: {"epic": set[str](), "findings": {"ticket"}},
    DEV_LEAD: {"plan": set[str](), "release": set[str](), "replacement": set[str](), "findings": set[str]()},
    CODER: {},
    QA_LEAD: {"findings": {"needs_plan"}},
    CI_AGENT: {"problems": set[str]()},
}


def text_of(role: str) -> str:
    return (TEXTS / f"{role}.md").read_text(encoding="utf-8")


def examples(role: str) -> list[str]:
    """The indented blocks of its text that are JSON."""
    blocks = re.findall(r"(?:^    .*\n?)+", text_of(role), re.MULTILINE)
    return [block for block in blocks if block.lstrip().startswith("{")]


def kind_of(example: str) -> str:
    there = json.loads(example)
    if "tasks" in there:
        if "text" in there:
            return "replacement"
        return "release" if any("kind" in task for task in there["tasks"]) else "plan"
    return next(name for name in ("stories", "findings", "problems") if name in there).replace("stories", "epic")


def keys(value: object) -> set[str]:
    """All that are in it. The numbers of rules and findings are none."""
    if isinstance(value, dict):
        return {key for key in value if not key.isdecimal()} | set[str]().union(*map(keys, value.values()))
    return set[str]().union(*map(keys, value)) if isinstance(value, list) else set()


@pytest.mark.parametrize("role", ROLES)
def test_a_text_has_the_commands_of_its_role_and_no_others(role: str):
    # nobody asks the CI agent anything, and a coder who is asked something isn't given this text
    never = {"answer", "pass"} if role == CODER or role not in ASKED else set[str]()
    said = set(re.findall(r"`swarm ([\w-]+)", text_of(role)))
    assert said == {*EVERYONE, *OWN[role]} - never


def test_the_texts_about_the_chat_have_its_commands():
    """Every request has the first one, and that of a session the other one too."""
    assert set(re.findall(r"`swarm ([\w-]+)", text_of("talk"))) == set(CHAT)
    assert set(re.findall(r"`swarm ([\w-]+)", text_of("chat"))) == {"ticket", "note"}


@pytest.mark.parametrize("role", ROLES)
def test_a_text_has_a_complete_example_of_each_file(role: str):
    found = {kind_of(example): example for example in examples(role)}
    assert found.keys() == HANDS_IN[role].keys() and len(found) == len(examples(role))
    for kind, more in HANDS_IN[role].items():
        read, needed = FORMS[kind]
        read(found[kind])  # it raises what is wrong
        assert needed | more <= keys(json.loads(found[kind])), kind


@pytest.mark.parametrize("role", ROLES)
def test_a_text_says_what_its_role_relies_on(role: str):
    assert len(re.findall(r"^(?:- )?You can rely on this: \w", text_of(role), re.MULTILINE)) == 1


@pytest.mark.parametrize("role", [role for role in ROLES if role != PRODUCT_MANAGER])
def test_a_text_says_where_the_gates_are(role: str):
    """With one repository they are beside its folder, where everything else belongs to others."""
    said = " ".join(text_of(role).split())
    assert "The folders beside it belong to others, except for `../gates`:" in said


def test_the_stories_of_the_example_say_what_they_leave_out():
    """A real model writes its own like them."""
    [epic] = [example for example in examples(PRODUCT_MANAGER) if kind_of(example) == "epic"]
    for story in json.loads(epic)["stories"]:
        assert LEAVES_OUT.search(story["text"]), story["text"]


@pytest.mark.parametrize(
    "text",
    [
        "People get a part off the total. It doesn't include discounts on single items.",
        "People get a part off the total. This does not cover single items.",
        "It doesn\u2019t include discounts on single items.",
        "Discounts on single items aren't included.",
        "Not included: discounts on single items.",
        "Discounts on single items are not part of this story.",
        "A discount on one item isn't a part of it.",
        "It isn't about discounts on single items.",
        "This story leaves out discounts on single items.",
        "Discounts on single items are left out.",
        "It excludes discounts on single items.",
        "Discounts on single items are out of scope.",
    ],
)
def test_a_story_that_says_what_it_leaves_out(text: str):
    assert LEAVES_OUT.search(text)


@pytest.mark.parametrize(
    "text",
    [
        "People get a part off the total.",
        "Only whole numbers from 0 to 100 are fine, everything else is refused with a message.",
        "A discount that isn't a whole number is refused, and no total is printed.",
        "The command never prints a total below 0, not even with a discount of 100.",
        "Without a discount, the total doesn't change.",
        "People see how many items are in the cart, including those that are there twice.",
    ],
)
def test_a_story_that_doesnt_say_what_it_leaves_out(text: str):
    assert not LEAVES_OUT.search(text)


@pytest.mark.parametrize("file", sorted(TEXTS.iterdir()), ids=lambda file: file.name)
def test_no_text_names_a_model_or_how_the_swarm_is_built(file: Path):
    text = file.read_text(encoding="utf-8")
    models = "|".join(model for provider in REAL.values() for model in provider.models)
    assert re.findall(rf"\b({models})\b", text, re.IGNORECASE) == []
    assert re.findall(r"\bsrc/|\bswarm_cafe\b", text) == []
    assert re.findall(r"\bstep \d|\bbuild order\b", text, re.IGNORECASE) == []
