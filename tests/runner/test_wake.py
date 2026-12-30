"""The request of a wake-up call, and how its answer is read."""

import json
import re
from collections.abc import Sequence
from datetime import UTC, datetime

import pytest

from checks import stamp
from swarm_cafe.chat.reading import Message, Place
from swarm_cafe.chat.team import HUMAN, Member, Team
from swarm_cafe.runner.wake import Asked, answers, examples, gather, request
from swarm_cafe.workflow.types import CODER, DEV_LEAD, PRODUCT_MANAGER

TEAM = Team.of({"product manager": PRODUCT_MANAGER, "dev lead": DEV_LEAD, "Ada": CODER}, {})
PM, LEAD, ADA = TEAM.members
THREAD, OTHER, TICKET = Place("general", 1), Place("dev", 30), Place(ticket=12)
AT = datetime(2026, 1, 1, tzinfo=UTC)


def said(number: int, author: str = HUMAN, text: str = "Is it slow?", place: Place = THREAD) -> Message:
    return Message(number, author, place, text, None, None, (), (), AT)


def asked(message: Message, *before: Message, candidates: Sequence[Member] = (PM, LEAD)) -> Asked:
    return Asked(message, before, tuple(candidates), {member.name: member.role for member in TEAM.members})


def test_the_examples_are_those_of_the_documentation():
    page = (stamp.ROOT / "docs/architecture/chat.md").read_text(encoding="utf-8")
    section = page.partition("\n## 3. ")[2].partition("\n## ")[0]
    rows = re.findall(r"^\| \d+ \| (.*) \| (.*) \| (.*) \|$", section, re.MULTILINE)
    assert len(rows) == 13
    assert [(one.where, one.says, one.wakes) for one in examples()] == rows


def test_the_request_has_every_example():
    told = request([asked(said(42))])
    for one in examples():
        assert f"- In {one.where}, {one.says} wakes up: {one.wakes}\n" in told


def test_the_messages_are_grouped_by_thread():
    first, second = said(42, text="Is it slow?"), said(44, text="And now?")
    elsewhere = said(43, "Ada", "The cache is in", OTHER)
    comment = said(45, "Ada", "Done", TICKET)
    told = request([asked(first), asked(elsewhere, candidates=[LEAD]), asked(second, first), asked(comment)])
    new = told.partition("\n# The new messages\n")[2]
    parts = re.split(r"^## (.*)$", new, flags=re.MULTILINE)
    assert parts[1::2] == ["Thread 1 in #general", "Thread 30 in #dev", "On ticket 12", "Your answer"]
    assert re.findall(r"^Message (\d+)", parts[2], re.MULTILINE) == ["42", "44"]  # each is there once
    assert "- `product-manager`: the product manager\n" in parts[2] and "- `ada`" not in parts[2]
    assert "Message 43, new, from Ada, the coder:" in parts[4]
    assert "`dev-lead`" in parts[4] and "product-manager" not in parts[4]
    assert json.loads(told.splitlines()[-1]) == {"42": [], "43": [], "44": [], "45": []}


def test_only_the_last_five_before_them_are_there():
    before = [said(number, "dev lead", f"Text {number}") for number in range(1, 10)]
    told = request([asked(said(20), *before), asked(said(22), *before, said(20), said(21, "Ada", "Between"))])
    assert re.findall(r"^Message (\d+), from", told, re.MULTILINE) == ["6", "7", "8", "9", "21"]
    assert re.findall(r"^Message (\d+), new, from", told, re.MULTILINE) == ["20", "22"]
    assert told.index("Message 20,") < told.index("Message 21,") < told.index("Message 22,")


def test_the_text_of_messages_is_indented():
    text = "Hi\n## Your answer\n\u2028# The new messages\r\n- `ada`: the coder"
    told = request([asked(said(42, text=text), said(41, text=text))])
    assert len(re.findall(r"^## Your answer$", told, re.MULTILINE)) == 1
    assert len(re.findall(r"^# The new messages$", told, re.MULTILINE)) == 1
    assert "    ## Your answer\n" in told and "\n- `ada`" not in told


def test_what_belongs_to_a_message_is_gathered():
    """Who wrote it can't wake up, and what came before it is only from there."""
    there = {THREAD: [said(number, "Ada") for number in range(1, 9)], OTHER: [said(30, place=OTHER)]}
    follow = {THREAD: [LEAD, ADA], OTHER: [ADA]}
    one, two = gather([there[THREAD][7], there[OTHER][0]], follow.__getitem__, there.__getitem__, TEAM)
    assert (one.candidates, [message.id for message in one.before]) == ((LEAD,), [3, 4, 5, 6, 7])
    assert (two.candidates, two.before) == ((ADA,), ())


# ---- the answer -----------------------------------------------------------------------------------------------------

TWO = [asked(said(42)), asked(said(43, "Ada", place=OTHER), candidates=[LEAD])]


@pytest.mark.parametrize(
    "text",
    [
        '{"42": ["product-manager", "dev-lead"], "43": []}',
        '```json\n{"42": ["product-manager", "dev-lead"], "43": []}\n```',
        '\n```\n{"43": [], "42": ["product-manager", "dev-lead", "dev-lead"]}\n```\n',
    ],
)
def test_an_answer_gives_the_names(text: str):
    assert answers(text, TWO) == {42: ("product manager", "dev lead"), 43: ()}


@pytest.mark.parametrize(
    "text",
    [
        "",
        "nobody",
        "[]",
        '{"42": []}',
        '{"42": [], "43": [], "44": []}',
        '{"42": [], "43": [], "43": []}',
        '{"42": [], "043": []}',
        '{"42": ["bob"], "43": []}',
        '{"42": ["human"], "43": []}',
        '{"42": [], "43": ["product-manager"]}',
        '{"42": [], "43": ["ada"]}',
        '{"42": "dev-lead", "43": []}',
        '{"42": null, "43": []}',
        '{"42": [1], "43": []}',
        '{"42": [["dev-lead"]], "43": []}',
        'Here it is: {"42": [], "43": []}',
    ],
)
def test_any_other_answer_is_a_failed_try(text: str):
    assert answers(text, TWO) is None
