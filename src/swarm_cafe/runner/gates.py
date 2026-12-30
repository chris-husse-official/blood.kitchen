"""Runs a gate when it has one of the machine's slots: check in an agent's container, the whole suite on the machine.

The slots belong to all swarms on the machine. Which runs of this swarm may try to get one, `Turnstile` says.
"""

import fcntl
import json
import os
import queue
import re
import sys
import threading
from collections import deque
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager, nullcontext, suppress
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from functools import partial
from itertools import dropwhile
from pathlib import Path
from typing import Any, TextIO, cast

from swarm_cafe.home import ProjectHome
from swarm_cafe.inside.gate import FAILED, STEPPED_BACK
from swarm_cafe.projects.settings import read_gates
from swarm_cafe.repo.central import ADOPTED
from swarm_cafe.repo.worktrees import Checkout, Worktrees
from swarm_cafe.runner.containers import Container, ContainersFailed, Image, Job, Running, package_folders
from swarm_cafe.runner.crew import Crew
from swarm_cafe.runner.image import INSIDE, LIVES, PYTHON, SOURCE
from swarm_cafe.runner.machine import Machine
from swarm_cafe.scheduler.plan import compete
from swarm_cafe.settings import SCRIPTS, Gate, Settings, Tools, Wrong
from swarm_cafe.workflow.types import GATES

CHECK = "check"
VERIFY = "verify"  # the whole suite
TAIL = 200  # lines
STOPPED = "stopped"
BROKE = "it broke off"  # its container or its process, without a result
_BACK = "it stepped back"  # never the reason of a run that has ended
_JUST = (
    "command -v just || { apt-get update && apt-get install -y --no-install-recommends just "
    "&& rm -rf /var/lib/apt/lists/*; }"
)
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


_WAITING = "waiting for a slot of "


@dataclass(frozen=True)
class Held:
    """What a run waits for. As a text it's for you, and names whoever has the slots."""

    gate: str
    holders: tuple[str, ...]
    own: str  # how those of this project begin

    def __str__(self) -> str:
        return self._said(self.holders)

    def for_agent(self) -> str:
        """Agents see nothing of other projects, so also not what they're called and what they work on."""
        mine = [holder for holder in self.holders if holder.startswith(self.own)]
        others = len(self.holders) - len(mine)
        return self._said([*mine, *(["another project" if others == 1 else "other projects"] if others else [])])

    def _said(self, holders: Sequence[str]) -> str:
        return f"{_WAITING}{self.gate}" + (f", held by {' and '.join(holders)}" if holders else "")


def without_waiting(lines: Sequence[str]) -> list[str]:
    """Those of a gate's file without who had its slot. They come before everything that the gate itself prints."""
    said = re.compile(rf"{_WAITING}({CHECK}|{VERIFY})(, held by .*)?")
    return list(dropwhile(said.fullmatch, lines))


# ---- what a gate is, for exactly these files ------------------------------------------------------------------------


@dataclass(frozen=True)
class GatesThere:
    check: str
    verify: str | None  # None: nobody has said yet what it is
    tools: Tools  # of the image that check runs in
    silence: Mapping[str, timedelta]  # of each gate: how long it may print nothing
    beside: bool = False  # they run in the folder with everything beside each other, not in the only repository

    def command(self, gate: str) -> str | None:
        return self.verify if gate == VERIFY else self.check


def gates_of(worktrees: Worktrees, settings: Settings, home: ProjectHome, version: str) -> GatesThere:
    """`version`: also only its content. A gate is what each adopted repository has as such, and then the script in the
    settings for everything else. Raises `Wrong`, for example when an epic breaks a file that says so."""
    parts = worktrees.parts(version)

    def text(repository: str, name: str) -> str | None:
        return worktrees.each[repository].central.text(parts[repository], name)

    return gates_in(text, list(parts), settings, home)


