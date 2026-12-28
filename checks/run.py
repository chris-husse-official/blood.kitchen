"""Runs the parts of a gate side by side: `python -m checks.run check|verify [--full | --recorded]`.

The parts that name what they read are the heavy ones. dvc.lock remembers with which files they passed (records.py).
`check` leaves them out and only says which are outdated, `verify` runs the outdated ones.

--full      runs everything, whatever dvc.lock says
--recorded  runs no heavy part, and fails when one is outdated: for pull requests, which rely on dvc.lock

The proofs of the migrations are in no gate (migrations/prove_all.py).

There are two lanes side by side, each with as many cores as there are. The tests are in one. The computation is in the
other, at the lowest priority, so it only takes what the tests leave idle. The short parts start at once.
"""

import argparse
import os
import queue
import signal
import subprocess
import sys
import threading
import time
import traceback
from collections.abc import Callable, Collection, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from io import TextIOBase
from typing import Literal, TextIO, override

from checks import records, stamp

type Lane = Literal["tests", "computation", "short"]

WORKERS = "{workers}"  # in a command: the number of workers
FEW = 8  # with fewer cores than this, no two big parts of the tests run side by side
QUIET = 15.0  # seconds until a running part shows its progress again; with the pauses it stays under 20
# what always runs also writes down what it saw of the machines, for the part that looks for gaps
PYTEST = [sys.executable, "-m", "pytest", "-n", WORKERS, "--dist", "worksteal", "--seen", "pytest", "-m"]

# the tests that have no part of their own. Those of the migrations are in migrations/prove_all.py
ALWAYS = (
    "not tlc and not crash and not detours and not gaps and not docker and not e2e and not github and not migrations "
    "and not proofs"
)


def _all(there: int) -> int:
    return there


def _at_most(most: int) -> Callable[[int], int]:
    return lambda there: min(most, there)


def of_15(cores: int) -> Callable[[int], int]:
    """As many as this of 15 cores, and in proportion for other numbers."""
    return lambda there: there if there < FEW else there * cores // 15


@dataclass(frozen=True)
class Part:
    command: list[str] | Callable[[], int]
    lane: Lane
    seconds: int  # about how long it takes. The longest starts first
    inputs: list[str] | None  # globs of everything a heavy part reads; None: it's light, and always runs
    gates: set[str]
    cores: Callable[[int], int] = _all  # of those that are there. A short part counts nowhere
    workers: Callable[[int], int] | None = None  # None: as many as cores
    after: set[str] = field(default_factory=set[str])  # it starts when these have ended, if they run at all
    covers: str | None = None  # the part that has passed too when this one has
    first: list[str] | None = None  # it runs before the command, which only starts when this has passed


# it's loaded with all tests, and wraps functions of the core while they run. With what it imports
PLUGIN = [
    *("tests/conftest.py", "tests/support/running.py", "tests/support/world.py"),
    *(f"checks/{name}.py" for name in ("__init__", "coverage", "document", "stamp")),
]
# all that the searches of the models read
MODELS = [
    *PLUGIN,
    "docs/implementation/*.tla",
    "docs/implementation/*.cfg",
    *(f"checks/{name}.py" for name in ("broken", "download", "names", "shapes", "tlc")),
    "tests/checks/test_models.py",
]
# all that the comparison of the code with the model reads. This file is in no list, since the number of workers
# changes no result
CODE = [
    "docs/implementation/workflow.*",
    "src/**/*.py",
    "src/**/*.sql",
    *(
        f"checks/{name}.py"
        for name in ("__init__", "compare", "document", "download", "names", "shapes", "tlc", "translate")
    ),
    "tests/support/world.py",
    "uv.lock",
    ".python-version",
]
# the tests of the comparison. They search the model too, two searches at a time with 4 cores each
COMPARED = ["tests/checks/test_compare.py", "tests/checks/test_translate.py"]
COMPARES_READ = [*CODE, *COMPARED, *PLUGIN]
COMPARES = [sys.executable, "-m", "pytest", *COMPARED, "-m"]
# the tests of the replay play a few epics of their own
REPLAYED = "tests/checks/test_replay.py"
REPLAY_READS = [*CODE, "checks/replay.py", "docs/implementation/epics.*", "tests/support/*.py", *PLUGIN]
REPLAYS = [sys.executable, "-m", "pytest", REPLAYED, "-m", "tlc"]
# the histories themselves aren't committed, so this is all that they come from, and the models
HISTORIES = [*REPLAY_READS, "tests/epics/*.py"]
# the crashes play whole epics and a conversation, so they read the code and the scripted team. In some of them the
# whole swarm runs, which also reads its texts
TEXTS = ["src/**/*.md", "src/**/*.toml"]  # what the swarm tells its agents
CRASHED_TOO = ["tests/chat/test_crashes.py", "tests/runner/test_whole_epic.py"]
CRASHED = [
    *CODE,
    *TEXTS,
    *("tests/support/*.py", "tests/crash/*.py", *CRASHED_TOO),
    *("tests/repo/conftest.py", "tests/runner/conftest.py", "tests/chat/conftest.py"),
    *PLUGIN,
]
CRASHES = [
    *(sys.executable, "-m", "pytest", "tests/crash", *CRASHED_TOO),
    *("-n", WORKERS, "--dist", "worksteal", "-m"),
]
# whole epics with the stand-in for the containers, which play them too
DETOURED = [*CODE, *TEXTS, "tests/support/*.py", "tests/repo/conftest.py", "tests/docker/*.py", *PLUGIN]
DETOURS = [
    sys.executable,
    "-m",
    "pytest",
    "tests/docker/test_whole_epic.py",
    "-n",
    WORKERS,
    "--dist",
    "worksteal",
    "-m",
]
SEARCHES = [sys.executable, "-m", "pytest", "tests/checks/test_models.py", "-m"]

