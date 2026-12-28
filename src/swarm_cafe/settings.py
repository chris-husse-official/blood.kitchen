"""The settings of a namespace: one YAML file, read once at the start."""

import os
import posixpath
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Literal, cast
from urllib.parse import urlsplit

import yaml

from swarm_cafe.chat.team import GENERAL, HUMAN, INSTRUCTIONS, MANAGER, Team, can_be_tagged, tag_of
from swarm_cafe.repo.central import is_address
from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD, ENGINEERING_MANAGER, PRODUCT_MANAGER, QA_LEAD

if TYPE_CHECKING:
    from swarm_cafe.providers import Provider

DEFAULT = """\
project: null                    # the path of a folder with a Git repository
main_branch: main
branch_prefix: swarm/
protected: []                    # globs, such as docs/design/**
approval: none                   # or: owner. You approve every merge. Or: merge_request, your colleagues do on GitHub
merge: rebase                    # or: commit, which adds a merge commit
transitions: sonnet low          # the default provider's model that decides yes-or-no questions

default_provider: claude
providers:
  claude:
    difficulties:                # any names; an employee's difficulty is looked up here
      high: fable high
      medium: opus high
      low: sonnet medium

employees:                       # at least one for each role
  - name: product manager
    role: product_manager
    difficulty: high             # or: provider: claude, model: opus xhigh
    personality: ""              # any text
  - name: dev lead
    role: dev_lead
    difficulty: high
  - name: coder
    role: coder
    difficulty: medium
  - name: QA lead
    role: qa_lead
    difficulty: high
  - name: CI agent
    role: ci_agent
    difficulty: medium

channels:                        # everyone is in #general
  product: [product manager]
  dev: [dev lead, coder, QA lead, CI agent]

limits:
  coders: 2                      # at once
  coder_minutes: 60
  answer_minutes: 15             # answers and reviews
  plan_minutes: 30               # plans, and starting an epic
  ci_minutes: 180                # what the CI agent does for an epic
  thread_messages: 50            # between employees without a word from you

gates:
  check:
    command: just check
    slots: 1                     # on this machine, over all swarms
    silence_minutes: 10
  verify:
    command: null                # the whole suite. Has to be set
    slots: 1
    silence_minutes: 30
    where: machine               # or: project. Then it only runs in the project's CI on GitHub, where main requires it

tools:
  base: debian:trixie-slim       # a Debian or Ubuntu image with the project's tools
  setup: []                      # shell lines, run as root when the image is built
  caches: {}                     # variable: name, such as CARGO_HOME: cargo. Or a fixed path: name, such as /nix: nix
"""

ROLES = (PRODUCT_MANAGER, DEV_LEAD, CODER, QA_LEAD, CI_AGENT, ENGINEERING_MANAGER)
NEEDED = (PRODUCT_MANAGER, DEV_LEAD, CODER, QA_LEAD, CI_AGENT)  # without one of these, no epic gets to its end
YEAR = 365 * 24 * 60  # in minutes, the longest time that can be set

GONE = ("name_servers",)  # settings of versions before. A file that still has one is read as if it hadn't

# what a container needs for itself, so no package folder is mounted over it or in it
_SYSTEM = (
    *(
        "/bin",
        "/boot",
        "/dev",
        "/etc",
        "/lib",
        "/lib32",
        "/lib64",
        "/libx32",
        "/proc",
        "/root",
        "/sbin",
        "/sys",
        "/usr",
    ),
    *("/home/agent", "/opt/swarm", "/run", "/tmp", "/var"),
)

_FOLDER = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*")
_CHANNEL = re.compile(r"[a-z][a-z0-9-]*")
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_BRANCH = re.compile(r"(?!HEAD$|.*(\.\.|//|/\.|\.lock(/|$)))[A-Za-z0-9_]([A-Za-z0-9._/-]*[A-Za-z0-9_-])?")
_PERSON = re.compile(r"[^<>\x00-\x1f\x7f]*[^<>\s\x00-\x1f\x7f][^<>\x00-\x1f\x7f]*")  # Git's authors have no < and >
_SECRET = re.compile(r"//.*@", re.DOTALL)  # in an address; rather too much of it than too little


