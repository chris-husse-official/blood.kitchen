"""A project whose pictures are in Git LFS, with a branch that can be reviewed."""

import hashlib
import json
import os
import shutil
import signal
import subprocess
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

from reviews import changes, rounds, server
from reviews.rounds import Answer

APPROVED = Answer("approved", "", None)


def commented(comment: str, group: str | None = None) -> Answer:
    return Answer("commented", comment, group)


def drawn(look: str) -> bytes:
    """A stand-in for a picture. Nobody here looks inside."""
    return f"\x89PNG {look}\n".encode("latin-1")


def name_of(look: str) -> str:
    return hashlib.sha256(drawn(look)).hexdigest()


class Repository:
    """`main` has three pictures, and the branch `feature/look` starts there."""

    def __init__(self, path: Path):
        self.root = path / "project"
        self.origin = path / "origin.git"

    def create(self) -> None:
        self.root.mkdir()
        self.git("init", "--quiet", "--bare", "--initial-branch=main", str(self.origin))
        self.git("init", "--quiet", "--initial-branch=main")
        self.git("remote", "add", "origin", self.origin.as_uri())
        self.git("lfs", "install", "--local")
        (self.root / ".gitattributes").write_text("web/pictures/*.png filter=lfs diff=lfs merge=lfs -text\n")
        (self.root / ".gitignore").write_text(".cache/\n")
        for story in ("button--main", "button--plain", "sidebar--empty"):
            self.draw(story, f"{story} on main")
        self.commit("first")
        self.git("push", "--quiet", "origin", "main")
        self.git("switch", "--quiet", "--create", "feature/look")

    def git(self, *args: str) -> str:
        variables = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        variables |= {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
        who = ["-c", "user.name=Owner", "-c", "user.email=owner@example.com"]
        done = subprocess.run(["git", *who, *args], cwd=self.root, env=variables, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def picture(self, story: str) -> Path:
        return self.root / f"web/pictures/{story}.png"

    def draw(self, story: str, look: str) -> None:
        self.picture(story).parent.mkdir(parents=True, exist_ok=True)
        self.picture(story).write_bytes(drawn(look))

    def commit(self, message: str = "a change") -> None:
        self.git("add", "--all")
        self.git("commit", "--quiet", "--allow-empty", "-m", message)

    def change_on_main_and_rebase(self, story: str, look: str = "changed on main") -> None:
        """The branch keeps its own pictures."""
        self.commit("the branch so far")
        self.git("switch", "--quiet", "main")
        self.draw(story, look)
        self.commit("somebody else's")
        self.git("push", "--quiet", "origin", "main")
        self.git("switch", "--quiet", "feature/look")
        self.git("rebase", "--quiet", "-X", "theirs", "main")

    def forget_lfs(self) -> None:
        """As after a checkout without the pictures: there are only pointers."""
        self.git("lfs", "uninstall", "--local")
        for file in self.root.glob("web/pictures/*.png"):
            file.unlink()
        self.git("-c", "filter.lfs.required=false", "checkout", "--", "web/pictures")
        shutil.rmtree(self.root / ".git/lfs/objects")

    def judge(self, **others: str) -> None:
        """Verdicts for all that have none: expected, in no group."""
        verdict = {"bucket": "expected", "reason": "It was asked for", "group": None} | others
        entries = [{"story": pair["story"], **verdict} for pair in rounds.prepare(self.root)["to_judge"]]
        rounds.judge(self.root, entries)

    def answer(self, stories: list[str], answer: Answer | None) -> None:
        """As the page does: for the pictures it shows."""
        folder = rounds.current(self.root)
        review = rounds.review(folder)
        shown = review["screens"] + [screen for closed in review["closed"] for screen in closed["screens"]]
        pairs = {screen["story"]: changes.Pair(screen["story"], screen["before"], screen["after"]) for screen in shown}
        rounds.answer(folder, [pairs[story] for story in stories], answer)

    def review(self, answers: dict[str, Answer], others: Answer | None = APPROVED) -> list[dict[str, Any]]:
        """A whole round. Returns the findings."""
        self.judge()
        folder = rounds.current(self.root)
        for screen in rounds.review(folder)["screens"]:
            self.answer([screen["story"]], answers.get(screen["story"], others))
        assert rounds.done(folder) == []
        return rounds.finish(self.root)["findings"]

    def pair(self, story: str) -> changes.Pair:
        return next(pair for pair in changes.changed(self.root) if pair.story == story)


@pytest.fixture(scope="session")
def template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Copying it is many times faster than creating it for every test."""
    folder = tmp_path_factory.mktemp("template")
    Repository(folder).create()
    return folder


@pytest.fixture
def repository(tmp_path: Path, template: Path) -> Generator[Repository]:
    shutil.copytree(template, tmp_path, dirs_exist_ok=True)
    repository = Repository(tmp_path)
    repository.git("remote", "set-url", "origin", repository.origin.as_uri())
    yield repository
    for about in repository.root.glob(".cache/reviews/*/*/server.json"):
        if server.runs(about.parent):
            os.kill(json.loads(about.read_text())["pid"], signal.SIGKILL)