def gates_in(
    text: Callable[[str, str], str | None], repositories: Sequence[str], settings: Settings, home: ProjectHome
) -> GatesThere:
    """`text`: gives a file of a repository. `repositories`: with `gates` when the project has something there."""
    slots = {name: gate.slots for name, gate in settings.gates.items()}
    names, beside = [name for name in repositories if name != GATES], len(repositories) > 1
    wrong: list[str] = []

    def read(file: str, there: str) -> tuple[Mapping[str, Gate], Tools] | None:
        try:
            return read_gates(file, there, slots, home.of.root)
        except Wrong as error:
            wrong.extend(error.problems)
            return None

    own = {name: there for name in names if (there := text(name, ADOPTED)) is not None}  # those that are adopted
    found = [read(f"{name}/{ADOPTED}" if len(names) > 1 else ADOPTED, there) for name, there in own.items()]
    shared: tuple[Mapping[str, Gate], Tools] | None = settings.gates, settings.tools
    if GATES in repositories:
        shared = read(f"{GATES}/gates.yaml", text(GATES, "gates.yaml") or "")
    if wrong:
        raise Wrong(*wrong)
    adopted = [one for one in found if one is not None]
    assert shared is not None  # else something was wrong
    of_all = {gate: text(GATES, gate) for gate in SCRIPTS} if GATES in repositories else {}
    # one that names its program needs the right to run, and any other is for the shell
    scripts = {
        gate: f"./{GATES}/{gate}" if script.startswith("#!") else f"sh {GATES}/{gate}"
        for gate, script in of_all.items()
        if script is not None
    }
    sources = adopted if len(own) == len(names) and not scripts else [*adopted, shared]
    silence = {gate: max(gates[gate].silence for gates, _ in sources) for gate in SCRIPTS}

    def command(gate: str, of: Sequence[str]) -> str:
        script = [scripts[gate]] if gate in scripts else []
        return " && ".join([*(f"(cd {name} && just {gate})" if beside else f"just {gate}" for name in of), *script])

    # as long as nobody has said anything, check is the usual one
    check, verify = command(CHECK, list(own)) or command(CHECK, names), command(VERIFY, list(own))
    tools = adopted[0][1] if adopted and len(names) == 1 else _with(shared[1], [tools for _, tools in adopted])
    tools = with_just(tools) if own else tools
    return GatesThere(check, verify or None, tools, silence, beside)


def _with(base: Tools, own: Sequence[Tools]) -> Tools:
    """The image of the settings, with what each adopted repository installs in it."""
    setup = (*base.setup, *(line for tools in own for line in tools.setup))
    caches = dict(base.caches)
    for tools in own:
        caches |= tools.caches
    return Tools(base.base, setup, caches)


def with_just(tools: Tools) -> Tools:
    """What the gates of an adopted repository need. The line does nothing when it's there already."""
    return replace(tools, setup=(*tools.setup, _JUST))


@dataclass(frozen=True)
class _Place:
    """Of a run that waits for a slot."""

    project: str
    order: tuple[int, int, int]


