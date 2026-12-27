"""A model says who has to wake up for messages without a tag: what it's asked, and how its answer is read."""

import json
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from typing import cast

from swarm_cafe.chat.reading import Message, Place
from swarm_cafe.chat.team import HUMAN, Member, Team
from swarm_cafe.runner.commands import called
from swarm_cafe.runner.decide import TEXTS, block, object_in

EXAMPLES = TEXTS / "wake_examples.toml"
BEFORE = 5  # so many earlier messages of a thread come along


@dataclass(frozen=True)
class Asked:
    """A message, and what the model has to know to say who wakes up for it."""

    message: Message
    before: tuple[Message, ...]  # in the same thread
    candidates: tuple[Member, ...]  # without the author
    roles: Mapping[str, str] = field(default_factory=dict[str, str])  # of the employees, by their names


@dataclass(frozen=True)
class Example:
    where: str
    says: str  # who, and what
    wakes: str


@cache
def examples() -> tuple[Example, ...]:
    there = tomllib.loads(EXAMPLES.read_text(encoding="utf-8"))
    return tuple(Example(**one) for one in there["example"])


def gather(
    messages: Sequence[Message],
    followers: Callable[[Place], Sequence[Member]],
    all_of: Callable[[Place], Sequence[Message]],
    team: Team,
) -> list[Asked]:
    """`all_of`: the messages of a thread, the first one first. Each thread is only read once."""
    places = {message.place for message in messages}
    follow = {place: followers(place) for place in places}
    there = {place: all_of(place) for place in places}
    roles = {member.name: member.role for member in team.members}
    found: list[Asked] = []
    for one in messages:
        before = [message for message in there[one.place] if message.id < one.id][-BEFORE:]
        candidates = [member for member in follow[one.place] if member.name != one.author]
        found.append(Asked(one, tuple(before), tuple(candidates), roles))
    return found


def request(asked: Sequence[Asked]) -> str:
    """All that waits, in one request."""
    parts = [(TEXTS / "wake.md").read_text(encoding="utf-8")]
    lines = "\n".join(f"- In {one.where}, {one.says} wakes up: {one.wakes}" for one in examples())
    parts.append(f'# Examples\n\n"You" in them is the owner. They name roles, and your answer has the tags.\n\n{lines}')
    parts.append("# The new messages")
    places: dict[Place, list[Asked]] = {}
    for one in asked:
        places.setdefault(one.message.place, []).append(one)
    for place, there in places.items():
        parts += _thread(place, there)
    form = json.dumps({str(one.message.id): list[str]() for one in asked})
    parts.append(
        "## Your answer\n\nAnswer with nothing but a JSON object that has the number of each new message, with a list "
        "of the tags of those who have to wake up. The list is empty when it's nobody. This is its form, with nobody "
        f"in it yet:\n\n{form}"
    )
    return "\n\n".join(part.strip() for part in parts) + "\n"


def _thread(place: Place, asked: Sequence[Asked]) -> list[str]:
    where = f"Thread {place.thread} in #{place.channel}" if place.ticket is None else f"On ticket {place.ticket}"
    new = {one.message.id: one.message for one in asked}
    roles = {name: role for one in asked for name, role in one.roles.items()}
    can = dict.fromkeys(member for one in asked for member in one.candidates)
    who = "\n".join(f"- `{member.tag}`: {called(member.name, member.role)}" for member in can) or "- nobody"
    # what was written between two new ones counts as earlier too, such as a message with a tag
    before = {message.id: message for one in asked for message in one.before if message.id not in new}
    shown = new | {number: before[number] for number in sorted(before)[-BEFORE:]}
    parts = [f"## {where}\n\nWho can wake up, but for a message of their own:\n\n{who}"]
    for number, message in sorted(shown.items()):
        author = "the owner" if message.author == HUMAN else called(message.author, roles.get(message.author))
        parts.append(f"Message {number}{', new' if number in new else ''}, from {author}:\n\n{block(message.text)}")
    return parts


def answers(text: str, asked: Sequence[Asked]) -> dict[int, tuple[str, ...]] | None:
    """The names of those who have to wake up for each message. None: it isn't what was asked for, so nobody guesses."""
    found = object_in(text)
    if found is None or found.keys() != {str(one.message.id) for one in asked}:
        return None
    chosen: dict[int, tuple[str, ...]] = {}
    for one in asked:
        tags = found[str(one.message.id)]
        names: dict[object, str] = {member.tag: member.name for member in one.candidates}
        if not isinstance(tags, list):
            return None
        there = cast(list[object], tags)
        if not all(isinstance(tag, str) and tag in names for tag in there):
            return None
        chosen[one.message.id] = tuple(dict.fromkeys(names[tag] for tag in there))
    return chosen
