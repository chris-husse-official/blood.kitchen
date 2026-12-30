"""Plays a script and kills itself: `python -m tests.crash.run_epic <db> <script> <n> [--changes]`.

The process gets SIGKILL right after its n-th commit, so nothing is closed and nothing is cleaned up. With `--changes`
only the commits count that changed what is on the disk. With 0 it plays to the end.

`crashes` does that for every commit of a script, in one process instead of thousands.

`on_github` has a whole swarm for an epic that is merged on GitHub. That one is killed where something is done outside
of the database.
"""

import argparse
import os
import shutil
import signal
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from swarm_cafe.repo.git import Git
from tests.repo.conftest import Project
from tests.support.containers import Local
from tests.support.fake_github import FakeGitHub
from tests.support.played import saved
from tests.support.scripts import DETOURS, MAIN, MAIN_NAME
from tests.support.swarms import HAND_IN, SwarmUnderTest, swarm
from tests.support.team import Script, open_core, play

SCRIPTS: dict[str, Script] = {MAIN_NAME: MAIN, **DETOURS}


@dataclass
class Disk:
    """The files of a database. SQLite makes the third one, `-shm`, again after a crash, so nothing depends on it."""

    path: Path
    before: list[bytes] = field(default_factory=list[bytes])

    def files(self) -> Iterator[Path]:
        yield from (file for file in (self.path, Path(f"{self.path}-wal")) if file.exists())

    def changed(self) -> bool:
        now = [file.read_bytes() for file in self.files()]
        before, self.before = self.before, now
        return now != before


def kill_me() -> None:
    os.kill(os.getpid(), signal.SIGKILL)


def dies_with_a_copy(disk: Disk, folder: Path) -> Path:
    """A process that was forked right after a commit copies the files as they are then, and is killed."""
    process = os.fork()
    if process == 0:
        try:
            for file in disk.files():
                shutil.copyfile(file, folder / file.name)
            kill_me()
        finally:
            os._exit(1)  # it must never go on with the play
    _, status = os.waitpid(process, 0)
    if not os.WIFSIGNALED(status) or os.WTERMSIG(status) != signal.SIGKILL:
        raise RuntimeError(f"the process should have been killed, but ended with {status}")
    return folder / disk.path.name


@dataclass
class Crashes:
    commits: int = 0
    changes: int = 0  # how many of them left something new on the disk
    played: list[int] = field(default_factory=list[int])  # after which commits it was started again
    different: list[str] = field(default_factory=list[str])  # those after which it didn't end the same way


def end(path: Path, script: Script) -> dict[str, list[tuple[Any, ...]]]:
    """Starts it with what is there, plays on to the end, and gives back everything that is saved then."""
    with open_core(path, script) as core:
        play(core, script)
        return saved(core._store)


def crashes(folder: Path, script: Script, share: int = 0, of: int = 1) -> Crashes:
    """Plays a script, and crashes after every commit.

    Most commits only end a look at the database and leave the same bytes on the disk as the one before. A crash there
    is the same crash, so it's only started again after those that changed something. `share` picks one in `of` of them.
    """
    folder.mkdir()
    expected = end(folder / "expected.db", script)
    disk = Disk(folder / "swarm.db")
    seen = Crashes()

    def crash() -> None:
        seen.commits += 1
        if not disk.changed():
            return
        seen.changes += 1
        if seen.changes % of != share:
            return
        seen.played.append(seen.commits)
        crashed = folder / "crashed"
        crashed.mkdir()
        try:
            now = end(dies_with_a_copy(disk, crashed), script)
            tables = [table for table in expected if now.get(table) != expected[table]]
            if tables:
                seen.different.append(f"after commit {seen.commits} it ends with other rows in {', '.join(tables)}")
        except Exception as error:  # the other commits are still tried
            seen.different.append(f"after commit {seen.commits} it doesn't go on: {type(error).__name__}: {error}")
        finally:
            shutil.rmtree(crashed)

    with open_core(disk.path, script, on_commit=crash) as core:
        play(core, script)
    return seen


# ---- on GitHub ------------------------------------------------------------------------------------------------------

BUILDS = f"echo one > one\n{HAND_IN}"
# where the swarm asks GitHub for something, or keeps what came of it
THERE = [
    *("pushed", "epic is open", "the project's CI has ended", "merge begins", "asked github to merge"),
    *("github has merged", "main has it", "merge handed in", "news saved"),
]
BEFORE = [
    *(
        "taken",
        "container started",
        "agent works",
        "gate runs",
        "tree checked",
        "commit known",
        "committed",
        "reviewed",
    ),
    *("merge computed", "merge checked", "branch moved", "result handed in"),
    *("epic work taken", "main computed", "main checked", "main is in"),
]
AFTER = ["told"]


@contextmanager
def on_github(folder: Path) -> Generator[tuple[SwarmUnderTest, FakeGitHub, Project]]:
    """Whatever was killed, no container may be left at the end."""
    project, containers = Project(folder / "project"), Local()
    try:
        with (
            FakeGitHub(Git(project.path / ".git")) as github,
            swarm(folder, project, containers=containers, says=[], on_github=github) as there,
        ):
            github.required_checks = ("verify",)
            github.ci = lambda commit: github.check("verify", commit, "success")
            yield there, github, project
        assert containers.left() == []
    finally:
        containers.clean()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m tests.crash.run_epic")
    parser.add_argument("db", type=Path)
    parser.add_argument("script", choices=SCRIPTS)
    parser.add_argument("n", type=int, help="after which commit it's killed; 0: never")
    parser.add_argument("--changes", action="store_true", help="count only commits that changed something")
    options = parser.parse_args()
    disk = Disk(options.db)
    disk.changed()  # what is there already is no change
    left: int = options.n

    def count() -> None:
        nonlocal left
        if options.changes and not disk.changed():
            return
        left -= 1
        if left == 0:
            kill_me()

    end_of = SCRIPTS[options.script]
    with open_core(options.db, end_of, on_commit=count) as core:
        play(core, end_of)


if __name__ == "__main__":
    main()
