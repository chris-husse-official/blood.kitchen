"""Runs a gate when it has one of the machine's slots: check in an agent's container, the whole suite on the machine.

The slots belong to all swarms on the machine. Which runs of this swarm may try to get one, `Turnstile` says.
"""

import json
import os
import queue
import sys
import threading
from collections import deque
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any, TextIO, cast

from swarm_cafe.home import Home
from swarm_cafe.inside.gate import FAILED, STEPPED_BACK
from swarm_cafe.repo.worktrees import Checkout
from swarm_cafe.runner.containers import Container, ContainersFailed, Job, Running, package_folders
from swarm_cafe.runner.crew import Crew
from swarm_cafe.runner.image import INSIDE, LIVES, PYTHON, SOURCE
from swarm_cafe.runner.machine import Machine
from swarm_cafe.scheduler.plan import compete
from swarm_cafe.settings import Settings

CHECK = "check"
VERIFY = "verify"  # the whole suite
TAIL = 200  # lines
STOPPED = "stopped"
BROKE = "it broke off"  # its container or its process, without a result
_BACK = "it stepped back"  # never the reason of a run that has ended
_LOOK = 0.1  # seconds between two looks at whether it has to stop

type _Start = Callable[[Callable[[str], None]], Running]  # with what hears its lines


@dataclass(frozen=True)
class GateRun:
    ok: bool
    waited: float  # seconds until it had a slot
    seconds: float  # without the waiting
    file: Path  # everything it printed
    lines: int  # how many those are
    tail: tuple[str, ...]
    why: str  # it has no result of its own. Empty when it has one
    left_out: bool = False  # it's the suite of a task, which passed and changed files. Those are thrown away


class Turnstile:
    """Who of this swarm may compete for a slot. Runs of all threads ask it."""

    def __init__(self, slots: Mapping[str, int]):
        self._slots = slots
        self._lock = threading.Lock()
        self._waiting: dict[str, dict[str, tuple[int, int, int]]] = {gate: {} for gate in slots}
        self._holding: dict[str, set[str]] = {gate: set() for gate in slots}

    def enter(self, gate: str, key: str, order: tuple[int, int, int]) -> None:
        with self._lock:
            self._waiting[gate][key] = order

    def may_compete(self, gate: str, key: str) -> bool:
        """Also when it has a slot already."""
        with self._lock:
            holding = self._holding[gate]
            waiting = [(order, one) for one, order in self._waiting[gate].items()]
            return key in holding or key in compete(waiting, len(holding), self._slots[gate])

    def has_slot(self, gate: str, key: str) -> None:
        with self._lock:
            self._waiting[gate].pop(key, None)
            self._holding[gate].add(key)

    def leave(self, gate: str, key: str) -> None:
        """It has ended, with or without a slot."""
        with self._lock:
            self._waiting[gate].pop(key, None)
            self._holding[gate].discard(key)


