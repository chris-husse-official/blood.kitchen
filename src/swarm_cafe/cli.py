"""`swarmcafe`: signing in, checking what is ready, serving and removing a namespace, and talking to its swarm."""

import argparse
import os
import platform
import queue
import re
import select
import signal
import sqlite3
import sys
import threading
import uuid
from collections import Counter
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import count
from pathlib import Path
from typing import IO, NoReturn, TextIO, override

from swarm_cafe import letters
from swarm_cafe.chat import reading as chat
from swarm_cafe.chat import saving, search, waking
from swarm_cafe.chat.reading import Message, Place
from swarm_cafe.chat.saving import Post, React, Seen
from swarm_cafe.chat.search import FoundTicket
from swarm_cafe.chat.team import HUMAN, Team, for_wishes
from swarm_cafe.chat.text import tags
from swarm_cafe.core import shown, waiting
from swarm_cafe.core import told as known
from swarm_cafe.core.core import Core
from swarm_cafe.home import BadName, Damaged, Home
from swarm_cafe.providers import REAL, NoLogin, Provider
from swarm_cafe.repo.central import is_address
from swarm_cafe.repo.folder import ProjectFolder
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.repo.worktrees import Worktrees
from swarm_cafe.runner import request
from swarm_cafe.runner.commands import NAMES
from swarm_cafe.runner.containers import BuildFailed, Containers, ContainersFailed
from swarm_cafe.runner.docker import Docker
from swarm_cafe.runner.gates import VERIFY
from swarm_cafe.runner.machine import of_namespace
from swarm_cafe.runner.network import name_servers
from swarm_cafe.runner.swarm import Swarm
from swarm_cafe.runner.trial import trial
from swarm_cafe.settings import Settings, Wrong, read
from swarm_cafe.store.db import OlderSchema, Store, StoreInUse, empty, in_use, reading, take_lock
from swarm_cafe.store.migrating import MigrationFailed, NoCopy, bring_up_to_date, latest_copy
from swarm_cafe.store.versions import CHAIN, Chain, NewerSchema, OtherSchema, WithdrawnSchema
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.types import SWARM, Level, State

SAID = 50  # so many messages are shown, the last ones
MODEL = "a model to decide"  # how it begins what a ticket waits for when that is a model
THREADS = 20  # of a channel are shown, the latest ones
FOUND = 50  # so many results of a search are shown, the newest ones
STOPPED = 130  # the exit code of a program that Ctrl-C ended


class Refusal(Exception):
    """What's wrong and what to do about it, a line for each problem."""


def main(arguments: list[str] | None = None) -> int:
    return run(
        sys.argv[1:] if arguments is None else arguments,
        root=Path.home() / ".swarmcafe",
        containers=lambda namespace, settings: Docker(
            namespace, name_servers(settings.name_servers), (os.getuid(), os.getgid())
        ),
        providers=REAL,
        clock=lambda: datetime.now(UTC),
        out=sys.stdout,
        err=sys.stderr,
        stdin=sys.stdin,
    )


def run(
    arguments: list[str],
    *,
    root: Path,
    containers: Callable[[str, Settings], Containers],
    providers: Mapping[str, Provider],
    clock: Callable[[], datetime],
    out: TextIO,
    err: TextIO,
    stdin: TextIO,
    only_coders: bool = False,
    chain: Chain = CHAIN,
) -> int:
    """The exit code. It has to be called in the main thread, which is the one that gets Ctrl-C.

    With `only_coders`, `check` asks for nobody else and for no command for the whole suite.
    """
    try:
        given = _parsed(arguments)
        home = Home(root, given.namespace)
        command = _Command(home, containers, providers, clock, out, stdin, only_coders, chain)
        match given.command:
            case "login":
                return command.login(given.provider)
            case "check":
                return command.check()
            case "serve":
                return command.serve()
            case "chat":
                return command.chat(given.words, given.replaces)
            case "tickets":
                return command.tickets(given.number)
            case _:
                return command.remove()
    except (Refusal, BadName, Damaged, ContainersFailed, GitFailed, OSError) as refused:
        what = f"Docker: {refused}" if isinstance(refused, ContainersFailed) else str(refused)
        print(what, file=err, flush=True)
        return 1
    except KeyboardInterrupt:
        return STOPPED


class _Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> NoReturn:
        # most messages repeat what was typed, and that can be a token. These two never do
        missing = message.startswith("the following arguments are required")
        if not missing and not message.endswith("expected one argument"):
            message = "there is no such command or option"
        self.refuse(message)

    def refuse(self, what: str) -> NoReturn:
        raise Refusal(f"{what}\n{self.format_usage().strip()}")