DOCKER = [sys.executable, "-m", "pytest", "tests/docker", "-n", WORKERS, "--dist", "worksteal", "-m", "docker"]
COMPARE = [sys.executable, "-m", "checks.compare", "--processes", WORKERS]
BOTH = {"check", "verify"}
PLAYED = {"pytest", "pytest-all"}  # they leave behind what other parts read

# the seconds are from whole gates on 15 cores
PARTS: dict[str, Part] = {
    "pytest": Part([*PYTEST, f"not slow and {ALWAYS}"], "tests", 157, None, {"check"}),
    "pytest-all": Part(
        [*PYTEST, ALWAYS], "tests", 436, None, {"verify"}, cores=lambda there: there if there < FEW else there - 4
    ),
    "gaps": Part(
        [sys.executable, "-m", "pytest", "tests/checks/test_no_gaps.py", "-m", "gaps"],
        "tests",
        1,
        None,
        BOTH,
        cores=_at_most(1),
        after=PLAYED,
    ),
    "crashes": Part([*CRASHES, "crash and not slow"], "tests", 60, CRASHED, {"check"}),
    "crashes-all": Part([*CRASHES, "crash"], "tests", 102, CRASHED, {"verify"}, cores=of_15(7), covers="crashes"),
    "detours": Part([*DETOURS, "detours"], "tests", 159, DETOURED, {"verify"}, cores=of_15(8)),
    # Docker, the machine's network and the internet can change without any file of ours. Its tests mostly wait
    "docker": Part(
        DOCKER,
        "tests",
        398,
        None,
        {"verify"},
        cores=_at_most(4),
        workers=lambda there: min(there, 4) if there < FEW else 8,
        first=[sys.executable, "-m", "tests.docker.image"],
    ),
    "models": Part([*SEARCHES, "tlc and not broken and not finishes"], "computation", 105, MODELS, BOTH, _at_most(4)),
    "finishes": Part([*SEARCHES, "finishes"], "computation", 68, MODELS, BOTH, _at_most(4)),
    "broken": Part([*SEARCHES, "broken", "-n", WORKERS], "computation", 17, MODELS, BOTH, _at_most(4)),
    "compare-tests": Part(
        [*COMPARES, "tlc and not slow"], "computation", 60, COMPARES_READ, {"check"}, cores=_at_most(8)
    ),
    "compare-tests-all": Part(
        [*COMPARES, "tlc"],
        "computation",
        113,
        COMPARES_READ,
        {"verify"},
        cores=_at_most(8),
        covers="compare-tests",
    ),
    "compare": Part([*COMPARE, "small"], "computation", 57, CODE, BOTH),
    "compare-larger": Part([*COMPARE, "larger"], "computation", 397, CODE, {"verify"}),
    "replay": Part(
        [sys.executable, "-m", "checks.replay"],
        "computation",
        5,
        HISTORIES,
        BOTH,
        cores=_at_most(2),
        after=PLAYED,
    ),
    "replay-tests": Part(
        REPLAYS,
        "computation",
        13,
        [*REPLAY_READS, REPLAYED],
        BOTH,
        cores=_at_most(2),
    ),
    "migrations": Part([sys.executable, "-m", "migrations.check"], "short", 12, None, {"check"}),
    "pyright": Part([sys.executable, "-m", "pyright"], "short", 37, None, BOTH),
    # light, although they read only files: a pull request would leave out a heavy part, and a changed look with it
    "web-types": Part([sys.executable, "-m", "website", "types"], "short", 8, None, BOTH),
    "web-lint": Part([sys.executable, "-m", "website", "lint"], "short", 4, None, BOTH),
    "web-tests": Part([sys.executable, "-m", "website", "tests"], "short", 9, None, BOTH),
    "pictures": Part([sys.executable, "-m", "website", "pictures", "check"], "short", 23, None, BOTH),
    # whether it passes also depends on main, which no input could say
    "approvals": Part([sys.executable, "-m", "reviews.approvals"], "short", 1, None, {"verify"}),
    "links": Part(["just", "links-check"], "short", 2, None, BOTH),
    "definitions": Part([sys.executable, "-m", "checks.definitions"], "short", 1, None, BOTH),
    "ruff-check": Part([sys.executable, "-m", "ruff", "check", "."], "short", 1, None, BOTH),
    "ruff-format": Part([sys.executable, "-m", "ruff", "format", "--check", "."], "short", 1, None, BOTH),
}


