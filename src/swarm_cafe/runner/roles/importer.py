"""The agent that imports a project: it finds out how the project is checked and what it requires.

It hands that in, the swarm tries it, and it can correct it. Nothing else that it does leaves its container.
"""

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Protocol, cast

from swarm_cafe.runner import request
from swarm_cafe.runner.commands import Misused
from swarm_cafe.runner.roles import forms
from swarm_cafe.runner.roles.shared import only_file
from swarm_cafe.runner.talk import Command, Ending
from swarm_cafe.runner.tool import Reply
from swarm_cafe.settings import Tools
from swarm_cafe.workflow.order import in_words

CORRECTIONS = 5
IMPORTER = "importer"
KEYS = (
    *("check", "verify", "support", "tools", "silence_minutes"),
    *("requirements", "missing", "needs", "branch_prefix", "tests"),
)

TRY = "Use `swarm try <file>`."
FAILING = "Use `swarm failing <file>`, with the tests that fail."
NEEDS = 'Use `swarm needs "<what has to be installed, and from where>"`.'
GIVE_UP = 'Use `swarm give-up "<what you tried, and what is missing>"`.'
_PART = re.compile(r"[A-Za-z0-9_.-]+")
_DONE = Ending("handed_in", "it's imported")


@dataclass(frozen=True)
class Imported:
    """What it hands in, for the whole project."""

    check: str  # a script. Empty: all of its repositories have their own
    verify: str
    support: Mapping[str, str]  # files beside the two, by their names in `gates/support`
    tools: Tools
    silence: Mapping[str, timedelta]  # of each gate: how long it may print nothing
    requirements: str
    missing: tuple[str, ...]  # requirements that it couldn't find, as questions
    branch_prefix: str | None = None  # None: the usual one fits
    has_tests: bool = True
    needs: Mapping[str, tuple[str, ...]] = field(default_factory=dict[str, tuple[str, ...]])  # of each repository


@dataclass(frozen=True)
class Raw:
    """The same as it's in its file. What the tools and the times mean, the settings know."""

    check: str
    verify: str
    support: Mapping[str, str]
    requirements: str
    missing: tuple[str, ...]
    branch_prefix: str | None
    has_tests: bool
    gates: Mapping[str, Any] = field(default_factory=dict[str, Any])  # what is in `gates.yaml`
    needs: Mapping[str, tuple[str, ...]] = field(default_factory=dict[str, tuple[str, ...]])


@dataclass(frozen=True)
class Tried:
    """What came of the two gates."""

    ok: bool
    said: str  # for the agent
    failed: bool = False  # one of them has a result of its own, and that isn't a pass
    changed: bool = False  # one of them has changed files of the project, which neither may do


class Swarm(Protocol):
    """What the swarm does for it. It's called in threads that can wait."""

    def read(self, raw: Raw) -> Imported:
        """Raises `Refused` with all that is wrong."""
        ...

    def tried(self, given: Imported) -> Tried: ...

    def whole_suite(self) -> Tried | None:
        """Of what was tried last, when that never got so far. None: it did."""
        ...

    def look_through(self, *texts: str) -> None:
        """What the owner is told. Raises `Refused` when there is a secret in it."""
        ...


@dataclass(frozen=True)
class Last:
    """What was found before and not saved, since somebody changed the settings meanwhile."""

    file: str  # as it was handed in
    changed: Sequence[str]  # what else the gates have now. Empty: only the repositories were changed


@dataclass(frozen=True)
class About:
    """What it's told about the project."""

    project: str
    repositories: Mapping[str, bool]  # whether each is adopted
    folder: str
    requirements: str  # as they're known until now
    talked: Sequence[tuple[str, str]]  # who said what about imports before that failed
    gates: str | None = None  # the folder with those that the settings have. None: there are none
    last: Last | None = None
    needs: Mapping[str, Sequence[str]] = field(default_factory=dict[str, Sequence[str]])  # as far as it's known
    required: str = ""  # what GitHub says that the branches require before a merge. Empty: nobody can say