def _parsed(arguments: list[str]) -> argparse.Namespace:
    parser = _parser()
    words: list[str] = []
    if arguments[:1] == ["chat"]:
        arguments, words = _options_and_text(arguments, ("--namespace", "--replaces"))
    given, others = parser.parse_known_args(arguments)
    if others:  # never repeated, since one can be a token
        token = " It never takes a token there, so leave that out." if given.command == "login" else ""
        parser.refuse(f"that's more than `{given.command}` takes.{token}")
    if given.command == "chat":
        given.words = words
    return given


def _options_and_text(arguments: list[str], valued: tuple[str, ...]) -> tuple[list[str], list[str]]:
    """What you write can begin with `-` too, so only exactly the options are options. `valued`: they have a value."""
    options, words, rest = arguments[:1], list[str](), arguments[1:]
    while rest:
        word = rest.pop(0)
        if word == "--":
            words += rest
            break
        if word in ("-h", "--help") or any(re.fullmatch(rf"{one}=\S*", word) for one in valued):
            options.append(word)
        elif word in valued:
            options += [word, *rest[:1]]
            rest = rest[1:]
        else:
            words.append(word)
    return options, words


_CHAT = """\
  swarmcafe chat                            what's new for you, and which threads have stopped
  swarmcafe chat read "#dev"                the latest threads of a channel
  swarmcafe chat read 42                    the thread of message 42
  swarmcafe chat read "#12"                 the comments on ticket 12
  swarmcafe chat write "#dev" "<text>"      a new thread
  swarmcafe chat write 42 "<text>"          an answer in the thread of message 42
  swarmcafe chat write "#12" "<text>"       a comment on ticket 12
  swarmcafe chat write 42 --replaces 57 "<text>"
                                            a correction of message 57
  swarmcafe chat react 42 👍
  swarmcafe chat search "<words>"           messages and tickets that have all the words"""


def _parser() -> _Parser:
    every = _Parser(add_help=False)
    every.add_argument("--namespace", default="default", help="which swarm it's about, `default` without it")
    parser = _Parser(prog="swarmcafe", description="A team of agents that builds your tickets")
    commands = parser.add_subparsers(dest="command", required=True)
    login = commands.add_parser(
        "login",
        parents=[every],
        help="sign in to a provider",
        description="Signs in to a provider, checks that it works, and remembers it. At a terminal it does the whole "
        "sign-in with you. Otherwise it reads a token from standard input.",
    )
    login.add_argument("provider", help="such as claude")
    commands.add_parser("check", parents=[every], help="say whether the settings and sign-ins are ready")
    commands.add_parser("serve", parents=[every], help="start the swarm")
    talk = commands.add_parser(
        "chat",
        parents=[every],
        help="read and write in the chat, and comments on tickets",
        description="Until there is a website: reads and writes in the chat, and comments on tickets. It also works "
        "while the swarm runs.\n\n" + _CHAT,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        usage="%(prog)s [-h] [--namespace NAMESPACE] [read | write | react | search] ...",
    )
    talk.add_argument("words", nargs="*", help=argparse.SUPPRESS)
    talk.add_argument("--replaces", metavar="<message>", help="with `write`: the message of yours that it corrects")
    tickets = commands.add_parser(
        "tickets",
        parents=[every],
        help="show the epics and what waits for you",
        description="Until there is a website: shows the epics that aren't finished, what they wait for, and what you "
        "have to know. With a number it shows everything about that ticket, and what was written on it. It also works "
        "while the swarm runs.",
    )
    tickets.add_argument("number", nargs="?", help="a ticket")
    commands.add_parser("remove", parents=[every], help="remove a namespace and everything in it")
    return parser


@dataclass(frozen=True)
class _Look:
    """At one of the things that a swarm needs."""

    about: str
    problems: list[str]
    ready: str = ""  # more about it when there is no problem