@dataclass
class _Running:
    started: float
    shown: float
    digest: str | None  # of the inputs, from before it started
    lines: list[str] = field(default_factory=list[str])


def _say(line: str) -> None:
    print(line, flush=True)


def _forget(name: str) -> None:
    pass


def available_cores() -> int:
    """All that this process may use, which can be fewer than the machine has."""
    return os.process_cpu_count() or 1


def leave_core_0() -> None:
    """For the desktop and everything else on the machine. CI has nothing else to do, so there it takes all.

    What this process starts afterwards keeps to it too.
    """
    if not hasattr(os, "sched_setaffinity"):  # macOS
        return
    if os.environ.get("CI"):  # `just omc gate run` leaves it free there too. The system ignores cores we may not use
        os.sched_setaffinity(0, range(os.cpu_count() or 1))
    elif rest := os.sched_getaffinity(0) - {0}:
        os.sched_setaffinity(0, rest)


def hear_ctrl_c() -> None:
    """Also when a shell started this with `&`, which makes it and all that it starts ignore Ctrl+C.

    Tests that press it would then wait forever.
    """
    signal.signal(signal.SIGINT, signal.default_int_handler)


def takes(part: Part, cores: int) -> int:
    """What it counts as in its lane, when there are this many cores."""
    return 0 if part.lane == "short" else max(1, min(part.cores(cores), cores))


def command(part: Part, cores: int) -> list[str] | Callable[[], int]:
    """With the number of workers for this many cores, and at the priority of its lane."""
    if callable(part.command):
        return part.command
    workers = max(1, (part.workers or part.cores)(cores))
    return [*_priority(part), *(word.replace(WORKERS, str(workers)) for word in part.command)]


def _priority(part: Part) -> list[str]:
    return ["nice", "-n", "19"] if part.lane == "computation" else []


def run(
    parts: Mapping[str, Part],
    *,
    current: Collection[str] = (),
    passed: Callable[[str], None] = _forget,
    cores: int | None = None,
    out: Callable[[str], None] = _say,
    clock: Callable[[], float] = time.monotonic,
    pause: float = 1.0,
) -> int:
    """Runs all parts, whatever fails, and shows the output of the failed ones at the end.

    The heavy parts in `current` are skipped. `passed` hears of each heavy part that passed, unless what it reads has
    changed meanwhile. In each lane, the longest part that still fits into its cores starts first.
    """
    there = available_cores() if cores is None else cores
    waiting = dict(sorted(parts.items(), key=lambda item: -item[1].seconds))
    running: dict[str, _Running] = {}
    failed: dict[str, str] = {}
    finished: queue.Queue[tuple[str, int]] = queue.Queue()
    with _output_of_each_thread():
        while waiting or running:
            now = clock()
            for name, part in list(waiting.items()):
                if name in current:
                    del waiting[name]
                    out(f"{name} skipped, nothing it reads has changed")
                    continue
                if part.after & (waiting.keys() | running.keys()):
                    continue
                used = sum(takes(parts[other], there) for other in running if parts[other].lane == part.lane)
                if used + takes(part, there) > there:
                    continue
                del waiting[name]
                digest = None if part.inputs is None else stamp.digest(part.inputs)
                running[name] = _Running(now, now, digest)
                given = (name, part, there, running[name].lines, finished)
                threading.Thread(target=_work, args=given, daemon=True).start()
            for name, part in running.items():
                if now - part.shown >= QUIET:
                    part.shown = now
                    out(f"{name} … {now - part.started:.0f} s{_last(part.lines)}")
            if not running:
                if waiting and all(part.after & waiting.keys() for part in waiting.values()):
                    raise ValueError(f"{', '.join(waiting)} wait for each other")
                continue
            try:
                name, code = finished.get(timeout=pause)
            except queue.Empty:
                continue
            done = running.pop(name)
            seconds = f"{clock() - done.started:.0f} s"
            if code == 0:
                out(f"{name} passed in {seconds}{_last(done.lines)}")
                inputs = parts[name].inputs
                if inputs is not None and done.digest is not None and stamp.digest(inputs) == done.digest:
                    passed(name)
            else:
                out(f"{name} failed in {seconds}")
                failed[name] = "\n".join([f"{name} failed with exit code {code}:", *done.lines])
    for name in parts:
        if name in failed:
            for line in failed[name].splitlines():
                out(line)
    return 1 if failed else 0


