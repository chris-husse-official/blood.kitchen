"""Has a coder build one task in a repository of yours: `python -m checks.try_task <repository> <task-file>`.

It plays everybody but the coder: the epic with your yes, the plan, and both reviews. You answer the coder's
questions. Everything happens in a namespace of its own, and the repository is only read: a project is a remote, so this
serves a copy of it to this machine while it runs.
"""

import argparse
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import uuid
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import unquote, urlsplit

import yaml

from swarm_cafe import cli
from swarm_cafe.core import inputs as i
from swarm_cafe.core.core import Core
from swarm_cafe.core.shown import Task
from swarm_cafe.home import Damaged, Home, ProjectHome, remove_folder
from swarm_cafe.projects.accounts import Accounts, Asks
from swarm_cafe.projects.adding import hidden
from swarm_cafe.projects.projects import IDLE
from swarm_cafe.projects.settings import project_text, settings_of, write_project
from swarm_cafe.projects.store import Refusal as DatabaseRefusal
from swarm_cafe.projects.store import migrated_store
from swarm_cafe.providers import REAL, Provider
from swarm_cafe.repo.epics import Epics
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.repo.worktrees import has_scripts, worktrees_of
from swarm_cafe.runner.containers import BuildFailed, Containers, ContainersFailed
from swarm_cafe.runner.crew import Thinker
from swarm_cafe.runner.docker import Docker
from swarm_cafe.runner.gates import gates_in
from swarm_cafe.runner.swarm import WAIT, Swarm
from swarm_cafe.settings import GATES_YAML, Repository, Settings, Wrong
from swarm_cafe.store.db import Store, StoreInUse, take_lock
from swarm_cafe.store.versions import CHAIN, Chain
from swarm_cafe.workflow.types import CODER, DEV_LEAD, GATES, OWNER, QA_LEAD, Level, State
from tests.support.git_daemon import daemon

REVIEWERS = {State.CODE_REVIEW: DEV_LEAD, State.QA_REVIEW: QA_LEAD}


_SERVED = re.compile(r"git://127\.0\.0\.1:\d+/[^\s'\"]*")  # an address of `git daemon`


class Refusal(Exception):
    """What's wrong and what to do about it."""


@dataclass(frozen=True)
class Wanted:
    title: str
    text: str


def main() -> int:
    return run(
        sys.argv[1:],
        root=Path.home() / ".swarmcafe",
        containers=lambda namespace, project: Docker(namespace, project, (os.getuid(), os.getgid())),
        providers=REAL,
        clock=lambda: datetime.now(UTC),
        variables=os.environ,
        out=sys.stdout,
        stdin=sys.stdin,
    )