class _Command:
    def __init__(
        self,
        home: Home,
        containers: Callable[[str, Settings], Containers],
        providers: Mapping[str, Provider],
        clock: Callable[[], datetime],
        out: TextIO,
        stdin: TextIO,
        only_coders: bool,
        chain: Chain,
    ):
        self._home = home
        self._containers = containers
        self._providers = providers
        self._clock = clock
        self._out = out
        self._stdin = stdin
        self._only_coders = only_coders
        self._chain = chain
        self._saying = threading.Lock()

    def _say(self, text: str) -> None:
        """One line, from any thread."""
        with self._saying:
            self._out.write(" ".join(text.splitlines()) + "\n")
            self._out.flush()

    # ---- login ------------------------------------------------------------------------------------------------------

    def login(self, name: str) -> int:
        provider = self._providers.get(name)
        if provider is None:
            # the word isn't repeated, since it can be the token
            there = ", ".join(self._providers)
            raise Refusal(f"there is no such provider, only {there}. Give only its name, and never a token")
        self._create()
        settings, wrong = self._read()
        if settings is None:
            raise Refusal("\n".join(wrong))
        containers = self._containers(self._home.namespace, settings)
        if problems := containers.problems():
            raise Refusal("\n".join(problems))
        self._home.sign_in(name)  # a damaged file is refused before anything is asked
        given = None if self._stdin.isatty() else self._given(name)
        if given is None:
            try:
                provider.ready_to_login()
            except NoLogin as missing:
                raise Refusal(str(missing)) from None
        if problems := self._build(containers, settings):  # before you sign in, so a failure doesn't cost you that
            raise Refusal("\n".join(problems))
        secret = self._at_the_terminal(provider) if given is None else given
        self._say(f"Trying it with a short request to {provider.cheapest.name}.")
        trouble = trial(provider, secret, self._home, settings.tools, containers, self._clock)
        if trouble is not None and trouble.kind == "sign_in":
            raise Refusal(f"{name} refused this sign-in, so it isn't saved: {trouble.text}\n{self._how(name)}")
        if trouble is not None and trouble.kind == "passing":
            raise Refusal(f"the sign-in couldn't be tried, so it isn't saved: {trouble.text}\nTry it again later")
        self._home.save_sign_in(name, secret)
        # a used-up limit belongs to somebody, so the sign-in is right
        but = "" if trouble is None else f" For now, {name} takes no more work: {trouble.text}"
        self._say(f"The sign-in for {name} works, and it's saved.{but}")
        return 0

    def _at_the_terminal(self, provider: Provider) -> str:
        asked = False

        def ask(question: str) -> str:
            nonlocal asked
            if not asked:
                self._say(question)
                asked = True
            return self._stdin.readline() if select.select([self._stdin], [], [], 0)[0] else ""

        try:
            return provider.login(self._say, ask)
        except NoLogin as refused:
            raise Refusal(str(refused)) from None

    def _given(self, name: str) -> str:
        secret = "".join(self._stdin.read().split())  # a long one can come in several lines
        if not secret:
            raise Refusal(f"there was no token on standard input. {self._how(name)}")
        if not (secret.isascii() and secret.isprintable()):
            raise Refusal(f"that isn't a token, it has characters that none can have. {self._how(name)}")
        return secret

    def _how(self, name: str) -> str:
        again = f"Run `swarmcafe login {name}{self._home.option}` at a terminal"
        return f"{again}, or give it a token on standard input"

    # ---- check ------------------------------------------------------------------------------------------------------

    def check(self) -> int:
        self._create()
        settings, wrong = self._read()
        containers = self._containers(self._home.namespace, settings or self._any_settings())
        ready = True
        for look in self._looks(settings, wrong, containers):
            ready = ready and not look.problems
            for problem in look.problems:
                self._out.write(problem + "\n")
            if not look.problems:
                self._say(f"{look.about}: ready{look.ready and f', {look.ready}'}")
        return 0 if ready else 1

    def _looks(self, settings: Settings | None, wrong: list[str], containers: Containers) -> Generator[_Look]:
        """Everything that has to be ready before work can start. What depends on something wrong is left out.

        When there are no problems, `containers` has its image.
        """
        config = self._home.config
        yield _Look("settings", wrong, str(config))
        docker = containers.problems()
        yield _Look("Docker", docker)
        if settings is None:
            return
        if settings.project is None:
            how = f"Give the path of a folder with a Git repository in {config}"
            yield _Look("project", [f"project: there is none. {how}"])
        else:
            yield _Look("project", self._wrong_project(settings, settings.project), settings.project)
        if not self._only_coders:
            yield _Look("employees", self._missing_roles(settings))
            yield _Look("whole suite", self._missing_suite(settings), settings.gates[VERIFY].command or "")
        used = {employee.model.provider for employee in settings.employees}
        for provider in sorted(used if self._only_coders else used | {settings.transitions.provider}):
            about = f"sign-in for {provider}"
            try:
                there = self._home.sign_in(provider) is not None
                how = f"Run `swarmcafe login {provider}{self._home.option}`"
                missing = [] if there else [f"{about}: there is none. {how}"]
            except Damaged as damaged:
                missing = [f"{about}: {damaged}"]
            # trying it again would cost a request each time
            yield _Look(about, missing, "it worked when it was saved")
        if not docker:
            yield _Look("tools", self._build(containers, settings))

    def _wrong_project(self, settings: Settings, project: str) -> list[str]:
        if is_address(project):
            how = "Merging there comes later. Give the path of a folder on this machine"
            return [f"project: {project} is an address. {how}"]
        worktrees = self._worktrees(settings, project)
        folder = ProjectFolder(Path(project), settings.main_branch, worktrees.central.git, self._home.folder_update)
        return worktrees.problems() or folder.problems()

    def _missing_roles(self, settings: Settings) -> list[str]:
        """The lines to add are right as they are: with a model that these settings have already."""
        if not (roles := settings.missing_roles()):
            return []
        model = settings.employees[0].model if settings.employees else settings.transitions
        taken = {employee.name for employee in settings.employees}
        lines: list[str] = []
        for role in roles:
            others = (f"{NAMES[role]} {number}" for number in count(2))
            name = NAMES[role] if NAMES[role] not in taken else next(name for name in others if name not in taken)
            lines += [
                f"  - name: {name}",
                f"    role: {role}",
                f"    provider: {model.provider}",
                f"    model: {model.name}{f' {model.effort}' if model.effort else ''}",
            ]
        wrong = f"employees: nobody is {', '.join(roles)}, and without them no epic gets to its end"
        how = f"Add these lines to `employees` in {self._home.config}, with any names and models:"
        return ["\n".join([f"{wrong}. {how}", *lines])]

    def _missing_suite(self, settings: Settings) -> list[str]:
        if settings.gates[VERIFY].command is not None:
            return []
        wrong = "gates.verify.command: there is none, and without it no epic can be tested and merged"
        how = f"Set the command that runs the project's whole suite in {self._home.config}, such as:"
        return [f"{wrong}. {how}\n  gates:\n    verify:\n      command: just verify"]

    # ---- serve ------------------------------------------------------------------------------------------------------

    def serve(self) -> int:
        self._create()
        with self._in_use():
            lock = take_lock(self._home.database, _holder("serve"))
        with lock:  # from before anything else is done until nothing of the swarm is left
            self._can_be_migrated()
            settings, wrong = self._read()
            containers = self._containers(self._home.namespace, settings or self._any_settings())
            try:
                looks = self._looks(settings, wrong, containers)
                if problems := [problem for look in looks for problem in look.problems]:
                    raise Refusal("\n".join(problems))
                assert settings is not None and settings.project is not None  # else there was a problem
                worktrees = self._worktrees(settings, settings.project)
                with migrated_store(self._home, lock, self._clock(), self._say, self._chain) as store:
                    core = Core(store, self._clock, team=settings.team)
                    there = (self._home, worktrees, containers, self._providers, self._clock, self._say)
                    swarm = Swarm(core, settings, *there)
                    swarm.recover()
                    self._say(f"The swarm {self._home.namespace} is running. Ctrl-C stops it.")
                    with ctrl_c(self._say) as stop:
                        swarm.run(stop)
            except KeyboardInterrupt:
                pass  # during the start, when no work runs yet
            finally:
                try:
                    containers.clean()  # a start that fails also leaves nothing of a swarm that was killed before
                except ContainersFailed:
                    pass  # the next start does it
        self._say("Stopped. The next start goes on from here.")
        return 0

    def _can_be_migrated(self) -> None:
        """Or it needs no migration. One that can't be is refused before anything else is looked at."""
        database = self._home.database
        if database.exists():
            with _usable(self._home, self._chain), suppress(OlderSchema), reading(database, self._chain):
                pass

    # ---- the chat, until there is a website -------------------------------------------------------------------------

    def chat(self, words: list[str], replaces: str | None) -> int:
        self._has_to_exist()
        try:
            "".join(words).encode()
        except UnicodeEncodeError:
            raise Refusal("there is something in it that isn't UTF-8. Write it again without that") from None
        if replaces is not None and words[:1] != ["write"]:
            raise Refusal(f"--replaces is only for `swarmcafe chat{self._home.option} write`")
        settings, wrong = self._read()
        if settings is None:
            raise Refusal("\n".join(wrong))
        match words:
            case []:
                self._news(settings.team)
            case ["read", where]:
                self._read_there(settings.team, where)
            case ["write", where, text]:
                self._write(settings.team, where, text, replaces)
            case ["react", message, emoji]:
                with self._saved() as con:
                    given = React(_new_id(), HUMAN, self._message(con, message), emoji)
                    self._can_be_taken(con, settings.team, given)
                self._send(given)
            case ["search", *some] if " ".join(some).strip():
                self._search(" ".join(some))
            case [("read" | "write" | "react" | "search") as what, *others]:
                raise Refusal(self._misused(what, len(others)))
            case _:
                how = "After it comes read, write, react or search, or nothing to see what's new for you"
                raise Refusal(f"`swarmcafe chat{self._home.option}` can't do that. {how}")
        return 0

    def _misused(self, what: str, words: int) -> str:
        after, meant = _AFTER[what]
        if what == "write" and words == 1:
            wrong = "the text is missing"
        elif words > 1:
            wrong = f"that's more than `{what}` takes"
        else:
            wrong = f"something is missing after `{what}`"
        return f"{wrong}. Use `swarmcafe chat{self._home.option} {what} {after}`, with {meant}"

    def _news(self, team: Team) -> None:
        coming = self._coming()  # first, so nothing is missed that the swarm takes in meanwhile
        with self._chat() as con:
            new = _unread(con, coming)
            written = {given.place for given in coming if isinstance(given, Post)}
            stopped = [place for place in waking.stopped(con, team) if place not in written]
            parts: list[str] = []
            if len(new) > SAID:
                parts.append(f"The last {SAID} of {len(new)} new messages:")
            by_place: dict[Place, list[Message]] = {}
            for message in new[-SAID:]:
                by_place.setdefault(message.place, []).append(message)
            parts += [_conversation(con, place, messages) for place, messages in by_place.items()]
            if stopped:
                lines = [f"- {_where(con, place)}, which begins:\n{_beginning(con, place)}" for place in stopped]
                why = f"Employees have written {team.limit} messages or more there since your last one"
                parts.append(f"These have stopped. {why}. Write there, and they go on:\n" + "\n".join(lines))
        self._show(parts or ["There is nothing new for you."])

    def _read_there(self, team: Team, where: str) -> None:
        coming = self._coming()
        with self._chat() as con:
            place = self._place(con, where)
            if place.channel is not None and place.thread is None:
                self._show(self._threads(con, team, place.channel))
                return
            messages = chat.messages(con, place)
            self._show([_conversation(con, place, messages)] if messages else [f"Nobody has written {place} yet."])
            unread = any(message.place == place for message in _unread(con, coming))
        if unread:
            seen = Seen(_new_id(), place, messages[-1].id)
            letters.put(self._home.chat, letters.packed(seen), seen.id)

    def _threads(self, con: sqlite3.Connection, team: Team, channel: str) -> list[str]:
        """The beginning and the end of each. So none of them counts as read."""
        threads = chat.threads(con, channel, THREADS)
        if not threads:
            if channel not in team.channels:
                there = ", ".join(f"#{one}" for one in team.channels)
                raise Refusal(f"there is no channel #{channel}, only {there}")
            return [f"Nobody has written in #{channel} yet."]
        parts: list[str] = []
        for one in threads:
            lines = [_message(one.first)]
            if one.answers > 1:
                lines.append(f"  … {one.answers - 1} more")
            if one.answers:
                lines.append(_message(one.last))
            parts.append("\n".join([f"{_head(con, one.first.place)}", *lines]))
        return [*parts, f"`swarmcafe chat{self._home.option} read <number>` shows all of a thread."]

    def _write(self, team: Team, where: str, text: str, replaces: str | None) -> None:
        with self._saved() as con:
            corrected = None if replaces is None else self._message(con, replaces)
            given = Post(_new_id(), HUMAN, self._place(con, where), text, corrected)
            self._can_be_taken(con, team, given)
        self._send(given)

    def _search(self, words: str) -> None:
        with self._chat() as con:
            found = search.find(con, words, FOUND)
            parts = [
                f"{one.level.capitalize()} {one.id}: {one.title}\n{_indented(one.text)}"
                if isinstance(one, FoundTicket)
                else _conversation(con, one.place, [one])
                for one in found
            ]
        self._show(parts or ["Nothing has all these words."])

    def _place(self, con: sqlite3.Connection | None, where: str) -> Place:
        """`#dev` is a channel, `#12` a ticket, and a number is where that message is."""
        if re.fullmatch(r"#[0-9]+", where):
            number = _number(where[1:])
            self._known(con, number)
            return Place(ticket=number)
        if where.startswith("#"):
            return Place(channel=where[1:])
        if not re.fullmatch(r"[0-9]+", where):
            how = 'Give a channel or a ticket in quotes, such as "#general" or "#12", or the number of a message'
            raise Refusal(f"{where!r} is no place in the chat. {how}")
        message = self._message(con, where)
        place = None if con is None else chat.place_of(con, message)
        assert place is not None  # else there was no such message
        return place

    def _message(self, con: sqlite3.Connection | None, number: str) -> int:
        if not re.fullmatch(r"[0-9]+", number):
            raise Refusal(f"{number!r} isn't the number of a message, such as 42")
        message = _number(number)
        if con is None or chat.place_of(con, message) is None:
            how = f'`swarmcafe chat{self._home.option} read "#general"` shows the latest ones there'
            raise Refusal(f"there is no message {message}. {how}")
        return message

    def _can_be_taken(self, con: sqlite3.Connection | None, team: Team, given: Post | React) -> None:
        if why := saving.refusal(con, team, given):
            raise Refusal(why)

    def _send(self, given: Post | React) -> None:
        letters.put(self._home.chat, letters.packed(given), given.id)
        if in_use(self._home.database):
            self._say("The swarm takes it in now.")
        else:
            how = f"`swarmcafe serve{self._home.option}` starts it"
            self._say(f"The next start of the swarm takes it in. {how}.")

    def _coming(self) -> list[Post | React | Seen]:
        """What you wrote and read, and the swarm hasn't taken in yet."""
        return [letters.unpacked(letter) for letter in letters.read(self._home.chat)]

    @contextmanager
    def _chat(self) -> Generator[sqlite3.Connection]:
        """What is saved, and nothing before the first start."""
        with self._saved() as con:
            if con is not None:
                yield con
                return
        with empty() as con:
            yield con

    def _show(self, parts: list[str]) -> None:
        self._out.write("\n\n".join(parts) + "\n")

    # ---- tickets, until there is a website ---------------------------------------------------------------------------

    def _known(self, con: sqlite3.Connection | None, ticket: int) -> None:
        # a number that is longer than any that SQLite has isn't one of a ticket either
        if con is None or ticket >= 2**63 or shown.place(con, ticket) is None:
            how = f"`swarmcafe tickets{self._home.option}` shows which there are"
            raise Refusal(f"there is no ticket {ticket}. {how}")

    def tickets(self, number: str | None) -> int:
        """Only reads."""
        self._has_to_exist()
        if number is not None and not number.isdecimal():
            raise Refusal(f"a ticket has a number. `swarmcafe tickets{self._home.option}` shows which there are")
        settings = self._read()[0] if number is None else None
        team = None if settings is None else settings.team
        with self._saved() as con:
            if number is not None:
                self._known(con, int(number))
                assert con is not None  # else no ticket is known
                parts = _all_about(con, int(number))
            elif con is None:
                write = f'`swarmcafe chat{self._home.option} write "#{for_wishes(team)}" "<what you want>"`'
                how = f"Say what you'd like to have: {write}"
                parts = [f"There are no tickets yet. {how}."]
            else:
                parts = _overview(con, self._clock(), self._home.option, team)
        self._out.write("\n\n".join(parts) + "\n")
        return 0

    @contextmanager
    def _saved(self) -> Generator[sqlite3.Connection | None]:
        """What the swarm has saved, without its lock. None: it has never run."""
        database = self._home.database
        if not database.exists():
            yield None
            return
        try:
            with reading(database, self._chain) as con:
                yield con
        except OtherSchema as other:
            raise Refusal(_other_version(self._home, other, self._chain)) from None
        except sqlite3.Error as error:
            how = f"Try it again, or {_put_back(database)}"
            raise Refusal(f"{database} can't be read: {error}. {how}") from None

    # ---- remove -----------------------------------------------------------------------------------------------------

    def remove(self) -> int:
        home = self._home
        self._has_to_exist()
        with self._in_use():
            lock = take_lock(home.database, _holder("remove"))
        with lock:
            containers = self._containers(home.namespace, self._any_settings())
            gone = containers.clean()
            jobs = of_namespace(home, {}).clean()
            images = containers.remove_images()
            home.remove()
        self._say(f"Removed the namespace {home.namespace}:")
        for what, names in (("containers and networks", gone), ("processes", jobs), ("images", images)):
            if names:
                self._say(f"  {what}: {', '.join(names)}")
        self._say(
            f"  {home.folder}: its settings, sign-ins, tickets, the copies of its database from before updates, "
            "records of all runs, package folders, "
            "and its copy of the project with all branches and worktrees"
        )
        return 0

    # ---- what several of them need ----------------------------------------------------------------------------------

    def _create(self) -> None:
        if self._home.create():
            self._say(f"The namespace {self._home.namespace} is new. Its settings are in {self._home.config}")

    def _has_to_exist(self) -> None:
        home = self._home
        if not home.folder.exists():
            there = sorted(path.name for path in _folders(home.root) if path != home.slots)
            others = f"There is {', '.join(there)}" if there else "There are none at all"
            raise Refusal(f"there is no namespace {home.namespace}. {others}")

    def _read(self) -> tuple[Settings | None, list[str]]:
        """The settings, or what's wrong with them."""
        config = self._home.config
        try:
            return read(config.read_text(encoding="utf-8"), self._providers), []
        except UnicodeDecodeError:
            return None, [f"settings: the file isn't text in UTF-8. Save {config} as that"]
        except Wrong as wrong:
            return None, [f"settings: {problem}. Correct it in {config}" for problem in wrong.problems]

    def _any_settings(self) -> Settings:
        """For what has to work with wrong settings too, and doesn't depend on them."""
        first = next(iter(self._providers))
        return read(f"{{default_provider: {first}, providers: {{}}, employees: []}}", self._providers)

    def _worktrees(self, settings: Settings, project: str) -> Worktrees:
        home = self._home
        return Worktrees(home.repo, home.worktrees, project, settings.main_branch, settings.branch_prefix)

    def _build(self, containers: Containers, settings: Settings) -> list[str]:
        """The problems with it."""
        self._say("Getting the image with the tools ready. The first time, that takes a few minutes.")
        try:
            containers.build(settings.tools)
        except BuildFailed as failed:
            how = f"Correct `tools` in {self._home.config}. The end of what Docker said:"
            return [f"tools: the image can't be built. {how}\n{failed}"]
        return []

    @contextmanager
    def _in_use(self) -> Generator[None]:
        try:
            yield
        except StoreInUse as used:
            who = used.holder or "another process"
            raise Refusal(
                f"the namespace {self._home.namespace} is in use by {who}. Stop that with Ctrl-C first"
            ) from None


