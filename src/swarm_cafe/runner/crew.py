"""The containers of the agents. Each agent lives in one, and a run or a check borrows it.

A run takes an idle agent of its employee. Only when all of them are busy, a new one starts, with its container. They
stay until the swarm stops, so there are never more than things that once went on at the same time.
"""

import threading
from collections import Counter
from collections.abc import Generator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from pathlib import Path

from swarm_cafe.home import Home
from swarm_cafe.runner.containers import (
    Container,
    Containers,
    ContainersFailed,
    Identity,
    Mount,
    identity,
    is_same,
    package_folders,
)
from swarm_cafe.settings import Settings, Tools
from swarm_cafe.workflow.types import CODER

THINKER = "thinker"

type _Who = tuple[str, bool]  # an employee, and whether it works in CI


@dataclass(frozen=True, eq=False)
class _Instance:
    who: _Who
    container: Container
    places: Mapping[Path, Identity]  # what is mounted in it


class Crew:
    def __init__(self, containers: Containers, home: Home, settings: Settings):
        self._containers = containers
        self._home = home
        self._settings = settings
        self._lock = threading.Lock()  # never held while a container starts or ends
        self._there: list[_Instance] = []
        self._idle: list[_Instance] = []
        self._numbers = Counter[str]()  # the last one of each role. None is used twice
        self._asking = threading.Lock()  # held while the one for questions starts
        self._thinker: Container | None = None

    def agent(self, employee: str, *, ci: bool = False) -> AbstractContextManager[Container]:
        """An agent of this employee that nobody else has meanwhile. Raises `ContainersFailed`.

        Afterwards nothing of what ran in it is left. `ci`: it works in CI's worktree, with CI's package folders.
        """
        return self._lent([(employee, ci)])

    def coder(self) -> AbstractContextManager[Container]:
        """For a check that no agent runs. It never waits for a coder: when all are busy, there is one more."""
        return self._lent([(one.name, False) for one in self._settings.employees if one.role == CODER])

    def thinker(self) -> Container:
        """The one that answers questions, several at once. It sees no files of the project."""
        with self._asking:
            if self._thinker is None or not self._thinker.is_there():
                if self._thinker is not None:
                    self._thinker.stop()
                    self._thinker = None
                packages, _ = package_folders(self._home.caches, self._settings.tools)
                self._thinker = self._containers.begin(THINKER, self._home.agents / THINKER, packages)
            return self._thinker

    def stop(self) -> None:
        """All of them. Nobody may need one any more."""
        with self._lock:
            there = [one.container for one in self._there]
            self._there.clear()
            self._idle.clear()
        with self._asking:
            if self._thinker is not None:
                there.append(self._thinker)
                self._thinker = None
        with ThreadPoolExecutor() as at_once:
            for one in there:
                at_once.submit(one.stop)

    @contextmanager
    def _lent(self, whose: Sequence[_Who]) -> Generator[Container]:
        """An idle one of these, or else a new one of the first."""
        one = self._take(whose) or self._begin(whose[0])
        try:
            yield one.container
        finally:
            self._give_back(one)

    def _take(self, whose: Sequence[_Who]) -> _Instance | None:
        while True:
            with self._lock:
                found = next((one for one in self._idle if one.who in whose), None)
                if found is None:
                    return None
                self._idle.remove(found)
            if found.container.is_there() and all(is_same(*place) for place in found.places.items()):
                return found
            self._end(found)

    def _begin(self, who: _Who) -> _Instance:
        employee, ci = who
        role = next(one.role for one in self._settings.employees if one.name == employee)
        with self._lock:
            self._numbers[role] += 1
            name = f"{role}-{self._numbers[role]}"
        mounts = what_it_sees(self._home, self._settings.tools, ci=ci)
        places = {mount.source: identity(mount.source) for mount in mounts}
        one = _Instance(who, self._containers.begin(name, self._home.agents / name, mounts), places)
        with self._lock:
            self._there.append(one)
        return one

    def _give_back(self, one: _Instance) -> None:
        try:
            one.container.clear()
        except ContainersFailed:
            self._end(one)
        else:
            with self._lock:
                self._idle.append(one)

    def _end(self, one: _Instance) -> None:
        with self._lock:
            if one in self._there:
                self._there.remove(one)
        one.container.stop()


def what_it_sees(home: Home, tools: Tools, *, ci: bool = False) -> tuple[Mount, ...]:
    """What is mounted in the container of an agent. Only a package folder can be at another path than the machine's."""
    packages, _ = package_folders(home.ci_caches if ci else home.caches, tools)
    home.slots.mkdir(parents=True, exist_ok=True)
    for file in list(home.slots.glob("*/*")):
        if file.suffix != ".lock":  # versions before kept there who holds a slot, also for other swarms
            file.unlink(missing_ok=True)
    if ci:  # check runs there too, on what the CI agent hands in
        return (Mount(home.ci_worktree, writable=True), Mount(home.repo), *packages, Mount(home.slots))
    home.worktrees.mkdir(parents=True, exist_ok=True)
    return (Mount(home.worktrees, writable=True), Mount(home.repo), *packages, Mount(home.slots))