def run(
    arguments: list[str],
    *,
    root: Path,
    containers: Callable[[str, str | None], Containers],
    providers: Mapping[str, Provider],
    clock: Callable[[], datetime],
    variables: Mapping[str, str],
    out: TextIO,
    stdin: TextIO,
    chain: Chain = CHAIN,
) -> int:
    """0 when the task is built and merged. It has to be called in the main thread, which gets Ctrl-C."""
    parser = argparse.ArgumentParser(prog="just try-task", description=__doc__)
    parser.add_argument("repository", type=Path)
    parser.add_argument("task_file", type=Path, help="its first line is the title, the rest says what to build")
    given = parser.parse_args(arguments)

    def say(text: str) -> None:
        out.write(text + "\n")
        out.flush()

    try:
        wanted = _wanted(given.task_file)
        repository = _repository(given.repository)
        home = _home(root, repository, say)
        settings = _settings(home, providers)
        if (wrong := missing(_check(home, settings, repository), repository, settings.repository.branch)) is not None:
            where, how = home.settings / GATES / "check", f"cd {settings.repository.name} && <your command>"
            raise Refusal(f"check's command doesn't fit the project: {wrong}. Write another one into {where}: `{how}`")
        names = {employee.model.provider for employee in settings.employees if employee.role == CODER}
        used = [providers[name] for name in sorted(names)]
        for provider in used:
            _sign_in(home, provider, variables)
        ready = cli.run(
            ["check", "--namespace", home.namespace],
            root=root,
            containers=containers,
            providers=providers,
            clock=clock,
            out=out,
            err=out,
            stdin=stdin,
            only_coders=True,
            chain=chain,
        )
        if ready != 0:
            return 1
        docker = containers(home.namespace, home.name)
        with _store(home, clock(), say, chain) as store:
            try:
                worktrees = worktrees_of(home, settings)
                core = Core(store, clock, team=settings.team, repositories=tuple(worktrees.each))
                there = (core, settings, home, worktrees, docker, providers, clock, say)
                thinker = Thinker(containers(home.namespace, None), home.of.thinker, home.caches, settings.tools)
                happened = threading.Event()
                accounts = Accounts(home.of, clock, say, asks=Asks(providers, thinker, happened.set))
                swarm = Swarm(
                    *there,
                    allowed=lambda: settings.limits.coders - swarm.coders,
                    accounts=accounts,
                    stop_waiting=happened,
                    thinker=thinker,
                    only_coders=True,
                )
                try:
                    swarm.recover()
                    trying = _Try(store, core, swarm, accounts, clock, happened, Epics(worktrees), stdin, say)
                    task = trying.task(wanted)
                    stopped = trying.until_merged(task, used)
                finally:
                    accounts.stop()
                    thinker.stop()
                return _result(store, core, home, repository, settings, task, stopped, say)
            finally:
                docker.clean()
    except (Refusal, DatabaseRefusal, Damaged, BuildFailed, ContainersFailed, GitFailed, OSError) as refused:
        say(str(refused))
        return 1
    except KeyboardInterrupt:  # before any work runs
        return cli.STOPPED


# ---- before it starts -----------------------------------------------------------------------------------------------


def _wanted(file: Path) -> Wanted:
    title, _, text = file.read_text(encoding="utf-8").partition("\n")
    if not title.strip():
        raise Refusal(f"{file} has no title. Write it in the first line, and below it what to build")
    return Wanted(title.strip(), text.strip() or title.strip())


def _repository(path: Path) -> Path:
    path = path.resolve()
    if not path.is_dir() or _git(path, "rev-parse", "--git-dir") is None:
        raise Refusal(f"{path} is no Git repository. Give the folder of one")
    return path


def _home(root: Path, repository: Path, say: Callable[[str], None]) -> ProjectHome:
    """Of a namespace that belongs to this repository, with its settings and a new copy of it."""
    home = Home(root, "try-" + re.sub(r"[^A-Za-z0-9._-]", "-", repository.name))
    home.create()
    copy = home.folder / "repository.git"
    address = daemon().address(copy)
    if there := home.projects():
        file = there[0].settings / "project.yaml"
        text = file.read_text()
        its = _belongs_to(copy, text)
        if its is None:
            named = _address_in(text)
            address = "no address" if named is None else f"the address {hidden(named)}"
            raise Refusal(
                f"{file} has {address}, which isn't one of a copy that this serves, so nobody can say to which "
                f"repository the namespace {home.namespace} belongs. If it's {repository}, write "
                f"{daemon().address(repository)} there. Otherwise remove it with `swarmcafe remove{home.option}`"
            )
        if its != repository:
            raise Refusal(
                f"the namespace {home.namespace} belongs to {its} already, which has the same folder name. "
                f"Rename one of the two folders, or remove it with `swarmcafe remove{home.option}`"
            )
        _copy(repository, copy)
        file.write_text(_SERVED.sub(address, text))  # each time it's served at another port
        return there[0]
    _copy(repository, copy)
    project = home.project("project")
    write_project(project, project_text([Repository("project", address, "main", "rebase")]), GATES_YAML)
    say(f"Its settings are in {home.settings}. `tools` in gates.yaml has to have what the project needs.")
    return project