# ---- the database ---------------------------------------------------------------------------------------------------


def migrated_store(home: Home, lock: IO[str], now: datetime, say: Callable[[str], None], chain: Chain) -> Store:
    """The database of a namespace, brought to the tables of this version first. The caller has its lock."""
    with _usable(home, chain):
        try:
            done = bring_up_to_date(home.database, home.copies, now, refill=search.refill, chain=chain)
        except NoCopy as none:
            raise Refusal(f"{none}. Make sure that there is room for a copy, and start it again") from None
        except MigrationFailed as failed:
            how = "If the disk is full, make room and start it again. Otherwise go on with the version you had before"
            raise Refusal(f"{failed}. {how}. The copy from before is {failed.copy}") from None
        if done is not None:
            say(
                f"The database was brought from version {done.before} to {done.after}. "
                f"The copy from before is {done.copy}. It's kept until you remove it."
            )
        return Store.open(home.database, lock=lock, chain=chain)


@contextmanager
def _usable(home: Home, chain: Chain) -> Generator[None]:
    """What can be wrong with a database, and what to do about it."""
    try:
        yield
    except OtherSchema as other:
        raise Refusal(_other_version(home, other, chain)) from None
    except sqlite3.Error as error:
        how = _put_back(home.database)
        raise Refusal(f"{home.database} can't be opened: {error}. {how[0].upper()}{how[1:]}") from None


