"""`swarmcafe`: signing in, checking what is ready, serving and removing a namespace."""

import argparse
import getpass
import os
import platform
import queue
import signal
import sqlite3
import sys
import threading
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn, TextIO, override

from swarm_cafe.core.core import Core
from swarm_cafe.home import BadName, Damaged, Home
from swarm_cafe.providers import REAL, Provider
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.repo.worktrees import Worktrees
from swarm_cafe.runner.containers import BuildFailed, Containers, ContainersFailed
from swarm_cafe.runner.docker import Docker
from swarm_cafe.runner.network import name_servers
from swarm_cafe.runner.swarm import Swarm
from swarm_cafe.runner.trial import trial
from swarm_cafe.settings import Settings, Wrong, read
from swarm_cafe.store.db import OtherSchema, Store, StoreInUse, take_lock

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
) -> int:
    """The exit code. It has to be called in the main thread, which is the one that gets Ctrl-C."""
    try:
        given = _parsed(arguments)
        home = Home(root, given.namespace)
        command = _Command(home, containers, providers, clock, out, stdin)
        match given.command:
            case "auth":
                return command.auth(given.provider)
            case "check":
                return command.check()
            case "serve":
                return command.serve()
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
    given, others = parser.parse_known_args(arguments)
    if others:  # never repeated, since one can be a token
        token = " It asks for the token, so leave that out." if given.command == "auth" else ""
        parser.refuse(f"that's more than `{given.command}` takes.{token}")
    return given


def _parser() -> _Parser:
    every = _Parser(add_help=False)
    every.add_argument("--namespace", default="default", help="which swarm it's about, `default` without it")
    parser = _Parser(prog="swarmcafe", description="A team of agents that builds your tickets")
    commands = parser.add_subparsers(dest="command", required=True)
    auth = commands.add_parser("auth", parents=[every], help="sign in to a provider")
    auth.add_argument("provider", help="such as claude")
    commands.add_parser("check", parents=[every], help="say whether the settings and sign-ins are ready")
    commands.add_parser("serve", parents=[every], help="start the swarm")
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
    ):
        self._home = home
        self._containers = containers
        self._providers = providers
        self._clock = clock
        self._out = out
        self._stdin = stdin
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
            how = f"Give the path or the address of a Git repository in {config}"
            yield _Look("project", [f"project: there is none. {how}"])
        else:
            yield _Look("project", self._worktrees(settings, settings.project).problems(), settings.project)
        for provider in sorted({employee.model.provider for employee in settings.employees}):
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

    # ---- remove -----------------------------------------------------------------------------------------------------

    def remove(self) -> int:
        home = self._home
        if not home.folder.exists():
            there = sorted(path.name for path in _folders(home.root) if path != home.slots)
            others = f"There is {', '.join(there)}" if there else "There are none at all"
            raise Refusal(f"there is no namespace {home.namespace}. {others}")
        with self._in_use():
            lock = take_lock(home.database, _holder("remove"))
        with lock:
            containers = self._containers(home.namespace, self._any_settings())
            gone = containers.clean()
            images = containers.remove_images()
            home.remove()
        self._say(f"Removed the namespace {home.namespace}:")
        for what, names in (("containers and networks", gone), ("images", images)):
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
                name = self._home.namespace
                raise Refusal(
                    f"{other} Use the version that made it, or remove the namespace and everything in it with "
                    f"`swarmcafe remove --namespace {name}`"
                ) from None
            except sqlite3.Error as error:
                raise Refusal(f"{self._home.database} can't be opened: {error}. Put back a copy that works") from None
        with store:
            yield store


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
