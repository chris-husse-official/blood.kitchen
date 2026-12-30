"""The files that agents hand in. What is wrong with one is all said at once, with its place."""

import json
from collections.abc import Callable
from typing import Any

import pytest

from swarm_cafe.core.inputs import Problem, StoryText, TaskPlan
from swarm_cafe.runner.roles import forms

EPIC = {
    "title": "Carts",
    "text": "What it's for",
    "stories": [
        {"title": "An empty cart", "text": "What it does", "rules": {"1": "It can be empty", "3": "It says so"}},
        {"ticket": 7, "title": "A full cart", "text": "", "rules": {"1": "It has a limit"}},
    ],
}
PLAN = {
    "tasks": [
        {"title": "Store it", "text": "How", "covers": [1, 2]},
        {
            "title": "Show it",
            "text": "How",
            "covers": [3],
            "fixes": [12],
            "builds_on": [5],
            "after": [0],
            "requires_ci": True,
        },
    ]
}
FINDINGS = {
    "findings": [
        {"what": "It has no colour", "place": "a.txt:3", "fix": "Give it one"},
        {"what": "The plan is wrong", "place": "the plan", "fix": "Plan it again", "ticket": 7, "needs_plan": True},
    ]
}
REPLACEMENT = {"text": "It was too big", "tasks": PLAN["tasks"][:1], "settled": {"12": 5}}


def test_an_epic():
    there = forms.epic(json.dumps(EPIC))
    assert (there.title, there.text, there.ticket) == ("Carts", "What it's for", None)
    assert there.stories == (
        StoryText("An empty cart", "What it does", {1: "It can be empty", 3: "It says so"}),
        StoryText("A full cart", "", {1: "It has a limit"}, 7),
    )
    assert forms.epic('{"ticket": 6, "title": "Carts", "text": "Only this changes"}').ticket == 6


def test_a_plan():
    first, second = forms.plan(json.dumps(PLAN))
    assert first == TaskPlan("Store it", "How", (1, 2))
    assert second == TaskPlan("Show it", "How", (3,), (12,), (5,), (0,), requires_ci=True)


def test_a_plan_for_a_release():
    tasks: list[dict[str, object]] = [
        {"title": "Merge", "text": "", "kind": "merge", "repository": "api"},
        {"title": "There", "text": "In the registry", "kind": "wait", "command": "curl x", "after": [0]},
    ]
    assert forms.plan(json.dumps({"tasks": tasks})) == (
        TaskPlan("Merge", "", repository="api", kind="merge"),
        TaskPlan("There", "In the registry", after=(0,), kind="wait", command="curl x"),
    )


@pytest.mark.parametrize(
    ("values", "says"),
    [
        ({"kind": "deploy"}, "tasks[0].kind: 'deploy' is no kind of task. It's one of work, merge, wait, change"),
        ({"kind": ["merge"]}, "tasks[0].kind: ['merge'] is no kind of task"),
        ({"repository": 3}, "tasks[0].repository: 3 isn't text"),
        ({"command": ""}, "tasks[0].command: is empty"),
    ],
)
def test_a_wrong_plan_for_a_release(values: dict[str, object], says: str):
    with pytest.raises(forms.Incomplete) as incomplete:
        forms.plan(json.dumps({"tasks": [{"title": "Do", "text": ""} | values]}))
    (problem,) = incomplete.value.problems
    assert problem.startswith(says)


def test_findings():
    assert forms.findings(json.dumps(FINDINGS)) == (
        Problem("It has no colour", "a.txt:3", "Give it one"),
        Problem("The plan is wrong", "the plan", "Plan it again", 7, needs_plan=True),
    )


def test_a_replacement():
    there = forms.replacement(json.dumps(REPLACEMENT))
    assert (there.text, there.tasks, there.settled) == (
        "It was too big",
        (TaskPlan("Store it", "How", (1, 2)),),
        {12: 5},
    )


@pytest.mark.parametrize(
    ("read", "wrong", "problems"),
    [
        (
            forms.epic,
            {"title": "Carts", "text": 3, "stories": [EPIC["stories"][0], {"title": "", "text": "x"}]},
            ("text: 3 isn't text", "stories[1].title: is empty", "stories[1].rules: is missing"),
        ),
        (
            forms.epic,
            {
                "title": "Carts",
                "text": "",
                "stories": [{"title": "x", "text": "", "rules": {"one": "a", "2": " ", "0": "b"}}, 5],
            },
            (
                "stories[0].rules: 'one' isn't the number of a rule",
                "stories[0].rules.2: is empty",
                "stories[0].rules.0: a rule's number is 1 or more",
                "stories[1]: isn't a group in braces",
            ),
        ),
        (
            forms.plan,
            {"tasks": [{"title": "x", "cover": [1], "covers": ["1"], "after": 1}]},
            (
                "tasks[0].cover: there is no such key, only title, text, covers, fixes, builds_on, after, "
                "requires_ci, repository, kind, command",
                "tasks[0].text: is missing",
                "tasks[0].covers[0]: '1' isn't a whole number",
                "tasks[0].after: isn't a list in brackets",
            ),
        ),
        (
            forms.findings,
            {"findings": [{"what": "x", "ticket": "7"}]},
            (
                "findings[0].place: is missing",
                "findings[0].fix: is missing",
                "findings[0].ticket: '7' isn't a whole number",
            ),
        ),
        (
            forms.replacement,
            {"tasks": [{"title": "x", "text": "", "requires_ci": 1}], "settled": {"12": "five"}},
            (
                "text: is missing",
                "tasks[0].requires_ci: isn't true or false",
                "settled.12: 'five' isn't a whole number",
            ),
        ),
    ],
)
def test_everything_wrong_is_named_at_once(read: Callable[[str], object], wrong: Any, problems: tuple[str, ...]):
    with pytest.raises(forms.Incomplete) as incomplete:
        read(json.dumps(wrong))
    assert incomplete.value.problems == problems


def test_what_is_wrong_is_given_as_one_tuple():
    assert forms.Incomplete(("a: is missing", "b: is empty")).problems == ("a: is missing", "b: is empty")


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ('{\n"tasks": [\n}', "it isn't valid JSON, in line 3: "),
        ("[]", "it isn't a group in braces"),
        ("{}", "tasks: is missing"),
        ('{"tasks": []}', "tasks: is empty"),
        ("[" * 100_000, "it isn't valid JSON"),
    ],
)
def test_a_file_that_is_no_plan(text: str, says: str):
    with pytest.raises(forms.Incomplete) as incomplete:
        forms.plan(text)
    (problem,) = incomplete.value.problems
    assert problem.startswith(says)


def test_a_new_epic_needs_stories():
    with pytest.raises(forms.Incomplete) as incomplete:
        forms.epic('{"title": "Carts", "text": "What it\'s for"}')
    assert incomplete.value.problems == ("stories: is missing",)
