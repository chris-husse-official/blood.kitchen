"""Runs the parts of a gate side by side: `python -m checks.run check|verify [--full | --recorded | --only <part>,…]`.

The parts that name what they read are the heavy ones. dvc.lock remembers with which files they passed (records.py).
`check` leaves them out and only says which are outdated, `verify` runs the outdated ones.

--full      runs everything, whatever dvc.lock says
--recorded  runs no heavy part, and fails when one is outdated: for pull requests, which rely on dvc.lock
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
from typing import TextIO, override

from checks import records, stamp

CORES = 12  # the most all parts together may use; less where there are fewer
QUIET = 15.0  # seconds until a running part shows its progress again; with the pauses it stays under 20
# what always runs also writes down what it saw of the machines, for the part that looks for gaps
PYTEST = [sys.executable, "-m", "pytest", "-n", "6", "--dist", "worksteal", "--seen", "pytest", "-m"]

# the tests that have no part of their own
ALWAYS = "not tlc and not crash and not detours and not gaps and not docker and not e2e"


@dataclass(frozen=True)
class Part:
    command: list[str] | Callable[[], int]
    cores: int
    inputs: list[str] | None  # globs of everything a heavy part reads; None: it's light, and always runs
    gates: set[str]
    after: set[str] = field(default_factory=set[str])  # it starts when these have ended, if they run at all
    covers: str | None = None  # the part that has passed too when this one has


# it's loaded with all tests, and wraps functions of the core while they run
PLUGIN = "tests/conftest.py"
# all that the searches of the models read
MODELS = [
    PLUGIN,
    "docs/implementation/*.tla",
    "docs/implementation/*.cfg",
    *(f"checks/{name}.py" for name in ("broken", "names", "shapes", "tlc")),
    "tests/checks/test_models.py",
]
# all that the comparison of the code with the model reads
CODE = [
    "docs/implementation/workflow.*",
    "src/**/*.py",
    "src/**/*.sql",
    "checks/*.py",
    "tests/support/world.py",
    "uv.lock",
    ".python-version",
]
# the tests of the comparison. They search the model too, one after another, since the search itself takes 4 cores
COMPARED = ["tests/checks/test_compare.py", "tests/checks/test_translate.py"]
COMPARES_READ = [*CODE, *COMPARED, PLUGIN, "tests/support/running.py"]
COMPARES = [sys.executable, "-m", "pytest", *COMPARED, "-m"]
# the tests of the replay play a few epics of their own
REPLAYED = "tests/checks/test_replay.py"
REPLAYS = [sys.executable, "-m", "pytest", REPLAYED, "-m", "tlc"]
# the histories themselves aren't committed, so this is all that they come from, and the models
HISTORIES = [*CODE, "docs/implementation/epics.*", "tests/support/*.py", "tests/epics/*.py", PLUGIN]
# the crashes play whole epics and a conversation, so they read the code and the scripted team. In one of them the whole
# swarm runs, which also reads its texts
CRASHED_TOO = ["tests/chat/test_crashes.py", "tests/runner/test_whole_epic.py"]
CRASHED = [
    *CODE,
    *("src/**/*.md", "src/**/*.toml", "src/**/*.sh"),
    *("tests/support/*.py", "tests/crash/*.py", *CRASHED_TOO),
    *("tests/repo/conftest.py", "tests/runner/conftest.py", "tests/chat/conftest.py"),
    PLUGIN,
]
CRASHES = [sys.executable, "-m", "pytest", "tests/crash", *CRASHED_TOO, "-n"]
# whole epics with the stand-in for the containers, which play them too
DETOURED = [*CODE, "tests/support/*.py", "tests/repo/conftest.py", "tests/docker/*.py", PLUGIN]
DETOURS = [sys.executable, "-m", "pytest", "tests/docker/test_whole_epic.py", "-n", "8", "--dist", "worksteal", "-m"]
SEARCHES = [sys.executable, "-m", "pytest", "tests/checks/test_models.py", "-m"]

PARTS: dict[str, Part] = {
    "pytest": Part([*PYTEST, f"not slow and {ALWAYS}"], 6, None, {"check"}),
    "pytest-all": Part([*PYTEST, ALWAYS], 6, None, {"verify"}),
    "gaps": Part(
        [sys.executable, "-m", "pytest", "tests/checks/test_no_gaps.py", "-m", "gaps"],
        1,
        None,
        {"check", "verify"},
        {"pytest", "pytest-all"},
    ),
    "crashes": Part([*CRASHES, "4", "-m", "crash and not slow"], 4, CRASHED, {"check"}),
    "crashes-all": Part([*CRASHES, "8", "-m", "crash"], 8, CRASHED, {"verify"}, covers="crashes"),
    "detours": Part([*DETOURS, "detours"], 8, DETOURED, {"verify"}),
    "models": Part([*SEARCHES, "tlc and not broken and not finishes"], 4, MODELS, {"check", "verify"}),
    "finishes": Part([*SEARCHES, "finishes"], 4, MODELS, {"check", "verify"}),
    "broken": Part([*SEARCHES, "broken", "-n", "4"], 4, MODELS, {"check", "verify"}),
    "compare-tests": Part([*COMPARES, "tlc and not slow"], 4, COMPARES_READ, {"check"}),
    "compare-tests-all": Part([*COMPARES, "tlc"], 4, COMPARES_READ, {"verify"}, covers="compare-tests"),
    "compare": Part([sys.executable, "-m", "checks.compare", "small"], 8, CODE, {"check", "verify"}),
    "compare-larger": Part([sys.executable, "-m", "checks.compare", "larger"], 8, CODE, {"verify"}),
    "replay": Part(
        [sys.executable, "-m", "checks.replay"], 2, HISTORIES, {"check", "verify"}, {"pytest", "pytest-all"}
    ),
    "replay-tests": Part(
        REPLAYS,
        2,
        [*CODE, "docs/implementation/epics.*", "tests/support/*.py", REPLAYED, PLUGIN],
        {"check", "verify"},
    ),
    # Docker, the machine's network and the internet can change without any file of ours
    "docker": Part([sys.executable, "-m", "pytest", "tests/docker", "-n", "4", "-m", "docker"], 4, None, {"verify"}),
    "pyright": Part([sys.executable, "-m", "pyright"], 2, None, {"check", "verify"}),
    # light, although they read only files: a pull request would leave out a heavy part, and a changed look with it
    "web-types": Part([sys.executable, "-m", "website", "types"], 1, None, {"check", "verify"}),
    "web-lint": Part([sys.executable, "-m", "website", "lint"], 1, None, {"check", "verify"}),
    "web-tests": Part([sys.executable, "-m", "website", "tests"], 2, None, {"check", "verify"}),
    "pictures": Part(
        [sys.executable, "-m", "website", "pictures", "check", "--workers", "4"], 4, None, {"check", "verify"}
    ),
    # whether it passes also depends on main, which no input could say
    "approvals": Part([sys.executable, "-m", "reviews.approvals"], 1, None, {"verify"}),
    "links": Part(["just", "links-check"], 1, None, {"check", "verify"}),
    "definitions": Part([sys.executable, "-m", "checks.definitions"], 1, None, {"check", "verify"}),
    "ruff-check": Part([sys.executable, "-m", "ruff", "check", "."], 1, None, {"check", "verify"}),
    "ruff-format": Part([sys.executable, "-m", "ruff", "format", "--check", "."], 1, None, {"check", "verify"}),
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
    """The cores to plan with: those this process may use, which can be fewer than the machine has."""
    return min(CORES, os.process_cpu_count() or 1)


def run(
    parts: Mapping[str, Part],
    *,
    current: Collection[str] = (),
    passed: Callable[[str], None] = _forget,
    cores: int = CORES,
    out: Callable[[str], None] = _say,
    clock: Callable[[], float] = time.monotonic,
    pause: float = 1.0,
) -> int:
    """Runs all parts, whatever fails, and shows the output of the failed ones at the end.

    The heavy parts in `current` are skipped. `passed` hears of each heavy part that passed, unless what it reads has
    changed meanwhile. A part that wants more than `cores` gets all of them, and so runs alone.
    """
    for name, part in parts.items():
        if part.cores > CORES:
            raise ValueError(f"{name} needs {part.cores} cores, and there are {CORES}")
    takes = {name: min(part.cores, cores) for name, part in parts.items()}
    waiting = dict(parts)
    running: dict[str, _Running] = {}
    failed: dict[str, str] = {}
    finished: queue.Queue[tuple[str, int]] = queue.Queue()
    with _output_of_each_thread():
        while waiting or running:
            now = clock()
            for name, part in list(waiting.items()):
                if part.after & (waiting.keys() | running.keys()):
                    continue
                if sum(takes[other] for other in running) + takes[name] > cores:
                    continue
                del waiting[name]
                if name in current:
                    out(f"{name} skipped, nothing it reads has changed")
                    continue
                digest = None if part.inputs is None else stamp.digest(part.inputs)
                running[name] = _Running(now, now, digest)
                threading.Thread(target=_work, args=(name, part, running[name].lines, finished), daemon=True).start()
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


def _work(name: str, part: Part, lines: list[str], finished: queue.Queue[tuple[str, int]]) -> None:
    code = 1
    sink = _Lines(lines)
    _threads.sink = sink
    try:
        code = part.command() if callable(part.command) else _command(part.command, lines)
    except BaseException:
        sink.write(traceback.format_exc())
    finally:
        sink.close()
        finished.put((name, code))


def _command(command: list[str], lines: list[str]) -> int:
    with subprocess.Popen(
        command,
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
    how.add_argument("--only", metavar="<part>,…", help="run only these parts")
    options = parser.parse_args(arguments)
    parts = {name: part for name, part in PARTS.items() if options.gate in part.gates}
    if options.only:
        only = options.only.split(",")
        for name in only:
            if name not in parts:
                parser.error(f"{options.gate} has no part {name}, only {', '.join(parts)}")
        parts = {name: part for name, part in parts.items() if name in only}
        return run(parts, passed=_save, cores=available_cores())
    try:  # first, so that a broken file doesn't only show at the end of a long run
        outdated = {name: why for name, why in records.outdated(_heavy()).items() if name in parts}
    except records.RecordsFailed as failed:
        _say(str(failed))
        return 1
    if options.full:
        return run(parts, passed=_save, cores=available_cores())
    if options.gate == "verify" and not options.recorded:
        current = {name for name, part in parts.items() if part.inputs is not None and name not in outdated}
        return run(parts, current=current, passed=_save, cores=available_cores())
    code = run({name: part for name, part in parts.items() if part.inputs is None}, cores=available_cores())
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
    sys.exit(main())