def _other_version(home: Home, other: OtherSchema, chain: Chain) -> str:
    remove = f"remove the namespace and everything in it with `swarmcafe remove --namespace {home.namespace}`"
    match other:
        case OlderSchema():
            return f"{other} Run `swarmcafe serve{home.option}` first, which copies it and brings it up to date"
        case NewerSchema():
            return str(other)
        case WithdrawnSchema():
            copy = latest_copy(home.copies, chain.numbers())
            which = f"The copy is {copy}" if copy else f"There is none in {home.copies}. Without one, {remove}"
            return f"{other}. {which}"
        case _:
            return f"{other} Use the version that made it, or {remove}"


def _put_back(database: Path) -> str:
    """SQLite would mix a copy with what these files have of the database before it."""
    return f"put back a copy that works, and remove {database}-wal and {database}-shm"


# ---- what `chat` shows ----------------------------------------------------------------------------------------------

_WHERE = 'a channel or a ticket in quotes, such as "#dev" or "#12", or the number of a message'
_AFTER = {  # what comes after each, and what that is
    "read": ("<where>", _WHERE),
    "write": ('<where> "<text>"', f"{_WHERE}, and the text in quotes too"),
    "react": ("<message> <emoji>", "the number of a message and an emoji, such as 👍"),
    "search": ('"<words>"', "the words that a message or a ticket has to have"),
}


