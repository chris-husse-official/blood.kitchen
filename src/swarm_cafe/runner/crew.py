"""The containers of the agents. Each agent lives in one, and a run or a check borrows it.

A run takes an idle agent of its employee whose container has the tools of what it works on. Only when there is none, a
new one starts, with its container. They stay until the swarm stops, or until no epic needs their tools any more.

The one that answers questions is no agent, and belongs to no project.
"""

import threading
from collections import Counter
from collections.abc import Generator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from pathlib import Path

from swarm_cafe.home import ProjectHome
from swarm_cafe.runner.containers import (
    Container,
    Containers,
    ContainersFailed,
    Identity,
    Image,
    Mount,
    identity,
    is_same,
    package_folders,
)
from swarm_cafe.settings import Settings, Tools
from swarm_cafe.workflow.types import CI_AGENT, CODER

THINKER = "thinker"

type _Who = tuple[str, bool]  # an employee, and whether it works in CI


@dataclass(frozen=True, eq=False)
class _Instance:
    who: _Who
    container: Container
    places: Mapping[Path, Identity]  # what is mounted in it


class Crew:
    def __init__(self, containers: Containers, home: ProjectHome, settings: Settings):
        self._containers = containers
        self._home = home
        self._settings = settings
        self._lock = threading.Lock()  # never held while a container starts or ends
        self._there: list[_Instance] = []
        self._idle: list[_Instance] = []
        self._ending: list[threading.Thread] = []  # each ends some that nobody needs
        self._numbers = Counter[str]()  # the last one of each role. None is used twice
        self._building: list[tuple[Tools, threading.Lock]] = []  # held while an image with these tools is built

    def image(self, tools: Tools) -> Image:
        """With these tools. It's built if there is none yet. Raises `BuildFailed` and `ContainersFailed`."""
        with self._lock:
            building = next((lock for one, lock in self._building if one == tools), None)
            if building is None:
                building = threading.Lock()
                self._building.append((tools, building))
        with building:
            return self._containers.build(tools)

    def agent(
        self, employee: str, image: Image | None = None, *, ci: bool = False
    ) -> AbstractContextManager[Container]:
        """An agent of this employee that nobody else has meanwhile. Raises `ContainersFailed`.

        Afterwards nothing of what ran in it is left. `image`: the one its container has, or else that of the settings.
        `ci`: it works in CI's worktree, with CI's package folders.
        """
        return self._lent([(employee, ci)], image)

    def for_check(self, image: Image | None = None, *, ci: bool = False) -> AbstractContextManager[Container]:
        """A coder that runs check for somebody else, or in CI's worktree a CI agent. It never waits for one: when all
        are busy, there is one more."""
        role = CI_AGENT if ci else CODER
        return self._lent([(one.name, ci) for one in self._settings.employees if one.role == role], image)

    def idle_tools(self) -> list[Tools]:
        with self._lock:
            return [one.container.image.tools for one in self._idle]

    def keep_only(self, needed: Sequence[Tools]) -> None:
        """Ends the idle agents whose container has other tools. Nobody waits for that, since what they've written can
        be many files."""
        with self._lock:
            over = [one for one in self._idle if one.container.image.tools not in needed]
            self._idle = [one for one in self._idle if one not in over]
        self._ending = [thread for thread in self._ending if thread.is_alive()]
        for one in over:
            self._ending.append(thread := threading.Thread(target=self._end, args=(one,), name="an agent ends"))
            thread.start()

    def stop(self) -> None:
        """All of them. Nobody may need one any more."""
        for thread in self._ending:
            thread.join()
        with self._lock:
            there = [one.container for one in self._there]
            self._there.clear()
            self._idle.clear()
        with ThreadPoolExecutor() as at_once:
            for one in there:
                at_once.submit(one.stop)

    @contextmanager
    def _lent(self, whose: Sequence[_Who], image: Image | None) -> Generator[Container]:
        """An idle one of these, or else a new one of the first."""
        image = image or self.image(self._settings.tools)
        one = self._take(whose, image) or self._begin(whose[0], image)
        try:
            yield one.container
        finally:
            self._give_back(one)

    def _take(self, whose: Sequence[_Who], image: Image) -> _Instance | None:
        while True:
            with self._lock:
                found = next(
                    (one for one in self._idle if one.who in whose and one.container.image.tools == image.tools), None
                )
                if found is None:
                    return None
                self._idle.remove(found)
            if found.container.is_there() and all(is_same(*place) for place in found.places.items()):
                return found
            self._end(found)

    def _begin(self, who: _Who, image: Image) -> _Instance:
        employee, ci = who
        role = next(one.role for one in self._settings.employees if one.name == employee)
        with self._lock:
            self._numbers[role] += 1
            name = f"{role}-{self._numbers[role]}"
        mounts = what_it_sees(self._home, self._settings, image.tools, ci=ci)
        places = {mount.source: identity(mount.source) for mount in mounts}
        one = _Instance(who, self._containers.begin(name, self._home.agents / name, mounts, image), places)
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