class Imports:
    """One session, and what came of it."""

    name = IMPORTER

    file: Callable[[str], str]  # what is in one that the current command names

    def __init__(self, about: About, swarm: Swarm):
        self._about = about
        self._swarm = swarm
        self._tries = 0
        self._last: Tried | None = None
        self._whole: Tried | None = None  # of the whole suite, when that only ran after what was tried last
        self._reminded = False
        self.ready: Imported | None = None  # what was tried last, when that counts
        self.failing: tuple[str, ...] = ()  # tests that already fail
        self.needs: str | None = None  # what has to be installed on the machine
        self.gave_up: str | None = None
        self._given: Imported | None = None
        self.commands: Mapping[str, Command] = {
            "try": self._try,
            "failing": self._failing,
            "needs": self._needs,
            "give-up": self._give_up,
        }

    def request(self) -> str:
        about = self._about
        kinds = {True: "which is adopted: it has its own gates", False: "which isn't adopted"}
        names = "\n".join(f"- `{name}`, {kinds[adopted]}" for name, adopted in about.repositories.items())
        parts = [
            (request.TEXTS / "import.md").read_text().strip(),
            f"# The project {about.project}",
            f"Its repositories are beside each other in `{about.folder}`, each in the folder with its name:\n\n{names}",
        ]
        if about.needs:
            what = "Hand in what still holds: people can have changed it."
            known = in_words(about.needs, about.repositories)
            parts.append(f"## What is known about what they need of each other\n\n{what}\n\n{known}")
        if about.requirements.strip():
            what = "Keep what still holds, also what you can't find: people have added to it."
            parts.append(f"## What is known about its requirements\n\n{what}\n\n{request.quoted(about.requirements)}")
        if about.required:
            what = "It belongs into the requirements too, with GitHub as its source."
            parts.append(f"## What GitHub requires\n\n{what}\n\n{request.quoted(about.required)}")
        if about.gates is not None:
            what = "Keep what still holds, also when you can't see why it's there: epics and people have changed them."
            parts.append(
                f"## How it's checked now\n\nIts gates, their support files and the tools in `gates.yaml` are in "
                f"`{about.gates}`. {what}"
            )
        if about.last is not None:
            changed = "\n".join(f"- `{name}`" for name in about.last.changed)
            what = (
                f"These files of its gates were changed:\n\n{changed}" if changed else "Its repositories were changed."
            )
            parts.append(
                f"## What was found before\n\n`{about.last.file}` was handed in before, but the settings were changed "
                f"while that was tried, so it wasn't saved. {what}\n\nStart from that file, bring these changes into "
                "it, and try it again."
            )
        if about.talked:
            said = "\n\n".join(
                f"{'The owner' if author == 'human' else 'The swarm'}:\n\n{request.quoted(text)}"
                for author, text in about.talked
            )
            parts.append(f"## What was said about it before\n\nIt was tried already, and that failed.\n\n{said}")
        return "\n\n".join(parts) + "\n"

    def again(self) -> str:
        return ""

    def stopped(self) -> Reply | Ending:
        if self.is_done:
            return _DONE
        if self._reminded:
            return Ending("failed", "it stopped without handing anything in, also after a reminder")
        self._reminded = True
        return Reply(
            True,
            "You stopped, but the import isn't done. Go on with `swarm try`. If you can't get the two gates to run, "
            "say with `swarm give-up` what you tried and what is missing. If you stop again without it, this has "
            "failed.",
        )

    # ---- its commands -----------------------------------------------------------------------------------------------

    def _try(self, words: list[str]) -> Reply:
        text = self.file(only_file(words, TRY))
        left = CORRECTIONS + 1 - self._tries
        if left <= 0:
            return Reply(False, f"Nothing is tried, since no corrections are left. {_LEFT}")
        given = self._swarm.read(raw(text))
        self._tries += 1
        self._given, self._last, self._whole = given, None, None
        self._last = tried = self._swarm.tried(given)
        if tried.ok:
            self.ready = given
            return Reply(True, f"{tried.said}\n\nThe project is imported. You're finished, so stop now.", ends=True)
        more = f"You can correct it {left - 1} more times." if left > 2 else "You can correct it once more."
        return Reply(False, f"{tried.said}\n\n{more if left > 1 else f'Now no corrections are left. {_LEFT}'}")

    def _failing(self, words: list[str]) -> Reply:
        tests = failing(self.file(only_file(words, FAILING)))
        self._swarm.look_through(*tests)
        if self._given is None or self._last is None or not (self._last.failed or self._last.changed):
            return Reply(False, "Nothing is handed in: nothing has failed yet in what you tried last. Try it first.")
        if self._last.changed:
            return Reply(False, _CHANGED)
        if whole := self._whole_suite("Hand in all tests that fail in one of the two with `swarm failing`"):
            return whole
        if self._whole is not None and self._whole.changed:
            return Reply(False, _CHANGED)
        self.ready, self.failing = self._given, tests
        return Reply(True, "Fixing them becomes the project's first epic. You're finished, so stop now.", ends=True)

    def _needs(self, words: list[str]) -> Reply:
        text = " ".join(words).strip()
        if not text:
            raise Misused(NEEDS)
        self._swarm.look_through(text)
        no = Reply(False, "Nothing is handed in: verify hasn't failed in what you tried last. Try it first.")
        if self._last is None or not self._last.failed:
            return no
        if whole := self._whole_suite("If the machine lacks something for it, say so again with `swarm needs`"):
            return whole
        if not (self._whole or self._last).failed:
            return no
        self.needs = text
        return Reply(True, "The owner is told what to install. You're finished, so stop now.", ends=True)

    def _give_up(self, words: list[str]) -> Reply:
        text = " ".join(words).strip()
        if not text:
            raise Misused(GIVE_UP)
        self._swarm.look_through(text)
        self.gave_up = text
        return Reply(True, "The owner is told. You're finished, so stop now.", ends=True)

    def _whole_suite(self, again: str) -> Reply | None:
        """Runs it when check failed before it. `again`: what to do then. None: it ran already."""
        whole = self._swarm.whole_suite()
        if whole is None:
            return None
        self._whole = whole
        return Reply(False, f"Check failed, so verify wasn't tried yet. Now it was.\n\n{whole.said}\n\n{again}.")

    @property
    def is_done(self) -> bool:
        return self.ready is not None or self.needs is not None or self.gave_up is not None


