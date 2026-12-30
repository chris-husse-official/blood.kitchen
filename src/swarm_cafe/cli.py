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
from collections import Counter
from collections.abc import Callable, Generator, Iterable, Mapping
from contextlib import AbstractContextManager, ExitStack, closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn, TextIO, override

from swarm_cafe import letters
from swarm_cafe.chat import reading as chat
from swarm_cafe.chat.reading import Place
from swarm_cafe.chat.saving import Post, React, Seen
from swarm_cafe.chat.team import Team, for_wishes
from swarm_cafe.connectors.github_api import ADDRESS
from swarm_cafe.connectors.github_login import GitHubLogin
from swarm_cafe.connectors.merge_requests import Refused, SignInRefused, Unreachable
from swarm_cafe.core import shown, waiting
from swarm_cafe.core import told as known
from swarm_cafe.core.runs import halted as all_halted
from swarm_cafe.home import BadName, Damaged, Home, ProjectHome
from swarm_cafe.projects.accounts import cannot_be_used
from swarm_cafe.projects.commands import FINDS_OUT, Yours, asked_for, sign_in, sign_out
from swarm_cafe.projects.help import coming, leave
from swarm_cafe.projects.looking import Look, Looks
from swarm_cafe.projects.projects import Projects
from swarm_cafe.projects.store import Refusal, accounts, only_reading, outages, shared_store
from swarm_cafe.projects.takeover import is_from_before, take_over
from swarm_cafe.providers import REAL, NoLogin, Provider
from swarm_cafe.repo.central import github_repository
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.runner import request
from swarm_cafe.runner.commands import listed
from swarm_cafe.runner.containers import Containers, ContainersFailed
from swarm_cafe.runner.docker import Docker
from swarm_cafe.runner.machine import machine_of
from swarm_cafe.store.db import StoreInUse, in_use, take_lock
from swarm_cafe.store.versions import CHAIN, SHARED_CHAIN, Chain
from swarm_cafe.talk import Talk, conversation, known_ticket
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.types import SWARM, Level, State

MODEL = "a model to decide"  # how it begins what a ticket waits for when that is a model
STOPPED = 130  # the exit code of a program that Ctrl-C ended


def main(arguments: list[str] | None = None) -> int:
    return run(
        sys.argv[1:] if arguments is None else arguments,
        root=Path.home() / ".swarmcafe",
        containers=lambda namespace, project: Docker(namespace, project, (os.getuid(), os.getgid())),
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
    containers: Callable[[str, str | None], Containers],
    providers: Mapping[str, Provider],
    clock: Callable[[], datetime],
    out: TextIO,
    err: TextIO,
    stdin: TextIO,
    only_coders: bool = False,
    chain: Chain = CHAIN,
    github: str = ADDRESS,
) -> int:
    """The exit code. It has to be called in the main thread, which is the one that gets Ctrl-C.

    `containers`: those of a project of a namespace. Without a project, they belong to none.

    With `only_coders`, `check` asks for nobody else and for no command for the whole suite.
    `github`: where GitHub is asked.
    """
    try:
        given = _parsed(arguments)
        home = Home(root, given.namespace)
        command = _Command(home, containers, providers, clock, out, stdin, only_coders, chain, github)
        match given.command:
            case "login":
                return command.login(given.provider, given.repository)
            case "logout":
                return command.logout(given.provider, given.repository)
            case "check":
                return command.check()
            case "serve":
                return command.serve()
            case "chat":
                return command.chat(given.words, given.replaces, given.project)
            case "tickets":
                return command.tickets(given.number, given.project)
            case "projects":
                return command.projects(given)
            case _:
                return command.remove()
    except (
        *(Refusal, BadName, Damaged, ContainersFailed, GitFailed, OSError),
        *(Unreachable, SignInRefused, Refused),
    ) as refused:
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
        arguments, words = _options_and_text(arguments, ("--namespace", "--project", "--replaces"))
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
  swarmcafe chat                            what's new for you in #help
  swarmcafe chat write "#help" "<text>"     a question to the assistant, who also adds projects
  swarmcafe chat --project shop             what's new for you there, and which threads have stopped