def _new(copy: Path) -> Path:
    """The next copy, until it's in the place of this one."""
    return copy.with_name(f"{copy.name}.new")


def _belongs_to(copy: Path, project: str) -> Path | None:
    """The repository of a namespace that is there. `project`: its settings, which once named the repository itself."""
    if there := next((one for one in (copy, _new(copy)) if one.exists()), None):
        its = _git(there, "config", "remote.origin.url")
        return None if its is None else Path(its.removesuffix("\n"))
    served = _SERVED.search(project)
    return None if served is None else Path(unquote(urlsplit(served[0]).path))


def _address_in(project: str) -> str | None:
    """The one in these settings, which can be broken by hand."""
    try:
        return str(yaml.safe_load(project)["repositories"][0]["address"])
    except yaml.YAMLError, KeyError, IndexError, TypeError:
        return None


def _copy(repository: Path, to: Path) -> None:
    """Its branches and tags as they are now."""
    new = _new(to)
    if new.exists():
        remove_folder(new)
    done = subprocess.run(
        ["git", "clone", "--quiet", "--bare", str(repository), str(new)], capture_output=True, text=True
    )
    if done.returncode != 0:
        raise Refusal(f"{repository} couldn't be copied: {done.stderr.strip()}")
    if to.exists():
        remove_folder(to)
    new.rename(to)


def _settings(home: ProjectHome, providers: Mapping[str, Provider]) -> Settings:
    try:
        return settings_of(home, providers)
    except Wrong as wrong:
        raise Refusal(f"{wrong}\nCorrect that in {home.of.settings}") from None


def _check(home: ProjectHome, settings: Settings, repository: Path) -> str:
    """What check runs, as the project and the settings are now."""

    def text(where: str, name: str) -> str | None:
        if where != GATES:
            return _git(repository, "cat-file", "blob", f"{settings.repository.branch}:{name}")
        file = home.settings / GATES / name
        return file.read_text() if file.exists() else None

    names = [settings.repository.name, *([GATES] if has_scripts(home) else [])]
    try:
        return gates_in(text, names, settings, home).check
    except Wrong as wrong:
        raise Refusal(str(wrong)) from None


def missing(command: str, repository: Path, branch: str) -> str | None:
    """What this command needs of the project and isn't there. A missing program is found when check runs.

    Only of a simple command. What a longer one needs, only a shell knows.
    """
    parts = shlex.shlex(command, posix=True, punctuation_chars=True)
    parts.whitespace_split, parts.commenters = True, ""
    try:
        words = list(parts)
    except ValueError:
        return None
    if any(re.fullmatch(r"[();<>|&]+", word) for word in words) or re.match(r"[A-Za-z_]\w*\+?=", command.lstrip()):
        return None
    if words[:1] == ["just"]:
        names = ("justfile", "Justfile", ".justfile")
        texts = [text for name in names if (text := _git(repository, "cat-file", "blob", f"{branch}:{name}"))]
        recipe = words[1] if len(words) > 1 and re.fullmatch(r"[\w-]+", words[1]) else None
        if not texts:
            return f"`{command}` needs a justfile, and {branch} has none"
        # what is imported can have it too
        there = rf"^@?{recipe}(\s[^\n]*)?:(?!=)|^alias\s+{recipe}\s|^import\b"
        if recipe is not None and not re.search(there, texts[0], re.MULTILINE):
            return f"the justfile of {branch} has no recipe {recipe}"
        return None
    script = words[1] if words[:1] in (["sh"], ["bash"]) and len(words) > 1 else next(iter(words), "")
    is_file = script != next(iter(words), "") or "/" in script
    if is_file and not script.startswith(("-", "/")):
        name = os.path.normpath(script)
        if _git(repository, "cat-file", "-e", f"{branch}:{name}") is None:
            return f"{branch} has no file {name}"
    return None


