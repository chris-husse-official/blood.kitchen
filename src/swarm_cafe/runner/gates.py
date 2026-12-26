"""Runs a gate, such as check, in a container of its own, when it has one of the machine's slots."""

import json
import os
import queue
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO, cast

from swarm_cafe.home import Home
from swarm_cafe.inside.gate import FAILED
from swarm_cafe.repo.worktrees import Checkout
from swarm_cafe.runner.containers import Containers, ContainersFailed, Job, Mount, workplace
from swarm_cafe.runner.image import INSIDE, PYTHON
from swarm_cafe.settings import Settings

TAIL = 200  # lines
STOPPED = "stopped"
BROKE = "its container broke"
_LOOK = 0.1  # seconds between two looks at whether it has to stop


@dataclass(frozen=True)
class GateRun:
    ok: bool
    waited: float  # seconds until it had a slot
    seconds: float  # without the waiting
    file: Path  # everything it printed
    lines: int  # how many those are
    tail: tuple[str, ...]
    why: str  # it has no result of its own. Empty when it has one


class Gates:
    def __init__(self, containers: Containers, home: Home, settings: Settings, clock: Callable[[], datetime]):
        self._containers = containers
        self._home = home
        self._settings = settings
        self._clock = clock

    def run(
        self,
        gate: str,
        checkout: Checkout,
        tree: str,
        number: str,
        *,
        on_line: Callable[[str], None],
        on_wait: Callable[[bool], None],
        stop: threading.Event,
    ) -> GateRun:
        """Returns when it has ended. Everything is called in this thread.

        `number` is used once in a namespace and begins with the ticket: "3-2" is the second run for task 3.
        `on_wait` is told when it begins to wait for a slot, and when that is over.
        """
        chosen = self._settings.gates[gate]
        slots = self._home.slots / gate
        slots.mkdir(parents=True, exist_ok=True)
        for slot in range(1, chosen.slots + 1):
            (slots / f"{slot}.lock").touch()
        mounts, variables = workplace(checkout, self._home, self._settings.tools)
        job = Job(
            name=f"{gate}-{number}",
            command=(PYTHON, f"{INSIDE}/gate.py", str(chosen.slots), str(slots), "--", "sh", "-c", chosen.command),
            folder=checkout.path,
            mounts=(*mounts, Mount(slots)),
            variables=variables,
            secrets={},
        )
        file = self._home.gates / f"{number}.log"
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("a", encoding="utf-8") as log:
            log.write(f"{gate} of {tree}: {chosen.command}\n")
            holder = f"{self._home.namespace}, task {number.split('-')[0]}"
            one = _One(gate, slots, chosen.slots, holder, log, on_line, on_wait, self._clock)
            why = self._watched(job, one, stop, chosen.silence.total_seconds())
            one.stop_waiting()
            if why:
                log.write(f"{why}\n")
        return GateRun(why == "" and not one.failed, one.waited, one.seconds(), file, one.lines, tuple(one.tail), why)

    def _watched(self, job: Job, one: _One, stop: threading.Event, silence: float) -> str:
        if stop.is_set():
            return STOPPED
        lines: queue.SimpleQueue[str] = queue.SimpleQueue()
        try:
            running = self._containers.start(job, lines.put)
        except ContainersFailed as failed:
            one.printed(str(failed))
            return BROKE
        why = ""
        try:
            while (code := running.wait(0)) is None:
                try:
                    one.heard(lines.get(timeout=_LOOK))
                except queue.Empty:
                    pass
                if stop.is_set():
                    why = STOPPED
                elif one.silent() >= silence:
                    minutes = round(silence / 60)
                    why = f"silent for {minutes} minute{'' if minutes == 1 else 's'}"
                if why:
                    running.kill()
                    code = running.wait()
                    break
            while not lines.empty():
                one.heard(lines.get())
        except BaseException:
            running.kill()
            raise
        if code in (0, FAILED):  # also when it ended just before it was stopped
            one.failed = code == FAILED
            return ""
        return why or BROKE


@dataclass
class _One:
    """A run of a gate, as far as its lines say."""

    gate: str
    slots: Path
    allowed: int
    holder: str
    log: TextIO
    on_line: Callable[[str], None]
    on_wait: Callable[[bool], None]
    clock: Callable[[], datetime]
    waited: float = 0.0
    failed: bool = False
    lines: int = 0
    tail: deque[str] = field(default_factory=lambda: deque[str](maxlen=TAIL))
    _waiting: datetime | None = None
    _started: datetime | None = None  # it has had its slot since then
    _last: datetime | None = None
    _said: str = ""

    def heard(self, line: str) -> None:
        self._last = self.clock()
        # Once it has a slot, all lines are the gate's own, whatever they look like
        news = None if self._started else _news(line)
        if news is None:
            self.printed(line)
        elif news["swarm"] == "waiting":
            if self._waiting is None:
                self._waiting = self._last
                self.on_wait(True)
            self._say_who()
        else:
            self.stop_waiting()
            self._started = self._last
            new = self.slots / f".{news['number']}.new"
            new.write_text(self.holder)
            os.replace(new, self.slots / f"{news['number']}.holder")  # nobody reads half of it

    def printed(self, line: str) -> None:
        self.log.write(line + "\n")
        self.tail.append(line)
        self.lines += 1
        self.on_line(line)

    def stop_waiting(self) -> None:
        if self._waiting is not None:
            self.waited = (self.clock() - self._waiting).total_seconds()
            self._waiting = None
            self.on_wait(False)

    def silent(self) -> float:
        """For how many seconds. Waiting for a slot isn't silence."""
        now = self.clock()
        self._last = self._last or now
        return 0.0 if self._waiting else (now - self._last).total_seconds()

    def seconds(self) -> float:
        return (self.clock() - self._started).total_seconds() if self._started else 0.0

    def _say_who(self) -> None:
        """Only when it isn't the same as before."""
        files = [self.slots / f"{slot}.holder" for slot in range(1, self.allowed + 1)]
        holders = " and ".join(file.read_text() for file in files if file.exists())
        said = f"waiting for a slot of {self.gate}" + (f", held by {holders}" if holders else "")
        if said != self._said:
            self._said = said
            self.log.write(said + "\n")
            self.on_line(said)


def _news(line: str) -> dict[str, Any] | None:
    """What inside/gate.py says about its slot."""
    try:
        news = json.loads(line)
    except ValueError:
        return None
    return cast(dict[str, Any], news) if isinstance(news, dict) and "swarm" in news else None