def _conversation(con: sqlite3.Connection, place: Place, messages: list[Message]) -> str:
    """These messages of a thread or a ticket."""
    return "\n".join([_head(con, place), *map(_message, messages)])


def _head(con: sqlite3.Connection, place: Place) -> str:
    where = _where(con, place)
    return f"{where[0].upper()}{where[1:]}:"


def _beginning(con: sqlite3.Connection, place: Place) -> str:
    """The first line of its first message."""
    return _indented(chat.messages(con, place)[0].text.strip().splitlines()[0])


def _where(con: sqlite3.Connection, place: Place) -> str:
    if place.ticket is not None:
        return f"ticket {place.ticket}, {shown.title(con, place.ticket)}"
    return f"thread {place.thread} of #{place.channel}"


def _message(message: Message) -> str:
    more = ["for you"] if message.author != HUMAN and HUMAN in tags(message.text) else []
    if message.replaces is not None:
        more.append(f"replaces {message.replaces}")
    if message.replaced_by is not None:
        more.append(f"replaced by {message.replaced_by}")
    if message.woken:
        more.append(f"woken up: {', '.join(message.woken)}")
    more += [f"{emoji} {_name(author)}" for author, emoji in message.reactions]
    about = f" ({'; '.join(more)})" if more else ""
    at = f"{message.at.astimezone():%Y-%m-%d %H:%M}"
    return f"{message.id} {at} {_name(message.author)}{about}:\n{_indented(message.text)}"