def _git(repository: Path, *arguments: str) -> str | None:
    """None: it failed."""
    done = subprocess.run(["git", "-C", str(repository), *arguments], capture_output=True, text=True, errors="replace")
    return done.stdout if done.returncode == 0 else None


def _sign_in(home: ProjectHome, provider: Provider, variables: Mapping[str, str]) -> None:
    """Only this command copies one. The namespaces of the product share nothing."""
    default = Home(home.of.root, "default")
    secret = variables.get(provider.secret_variable, "").strip() or default.sign_in(provider.name)
    if secret is None:
        raise Refusal(f"there is no sign-in for {provider.name}. {_how_to_sign_in(provider)}")
    home.save_sign_in(provider.name, secret)


def _how_to_sign_in(provider: Provider) -> str:
    return f"Set {provider.secret_variable}, or run `swarmcafe login {provider.name}`, and try again"


@contextmanager
def _store(home: ProjectHome, now: datetime, say: Callable[[str], None], chain: Chain) -> Generator[Store]:
    try:
        lock = take_lock(home.database, f"`just try-task`, process {os.getpid()}")
    except StoreInUse as used:
        who = used.holder or "another process"
        raise Refusal(f"the namespace {home.namespace} is in use by {who}. Stop that first") from None
    with lock, migrated_store(home, lock, now, say, chain) as store:
        yield store


# ---- while it runs --------------------------------------------------------------------------------------------------