class Gates:
    def __init__(
        self,
        crew: Crew,
        machine: Machine,
        home: Home,
        settings: Settings,
        clock: Callable[[], datetime],
    ):
        self._crew = crew
        self._machine = machine
        self._home = home
        self._settings = settings
        self._clock = clock
        self._turnstile = Turnstile({name: gate.slots for name, gate in settings.gates.items()})

    def run(
        self,
        gate: str,
        checkout: Checkout,
        tree: str,
        number: str,
        *,
        container: Container | None = None,
        what: str,
        order: tuple[int, int, int],
        on_line: Callable[[str], None],
        on_wait: Callable[[bool], None],
        stop: threading.Event,
    ) -> GateRun:
        """Returns when it has ended. Everything is called in this thread. `verify` runs in CI's worktree.

        `container`: that of the agent that runs it. None: an idle coder's, and only while it's needed.

        `order`: where the work it's for comes in the scheduler's order. While enough earlier runs wait for a slot, it
        isn't started, and when one comes that is earlier, it steps back for it. All of that is waiting.

        `number` is used once in a namespace and begins with the ticket: "3-2" is the second run for task 3.
        `what`: the ticket as those who wait for the slot read it, such as "task 3".
        `on_wait` is told when it begins to wait for a slot, and when that is over.
        """
        chosen = self._settings.gates[gate]
        assert chosen.command is not None  # nothing starts before it's set
        slots = self._home.slots / gate
        slots.mkdir(parents=True, exist_ok=True)
        for slot in range(1, chosen.slots + 1):
            (slots / f"{slot}.lock").touch()
        holders = self._home.holders / gate
        holders.mkdir(parents=True, exist_ok=True)
        runs = _Runs(gate, number, checkout.path, slots, chosen.slots, chosen.command)
        file = self._home.gates / f"{number}.log"
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("a", encoding="utf-8") as log:
            log.write(f"{gate} of {tree}: {chosen.command}\n")
            holder = f"{self._home.namespace}, {what}"
            turn = _Turn(self._turnstile, gate, number)
            one = _One(gate, holders, chosen.slots, holder, log, on_line, on_wait, turn.has_slot, self._clock)
            self._turnstile.enter(gate, number, order)
            try:
                why = self._in_turn(runs, container, one, turn, stop, chosen.silence.total_seconds())
            finally:
                self._turnstile.leave(gate, number)
            one.stop_waiting()
            if why:
                log.write(f"{why}\n")
        return GateRun(why == "" and not one.failed, one.waited, one.seconds(), file, one.lines, tuple(one.tail), why)

    def _in_turn(
        self,
        runs: _Runs,
        container: Container | None,
        one: _One,
        turn: _Turn,
        stop: threading.Event,
        silence: float,
    ) -> str:
        """Again after each time that it stepped back."""
        while True:
            while not turn.may_compete():
                one.waits()
                if stop.wait(_LOOK):
                    return STOPPED
            if stop.is_set():
                return STOPPED
            try:
                with self._place(runs, container) as (start, back):
                    why = self._watched(start, back, one, turn, stop, silence)
            except ContainersFailed as failed:
                one.printed(str(failed))
                return BROKE
            if why != _BACK:
                return why

    @contextmanager
    def _place(self, runs: _Runs, container: Container | None) -> Generator[tuple[_Start, Path]]:
        """Where it runs: what starts it there, and the file that makes it step back."""
        back = f"{runs.gate}-{runs.number}.back"
        if runs.gate == VERIFY:
            _, variables = package_folders(self._home.ci_caches, self._settings.tools)
            file = self._home.gates / back
            job = runs.job((sys.executable, str(SOURCE / "gate.py")), str(file), variables)
            yield partial(self._machine.start, job), file
            return
        in_ci = runs.folder == self._home.ci_worktree  # of the CI agent, whose container has CI's package folders
        _, variables = package_folders(self._home.ci_caches if in_ci else self._home.caches, self._settings.tools)
        with self._crew.coder() if container is None else nullcontext(container) as there:
            job = runs.job((PYTHON, f"{INSIDE}/gate.py"), f"{LIVES}/{back}", variables)
            yield partial(there.run, job), there.folder / back

    def _watched(self, start: _Start, back: Path, one: _One, turn: _Turn, stop: threading.Event, silence: float) -> str:
        back.unlink(missing_ok=True)  # a killed swarm can have left it
        lines: queue.SimpleQueue[str] = queue.SimpleQueue()
        running = start(lines.put)
        why = ""
        try:
            while (code := running.wait(0)) is None:
                try:
                    one.heard(lines.get(timeout=_LOOK))
                except queue.Empty:
                    pass
                if not turn.may_compete():
                    _ask_for(back)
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
        finally:
            back.unlink(missing_ok=True)
        if code == STEPPED_BACK:
            return _BACK
        if code in (0, FAILED):  # also when it ended just before it was stopped
            one.failed = code == FAILED
            return ""
        return why or BROKE


def _ask_for(back: Path) -> None:
    try:
        back.touch(exist_ok=False)  # so never through a link: the agent can put one there
    except FileExistsError:
        pass


@dataclass(frozen=True)
class _Runs:
    """What a run of a gate is, wherever that is."""

    gate: str
    number: str
    folder: Path
    slots: Path
    allowed: int
    command: str

    def job(self, program: tuple[str, ...], back: str, variables: Mapping[str, str]) -> Job:
        return Job(
            name=f"{self.gate}-{self.number}",
            command=(*program, str(self.allowed), str(self.slots), back, "--", "sh", "-c", self.command),
            folder=self.folder,
            variables=variables,
            secrets={},
        )


@dataclass(frozen=True)
class _Turn:
    """What a run of a gate has to do with the others of this swarm."""

    turnstile: Turnstile
    gate: str
    key: str

    def may_compete(self) -> bool:
        return self.turnstile.may_compete(self.gate, self.key)

    def has_slot(self) -> None:
        self.turnstile.has_slot(self.gate, self.key)


@dataclass
class _One:
    """A run of a gate, as far as its lines say."""

    gate: str
    holders: Path  # a file for each slot, with who has it
    allowed: int
    holder: str
    log: TextIO
    on_line: Callable[[str], None]
    on_wait: Callable[[bool], None]
    on_slot: Callable[[], None]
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
            self.waits()
        else:
            self.on_slot()
            self.stop_waiting()
            self._started = self._last
            new = self.holders / f".{news['number']}.new"
            new.write_text(self.holder)
            os.replace(new, self.holders / f"{news['number']}.holder")  # nobody reads half of it

    def printed(self, line: str) -> None:
        self.log.write(line + "\n")
        self.tail.append(line)
        self.lines += 1
        self.on_line(line)

    def waits(self) -> None:
        if self._waiting is None:
            self._waiting = self.clock()
            self.on_wait(True)
        self._say_who()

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
        files = [self.holders / f"{slot}.holder" for slot in range(1, self.allowed + 1)]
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