def _name(author: str) -> str:
    return "You" if author == HUMAN else author


def _indented(text: str) -> str:
    return "\n".join(f"    {line}" for line in text.splitlines())


def _unread(con: sqlite3.Connection, coming: list[Post | React | Seen]) -> list[Message]:
    """What is new for you, without what you have read since the swarm took something in."""
    until: dict[Place, int] = {}
    for given in coming:
        if isinstance(given, Seen):
            until[given.place] = max(given.until, until.get(given.place, 0))
    return [message for message in chat.new_for_you(con) if message.id > until.get(message.place, 0)]


def _number(digits: str) -> int:
    """One that is longer than any number of a message or ticket is cut to one that nothing has either."""
    return int(digits[:18])


def _new_id() -> str:
    return f"chat-{uuid.uuid4().hex}"


# ---- what `tickets` shows -------------------------------------------------------------------------------------------


def _overview(con: sqlite3.Connection, now: datetime, option: str, team: Team | None) -> list[str]:
    refused = _refused(con)
    waits = {one.ticket: one for one in waiting.waiting(con, MACHINES, refused)}
    parts = [_epic(con, epic.id, waits) for epic in shown.open_epics(con)]
    told = [f"- {one.text}" for one in known.told(con, MACHINES, refused, now, option, team)]
    if told:
        parts.append("What you have to know:\n" + "\n".join(told))
    return parts if shown.open_epics(con) else ["There is no open epic.", *parts]