class Thinker:
    """The container that answers questions, several at once, for all projects. It sees no files of any of them. The
    other agents that are in no crew have one like it, with what they may see."""

    def __init__(
        self,
        containers: Containers,
        folder: Path,
        caches: Path,
        tools: Tools,
        *,
        name: str = THINKER,
        sees: tuple[Mount, ...] = (),
        images: Containers | None = None,
    ):
        """`containers`: those that belong to no project, or to the one that it's for. `caches`: where its package
        folders are. `images`: whose image it has, when that belongs to somebody else than its container."""
        self._name = name
        self._sees = sees
        self._containers = containers
        self._images = images or containers
        self._folder = folder
        self.caches = caches
        self.tools = tools
        self._starting = threading.Lock()  # held while it starts or ends
        self._there: Container | None = None
        self._asked = 0  # questions that it answers now

    @contextmanager
    def lent(self) -> Generator[Container]:
        """For one question. When nobody else asks anything at the end, nothing is left of what was asked: the next
        question can be about another project. Raises `BuildFailed` and `ContainersFailed`."""
        there = self._begun()
        try:
            yield there
        finally:
            with self._starting:
                self._asked -= 1
                if self._asked == 0 and self._there is not None:
                    try:
                        self._there.clear()
                    except ContainersFailed:
                        self._there.stop()
                        self._there = None

    def _begun(self) -> Container:
        """It starts when it's needed first, or when it's gone."""
        with self._starting:
            if self._there is None or not self._there.is_there():
                if self._there is not None:
                    self._there.stop()
                    self._there = None
                packages, _ = package_folders(self.caches, self.tools)
                self._there = self._containers.begin(
                    self._name, self._folder, (*self._sees, *packages), self._images.build(self.tools)
                )
            self._asked += 1
            return self._there

    def stop(self) -> None:
        """Nobody may need it any more."""
        with self._starting:
            if self._there is not None:
                self._there.stop()
                self._there = None


def what_it_sees(home: ProjectHome, settings: Settings, tools: Tools, *, ci: bool = False) -> tuple[Mount, ...]:
    """What is mounted in the container of an agent. Only a package folder can be at another path than the machine's."""
    packages, _ = package_folders(home.ci_caches if ci else home.caches, tools)
    home.slots.mkdir(parents=True, exist_ok=True)
    for file in list(home.slots.glob("*/*")):
        if file.suffix != ".lock":  # versions before kept there who holds a slot, also for other swarms
            file.unlink(missing_ok=True)
    # but not that of the settings, which has the gates of every project
    copies = [Mount(home.repo), *(Mount(home.repository(one.name)) for one in settings.repositories[1:])]
    if ci:  # check runs there too, on what the CI agent hands in
        return (Mount(home.ci_worktree, writable=True), *copies, *packages, Mount(home.slots))
    home.worktrees.mkdir(parents=True, exist_ok=True)
    return (Mount(home.worktrees, writable=True), *copies, *packages, Mount(home.slots))