With the name of a project after `--project`:

  read "#dev"                               the latest threads of a channel
  read 42                                   the thread of message 42
  read "#12"                                the comments on ticket 12
  write "#dev" "<text>"                     a new thread
  write 42 "<text>"                         an answer in the thread of message 42
  write "#12" "<text>"                      a comment on ticket 12
  write 42 --replaces 57 "<text>"           a correction of message 57
  react 42 👍
  search "<words>"                          messages and tickets that have all the words

In #help it's the same, but there are no tickets."""

_PROJECTS = """\
  swarmcafe projects                                 all of them, with their states
  swarmcafe projects add <address>#main              a new one. Several addresses are one project
  swarmcafe projects add-repository shop <address>#main
                                                     another repository for the project shop
  swarmcafe projects adopt shop [web]                its repository web gets its own gates and tools
  swarmcafe projects archive shop                    stops its work and hides it
  swarmcafe projects unarchive shop
  swarmcafe projects delete shop                     removes an archived one for good. Its remote stays
  swarmcafe projects backup <address>                a private repository that gets a copy of all settings"""


def _parser() -> _Parser:
    every = _Parser(add_help=False)
    every.add_argument("--namespace", default="default", help="which swarm it's about, `default` without it")
    parser = _Parser(prog="swarmcafe", description="A team of agents that builds your tickets")
    commands = parser.add_subparsers(dest="command", required=True)
    login = commands.add_parser(
        "login",
        parents=[every],
        help="sign in to a provider or to GitHub",
        description="Signs in to a provider, checks that it works, and remembers it. At a terminal it does the whole "
        "sign-in with you. Otherwise it reads a token from standard input, but not for GitHub.",
    )
    login.add_argument("provider", help="such as claude, or github")
    about = "only for github: a repository of the owner that the sign-in is for, as owner/name or its address"
    login.add_argument("repository", nargs="?", help=about)
    logout = commands.add_parser("logout", parents=[every], help="remove the sign-in for a provider or for GitHub")
    logout.add_argument("provider", help="such as claude, or github")
    logout.add_argument("repository", nargs="?", help=f"{about}. Without it, all sign-ins for github go")
    commands.add_parser("check", parents=[every], help="say whether the settings and sign-ins are ready")
    commands.add_parser("serve", parents=[every], help="start the swarm")
    talk = commands.add_parser(
        "chat",
        parents=[every],
        help="read and write in the chat, and comments on tickets",
        description="Until there is a website: reads and writes in the chat, and comments on tickets. It also works "
        "while the swarm runs. Without `--project`, it's about #help.\n\n" + _CHAT,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        usage="%(prog)s [-h] [--namespace NAMESPACE] [--project PROJECT] [read | write | react | search] ...",
    )
    talk.add_argument("words", nargs="*", help=argparse.SUPPRESS)
    talk.add_argument("--project", help="whose chat it is. Without it, it's #help")
    talk.add_argument("--replaces", metavar="<message>", help="with `write`: the message of yours that it corrects")
    tickets = commands.add_parser(
        "tickets",
        parents=[every],
        help="show the epics and what waits for you",
        description="Until there is a website: shows the epics that aren't finished, what they wait for, and what you "
        "have to know. With a number it shows everything about that ticket, and what was written on it. It also works "
        "while the swarm runs.",
    )
    tickets.add_argument("--project", help="whose tickets. It can be left out when there is only one")
    tickets.add_argument("number", nargs="?", help="a ticket")
    projects = commands.add_parser(
        "projects",
        parents=[every],
        help="show, add, adopt, archive and delete projects",
        description="Until there is a website: shows your projects, and changes which there are. It also works while "
        "the swarm runs.\n\n" + _PROJECTS,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _add_projects(projects)
    commands.add_parser("remove", parents=[every], help="remove a namespace and everything in it")
    return parser


def _add_projects(there: _Parser) -> None:
    there.add_argument("--archived", action="store_true", help="show those that are archived too")
    again = _Parser(add_help=False)  # what was given before the command stays
    again.add_argument("--namespace", default=argparse.SUPPRESS, help="which swarm it's about, `default` without it")
    whats = there.add_subparsers(dest="what", metavar="<command>")

    def what(name: str, help: str) -> _Parser:
        return whats.add_parser(name, parents=[again], help=help)

    address = "its address, and after # the branch that it works for, or else the default one"
    add = what("add", "add a project")
    add.add_argument("addresses", nargs="+", metavar="address", help=address)
    add.add_argument("--name", help="how it's called. Without it, like its first repository")
    more = what("add-repository", "add a repository to a project")
    more.add_argument("project")
    more.add_argument("addresses", nargs="+", metavar="address", help=address)
    adopt = what("adopt", "give a repository its own gates and tools, with an epic")
    adopt.add_argument("project")
    adopt.add_argument(
        "repository", nargs="?", help="its name in the project. It can be left out when it's the only one"
    )
    what("archive", "stop the work on a project, and hide it").add_argument("project")
    what("unarchive", "go on with an archived project").add_argument("project")
    what("delete", "remove an archived project for good").add_argument("project")
    what("backup", "name a private repository that gets a copy of all settings").add_argument("address")


_GITHUB = "https://github.com"
_LIKE_THIS = f"Give it as owner/name, or its address, such as {_GITHUB}/<owner>/<name>"


class _Command:
    def __init__(
        self,
        home: Home,
        containers: Callable[[str, str | None], Containers],
        providers: Mapping[str, Provider],
        clock: Callable[[], datetime],
        out: TextIO,
        stdin: TextIO,
        only_coders: bool,
        chain: Chain,
        github: str,
    ):
        self._home = home
        self._containers = containers
        self._providers = providers
        self._clock = clock
        self._out = out
        self._stdin = stdin
        self._chain = chain
        self._github = github
        self._saying = threading.Lock()
        self._looks = Looks(home, providers, clock, self._say, github, only_coders)
        self._yours = Yours(home, self._looks)

    def _say(self, text: str) -> None:
        """One line, from any thread."""
        with self._saying:
            self._out.write(" ".join(text.splitlines()) + "\n")
            self._out.flush()

    # ---- login ------------------------------------------------------------------------------------------------------

    def login(self, name: str, repository: str | None) -> int:
        if name == "github":
            return self._login_github(repository)
        provider = self._providers.get(name)
        if provider is None:
            # the word isn't repeated, since it can be the token
            there = ", ".join([*self._providers, "github"])
            raise Refusal(f"there is no such provider, only {there}. Give only its name, and never a token")
        if repository is not None:  # never repeated, since it can be the token
            raise Refusal(f"only github takes more than its name, and never a token. {self._how(name)}")
        self._create()
        containers = self._containers(self._home.namespace, None)
        given: str | None = None

        def ready() -> None:
            nonlocal given
            if self._stdin.isatty():
                provider.ready_to_login()
            else:
                given = self._given(name)

        def how() -> str:
            return self._at_the_terminal(provider) if given is None else given

        there = (self._home, provider, containers, self._looks, self._say, self._clock)
        trouble = sign_in(*there, ready, how, self._how(name))
        but = "" if trouble is None else f" For now, {name} takes no more work: {trouble}"
        self._say(f"The sign-in for {name} works, and it's saved.{but}")
        return 0

    def logout(self, name: str, given: str | None) -> int:
        self._has_to_exist()
        self._has_to_be_taken_over()
        if name not in (*self._providers, "github") or given is not None and name != "github":
            there = ", ".join([*self._providers, "github"])  # nothing is repeated, since it can be a token
            raise Refusal(f"that isn't an account. Give only its name: {there}. After github, a repository can follow")
        repository = None if given is None else self._on_github(given)
        for gone in sign_out(self._home, name, None if repository is None else repository.split("/")[0]):
            self._say(f"The sign-in for {gone} is removed. Who works with it now finishes that, and nobody starts.")
        return 0

    def _on_github(self, given: str) -> str:
        repository = github_repository(given) or github_repository(f"{_GITHUB}/{given}")
        if repository is None:  # never repeated, since it can be a token
            raise Refusal(f"that isn't a repository on GitHub. {_LIKE_THIS}")
        return repository

    def _login_github(self, given: str | None) -> int:
        """`given`: a repository, and whoever it belongs to is the one that an app is for."""
        self._create()
        repository = None if given is None else self._on_github(given)
        if not self._stdin.isatty():
            raise Refusal(f"signing in to GitHub takes your answers. {self._how('github')}")
        self._home.sign_ins()  # a damaged file is refused before anything is asked
        repository = repository or self._first_on_github()
        there = GitHubLogin(self._home, self._say, self._clock, self._github)
        try:
            if self._as_app():
                there.as_app(repository or self._ask_for_a_repository())
            else:
                there.as_account(self._stdin, repository)
        except NoLogin as refused:
            raise Refusal(str(refused)) from None
        self._say("The sign-in for github works, and it's saved.")
        return 0

    def _first_on_github(self) -> str | None:
        """Of the projects that are there. Whatever is wrong with their settings is for `check`."""
        for project in self._home.projects():
            settings, _ = self._looks.read(project)
            for one in () if settings is None else settings.repositories:
                if repository := github_repository(one.address):
                    return repository
        return None

    def _ask_for_a_repository(self) -> str:
        self._say(f"An app belongs to the owner of repositories. Which one is it for? {_LIKE_THIS}")
        while line := self._stdin.readline():
            text = line.strip()
            if repository := github_repository(text) or github_repository(f"{_GITHUB}/{text}"):
                return repository
            if text:
                self._say(f"That isn't a repository on GitHub. {_LIKE_THIS}")
        raise Refusal(f"nobody named a repository. {self._how('github')}")

    def _as_app(self) -> bool:
        """Else with your own account."""
        self._say("How is the swarm to sign in to GitHub?")
        self._say("  1  as an app of its own, for the repositories that you choose. You can approve its pull requests")
        self._say("  2  with your own account, through GitHub's command `gh`. It covers all that you can reach")
        while True:
            self._say("Type 1 or 2 and press Enter. Without a number, it's 1.")
            line = self._stdin.readline()
            if not line:
                raise Refusal(f"nobody chose a way. {self._how('github')}")
            match line.strip().lower():
                case "" | "1" | "app":
                    return True
                case "2" | "account":
                    return False
                case _:
                    pass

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
        if name == "github":
            return again
        return f"{again}, or give it a token on standard input"

    # ---- check ------------------------------------------------------------------------------------------------------

    def check(self) -> int:
        """Without a project or an account the swarm can start, so that is no failure."""
        self._create()
        home, closed = self._home, self._closed_projects()
        there = [project for project in home.projects() if project.name not in closed]
        ready = self._show_looks(self._looks.shared(self._containers(home.namespace, None)))
        for project in there:
            if len(there) > 1:
                self._say(f"The project {project.name}:")
            ready &= self._show_looks(self._looks.project(project, self._containers(home.namespace, project.name)))
        if closed:
            self._say(f"Archived or being deleted, so not looked at: {', '.join(sorted(closed))}")
        elif not there:
            self._say(self._no_project())
        return 0 if ready else 1

    def _closed_projects(self) -> set[str]:
        """Those that are archived or being deleted. They need nothing to be ready. Without a database that this version
        can read, nobody knows of any."""
        try:
            return {name for name, known in self._yours.saved().items() if known.state in ("archived", "deleting")}
        except Refusal:
            return set()

    def _show_looks(self, looks: Iterable[Look]) -> bool:
        """Whether all of them are ready."""
        ready = True
        for look in looks:
            ready = ready and (not look.problems or look.can_wait)
            for problem in look.problems:
                self._out.write(problem + "\n")
            if not look.problems:
                self._say(f"{look.about}: ready{look.ready and f', {look.ready}'}")
            for hint in look.hints:
                self._say(hint)
        return ready

    # ---- serve ------------------------------------------------------------------------------------------------------

    def serve(self) -> int:
        home = self._home
        if not is_from_before(home):
            self._create()
        with self._in_use():
            lock = take_lock(home.shared_database, _holder("serve"))
        with lock:  # from before anything else is done until nothing of the swarm is left
            containers = self._containers(home.namespace, None)
            try:
                take_over(home, self._clock(), _holder("serve"), self._say, chain=self._chain)
                if problems := [problem for look in self._looks.shared(containers) for problem in look.problems]:
                    raise Refusal("\n".join(problems))
                with closing(shared_store(home, lock, self._clock, self._say)) as shared:
                    there = (shared, self._containers, self._providers, self._clock, self._say, self._looks)
                    projects = Projects(home, *there, holder=_holder("serve"), chain=self._chain)
                    try:
                        projects.recover()
                        with ctrl_c(self._say) as stop:
                            self._say(f"The swarm {home.namespace} starts. Ctrl-C stops it.")
                            projects.run(stop)
                    finally:
                        projects.stop()
            except KeyboardInterrupt:
                pass  # during the start, when no work runs yet
            finally:
                try:
                    containers.clean()  # a start that fails also leaves nothing of a swarm that was killed before
                except ContainersFailed:
                    pass  # the next start does it
        self._say("Stopped. The next start goes on from here.")
        return 0

    # ---- the chat, until there is a website -------------------------------------------------------------------------

    def chat(self, words: list[str], replaces: str | None, project: str | None) -> int:
        self._has_to_exist()
        self._has_to_be_taken_over()
        try:
            "".join(words).encode()
        except UnicodeEncodeError:
            raise Refusal("there is something in it that isn't UTF-8. Write it again without that") from None
        return self._talk(project).chat(words, replaces)

    def _talk(self, project: str | None) -> Talk:
        """Without a project, in `#help`."""
        home, serve = self._home, f"swarmcafe serve{self._home.option}"
        if project is None:

            def leaves(given: Post | React | Seen) -> None:
                leave(home, given)

            return Talk(
                *(Team.in_help(), home.option, serve, home.shared_database),
                lambda: only_reading(home.shared_database, home.copies, home, SHARED_CHAIN),
                *(lambda: coming(home), leaves, self._say, self._out),
                projects=[one.name for one in home.projects()],
            )
        its = self._its(project)
        settings, wrong = self._looks.read(its, folders=True)
        if settings is None:
            raise Refusal("\n".join(wrong))

        def put(given: Post | React | Seen) -> None:
            if not isinstance(given, Seen) and self._yours.known(its.name).state == "archived":
                how = f"`swarmcafe projects unarchive {its.name}{home.option}` lets it go on"
                raise Refusal(f"{its.name} is archived, so nobody reads that. {how}")
            letters.put(its.chat, letters.packed(given), given.id)

        return Talk(
            *(settings.team, its.its_option, serve, its.database, lambda: self._saved(its)),
            *(lambda: [letters.unpacked(one) for one in letters.read(its.chat)], put, self._say, self._out),
        )

    # ---- tickets, until there is a website ---------------------------------------------------------------------------

    def tickets(self, number: str | None, project: str | None) -> int:
        """Only reads."""
        self._has_to_exist()
        self._has_to_be_taken_over()
        its = self._its(project)
        option = its.its_option
        if number is not None and not number.isdecimal():
            raise Refusal(f"a ticket has a number. `swarmcafe tickets{option}` shows which there are")
        settings = self._looks.read(its, folders=True)[0] if number is None else None
        team = None if settings is None else settings.team
        with self._saved(its) as con:
            if number is not None:
                known_ticket(con, int(number), option)
                assert con is not None  # else no ticket is known
                parts = _all_about(con, int(number))
            elif con is None:
                write = f'`swarmcafe chat{option} write "#{for_wishes(team)}" "<what you want>"`'
                how = f"Say what you'd like to have: {write}"
                parts = [f"There are no tickets yet. {how}.", *_to_know(self._of_the_swarm(its))]
            else:
                parts = _overview(con, option, team, self._of_the_swarm(its))
        self._out.write("\n\n".join(parts) + "\n")
        return 0

    def _of_the_swarm(self, its: ProjectHome) -> list[str]:
        """Which services can't be reached, and why the project doesn't run."""
        home, project = self._home, its.name
        with only_reading(home.shared_database, home.copies, home, SHARED_CHAIN) as con:
            if con is None:
                return []
            row = con.execute("SELECT why FROM project WHERE name = ? AND why IS NOT NULL", (project,)).fetchone()
            why = [] if row is None else [f"The project {project} doesn't run: {row['why']}"]
            used = [cannot_be_used(one, home.option, self._clock()) for one in accounts(con)]
            return [*used, *outages(con).values(), *why]

    def _saved(self, project: ProjectHome) -> AbstractContextManager[sqlite3.Connection | None]:
        """What the project's swarm has saved, without its lock. None: it has never run."""
        return only_reading(project.database, project.copies, project.of, self._chain)

    # ---- projects, until there is a website --------------------------------------------------------------------------

    def projects(self, given: argparse.Namespace) -> int:
        """Shows them, or leaves what you want for the swarm."""
        yours = self._yours
        if given.what in ("add", "backup"):  # so you can begin with it
            self._create()
        self._has_to_exist()
        self._has_to_be_taken_over()
        match given.what:
            case "add":
                name, found = yours.add([asked_for(one) for one in given.addresses], given.name)
                self._now(f"The project {name} can be added. {FINDS_OUT}.", found.requirements())
            case "add-repository":
                names, found = yours.add_repository(given.project, [asked_for(one) for one in given.addresses])
                what = f"{listed(names)} can be added to {given.project}, which works on as before until then"
                self._now(f"{what}. {FINDS_OUT}.", found.requirements())
            case "adopt":
                yours.adopt(given.project, given.repository)
                self._now("An epic moves its gates and its tools into the repository. #help says which one it is.")
            case "archive":
                yours.archive(given.project)
                self._now(f"A merge that is running is finished, and all other work on {given.project} is halted.")
            case "unarchive":
                yours.unarchive(given.project)
                self._now(f"{given.project} goes on once its remotes can be used. If not, #help says why.")
            case "delete":
                yours.can_be_deleted(given.project)
                self._say(f"Everything that is here of {given.project} is removed for good: its tickets, its chat, all")
                self._say("branches that weren't pushed, and its settings. The remote isn't touched.")
                self._say(f"Type its name, {given.project}, to confirm it:")
                yours.delete(given.project, self._stdin.readline().strip())
                self._now("#help says when it's done.")
            case "backup":
                yours.back_up(given.address)
                self._now(f"Every change of the settings is pushed to {given.address}. That one has to be private.")
            case _:
                self._show_projects(yours, archived=given.archived)
        return 0

    def _show_projects(self, yours: Yours, *, archived: bool) -> None:
        lines: list[str] = []
        there, option = yours.projects(), self._home.option
        for one in there:
            if one.state == "archived" and not archived:
                continue
            new = "new. The next start of the swarm begins with it"
            lines.append(f"{one.name}: {new if one.state == 'new' else one.state.replace('_', ' ')}")
            lines += [f"    {line}" for line in (one.why or "").splitlines()]
            for repository in one.repositories:
                how = "adopted" if repository.adopted else "imported"
                lines.append(f"  {repository.name} ({how}): {repository.address}")
        hidden = [one.name for one in there if one.state == "archived"]
        if hidden and not archived:
            lines.append(f"{len(hidden)} archived. `swarmcafe projects --archived{option}` shows that too")
        if not there:
            lines.append(self._no_project())
        if asked := yours.coming():
            lines += ["", "What you asked for, and the swarm hasn't done yet:", *(f"- {one}" for one in asked)]
        self._out.write("\n".join(lines) + "\n")

    def _now(self, *what: str) -> None:
        home = self._home
        if in_use(home.shared_database):
            when = f"The swarm does it now. `swarmcafe chat{home.option}` shows #help"
        else:
            when = f"The next start of the swarm does it. `swarmcafe serve{home.option}` starts it"
        for line in (*what, f"{when}."):
            if line:
                self._say(line)

    # ---- remove -----------------------------------------------------------------------------------------------------

    def remove(self) -> int:
        home = self._home
        self._has_to_exist()
        databases = [home.shared_database, *(project.database for project in home.projects())]
        if is_from_before(home):
            databases.append(home.folder / "swarm.db")
        with ExitStack() as locks:
            for database in databases:
                with self._in_use():
                    locks.enter_context(take_lock(database, _holder("remove")))
            containers = self._containers(home.namespace, None)
            gone = containers.clean()
            jobs = machine_of(home, {}).clean()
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
        self._has_to_be_taken_over()
        if self._home.create():
            self._say(f"The namespace {self._home.namespace} is new. Its settings are in {self._home.settings}")

    def _has_to_exist(self) -> None:
        home = self._home
        if not home.folder.exists():
            there = sorted(path.name for path in _folders(home.root) if path not in (home.slots, home.holders))
            others = f"There is {', '.join(there)}" if there else "There are none at all"
            raise Refusal(f"there is no namespace {home.namespace}. {others}")

    def _has_to_be_taken_over(self) -> None:
        """Else nothing can be read in it, and nothing new may get there."""
        if is_from_before(self._home):
            raise Refusal(
                f"the namespace {self._home.namespace} is from before there could be several projects. "
                f"Run `swarmcafe serve{self._home.option}` first, which brings it up to date"
            )

    def _its(self, name: str | None) -> ProjectHome:
        """Without a name, the only one there is."""
        there = {one.name: one for one in self._home.projects()}
        if not there:
            raise Refusal(self._no_project())
        if name is None and len(there) == 1:
            return next(iter(there.values()))
        if name is None:
            raise Refusal(f"there are several projects, {listed(list(there))}. Say which one with `--project <name>`")
        if name not in there:
            raise Refusal(f"there is no project {name}, only {listed(list(there))}")
        return there[name]

    def _no_project(self) -> str:
        how = f"`swarmcafe projects add <address>#<branch>{self._home.option}`"
        return f"project: there is none. Add one with {how}"

    @contextmanager
    def _in_use(self) -> Generator[None]:
        try:
            yield
        except StoreInUse as used:
            who = used.holder or "another process"
            raise Refusal(
                f"the namespace {self._home.namespace} is in use by {who}. Stop that with Ctrl-C first"
            ) from None


# ---- what `tickets` shows -------------------------------------------------------------------------------------------


def _to_know(told: list[str]) -> list[str]:
    return ["What you have to know:\n" + "\n".join(f"- {one}" for one in told)] if told else []


def _overview(con: sqlite3.Connection, option: str, team: Team | None, more: list[str]) -> list[str]:
    """`more`: what you have to know beside what this database says."""
    refused = _refused(con)
    waits = {one.ticket: one for one in waiting.waiting(con, MACHINES, refused)}
    parts = [_epic(con, epic.id, waits) for epic in shown.open_epics(con)]
    parts += _to_know([*(one.text for one in known.told(con, MACHINES, refused, option, team)), *more])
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
    halted = {one.ticket for one in all_halted(con)}
    for row in there:
        id, itself = row["id"], row["id"] == epic
        name = "it" if itself else f"{row['level']} {id}"
        if id in works:
            who = "the swarm" if works[id] == SWARM else works[id]
            lines.append(f"  {who} {'is halted on' if id in halted else 'works on'} {name}")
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
    return [request.ticket(there), *([conversation(con, place, said)] if said else [])]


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
