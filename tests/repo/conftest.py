"""A project with a few commits, and a worktree manager for it."""

import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any, Self

import pytest

from swarm_cafe.repo.central import Access
from swarm_cafe.repo.epics import Epics
from swarm_cafe.repo.worktrees import Checkout, Source, Worktrees
from tests.support.git_daemon import serve

EPIC, OTHER_EPIC = 1, 2
CLEAN_UP = ("-c", "gc.reflogExpire=now", "-c", "gc.reflogExpireUnreachable=now", "gc", "--quiet", "--prune=now")


class Project:
    """An ordinary repository, as its owner uses it, and the remote with it. What is pushed there is in its files at
    once, and what is committed in it is there at once."""

    def __init__(self, path: Path):
        self.path = path
        path.mkdir()
        self.git("init", "--quiet", "--initial-branch=main")
        self.save({"a.txt": "one\ntwo\nthree\n", "docs/design/T1.md": "a rule\n", ".gitignore": "target/\n"}, "first")
        self.save({"src/main.txt": "code\n"}, "second")
        self.git("tag", "v1")
        self.git("branch", "somebodys")
        self.address = serve(path / ".git")

    @classmethod
    def at(cls, path: Path, address: str) -> Self:
        """One that is there already, and served."""
        there = cls.__new__(cls)
        there.path, there.address = path, address
        return there

    def git(self, *args: str) -> str:
        variables = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        variables |= {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
        who = ["-c", "user.name=Owner", "-c", "user.email=owner@example.com"]
        done = subprocess.run(
            ["git", *who, *args], cwd=self.path, env=variables, check=True, capture_output=True, text=True
        )
        return done.stdout.strip()

    def save(self, files: dict[str, str], message: str) -> None:
        write(self.path, files)
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", message)


class Manager(Worktrees):
    """With short ways to do what a coder's run does."""

    def __init__(self, folder: Path, project: str, main_branch: str = "main", access: Access | None = None):
        self.repo = folder / "repo.git"
        self.folder = folder / "worktrees"
        self.owners = folder / "worktree-owners"
        its = Source("shop", self.repo, project, main_branch, access)
        super().__init__([its], self.folder, "swarm/", owners=self.owners, versions=folder / "versions.git")
        self.follow = Epics(self)

    def prepare(self, epic: int, task: int, repository: str | None = None, **options: Any) -> Checkout:
        """The epic begins with its first task, if it hasn't before."""
        if self.central.commit(self.central.epic(epic)) is None:
            self.follow.begin(epic)
        return super().prepare(epic, task, repository, **options)

    def build(self, task: int, files: dict[str, str], *, epic: int = EPIC, work: int | None = None) -> str:
        checkout = self.prepare(epic, task)
        write(checkout.path, files)
        return self.hand_in(task, epic=epic, work=work)

    def hand_in(self, task: int, *, epic: int = EPIC, work: int | None = None) -> str:
        assert self.refused(task, epic=epic) == []
        return self.commit(epic, task, work or task * 10, "Ada", f"Build {task}", self.tree(epic))

    def refused(self, task: int, protected: tuple[str, ...] = (), *, epic: int = EPIC, **options: Any) -> list[str]:
        """What a hand-in of the files as they are is told."""
        return self.refusals(epic, task, self.tree(epic), protected, **options)

    def finish(self, task: int, *, epic: int = EPIC) -> str:
        merge = self.merge(epic, task, f"Task {task}")
        assert merge.commit is not None
        self.check_out(epic, merge.commit)
        assert self.advance(epic, merge.onto, merge.commit)
        self.drop_task(task)
        return merge.commit

    def show(self, *args: str) -> str:
        """What Git says about the central copy."""
        done = subprocess.run(["git", f"--git-dir={self.repo}", *args], check=True, capture_output=True)
        return os.fsdecode(done.stdout).strip()

    def clean_up(self) -> None:
        """What Git does by itself, only that it waits for weeks before it removes what no branch has."""
        self.show(*CLEAN_UP)

    def branches(self) -> list[str]:
        return self.show("for-each-ref", "--format=%(refname:short)", "refs/heads").split()

    def files(self, commit: str) -> list[str]:
        return [name for name in self.show("ls-tree", "-r", "-z", "--name-only", commit).split("\0") if name]


def nest(folder: Path) -> None:
    """Makes the folder a repository of its own, without any commit."""
    subprocess.run(["git", "init", "--quiet", str(folder)], check=True, capture_output=True)


def write(folder: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)


def read(checkout: Checkout, name: str) -> str:
    return (checkout.path / name).read_text()


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project(tmp_path / "project")


@pytest.fixture
def manager(tmp_path: Path, project: Project) -> Manager:
    return Manager(tmp_path / "namespace", project.address)


@pytest.fixture
def restarted(tmp_path: Path, project: Project) -> Callable[[], Manager]:
    """The manager of the next start, which only knows what is on the disk."""
    return lambda: Manager(tmp_path / "namespace", project.address)