def _last(lines: list[str]) -> str:
    last = next((line.strip() for line in reversed(lines) if line.strip()), "")
    return f": {last}" if last else ""


def _work(name: str, part: Part, cores: int, lines: list[str], finished: queue.Queue[tuple[str, int]]) -> None:
    code = 1
    sink = _Lines(lines)
    _threads.sink = sink
    try:
        first = _started([*_priority(part), *part.first], lines) if part.first else 0
        does = command(part, cores)
        code = first or (does() if callable(does) else _started(does, lines))
    except BaseException:
        sink.write(traceback.format_exc())
    finally:
        sink.close()
        finished.put((name, code))


def _started(words: list[str], lines: list[str]) -> int:
    with subprocess.Popen(
        words,
        cwd=stamp.ROOT,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
    ) as process:
        assert process.stdout is not None
        lines.extend(line.rstrip("\n") for line in process.stdout)
    return process.returncode


class _Lines(TextIOBase):
    """Collects what is written, line by line."""

    def __init__(self, lines: list[str]) -> None:
        self._lines = lines
        self._open = ""

    @override
    def write(self, text: str, /) -> int:
        *whole, self._open = (self._open + text).split("\n")
        self._lines.extend(whole)
        return len(text)

    @override
    def close(self) -> None:
        if self._open:
            self._lines.append(self._open)
            self._open = ""
        super().close()


_threads = threading.local()


class _EachThread(TextIOBase):
    """Sends what a part prints to its own lines, and everything else to where it went before."""

    def __init__(self, before: TextIO) -> None:
        self._before = before

    @override
    def write(self, text: str, /) -> int:
        sink: TextIOBase | None = getattr(_threads, "sink", None)
        return self._before.write(text) if sink is None else sink.write(text)

    @override
    def flush(self) -> None:
        if getattr(_threads, "sink", None) is None:
            self._before.flush()


@contextmanager
def _output_of_each_thread() -> Generator[None]:
    before = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = _EachThread(before[0]), _EachThread(before[1])
    try:
        yield
    finally:
        sys.stdout, sys.stderr = before


def _heavy() -> dict[str, list[str]]:
    return {name: part.inputs for name, part in PARTS.items() if part.inputs is not None}


def _save(name: str) -> None:
    covers = PARTS[name].covers
    records.save([name, covers] if covers else [name], _heavy())


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m checks.run")
    parser.add_argument("gate", choices=["check", "verify"])
    how = parser.add_mutually_exclusive_group()
    how.add_argument("--full", action="store_true", help=f"run everything, whatever {records.LOCK} says")
    how.add_argument("--recorded", action="store_true", help=f"fail when a heavy part is outdated in {records.LOCK}")
    options = parser.parse_args(arguments)
    parts = {name: part for name, part in PARTS.items() if options.gate in part.gates}
    try:  # first, so that a broken file doesn't only show at the end of a long run
        outdated = {name: why for name, why in records.outdated(_heavy()).items() if name in parts}
    except records.RecordsFailed as failed:
        _say(str(failed))
        return 1
    if options.full:
        return run(parts, passed=_save)
    if options.gate == "verify" and not options.recorded:
        current = {name for name, part in parts.items() if part.inputs is not None and name not in outdated}
        return run(parts, current=current, passed=_save)
    code = run({name: part for name, part in parts.items() if part.inputs is None})
    for name, why in outdated.items():
        _say(f"{name} is outdated: {why}")
    if outdated:
        _say(f"Before you push, run `just verify` and commit {records.LOCK}.")
    return 1 if outdated and options.recorded else code


def _stopped(*_: object) -> None:
    _say("Stopped before it was done. If it ran out of time, see the limit in omc/bin.")
    os._exit(1)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _stopped)
    hear_ctrl_c()
    leave_core_0()
    sys.exit(main())
