"""The files that agents hand in: an epic with its stories, a plan, findings, and what replaces a task. All are JSON."""

import json
from collections.abc import Iterator, Mapping
from typing import Any, cast

from swarm_cafe.core.inputs import Problem, ReplaceTask, StoryText, TaskKind, TaskPlan, WriteEpic
from swarm_cafe.runner.commands import Refused
from swarm_cafe.workflow.types import CHANGE, MERGE, WAIT, WORK

KINDS: tuple[TaskKind, ...] = (WORK, MERGE, WAIT, CHANGE)


class Incomplete(Refused):
    """Everything that is wrong with a file, each with its place in it."""

    def __init__(self, problems: tuple[str, ...]):
        super().__init__(*problems)


def epic(text: str) -> WriteEpic:
    """A new one, or with `ticket` a new version of that one."""
    there = File(text)
    top = there.group("", there.top, "title", "text", "ticket", "stories")
    title, purpose = there.text(top, "title"), there.text(top, "text", empty=True)
    ticket = there.maybe_number(top, "ticket")
    stories = [
        StoryText(there.text(one, "title"), there.text(one, "text", empty=True), there.rules(one), _ticket(there, one))
        for one in there.groups(top, "stories", ("ticket", "title", "text", "rules"), needed=ticket is None)
    ]
    there.done()
    return WriteEpic(id="", title=title, text=purpose, stories=tuple(stories), ticket=ticket)


def plan(text: str) -> tuple[TaskPlan, ...]:
    there = File(text)
    tasks = there.tasks(there.group("", there.top, "tasks"), needed=True)
    there.done()
    return tasks


def findings(text: str) -> tuple[Problem, ...]:
    there = File(text)
    keys = ("what", "place", "fix", "ticket", "needs_plan")
    found = tuple(
        Problem(
            what=there.text(one, "what"),
            place=there.text(one, "place"),
            fix=there.text(one, "fix"),
            ticket=_ticket(there, one),
            needs_plan=there.flag(one, "needs_plan"),
        )
        for one in there.groups(there.group("", there.top, "findings"), "findings", keys, needed=True)
    )
    there.done()
    return found


def problems(text: str) -> tuple[Problem, ...]:
    """What the CI agent found. Its tests and the missing check are part of what a coder reads."""
    there = File(text)
    keys = ("what", "tests", "place", "fix", "check", "repository")
    found: list[Problem] = []
    for one in there.groups(there.group("", there.top, "problems"), "problems", keys, needed=True):
        what, tests = there.text(one, "what"), there.texts(one, "tests")
        place, fix, check = there.text(one, "place"), there.text(one, "fix"), there.text(one, "check")
        found.append(
            Problem(
                what=f"{what.rstrip(' .')}. These tests failed: {', '.join(tests)}",
                place=place,
                fix=f"{fix.rstrip(' .')}. A fast check that would have caught it: {check}",
                repository=there.text(one, "repository") if "repository" in one else None,
            )
        )
    there.done()
    return tuple(found)


def replacement(text: str) -> ReplaceTask:
    there = File(text)
    top = there.group("", there.top, "text", "tasks", "settled")
    why, tasks = there.text(top, "text"), there.tasks(top, needed=False)
    settled = there.numbered(top, "settled", "finding")
    by = {finding: there.number(f"settled.{finding}", task) for finding, task in settled.items()}
    there.done()
    return ReplaceTask(id="", ticket=0, text=why, tasks=tasks, settled=by)


def _ticket(there: File, group: Group) -> int | None:
    return there.maybe_number(group, "ticket")


class Group(dict[str, Any]):
    """A group in the file, with its place."""

    def __init__(self, place: str, values: Mapping[str, Any]):
        super().__init__(values)
        self.place = place

    def at(self, key: str) -> str:
        return f"{self.place}.{key}" if self.place else key


