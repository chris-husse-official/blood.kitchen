"""The swarm is killed at each point at which it saves something about its projects, and that ends as it would have
without it.

At each of these points, the files of the swarm are copied as they are then. Afterwards a new one starts with each copy,
and has to come to the same end.
"""

import os
import re
import shutil
import subprocess
import threading
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.chat.chat import Chat
from swarm_cafe.core.core import Core
from swarm_cafe.projects.store import SharedStore
from swarm_cafe.repo.git import Git
from swarm_cafe.repo.settings_repository import BY_HAND
from tests.support.projects import Together, running

TRIED = {"ci-worktree", "agents", ".holders"}  # the folders of these


@dataclass
class Copies:
    """Of the swarm's folder, after everything that is saved from a certain point on."""

    home: Path
    folder: Path
    begins: Callable[[str], bool]  # with this one
    points: list[str] = field(default_factory=list[str])
    on: bool = False
    over: bool = False
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def reached(self, point: str) -> None:
        with self._lock:
            self.on = not self.over and (self.on or self.begins(point))
            if self.on:
                # a process of its own, since closing a database here would let go of the locks that SQLite has
                subprocess.run(["cp", "-a", self.home, self.folder / str(len(self.points))], check=True)
                self.points.append(point)

    def has(self, path: str | Path) -> bool:
        """Something that a start goes on with. What is only there while a gate or an agent runs, it makes anew."""
        there = Path(path)
        return there.is_relative_to(self.home) and TRIED.isdisjoint(there.relative_to(self.home).parts)

    def put_back(self, number: int) -> None:
        shutil.rmtree(self.home)
        os.rename(self.folder / str(number), self.home)


def _keeps(args: tuple[str, ...]) -> bool:
    """Not when only what a worktree has checked out is another commit."""
    return args[0] == "update-ref" and args[1] != "--no-deref"


@contextmanager
def copied(there: Together, begins: Callable[[str], bool]) -> Generator[Copies]:
    folder = there.root / "copies"
    folder.mkdir()
    copies = Copies(there.root / "home", folder, begins)

    def after(patch: pytest.MonkeyPatch, where: Any, name: str, says: Callable[..., str | None]) -> None:
        real = getattr(where, name)

        def does(*args: Any, **others: Any) -> Any:
            done = real(*args, **others)
            if (point := says(*args)) is not None:
                copies.reached(point)
            return done

        patch.setattr(where, name, does)

    with pytest.MonkeyPatch.context() as patch:
        after(patch, os, "replace", lambda _, new: f"file {Path(new).name}" if copies.has(new) else None)
        after(patch, shutil, "rmtree", lambda path, *_: f"removed {Path(path).name}" if copies.has(path) else None)
        after(patch, Git, "run", lambda _, *args: " ".join(args[:3]) if _keeps(args) else None)
        after(patch, Core, "ready_at_once", lambda *_: "the first epic")
        after(patch, Chat, "tell", lambda _, told: f"in the chat: {told.key}")
        after(patch, SharedStore, "comes_to", lambda _, name, state, *why: f"{name} is {state}")
        after(patch, SharedStore, "begins", lambda _, order: f"begins {order}")
        after(patch, SharedStore, "tell", lambda _, key, text: f"told: {key}")
        after(patch, SharedStore, "forget", lambda _, name: f"{name} is forgotten")
        yield copies


def files(folder: Path) -> Mapping[str, bytes]:
    return {str(one.relative_to(folder)): one.read_bytes() for one in sorted(folder.rglob("*")) if one.is_file()}


def outcome(there: Together) -> Mapping[str, Any]:
    """Everything that can be different after a kill."""
    home, found = there.home, dict[str, Any]()
    settings = Git(home.settings / ".git")
    found["states"] = {one.name: (one.state, one.why, one.repositories) for one in there.outer.list()}
    # a deleted project's settings, with its address, can be gone by the time you're told
    found["told"] = [re.sub(r"1 second| \(git://[^)]*\)", "", text) for text in there.told()]
    found["settings"] = {name: text for name, text in files(home.settings).items() if not name.startswith(".git/")}
    history = settings.run("log", "--format=%s").decode().splitlines()
    found["history"] = [what for what in history if what != BY_HAND]  # each start commits what isn't yet
    found["imports"] = sorted(str(one.relative_to(home.imports)) for one in home.imports.rglob("*"))
    found["copies"] = sorted(one.name for one in home.folder.glob("projects/*/*.git"))
    for name in there.states():
        if there.is_open(name):
            one = there[name]
            epics = one.all("SELECT id FROM ticket WHERE level = 'epic' ORDER BY id")
            stories = one.all("SELECT id FROM ticket WHERE level = 'story' ORDER BY id")
            shown = [one.core.shown(number) for (number,) in [*epics, *stories]]
            found[f"tickets of {name}"] = [(ticket.title, ticket.text) for ticket in shown if ticket is not None]
            found[f"asked in {name}"] = [text for _, text in one.said("#general")]
    return found


def the_same_after_each_kill(
    there: Together, begins: Callable[[str], bool], over: Callable[[Together], object], *has: str
) -> None:
    """`over`: the import has ended, and nothing of it goes on. `has`: points that have to be among them."""
    with copied(there, begins) as copies:
        there.until(lambda: over(there))
        there.settle()
        copies.over = True
    right = outcome(there)
    there.close()
    assert all(any(point.startswith(one) for point in copies.points) for one in has), "\n".join(copies.points)
    print(f"killed at {len(copies.points)} points")
    try:
        for number, point in enumerate(copies.points):
            copies.put_back(number)
            again = Together(there.root, clock=there.clock)
            again.projects = there.projects
            with running(again):
                again.until(partial(over, again))
                again.settle()
                now = outcome(again)
                different = {name: (now.get(name), there) for name, there in right.items() if now.get(name) != there}
                assert not different and now.keys() == right.keys(), f"killed after {number}, {point}: {different}"
    finally:
        shutil.rmtree(there.root / "copies")
        there.open()  # whoever has opened it closes it
