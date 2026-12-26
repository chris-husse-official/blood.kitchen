"""`swarmcafe`: signing in, checking what is ready, serving and removing a namespace, and talking to its swarm."""

import argparse
import getpass
import os
import platform
import queue
import re
import signal
import sqlite3
import sys
import threading
import uuid
from collections import Counter
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import count
from pathlib import Path
from typing import NoReturn, TextIO, override

from swarm_cafe import inbox
from swarm_cafe.core import messages, shown, waiting
from swarm_cafe.core.core import Core
from swarm_cafe.home import BadName, Damaged, Home
from swarm_cafe.providers import REAL, Provider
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
from swarm_cafe.store.db import OtherSchema, Store, StoreInUse, reading, take_lock
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.types import SWARM, Level, State

SAID = 50  # so many messages are shown, the last ones
MODEL = "a model to decide"  # how it begins what a ticket waits for when that is a model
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
) -> int:
    """The exit code. It has to be called in the main thread, which is the one that gets Ctrl-C.

    With `only_coders`, `check` asks for nobody else and for no command for the whole suite.
    """
    try:
        given = _parsed(arguments)
        home = Home(root, given.namespace)
        command = _Command(home, containers, providers, clock, out, stdin, only_coders)
        match given.command:
            case "auth":
                return command.auth(given.provider)
            case "check":
                return command.check()
            case "serve":
                return command.serve()
            case "tell":
                return command.tell(given.words)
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
    if arguments[:1] == ["tell"]:
        arguments, words = _options_and_text(arguments)
    given, others = parser.parse_known_args(arguments)
    if others:  # never repeated, since one can be a token
        token = " It asks for the token, so leave that out." if given.command == "auth" else ""
        parser.refuse(f"that's more than `{given.command}` takes.{token}")
    if given.command == "tell":
        given.words = words
    return given


def _options_and_text(arguments: list[str]) -> tuple[list[str], list[str]]:
    """What you say can begin with `-` too, so only exactly the options of `tell` are options."""
    options, words, rest = arguments[:1], list[str](), arguments[1:]
    while rest:
        word = rest.pop(0)
        if word == "--":
            words += rest
            break
        if word in ("-h", "--help") or re.fullmatch(r"--namespace=\S*", word):
            options.append(word)
        elif word == "--namespace":
            options += [word, *rest[:1]]
            rest = rest[1:]
        else:
            words.append(word)
    return options, words


