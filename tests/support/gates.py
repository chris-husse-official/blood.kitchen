"""A gate in a worktree that isn't a real one, as all that matters here is what the gate prints and when it ends."""

import fcntl
import os
import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from swarm_cafe.home import Home
from swarm_cafe.repo.worktrees import Checkout
from swarm_cafe.runner.containers import Container, Containers
from swarm_cafe.runner.crew import Crew, what_it_sees
from swarm_cafe.runner.gates import GateRun, Gates, GatesThere
from swarm_cafe.runner.machine import Machine
from swarm_cafe.scheduler.plan import Group
from tests.support.settings import made

TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


class Clock:
    """The real time, moved forward by tests."""

    def __init__(self) -> None:
        self.ahead = timedelta()

    def __call__(self) -> datetime:
        return datetime.now(UTC) + self.ahead


class Suite:
    """The gate `check` of one swarm. Each run has a container of its own, named like its job, unless `lends` is False.

    `beside`: one that belongs to the same swarm.
    """

    def __init__(
        self,
        containers: Containers,
        root: Path,
        command: str,
        *,
        namespace: str = "default",
        slots: int = 1,
        beside: Suite | None = None,
        lends: bool = True,
    ):
        self.home = Home(root, namespace).project("shop")
        self.containers = containers
        self.lends = lends
        self.clock = beside.clock if beside else Clock()
        self.level = "task"
        self.lines: list[str] = []
        self.waits: list[bool] = []
        self.stop = threading.Event()
        self.on_line: Callable[[str], None] = lambda line: None
        settings = made(shared={"slots": {"check": slots}})
        silence = {name: gate.silence for name, gate in settings.gates.items()}
        self.there = GatesThere(command, None, settings.tools, silence)
        self.settings = settings
        self.crew = beside.crew if beside else Crew(containers, self.home, settings)
        machine = Machine(str(self.home.folder), os.environ)
        self.gates = beside.gates if beside else Gates(self.crew, machine, self.home, settings, self.clock)
        folder = self.home.worktrees / "1"
        worktree = folder / "shop"
        for place in (worktree, self.home.repo):
            place.mkdir(parents=True, exist_ok=True)
        (worktree / ".git").touch()
        self.checkout = Checkout(worktree, folder, {"shop": worktree})

    def run(self, number: str = "3-1", group: Group = Group.NEW) -> GateRun:
        if not self.lends:
            return self._run(number, group, None)
        name = f"check-{number}"
        mounts = what_it_sees(self.home, self.settings, self.there.tools)
        image = self.containers.build(self.there.tools)
        container = self.containers.begin(name, self.home.agents / name, mounts, image)
        try:
            return self._run(number, group, container)
        finally:
            container.stop()

    def _run(self, number: str, group: Group, container: Container | None) -> GateRun:
        def heard(line: str) -> None:
            self.lines.append(line)
            self.on_line(line)

        return self.gates.run(
            "check",
            self.checkout,
            TREE,
            number,
            self.there,
            container=container,
            what=f"{self.level} {number.split('-')[0]}",
            order=(group, 0, int(number.split("-")[0])),
            on_line=heard,
            on_wait=self.waits.append,
            on_held=lambda held: heard(str(held)),
            stop=self.stop,
        )

    @contextmanager
    def running(self, number: str = "3-1", group: Group = Group.NEW) -> Generator[list[GateRun]]:
        """In a thread. The list has its result afterwards."""
        results: list[GateRun] = []
        thread = threading.Thread(target=lambda: results.append(self.run(number, group)))
        thread.start()
        try:
            yield results
        finally:
            thread.join(60)
            assert not thread.is_alive()


def until(condition: Callable[[], object], seconds: float = 120) -> None:
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "it didn't happen in time"
        time.sleep(0.02)


def taken(lock: Path) -> bool:
    if not lock.exists():
        return False
    with lock.open("rb") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False