def _epic(con: sqlite3.Connection, epic: int, waits: Mapping[int, waiting.Waiting]) -> str:
    """Its state, and what it and the tickets below it wait for. One that only waits for others is left out."""
    there = con.execute("SELECT id, level, state FROM ticket WHERE epic = ? ORDER BY id", (epic,)).fetchall()
    tasks = Counter(row["state"] for row in there if row["level"] == Level.TASK)
    count = tasks.total() - tasks[State.CANCELLED]
    merged = f", {tasks[State.DONE]} of {count} {'task' if count == 1 else 'tasks'} merged" if count else ""
    state = next(row["state"] for row in there if row["id"] == epic).replace("_", " ")
    lines = [f"{epic}: {shown.title(con, epic)} ({state}){merged}"]
    works = {row["ticket"]: row["employee"] for row in con.execute(_WORKS, (epic,))}
    in_the_way = shown.in_the_way(con)
    for row in there:
        id, itself = row["id"], row["id"] == epic
        name = "it" if itself else f"{row['level']} {id}"
        if itself and row["state"] == State.RELEASE and in_the_way:  # also while its merge is held up half way
            lines.append(f"  it waits for {in_the_way}")
        elif id in works:
            who = "the swarm" if works[id] == SWARM else works[id]
            lines.append(f"  {who} works on {name}")
        elif (one := waits.get(id)) is not None and (itself or one.role is not None or one.reason.startswith(MODEL)):
            # the other reasons are whole sentences
            how = "waits for" if one.reason.startswith(MODEL) or row["state"] == State.BLOCKED else "waits:"
            lines.append(f"  {name} {how} {' '.join(one.reason.split())}")
    return "\n".join(lines)


_WORKS = "SELECT w.ticket, w.employee FROM work w JOIN ticket t ON t.id = w.ticket WHERE t.epic = ? AND w.ended IS NULL"


def _refused(con: sqlite3.Connection) -> list[int]:
    """The tickets whose step the database refused. Only the swarm that runs knows them, but it has saved why."""
    return [row[0] for row in con.execute("SELECT id FROM ticket WHERE waits_for GLOB ?", (f"{known.BUG}*",))]


def _all_about(con: sqlite3.Connection, ticket: int) -> list[str]:
    there = shown.shown(con, ticket)
    assert there is not None
    place = Place(ticket=ticket)
    said = chat.messages(con, place)
    return [request.ticket(there), *([_conversation(con, place, said)] if said else [])]


def _holder(command: str) -> str:
    return f"`swarmcafe {command}`, process {os.getpid()} on {platform.node()}, started in {os.getcwd()}"


def _folders(root: Path) -> list[Path]:
    return [path for path in root.iterdir() if path.is_dir()] if root.exists() else []


@contextmanager
def ctrl_c(say: Callable[[str], None]) -> Generator[threading.Event]:
    """It's set by the first Ctrl-C. The second one ends this process at once."""
    stop = threading.Event()
    # A handler interrupts the main thread anywhere, also while that has a lock. So it takes none itself
    pressed: queue.SimpleQueue[bool] = queue.SimpleQueue()
    times: list[int] = []

    def handle(number: int, _: object) -> None:
        if times:
            os._exit(STOPPED)
        times.append(number)
        pressed.put(True)

    def wait() -> None:
        if pressed.get():
            say("Stopping, and saving what isn't finished. Another Ctrl-C stops at once.")
            stop.set()

    waiting = threading.Thread(target=wait, daemon=True)
    waiting.start()
    before = signal.signal(signal.SIGINT, handle)
    try:
        yield stop
    finally:
        signal.signal(signal.SIGINT, before)
        pressed.put(False)
        waiting.join()