def _parser() -> _Parser:
    every = _Parser(add_help=False)
    every.add_argument("--namespace", default="default", help="which swarm it's about, `default` without it")
    parser = _Parser(prog="swarmcafe", description="A team of agents that builds your tickets")
    commands = parser.add_subparsers(dest="command", required=True)
    auth = commands.add_parser("auth", parents=[every], help="sign in to a provider")
    auth.add_argument("provider", help="such as claude")
    commands.add_parser("check", parents=[every], help="say whether the settings and sign-ins are ready")
    commands.add_parser("serve", parents=[every], help="start the swarm")
    chat = "Until there is a chat"
    tell = commands.add_parser(
        "tell",
        parents=[every],
        help="say something to the product manager",
        description=f"{chat}: says something to the product manager, such as what you'd like to have. It also works "
        "while the swarm runs.",
        usage="%(prog)s [-h] [--namespace NAMESPACE] [number] <text>",
    )
    tell.add_argument("words", nargs="*", metavar="[number] <text>", help="the ticket it's about, and what you say")
    tickets = commands.add_parser(
        "tickets",
        parents=[every],
        help="show the epics and what waits for you",
        description=f"{chat}: shows the epics that aren't finished, what they wait for, and what you have to know. "
        "With a number it shows everything about that ticket. It also works while the swarm runs.",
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
    ):
        self._home = home
        self._containers = containers
        self._providers = providers
        self._clock = clock
        self._out = out
        self._stdin = stdin
        self._only_coders = only_coders
        self._saying = threading.Lock()

    def _say(self, text: str) -> None:
        """One line, from any thread."""
        with self._saying:
            self._out.write(" ".join(text.splitlines()) + "\n")
            self._out.flush()

    # ---- auth -------------------------------------------------------------------------------------------------------

    def auth(self, name: str) -> int:
        provider = self._providers.get(name)
        if provider is None:
            # the word isn't repeated, since it can be the token
            there = ", ".join(self._providers)
            raise Refusal(f"there is no such provider, only {there}. The token is asked for afterwards")
        self._create()
        settings, wrong = self._read()
        if settings is None:
            raise Refusal("\n".join(wrong))
        containers = self._containers(self._home.namespace, settings)
        if problems := containers.problems():
            raise Refusal("\n".join(problems))
        self._home.sign_in(name)  # a damaged file is refused before anything is asked
        self._say(f"{provider.how_to_sign_in}.")
        secret = self._secret(provider)
        if problems := self._build(containers, settings):
            raise Refusal("\n".join(problems))
        self._say(f"Trying it with a short request to {provider.cheapest.name}.")
        trouble = trial(provider, secret, self._home, settings.tools, containers, self._clock)
        if trouble is not None and trouble.kind == "sign_in":
            raise Refusal(f"{name} refused this sign-in, so it isn't saved: {trouble.text}\n{provider.how_to_sign_in}")
        if trouble is not None and trouble.kind == "passing":
            raise Refusal(f"the sign-in couldn't be tried, so it isn't saved: {trouble.text}\nTry it again later")
        self._home.save_sign_in(name, secret)
        # a used-up limit belongs to somebody, so the sign-in is right
        but = "" if trouble is None else f" For now, {name} takes no more work: {trouble.text}"
        self._say(f"The sign-in for {name} works, and it's saved.{but}")
        return 0

    def _secret(self, provider: Provider) -> str:
        try:
            given = getpass.getpass("Token (it isn't shown): ") if self._stdin.isatty() else self._stdin.read()
        except EOFError:  # Ctrl-D
            given = ""
        secret = "".join(given.split())  # a long one can come in several lines
        if not secret:
            raise Refusal(f"there was no sign-in. {provider.how_to_sign_in}")
        if not (secret.isascii() and secret.isprintable()):
            raise Refusal(f"that isn't a sign-in, it has characters that none can have. {provider.how_to_sign_in}")
        return secret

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
                how = f"Run `swarmcafe auth {provider}{self._home.option}`"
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
        with self._store() as store:
            settings, wrong = self._read()
            containers = self._containers(self._home.namespace, settings or self._any_settings())
            try:
                looks = self._looks(settings, wrong, containers)
                if problems := [problem for look in looks for problem in look.problems]:
                    raise Refusal("\n".join(problems))
                assert settings is not None and settings.project is not None  # else there was a problem
                worktrees = self._worktrees(settings, settings.project)
                core = Core(store, self._clock)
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

    # ---- talking to it, until there is a chat -----------------------------------------------------------------------

    def tell(self, words: list[str]) -> int:
        self._has_to_exist()
        how = f'Use `swarmcafe tell{self._home.option} "<text>"`, with the number of a ticket before the text if '
        how += "it's about one"
        match words:
            case [number, text] if number.isdecimal():
                ticket = int(number)
            case [text] if not text.isdecimal():
                ticket = None
            case [] | [_]:
                raise Refusal(f"the text is missing. {how}")
            case _:
                raise Refusal(f"that's more than one text. Put the text in quotes. {how}")
        if not text.strip():
            raise Refusal(f"the text is empty. {how}")
        try:
            text.encode()
        except UnicodeEncodeError:
            raise Refusal("the text has something that isn't UTF-8. Write it again without that") from None
        if ticket is not None:
            with self._saved() as con:
                self._can_be_told(con, ticket)
        inbox.put(self._home.inbox, ticket, text, uuid.uuid4().hex)
        self._say(
            "The product manager gets it as soon as the swarm runs. If it doesn't run now, start it with "
            f"`swarmcafe serve{self._home.option}`. The answer is in what that prints, and in "
            f"`swarmcafe tickets{self._home.option}{'' if ticket is None else f' {ticket}'}`."
        )
        return 0

    def _can_be_told(self, con: sqlite3.Connection | None, ticket: int) -> None:
        self._known(con, ticket)
        assert con is not None  # else no ticket is known
        if several := messages.several(con, ticket):
            asks = "\n".join(f"  {id}: {' '.join(question.split())}" for id, question in several)
            how = f'Answer one at a time, such as `swarmcafe tell{self._home.option} {several[0][0]} "<your answer>"`'
            raise Refusal(f"several tickets of epic {ticket} ask you something:\n{asks}\n{how}")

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
        with self._saved() as con:
            if number is not None:
                self._known(con, int(number))
                assert con is not None  # else no ticket is known
                parts = _all_about(con, int(number))
            elif con is None:
                how = f'Say what you\'d like to have: `swarmcafe tell{self._home.option} "<what you want>"`'
                parts = [f"There are no tickets yet. {how}."]
            else:
                parts = _overview(con, self._clock(), self._home.option)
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
            with reading(database) as con:
                yield con
        except OtherSchema as other:
            raise self._other_version(other) from None
        except sqlite3.Error as error:
            raise Refusal(f"{database} can't be read: {error}. Try it again, or put back a copy that works") from None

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
            f"  {home.folder}: its settings, sign-ins, tickets, records of all runs, package folders, "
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

    def _other_version(self, other: OtherSchema) -> Refusal:
        return Refusal(
            f"{other} Use the version that made it, or remove the namespace and everything in it with "
            f"`swarmcafe remove --namespace {self._home.namespace}`"
        )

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

    @contextmanager
    def _store(self) -> Generator[Store]:
        """Only one process has it, from before anything else is done."""
        with self._in_use():
            try:
                store = Store.open(self._home.database, holder=_holder("serve"))
            except OtherSchema as other:
                raise self._other_version(other) from None
            except sqlite3.Error as error:
                raise Refusal(f"{self._home.database} can't be opened: {error}. Put back a copy that works") from None
        with store:
            yield store


# ---- what `tickets` shows -------------------------------------------------------------------------------------------


def _overview(con: sqlite3.Connection, now: datetime, option: str) -> list[str]:
    refused = _refused(con)
    waits = {one.ticket: one for one in waiting.waiting(con, MACHINES, refused)}
    parts = [_epic(con, epic.id, waits) for epic in shown.open_epics(con)]
    told = [f"- {one.text}" for one in messages.told(con, MACHINES, refused, now, option)]
    if told:
        parts.append("What you have to know:\n" + "\n".join(told))
    if said := messages.conversation(con, None, SAID):
        parts.append(f"What was said about no ticket:\n{request.conversation(said)}")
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
    return [row[0] for row in con.execute("SELECT id FROM ticket WHERE waits_for GLOB ?", (f"{messages.BUG}*",))]


def _all_about(con: sqlite3.Connection, ticket: int) -> list[str]:
    there = shown.shown(con, ticket)
    assert there is not None
    said = messages.conversation(con, ticket, SAID)
    return [request.ticket(there), *([f"## What was said about it\n\n{request.conversation(said)}"] if said else [])]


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