_LEFT = (
    "If tests fail that the project has, name them with `swarm failing`. If something is missing on the machine, use "
    "`swarm needs`. Otherwise say with `swarm give-up` what you tried and what is missing."
)

_CHANGED = (
    "Nothing is handed in: a gate changed files of the project in what you tried last, and neither may do that. Let it "
    "work on a copy, and try it again. If you can't, say so with `swarm give-up`."
)


# ---- its files ------------------------------------------------------------------------------------------------------


def raw(text: str) -> Raw:
    there = forms.File(text)
    top = there.group("", there.top, *KEYS)
    support = top.get("support", {})
    if not isinstance(support, dict):
        there.wrong("support", "isn't a group in braces, with the text of each file by its name")
        support = {}
    files = {
        name: there.words(f"support.{name}", one, empty=True) for name, one in cast(dict[str, object], support).items()
    }
    for name in files:
        if not all(_PART.fullmatch(part) and part.strip(".") for part in name.split("/")):
            there.wrong(f"support.{name}", "can't be the name of a file. Use letters, digits, and - _ . and /")
    silence = top.get("silence_minutes", {})
    if not isinstance(silence, dict) or cast(dict[str, object], silence).keys() - {"check", "verify"}:
        there.wrong("silence_minutes", 'isn\'t a group such as {"verify": 45}')
        silence = {}
    gates: dict[str, Any] = {
        name: {"silence_minutes": minutes} for name, minutes in cast(dict[str, object], silence).items()
    }
    needs = top.get("needs", {})
    if not isinstance(needs, dict):
        there.wrong("needs", 'isn\'t a group such as {"web": ["api"], "api": []}')
        needs = {}
    group = forms.Group("needs", cast(dict[str, Any], needs))
    others = {name: tuple(there.words(f"needs.{name}", one) for one in there.items(group, name)) for name in group}
    prefix = top.get("branch_prefix")
    found = Raw(
        check=there.text(top, "check", empty=True).strip(),
        verify=there.text(top, "verify", empty=True).strip(),
        support=files,
        requirements=there.text(top, "requirements").strip(),
        missing=tuple(there.texts(top, "missing")) if top.get("missing") else (),
        branch_prefix=None if prefix is None else there.words("branch_prefix", prefix),
        has_tests=top.get("tests", True) is not False,
        gates=gates | ({"tools": top["tools"]} if "tools" in top else {}),
        needs=others,
    )
    there.done()
    return found


def handed_in(found: Imported) -> str:
    """The file that `raw` reads, for whoever goes on with it."""
    given: dict[str, Any] = {
        "check": found.check,
        "verify": found.verify,
        "support": dict(found.support),
        "tools": {"base": found.tools.base, "setup": list(found.tools.setup), "caches": dict(found.tools.caches)},
        "silence_minutes": {gate: round(time.total_seconds() / 60) for gate, time in found.silence.items()},
        "requirements": found.requirements,
        "missing": list(found.missing),
        "tests": found.has_tests,
    }
    prefix = {} if found.branch_prefix is None else {"branch_prefix": found.branch_prefix}
    needs = {"needs": {name: list(others) for name, others in found.needs.items()}} if found.needs else {}
    return json.dumps(given | needs | prefix, indent=2, ensure_ascii=False) + "\n"


def failing(text: str) -> tuple[str, ...]:
    there = forms.File(text)
    found = there.texts(there.group("", there.top, "tests"), "tests")
    there.done()
    return tuple(found)