class Wrong(Exception):
    """Everything that is wrong with the file, each with its place in it. A password in an address is hidden."""

    def __init__(self, *problems: str):
        problems = tuple(_SECRET.sub("//***@", problem) for problem in problems)
        super().__init__("\n".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Model:
    provider: str
    name: str
    effort: str | None  # None: the provider's own default


@dataclass(frozen=True)
class Employee:
    name: str
    role: str
    model: Model
    personality: str = ""  # any text


@dataclass(frozen=True)
class Gate:
    command: str | None  # None: it still has to be set, which only `verify` allows
    slots: int
    silence: timedelta  # how long it may print nothing
    where: Literal["container", "machine", "project"] = "container"  # project: in its own CI


@dataclass(frozen=True)
class Limits:
    coders: int
    coder: timedelta
    answer: timedelta  # also for reviews
    plan: timedelta  # also for starting an epic
    ci: timedelta


@dataclass(frozen=True)
class Tools:
    base: str
    setup: tuple[str, ...]
    caches: Mapping[str, str]  # an environment variable or a path in the container, and the name of the folder there


@dataclass(frozen=True)
class Settings:
    project: str | None
    main_branch: str
    branch_prefix: str
    protected: tuple[str, ...]
    approval: Literal["none", "owner", "merge_request"]  # of the epics that are created from now on
    merge: Literal["rebase", "commit"]  # how an epic gets into main
    transitions: Model  # decides yes-or-no questions
    employees: tuple[Employee, ...]
    team: Team  # the same employees, as the chat knows them
    limits: Limits
    gates: Mapping[str, Gate]
    tools: Tools

    def missing_roles(self) -> list[str]:
        """Those that an epic needs and nobody has."""
        there = {employee.role for employee in self.employees}
        return [role for role in NEEDED if role not in there]


def read(text: str, providers: Mapping[str, Provider], swarm: Path | None = None) -> Settings:
    """What the file leaves out has its default. Raises `Wrong`.

    `swarm`: the folder of all namespaces. The worktrees are in it, so no package folder may hide it in a container.
    """
    reader = _Reader(providers, swarm)
    settings = reader.settings(_parsed(text))
    if reader.problems:
        raise Wrong(*reader.problems)
    return settings


def _parsed(text: str) -> object:
    """The parser's own message would show the line, which can have a password in it."""
    try:
        return yaml.safe_load(text)
    except yaml.MarkedYAMLError as error:
        where = "" if error.problem_mark is None else f" in line {error.problem_mark.line + 1}"
        raise Wrong(f"the file isn't valid YAML{where}: {error.problem}") from None
    except yaml.YAMLError, ValueError:
        raise Wrong("the file isn't valid YAML: it has a character or a value that can't be read") from None


_DEFAULTS: dict[str, Any] = yaml.safe_load(DEFAULT)


class _Reader:
    """Reads on after a problem, so that all of them come at once."""

    def __init__(self, providers: Mapping[str, Provider], swarm: Path | None):
        self.providers = providers
        self.swarm = swarm
        self.problems: list[str] = []
        self.names: list[str] = []  # of all employees, also of those with something wrong

    def settings(self, given: object) -> Settings:
        if given is not None and not isinstance(given, dict):
            raise Wrong("the file isn't a group of settings, such as `main_branch: main`")
        known = {name: value for name, value in cast(dict[object, object], given or {}).items() if name not in GONE}
        there = self.group("", known, _DEFAULTS)
        limits = self.group("limits", there["limits"], _DEFAULTS["limits"])
        tools = self.group("tools", there["tools"], _DEFAULTS["tools"])
        employees = self.employees(there)
        return Settings(
            project=self.project(there["project"]),
            main_branch=self.branch("main_branch", there["main_branch"], "", "be the name of a branch"),
            branch_prefix=self.branch("branch_prefix", there["branch_prefix"], "epic-1", "begin the name of a branch"),
            protected=self.texts("protected", there["protected"]),
            approval=self.approval(there["approval"], there["project"]),
            merge=self.merge(there["merge"]),
            transitions=self.transitions(there, isinstance(given, dict) and "transitions" in given),
            employees=employees,
            team=Team.of(
                {employee.name: employee.role for employee in employees},
                self.channels(there["channels"]),
                self.number("limits.thread_messages", limits["thread_messages"]),
            ),
            limits=Limits(
                coders=self.number("limits.coders", limits["coders"]),
                coder=self.minutes("limits.coder_minutes", limits["coder_minutes"]),
                answer=self.minutes("limits.answer_minutes", limits["answer_minutes"]),
                plan=self.minutes("limits.plan_minutes", limits["plan_minutes"]),
                ci=self.minutes("limits.ci_minutes", limits["ci_minutes"]),
            ),
            gates=self.gates(there["gates"], there["project"]),
            tools=Tools(
                base=self.text("tools.base", tools["base"]),
                setup=self.texts("tools.setup", tools["setup"]),
                caches=self.caches(tools["caches"]),
            ),
        )

    # ---- the parts --------------------------------------------------------------------------------------------------

    def project(self, value: object) -> str | None:
        """What was given is never repeated, since it can have a password in it."""
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            self.wrong("project", "isn't a path or an address of a Git repository")
            return None
        try:
            address = urlsplit(value)
            secret = address.password is not None or address.scheme in ("http", "https") and "@" in address.netloc
        except ValueError:
            self.wrong("project", "isn't a path or an address of a Git repository")
            return None
        if secret:
            self.wrong(
                "project", "the address of the project has a password in it, which agents could read. Leave it out"
            )
        return os.path.expanduser(value)

    def approval(self, value: object, project: object) -> Literal["none", "owner", "merge_request"]:
        if value == "owner":
            return "owner"
        if value == "merge_request":
            if isinstance(project, str) and is_address(project):
                return "merge_request"
            why = "is for a project on GitHub, and nobody can approve anything in a folder"
            self.wrong("approval", f"'merge_request' {why}. Set it to owner, and you approve every merge")
        elif value != "none":
            self.choice("approval", value, ("none", "owner", "merge_request"))
        return "none"

    def merge(self, value: object) -> Literal["rebase", "commit"]:
        if value == "commit":
            return "commit"
        if value != "rebase":
            self.choice("merge", value, ("rebase", "commit"))
        return "rebase"

    def choice(self, place: str, value: object, there: tuple[str, ...]) -> None:
        """Says what's wrong with a value that is none of `there`."""
        text = self.text(place, value)
        if text and text not in there:
            self.wrong(place, f"there is no {text!r}, {_only(there)}")

    def transitions(self, there: Mapping[str, Any], given: bool) -> Model:
        """The default file names one of its own default provider. Another provider has its cheapest instead."""
        default = there["default_provider"]
        provider = self.providers.get(default) if isinstance(default, str) else None
        if provider is None:  # which is said where the employees' models are looked up
            return Model("", "", None)
        if not given and default != _DEFAULTS["default_provider"]:
            return provider.cheapest
        return self.model("transitions", there["transitions"], provider) or provider.cheapest

    def employees(self, there: Mapping[str, Any]) -> tuple[Employee, ...]:
        difficulties = self.difficulties(there["providers"])
        default = self.text("default_provider", there["default_provider"])
        if default and default not in self.providers:
            self.wrong("default_provider", f"there is no provider {default!r}, {_only(self.providers)}")
        found: list[Employee] = []
        for at, one in enumerate(self.items("employees", there["employees"])):
            place = f"employees[{at}]"
            keys: dict[str, Any] = dict.fromkeys(["name", "role", "difficulty", "provider", "model", "personality"])
            given = self.group(place, one, keys)
            name = self.text(f"{place}.name", given["name"])
            if name and not _PERSON.fullmatch(name):
                self.wrong(f"{place}.name", f"{name!r} isn't allowed, a name has no line breaks and no < or >")
            role = self.text(f"{place}.role", given["role"])
            if name and _PERSON.fullmatch(name):
                self.tag(f"{place}.name", name, role)
            self.names.append(name)
            if role and role not in ROLES:
                self.wrong(f"{place}.role", f"there is no {role!r}, {_only(ROLES)}")
            model = self.employees_model(place, given, default, difficulties)
            personality = given["personality"]
            if personality is not None and not isinstance(personality, str):
                self.wrong(f"{place}.personality", f"{personality!r} isn't text")
                personality = None
            if model is not None:
                found.append(Employee(name, role, model, (personality or "").strip()))
        return tuple(found)

    def tag(self, place: str, name: str, role: str) -> None:
        """Everybody is called by a tag of their own, which comes from the name."""
        tag = tag_of(name)
        same = next((other for other in self.names if tag_of(other) == tag), None)
        if name in self.names:
            self.wrong(place, f"{name!r} is there twice")
        elif same is not None:
            self.wrong(place, f"{name!r} has the same tag as {same!r}, @{tag}")
        elif tag == HUMAN:
            self.wrong(place, f"{name!r} isn't allowed, @{HUMAN} is you")
        elif tag == tag_of(MANAGER) and role in ROLES and role != ENGINEERING_MANAGER:
            self.wrong(place, f"{name!r} isn't allowed for a {role}, only for the {ENGINEERING_MANAGER}")
        elif not can_be_tagged(name):
            self.wrong(place, f"{name!r} can't be tagged, so use letters, digits, spaces and hyphens")

    def channels(self, value: object) -> dict[str, tuple[str, ...]]:
        """Those of the default file name its own employees. Whoever of them isn't there is left out."""
        found: dict[str, tuple[str, ...]] = {}
        for channel, given in self.named("channels", value).items():
            place = f"channels.{channel}"
            if channel == GENERAL:
                self.wrong(place, "is always there, with everyone in it. Leave it out")
            elif channel == INSTRUCTIONS:
                self.wrong(place, "is always there, and only you write in it. Leave it out")
            elif not _CHANNEL.fullmatch(channel):
                only = "only lowercase letters, digits and - can be in it, and it begins with a letter"
                self.wrong("channels", f"{channel!r} can't be the name of a channel, {only}")
            else:
                usual = given == _DEFAULTS["channels"].get(channel)
                names = self.texts(place, given)
                for at, name in enumerate(names):
                    if name and name not in self.names and not usual:
                        there = tuple(one for one in self.names if one)
                        self.wrong(f"{place}[{at}]", f"there is no employee {name!r}, {_only(there)}")
                found[channel] = tuple(name for name in dict.fromkeys(names) if name in self.names)
        return found

    def employees_model(
        self, place: str, given: Mapping[str, Any], default: str, difficulties: Mapping[str, Mapping[str, Model | None]]
    ) -> Model | None:
        difficulty, provider, model = (given[key] for key in ("difficulty", "provider", "model"))
        if difficulty is not None and (provider is not None or model is not None):
            self.wrong(place, "has difficulty beside provider and model, and only one of the two is allowed")
        elif difficulty is not None:
            name = self.text(f"{place}.difficulty", difficulty)
            known = difficulties.get(default, {})
            if name in known:
                return known[name]
            if name and default in self.providers:
                self.wrong(f"{place}.difficulty", f"there is no {name!r}, {_only(known)}")
        elif provider is None and model is None:
            self.wrong(place, "needs difficulty, or provider and model")
        elif provider is None:
            self.wrong(place, "model needs provider beside it")
        elif model is None:
            self.wrong(place, "provider needs model beside it")
        else:
            name = self.text(f"{place}.provider", provider)
            if name in self.providers:
                return self.model(f"{place}.model", model, self.providers[name])
            if name:
                self.wrong(f"{place}.provider", f"there is no provider {name!r}, {_only(self.providers)}")
        return None

    def difficulties(self, value: object) -> dict[str, dict[str, Model | None]]:
        """Of each provider. None is a model that is wrong, which has been said already."""
        found: dict[str, dict[str, Model | None]] = {}
        for name, given in self.named("providers", value).items():
            place = f"providers.{name}"
            if name not in self.providers:
                self.wrong(place, f"there is no such provider, {_only(self.providers)}")
                continue
            usual = _DEFAULTS["providers"].get(name, {"difficulties": {}})
            levels = self.named(f"{place}.difficulties", self.group(place, given, usual)["difficulties"])
            found[name] = {
                level: self.model(f"{place}.difficulties.{level}", model, self.providers[name])
                for level, model in levels.items()
            }
        return found

    def model(self, place: str, value: object, provider: Provider) -> Model | None:
        text = self.text(place, value)
        if not text:
            return None
        name, *efforts = text.split()
        if len(efforts) > 1:
            self.wrong(place, f"{text!r} isn't a model, or a model and its effort")
        elif name not in provider.models:
            self.wrong(place, f"{provider.name} has no model {name!r}, {_only(provider.models)}")
        elif efforts and efforts[0] not in provider.efforts:
            self.wrong(place, f"{provider.name} has no effort {efforts[0]!r}, {_only(provider.efforts)}")
        else:
            return Model(provider.name, name, efforts[0] if efforts else None)
        return None

    def verify_where(self, place: str, value: object, project: object) -> Literal["machine", "project"]:
        if value != "project":
            self.choice(place, value, ("machine", "project"))
        elif isinstance(project, str) and is_address(project):
            return "project"
        else:
            why = "is for a project on GitHub, and this one has no CI of its own there"
            self.wrong(place, f"'project' {why}. Set it to machine")
        return "machine"

    def gates(self, value: object, project: object) -> dict[str, Gate]:
        """`check` and `verify` are always there. Any other gate needs its command."""
        found: dict[str, Gate] = {}
        for name, given in {"check": None, "verify": None, **self.named("gates", value)}.items():
            place = f"gates.{name}"
            if not _FOLDER.fullmatch(name):
                self.wrong("gates", _no_folder(name))
                continue
            usual = _DEFAULTS["gates"].get(name, {**_DEFAULTS["gates"]["check"], "command": _MISSING})
            gate = self.group(place, given, usual)
            not_yet = name == "verify" and gate["command"] is None
            found[name] = Gate(
                command=None if not_yet else self.text(f"{place}.command", gate["command"]),
                slots=self.number(f"{place}.slots", gate["slots"]),
                silence=self.minutes(f"{place}.silence_minutes", gate["silence_minutes"]),
                where=self.verify_where(f"{place}.where", gate["where"], project) if name == "verify" else "container",
            )
        return found

    def caches(self, value: object) -> dict[str, str]:
        found: dict[str, str] = {}
        for variable, given in self.named("tools.caches", value).items():
            place = f"tools.caches.{variable}"
            if variable.startswith("/"):
                self.fixed_path(variable, found)
            elif not _VARIABLE.fullmatch(variable):
                self.wrong("tools.caches", f"{variable!r} can't be the name of a variable")
                continue
            found[variable] = self.text(place, given)
            if found[variable] and not _FOLDER.fullmatch(found[variable]):
                self.wrong(place, _no_folder(found[variable]))
        return found

    def fixed_path(self, path: str, others: Iterable[str]) -> None:
        """Where a package folder is in the container. `others`: those before it."""
        if posixpath.normpath(path) != path or path.startswith("//") or not path.isprintable():
            self.wrong("tools.caches", f"{path!r} isn't the full path of a folder. Write it like /nix")
            return
        cannot = f"{path} can't be a package folder, since"
        if self.swarm is not None and _overlap(path, str(self.swarm)):
            self.wrong("tools.caches", f"{cannot} the swarm's own files are in {self.swarm}. Choose another path")
        elif needed := next((one for one in _SYSTEM if _overlap(path, one)), None):
            self.wrong("tools.caches", f"{cannot} the container needs {needed} for itself. Choose another path")
        elif other := next((one for one in others if one.startswith("/") and _overlap(path, one)), None):
            inner, outer = sorted((path, other), key=len, reverse=True)
            self.wrong("tools.caches", f"{inner} is inside of {outer}, which is a package folder already. Remove one")

    # ---- values -----------------------------------------------------------------------------------------------------

    def wrong(self, place: str, what: str) -> None:
        self.problems.append(f"{place}: {what}")

    def named(self, place: str, value: object) -> dict[str, object]:
        """A group whose names you choose."""
        if value is None:
            return {}
        if not isinstance(value, dict):
            self.wrong(place, f"{value!r} isn't a group of settings")
            return {}
        given = cast(dict[object, object], value)
        for key in given:
            if not isinstance(key, str):
                self.wrong(place, f"the name {key!r} isn't text. Put it in quotes")
        return {key: one for key, one in given.items() if isinstance(key, str)}

    def group(self, place: str, value: object, usual: Mapping[str, Any]) -> dict[str, Any]:
        """A group whose names are those of `usual`, which also has what is left out."""
        given = self.named(place, value)
        for key in [key for key in given if key not in usual]:
            self.wrong(f"{place}.{key}" if place else key, f"there is no such setting, {_only(usual)}")
        # An empty group or list has its default. A single value without one is wrong, which `text` and `number` say
        empty = {key for key, one in given.items() if one is None and isinstance(usual.get(key), dict | list)}
        return {key: given[key] if key in given and key not in empty else usual[key] for key in usual}

    def items(self, place: str, value: object) -> list[object]:
        if isinstance(value, list):
            return cast(list[object], value)
        self.wrong(place, f"{value!r} isn't a list")
        return []

    def texts(self, place: str, value: object) -> tuple[str, ...]:
        return tuple(self.text(f"{place}[{at}]", one) for at, one in enumerate(self.items(place, value)))

    def text(self, place: str, value: object) -> str:
        """Empty when something is wrong with it."""
        if value is _MISSING:
            self.wrong(place, "is missing")
        elif value is None or isinstance(value, str) and not value.strip():
            self.wrong(place, "has no value")
        elif not isinstance(value, str):
            self.wrong(place, f"{value!r} isn't text")
        else:
            return value
        return ""

    def branch(self, place: str, value: object, rest: str, use: str) -> str:
        """`rest` is what comes after it in the name of a branch."""
        if isinstance(value, str) and not (value and _BRANCH.fullmatch(value + rest)):
            self.wrong(place, f"{value!r} can't {use}")
            return ""
        return self.text(place, value)

    def number(self, place: str, value: object, most: int | None = None) -> int:
        if value is None:
            self.wrong(place, "has no value")
        elif isinstance(value, float):
            self.wrong(place, f"{value!r} isn't a whole number")
        elif not isinstance(value, int) or isinstance(value, bool):
            self.wrong(place, f"{value!r} isn't a number")
        elif value < 1:
            self.wrong(place, f"{value} isn't allowed, it has to be 1 or more")
        elif most is not None and value > most:
            self.wrong(place, f"{value} isn't allowed, it has to be {most} or less")
        else:
            return value
        return 1

    def minutes(self, place: str, value: object) -> timedelta:
        return timedelta(minutes=self.number(place, value, most=YEAR))


_MISSING = object()


def _only(there: Mapping[str, Any] | tuple[str, ...]) -> str:
    return f"only {', '.join(there)}" if there else "there are none"


def _overlap(one: str, other: str) -> bool:
    """They are the same folder, or one is inside of the other."""
    first, second = PurePosixPath(one), PurePosixPath(other)
    return first.is_relative_to(second) or second.is_relative_to(first)


def _no_folder(name: str) -> str:
    return (
        f"{name!r} can't be the name of a folder, only letters, digits, -, _ and . can be in it, and no . at the start"
    )