class File:
    """Reads on after a problem, so that all of them come at once. They're in the order of the file's keys."""

    def __init__(self, text: str):
        self.problems: list[str] = []
        try:
            self.top: object = json.loads(text)
        except json.JSONDecodeError as error:
            raise Incomplete((f"it isn't valid JSON, in line {error.lineno}: {error.msg}",)) from None
        except ValueError, RecursionError:
            raise Incomplete(("it isn't valid JSON",)) from None
        if not isinstance(self.top, dict):
            raise Incomplete(('it isn\'t a group in braces, such as {"title": "…"}',))

    def done(self) -> None:
        if self.problems:
            raise Incomplete(tuple(self.problems))

    def wrong(self, place: str, what: str) -> None:
        self.problems.append(f"{place}: {what}")

    def group(self, place: str, value: object, *keys: str) -> Group:
        if not isinstance(value, dict):
            self.wrong(place, "isn't a group in braces")
            return Group(place, {key: _WRONG for key in keys})
        there = Group(place, cast(dict[str, Any], value))
        for key in there:
            if key not in keys:
                self.wrong(there.at(key), f"there is no such key, only {', '.join(keys)}")
        return there

    def groups(self, there: Group, key: str, keys: tuple[str, ...], *, needed: bool) -> Iterator[Group]:
        place = there.at(key)
        given = self.items(there, key)
        if needed and key not in there:
            self.wrong(place, "is missing")
        elif needed and there[key] == []:
            self.wrong(place, "is empty")
        for at, one in enumerate(given):
            yield self.group(f"{place}[{at}]", one, *keys)

    def items(self, there: Group, key: str) -> list[object]:
        value = there.get(key, [])
        if isinstance(value, list):
            return cast(list[object], value)
        if value is not _WRONG:
            self.wrong(there.at(key), "isn't a list in brackets")
        return []

    def text(self, there: Group, key: str, *, empty: bool = False) -> str:
        if key not in there:
            self.wrong(there.at(key), "is missing")
            return ""
        return self.words(there.at(key), there[key], empty=empty)

    def words(self, place: str, value: object, *, empty: bool = False) -> str:
        if value is _WRONG:
            return ""
        if not isinstance(value, str):
            self.wrong(place, f"{value!r} isn't text")
            return ""
        if not empty and not value.strip():
            self.wrong(place, "is empty")
        return value

    def texts(self, there: Group, key: str) -> list[str]:
        """At least one."""
        if key not in there:
            self.wrong(there.at(key), "is missing")
        given = self.items(there, key)
        if there.get(key) == []:
            self.wrong(there.at(key), "is empty")
        return [self.words(f"{there.at(key)}[{at}]", one) for at, one in enumerate(given)]

    def number(self, place: str, value: object) -> int:
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        self.wrong(place, f"{value!r} isn't a whole number")
        return 0

    def maybe_number(self, there: Group, key: str) -> int | None:
        value = there.get(key)
        return None if value is None or value is _WRONG else self.number(there.at(key), value)

    def numbers(self, there: Group, key: str) -> tuple[int, ...]:
        return tuple(self.number(f"{there.at(key)}[{at}]", one) for at, one in enumerate(self.items(there, key)))

    def flag(self, there: Group, key: str) -> bool:
        value = there.get(key, False)
        if not isinstance(value, bool) and value is not _WRONG:
            self.wrong(there.at(key), "isn't true or false")
        return value is True

    def numbered(self, there: Group, key: str, what: str) -> dict[int, object]:
        """A group whose keys are numbers of something. JSON has them as text."""
        value = there.get(key, {})
        if value is _WRONG:
            return {}
        if not isinstance(value, dict):
            self.wrong(there.at(key), "isn't a group in braces")
            return {}
        given = cast(dict[str, object], value)
        for name in given:
            if not (name.isascii() and name.isdecimal()):
                self.wrong(there.at(key), f"{name!r} isn't the number of a {what}")
        return {int(name): one for name, one in given.items() if name.isascii() and name.isdecimal()}

    def rules(self, there: Group) -> dict[int, str]:
        place = there.at("rules")
        if "rules" not in there:
            self.wrong(place, "is missing")
        elif there["rules"] == {}:
            self.wrong(place, "is empty")
        given = self.numbered(there, "rules", "rule")
        rules = {number: self.words(f"{place}.{number}", text) for number, text in given.items()}
        if 0 in rules:
            self.wrong(f"{place}.0", "a rule's number is 1 or more")
        return rules

    def kind(self, there: Group) -> TaskKind:
        value = there.get("kind", WORK)
        if value in KINDS:
            return value
        if value is not _WRONG:
            self.wrong(there.at("kind"), f"{value!r} is no kind of task. It's one of {', '.join(KINDS)}")
        return WORK

    def tasks(self, there: Group, *, needed: bool) -> tuple[TaskPlan, ...]:
        keys = (
            "title",
            "text",
            "covers",
            "fixes",
            "builds_on",
            "after",
            "requires_ci",
            "repository",
            "kind",
            "command",
        )
        return tuple(
            TaskPlan(
                title=self.text(one, "title"),
                text=self.text(one, "text", empty=True),
                covers=self.numbers(one, "covers"),
                fixes=self.numbers(one, "fixes"),
                builds_on=self.numbers(one, "builds_on"),
                after=self.numbers(one, "after"),
                requires_ci=self.flag(one, "requires_ci"),
                repository=self.words(one.at("repository"), one.get("repository", ""), empty=True),
                kind=self.kind(one),
                command=self.text(one, "command") if "command" in one else None,
            )
            for one in self.groups(there, "tasks", keys, needed=needed)
        )


_WRONG = object()  # what has been said already