class _Try:
    def __init__(
        self,
        store: Store,
        core: Core,
        swarm: Swarm,
        accounts: Accounts,
        clock: Callable[[], datetime],
        happened: threading.Event,
        epics: Epics,
        stdin: TextIO,
        say: Callable[[str], None],
    ):
        """`happened`: what the swarm sets when it would do something."""
        self._store = store
        self._core = core
        self._swarm = swarm
        self._accounts = accounts
        self._clock = clock
        self._happened = happened
        self._epics = epics
        self._stdin = stdin
        self._say = say

    def task(self, wanted: Wanted) -> int:
        """The one from before if it isn't finished, or else a new one. All others are cancelled."""
        open_ones = {one.ticket for one in self._core.waiting()} | {one.ticket for one in self._core.open_work()}
        found: Task | None = None
        epics: list[int] = []
        for ticket in sorted(open_ones):
            there = self._core.shown(ticket)
            assert there is not None
            if there.level == Level.EPIC:
                epics.append(ticket)
            elif there.level == Level.TASK and (there.title, there.text) == (wanted.title, wanted.text):
                found = self._core.task(ticket)
        for epic in epics:
            if found is None or epic != found.epic:
                self._hand_in(i.Cancel, ticket=epic)
        self._play()
        if found is not None:
            self._say(f"Going on with task {found.id}, which was begun before.")
            return found.id
        return self._new(wanted)

    def _new(self, wanted: Wanted) -> int:
        story = i.StoryText(wanted.title, wanted.text, {1: wanted.title})
        event = self._hand_in(i.WriteEpic, title=wanted.title, text=wanted.text, stories=(story,))
        epic, number = self._core.created(event)
        self._hand_in(i.Agree, ticket=epic, text="Yes")
        self._play()
        self._hand_in(i.RoomForEpic, ticket=epic)
        self._epics.begin(epic)
        self._hand_in(i.CheckedAgainstMain, ticket=epic)
        self._play()
        plan = i.TaskPlan(wanted.title, wanted.text, covers=(1,))
        [task] = self._core.created(self._hand_in(i.Plan, ticket=number, tasks=(plan,)))
        return task

    def until_merged(self, task: int, providers: list[Provider]) -> str | None:
        """Why it ended before that."""
        with cli.ctrl_c(self._say) as stop:
            try:
                while not stop.is_set():
                    self._happened.clear()
                    self._accounts.look(self._clock())
                    runs = self._swarm.tick()
                    self._play()
                    now = self._core.task(task)
                    assert now is not None
                    if now.state == State.DONE and not runs:
                        return None
                    if now.state in REVIEWERS:
                        self._hand_in(i.Review, ticket=task, role=REVIEWERS[now.state], sha=self._commit(task))
                    elif now.state == State.BLOCKED:
                        if (answer := self._answer(task)) is None:
                            return "it waits for your answer"
                        self._hand_in(i.Reply, ticket=task, role=OWNER, text=answer)
                    elif refused := self._refused(providers):
                        return f"{refused.name} refused the sign-in. {_how_to_sign_in(refused)}"
                    elif runs:
                        self._happened.wait(WAIT)
                    elif now.state != State.DONE:
                        stop.wait(IDLE)
                return "you stopped it"
            finally:
                self._swarm.stop()

    def _play(self) -> None:
        """Everything that a model is asked gets a yes."""
        self._core.run_until_quiet()
        while questions := self._core.questions():
            asked = questions[0]
            answers = dict.fromkeys(asked.transitions, True)
            self._hand_in(i.LlmAnswer, ticket=asked.ticket, question=asked.id, answers=answers)
            self._core.run_until_quiet()

    def _answer(self, task: int) -> str | None:
        """None: there is none."""
        there = self._core.shown(task)
        assert there is not None
        asked = there.questions[-1]
        by, role = (who.replace("_", " ") for who in (asked.by, asked.role))
        self._say(f"\nThe {by} asks the {role}: {asked.text}\nYour answer, in one line:")
        # Ctrl-C has to end the reading
        before = signal.signal(signal.SIGINT, signal.default_int_handler)
        try:
            while line := self._stdin.readline():
                if line.strip():
                    return line.strip()
        except KeyboardInterrupt:
            pass
        finally:
            signal.signal(signal.SIGINT, before)
        return None

    def _refused(self, providers: list[Provider]) -> Provider | None:
        return next((provider for provider in providers if self._accounts.is_refused(provider.name)), None)

    def _commit(self, task: int) -> str:
        """The last one that was handed in."""
        query = "SELECT sha FROM result WHERE ticket = ? AND kind = 'commit' AND late = 0 ORDER BY id DESC LIMIT 1"
        with self._store.transaction() as con:
            return con.execute(query, (task,)).fetchone()[0]

    def _hand_in(self, kind: Callable[..., i.Input], **values: Any) -> int:
        return self._core.hand_in(kind(id=f"try-{uuid.uuid4()}", **values))


# ---- afterwards -----------------------------------------------------------------------------------------------------


def _result(
    store: Store,
    core: Core,
    home: ProjectHome,
    repository: Path,
    settings: Settings,
    number: int,
    stopped: str | None,
    say: Callable[[str], None],
) -> int:
    task = core.task(number)
    assert task is not None
    with store.transaction() as con:
        runs = con.execute("SELECT file, how, cost FROM run WHERE ticket = ? ORDER BY id", (number,)).fetchall()
    cost = sum(run["cost"] or 0 for run in runs)
    if stopped is None:
        say(f"\nTask {number} is built and merged into its epic's branch: {task.title}")
    else:
        say(f"\nTask {number} isn't finished, because {stopped}. The same command goes on with it.")
    say(f"It cost ${cost:.2f}. What happened in each run:")
    for one in runs:
        say(f"  {one['file']} ({str(one['how']).replace('_', ' ')})")
    if stopped is None:
        branch = f"{settings.branch_prefix}epic-{task.epic}"
        fetch = ["git", "-C", str(repository), "fetch", str(home.repo), f"{branch}:{branch}"]
        say(f"To get it as the branch {branch} of your repository:\n  {shlex.join(fetch)}")
    return 0 if stopped is None else 1


if __name__ == "__main__":
    sys.exit(main())
