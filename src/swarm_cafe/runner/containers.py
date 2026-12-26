"""What the swarm needs from containers. `Docker` does it for real, and tests have a stand-in without Docker."""

import codecs
import io
import os
import select
import subprocess
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Protocol

from swarm_cafe.home import Home
from swarm_cafe.repo.worktrees import Checkout
from swarm_cafe.settings import Tools

UNENDED = 10.0  # seconds until the beginning of a line is passed on, such as the dots of a test runner
ENDING = 10.0  # seconds until a program that should have ended is killed


class BuildFailed(Exception):
    """With the end of the output."""


class ContainersFailed(Exception):
    """Docker couldn't do what it was asked for."""


@dataclass(frozen=True)
class Mount:
    source: Path
    writable: bool = False
    target: Path | None = None  # None: the same path


@dataclass(frozen=True)
class Job:
    name: str  # of only one at a time in a namespace
    command: tuple[str, ...]
    folder: Path
    mounts: tuple[Mount, ...]
    variables: Mapping[str, str]
    secrets: Mapping[str, str] = field(repr=False)  # variables too, but never shown


class Running(Protocol):
    """Its containers are gone after either end."""

    def wait(self, timeout: float | None = None) -> int | None:
        """The exit code. None: it's still running."""
        ...

    def kill(self) -> None: ...


class Containers(Protocol):
    def problems(self) -> list[str]:
        """Why no container can be started. Changes nothing."""
        ...

    def build(self, tools: Tools) -> None:
        """The image of all jobs from now on. Raises `BuildFailed`."""
        ...

    def start(self, job: Job, on_line: Callable[[str], None]) -> Running:
        """Raises `ContainersFailed`, and then the job's command never ran. `on_line` is called in another thread."""
        ...

    def clean(self) -> list[str]:
        """Removes the namespace's containers and networks, and says which."""
        ...

    def remove_images(self) -> list[str]: ...


def workplace(
    checkout: Checkout, home: Home, tools: Tools, caches: Path | None = None
) -> tuple[tuple[Mount, ...], dict[str, str]]:
    """What every agent and gate in a worktree sees of the machine, all at the machine's own paths.

    `caches`: where its package folders are, when they aren't those that all others share.
    """
    packages, variables = package_folders(caches or home.caches, tools)
    mounts = (
        Mount(checkout.path, writable=True),
        Mount(checkout.git_file),  # above the worktree's own, so that it can't be replaced either
        Mount(home.repo),
        *packages,
    )
    return mounts, variables


def package_folders(folder: Path, tools: Tools) -> tuple[tuple[Mount, ...], dict[str, str]]:
    """Those of `tools.caches` in this folder, which outlive the containers."""
    caches = {variable: folder / name for variable, name in tools.caches.items()}
    for cache in caches.values():
        cache.mkdir(parents=True, exist_ok=True)
    mounts = tuple(Mount(cache, writable=True) for cache in dict.fromkeys(caches.values()))
    return mounts, {variable: str(cache) for variable, cache in caches.items()}


class Process:
    """A `Running` that is a program on this machine. `end` stops everything it started, and can be called twice."""

    def __init__(
        self,
        command: list[str],
        on_line: Callable[[str], None],
        end: Callable[[], None],
        *,
        variables: Mapping[str, str],
        folder: Path | None = None,
    ):
        self._end = end
        self._done = threading.Event()
        self._process = subprocess.Popen(
            command,
            cwd=folder,
            env=variables,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
            process_group=0,  # Ctrl-C is for the swarm, which then ends its jobs itself
        )
        self.pid = self._process.pid
        assert self._process.stdout is not None
        reader = threading.Thread(target=self._read, args=(self._process.stdout, on_line), daemon=True)
        reader.start()
        threading.Thread(target=self._watch, args=(reader,), daemon=True).start()

    def wait(self, timeout: float | None = None) -> int | None:
        return self._process.returncode if self._done.wait(timeout) else None

    def kill(self) -> None:
        self._end()
        if not self._done.wait(ENDING):
            self._process.kill()
            self._done.wait()

    def _read(self, output: IO[bytes], on_line: Callable[[str], None]) -> None:
        try:
            read_lines(output, on_line)
        except BaseException:
            self._process.kill()  # nobody would read what it prints, and it would wait for that forever
            raise

    def _watch(self, reader: threading.Thread) -> None:
        self._process.wait()
        try:
            self._end()
            reader.join(ENDING)
        finally:
            self._done.set()


def read_lines(output: IO[bytes], on_line: Callable[[str], None]) -> None:
    """Until the output ends. What a progress bar overwrites counts as a line, and so does one that isn't ended."""
    decoder = io.IncrementalNewlineDecoder(codecs.getincrementaldecoder("utf-8")("replace"), translate=True)
    there = select.poll()
    there.register(output, select.POLLIN)
    begun = ""
    while True:
        if not there.poll(UNENDED * 1000 if begun else None):
            on_line(begun)
            begun = ""
            continue
        chunk = os.read(output.fileno(), 1 << 16)
        *lines, begun = (begun + decoder.decode(chunk, final=not chunk)).split("\n")
        for line in lines:
            on_line(line)
        if not chunk:
            if begun:
                on_line(begun)
            return