class Turnstile:
    """Who of this swarm may compete for a slot, in all its projects. Runs of all threads ask it."""

    def __init__(self, slots: Mapping[str, int]):
        self._slots = slots
        self._lock = threading.Lock()
        self._waiting: dict[str, dict[str, _Place]] = {gate: {} for gate in slots}
        self._holding: dict[str, set[str]] = {gate: set() for gate in slots}
        self._last: dict[str, str] = {}  # which project got a slot of each gate last

    def enter(self, gate: str, key: str, order: tuple[int, int, int], project: str = "") -> None:
        """`key`: no run of another project has the same. `order`: only counts within its project."""
        with self._lock:
            self._waiting[gate][key] = _Place(project, order)

    def may_compete(self, gate: str, key: str) -> bool:
        """Also when it has a slot already."""
        with self._lock:
            holding = self._holding[gate]
            there = self._waiting[gate]
            waiting = [(one.order, name) for name, one in there.items()]
            of = {name: one.project for name, one in there.items()}
            may = compete(waiting, len(holding), self._slots[gate], of, self._last.get(gate))
            return key in holding or key in may

    def has_slot(self, gate: str, key: str) -> None:
        with self._lock:
            if (its := self._waiting[gate].pop(key, None)) is not None:
                self._last[gate] = its.project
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
        home: ProjectHome,
        settings: Settings,
        clock: Callable[[], datetime],
        turnstile: Turnstile | None = None,
    ):
        """`turnstile`: the one that all projects of the swarm share. Without it, this one is alone."""
        self._crew = crew
        self._machine = machine
        self._home = home
        self._settings = settings
        self._clock = clock
        self._turnstile = turnstile or Turnstile({name: gate.slots for name, gate in settings.gates.items()})

    def run(
        self,
        gate: str,
        checkout: Checkout,
        tree: str,
        number: str,
        there: GatesThere,
        *,
        container: Container | None = None,
        image: Image | None = None,
        what: str,
        order: tuple[int, int, int],
        on_line: Callable[[str], None],
        on_wait: Callable[[bool], None],
        on_held: Callable[[Held], None],
        stop: threading.Event,
    ) -> GateRun:
        """Returns when it has ended. Everything is called in this thread. `verify` runs in CI's worktree.

        `there`: what the gates are for this tree. `container`: that of the agent that runs it. Without one, check runs
        in an idle one with this image, and has it only while it's needed.

        `order`: where the work it's for comes in the scheduler's order. While enough earlier runs wait for a slot, it
        isn't started, and when one comes that is earlier, it steps back for it. All of that is waiting.

        `number` is used once in a project and begins with the ticket: "3-2" is the second run for task 3.
        `what`: the ticket as those who wait for the slot read it, such as "task 3".
        `on_wait` is told when it begins to wait for a slot, and when that is over. `on_held`: who has the slots, each
        time that it's somebody else.
        """
        chosen, command = self._settings.gates[gate], there.command(gate)
        assert command is not None  # nothing starts before it's set
        slots = self._home.slots / gate
        slots.mkdir(parents=True, exist_ok=True)
        for slot in range(1, chosen.slots + 1):
            (slots / f"{slot}.lock").touch()
        holders = self._home.holders / gate
        holders.mkdir(parents=True, exist_ok=True)
        folder = checkout.folder if there.beside else checkout.path
        runs = _Runs(gate, number, folder, slots, chosen.slots, command, there.tools, image)
        file = self._home.gates / f"{number}.log"
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("a", encoding="utf-8") as log:
            log.write(f"{gate} of {tree}: {command}\n")
            own = _own(self._home)
            key = f"{self._home.name} {number}"
            turn = _Turn(self._turnstile, gate, key)
            hears = (on_line, on_wait, on_held, turn.has_slot)
            one = _One(gate, holders, chosen.slots, own, what, log, *hears, self._clock)
            self._turnstile.enter(gate, key, order, self._home.name)
            try:
                why = self._in_turn(runs, container, one, turn, stop, there.silence[gate].total_seconds())
            finally:
                self._turnstile.leave(gate, key)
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
            _, variables = package_folders(self._home.ci_caches, runs.tools)
            file = self._home.gates / back
            job = runs.job((sys.executable, str(SOURCE / "gate.py")), str(file), variables)
            yield partial(self._machine.start, job), file
            return
        # only CI agents see it, and they have CI's package folders
        in_ci = runs.folder.is_relative_to(self._home.ci_worktree)
        _, variables = package_folders(self._home.ci_caches if in_ci else self._home.caches, runs.tools)
        borrowed = self._crew.for_check(runs.image, ci=in_ci) if container is None else nullcontext(container)
        with borrowed as there:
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
    tools: Tools
    image: Image | None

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
    own: str  # how what is there about this project begins
    what: str
    log: TextIO
    on_line: Callable[[str], None]
    on_wait: Callable[[bool], None]
    on_held: Callable[[Held], None]
    on_slot: Callable[[], None]
    clock: Callable[[], datetime]
    waited: float = 0.0
    failed: bool = False
    lines: int = 0
    tail: deque[str] = field(default_factory=lambda: deque[str](maxlen=TAIL))
    _waiting: datetime | None = None
    _started: datetime | None = None  # it has had its slot since then
    _last: datetime | None = None
    _held: Held | None = None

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
            new.write_text(f"{self.own}{self.what}")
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
        held = Held(self.gate, tuple(file.read_text() for file in files if file.exists()), self.own)
        if held != self._held:
            self._held = held
            self.log.write(f"{held}\n")
            self.on_held(held)


def _own(project: ProjectHome) -> str:
    """How what is noted down about its runs begins."""
    return f"{project.namespace}, {project.name}, "


def forget_holders(project: ProjectHome) -> None:
    """Removes what is noted down about this project at slots that nobody has. Whoever has one writes its own there."""
    own = _own(project)
    for file in [*project.holders.glob("*/*.holder"), *project.holders.glob("*/.*.new")]:  # the latter after a crash
        number = file.name.strip(".").split(".")[0]
        lock = project.slots / file.parent.name / f"{number}.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        with lock.open("ab") as slot, suppress(BlockingIOError, FileNotFoundError):
            fcntl.flock(slot, fcntl.LOCK_EX | fcntl.LOCK_NB)  # so nobody gets it and writes there meanwhile
            if file.read_text().startswith(own):
                file.unlink()


def _news(line: str) -> dict[str, Any] | None:
    """What inside/gate.py says about its slot."""
    try:
        news = json.loads(line)
    except ValueError:
        return None
    return cast(dict[str, Any], news) if isinstance(news, dict) and "swarm" in news else None
