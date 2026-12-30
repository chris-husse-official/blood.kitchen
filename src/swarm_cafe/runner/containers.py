"""What the swarm needs from containers. `Docker` does it for real, and tests have a stand-in without Docker."""

import codecs
import io
import os
import select
import subprocess
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import IO, Protocol

from swarm_cafe.home import remove_folder
from swarm_cafe.settings import Tools

UNENDED = 10.0  # seconds until the beginning of a line is passed on, such as the dots of a test runner
ENDING = 10.0  # seconds until a program that should have ended is killed
AGAIN = 0.5  # seconds until what it started is ended once more, as it may only have begun meanwhile

OWN = ("swarm", "home", "tmp", "var-tmp")  # the folders of every container. The first one is for the swarm too

type Identity = tuple[int, int]  # the device and the inode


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
    name: str  # of only one at a time in a project
    command: tuple[str, ...]
    folder: Path
    variables: Mapping[str, str]
    secrets: Mapping[str, str] = field(repr=False)  # variables too, but never shown


class Running(Protocol):
    """Nothing that it started is left after either end."""

    def wait(self, timeout: float | None = None) -> int | None:
        """The exit code. None: it's still running."""
        ...

    def kill(self) -> None: ...


@dataclass(frozen=True)
class Image:
    name: str
    tools: Tools  # that it was built from


class Container(Protocol):
    """An agent lives in it. It runs one job after the other, or several at once."""

    @property
    def image(self) -> Image:
        """The one that it was started with."""
        ...

    @property
    def name(self) -> str: ...

    @property
    def folder(self) -> Path:
        """Of its own, on the machine. In the container it's `image.LIVES`."""
        ...

    def run(self, job: Job, on_line: Callable[[str], None]) -> Running:
        """`on_line` is called in another thread. In a container that is gone, the job ends at once."""
        ...

    def clear(self) -> None:
        """Nothing of its jobs is left afterwards, but for the project's files. Raises `ContainersFailed`."""
        ...

    def is_there(self) -> bool: ...

    def stop(self) -> None:
        """It's gone, with everything in it and its folders. Can be called twice."""
        ...


class Containers(Protocol):
    def problems(self) -> list[str]:
        """Why no container can be started. Changes nothing."""
        ...

    def build(self, tools: Tools) -> Image:
        """Again, it's the one that is there. Raises `BuildFailed` when these tools can't be installed, and
        `ContainersFailed` when it's nobody's fault."""
        ...

    def begin(self, name: str, folder: Path, mounts: tuple[Mount, ...], image: Image) -> Container:
        """One that stays until it's stopped. `folder`: for all that can be written in it beside the mounts.

        Raises `ContainersFailed`, and then nothing of it is left.
        """
        ...

    def clean(self) -> list[str]:
        """Removes the project's containers and networks, and says which."""
        ...

    def remove_images(self) -> list[str]: ...


def package_folders(folder: Path, tools: Tools) -> tuple[tuple[Mount, ...], dict[str, str]]:
    """Those of `tools.caches` in this folder, which outlive the containers. And the variables that point to them.

    One with a fixed path is mounted there and has no variable. All others are at the machine's own path.
    """
    mounts: list[Mount] = []
    variables: dict[str, str] = {}
    for place, name in tools.caches.items():
        cache = folder / name
        cache.mkdir(parents=True, exist_ok=True)
        if place.startswith("/"):
            mounts.append(Mount(cache, writable=True, target=Path(place)))
        else:
            mounts.append(Mount(cache, writable=True))
            variables[place] = str(cache)
    return tuple(dict.fromkeys(mounts)), variables


def create_own(folder: Path, mounts: Iterable[Mount] = (), names: Sequence[str] = OWN) -> dict[Path, Identity]:
    """The folders of a container that begins, with nothing in them but the places of `mounts`. Returns these places.

    `mounts`: those that are mounted inside of these folders, with their target there. Docker would make the missing
    folders as root, and then nobody else could remove them.
    """
    places: list[Path] = []
    if folder.exists():
        remove_folder(folder)
    for name in names:
        (folder / name).mkdir(parents=True)
    for mount in mounts:
        assert mount.target is not None
        if mount.source.is_dir():
            mount.target.mkdir(parents=True, exist_ok=True)
        else:
            mount.target.parent.mkdir(parents=True, exist_ok=True)
            mount.target.touch()
        places.append(mount.target)
    return {place: identity(place) for place in places}


def empty_own(folder: Path, kept: Mapping[Path, Identity] = MappingProxyType({})) -> None:
    """They stay themselves, since the container has them mounted, and so do the places that `create_own` returned.

    Raises `ContainersFailed`.
    """
    try:
        for own in sorted(folder.iterdir()):
            _empty(own, kept)
    except OSError as error:
        raise ContainersFailed(f"what a job left couldn't be removed: {error}") from None
    for place, known in kept.items():
        if not is_same(place, known):  # another one has files of the job in it, and nothing is mounted there
            raise ContainersFailed(f"a job has removed or moved {place}, where something is mounted")


def identity(place: Path) -> Identity:
    """Which file or folder it is, whatever its path."""
    there = place.lstat()
    return there.st_dev, there.st_ino


def is_same(place: Path, known: Identity) -> bool:
    try:
        return identity(place) == known
    except OSError:
        return False


def _empty(folder: Path, kept: Mapping[Path, Identity]) -> None:
    folder.chmod(0o755)
    for path in folder.iterdir():
        if path.is_symlink():  # first of all, as a job can put a link in the place of a folder that is kept
            path.unlink()
        elif path in kept:
            pass
        elif not path.is_dir():
            path.unlink()
        elif any(place.is_relative_to(path) for place in kept):
            _empty(path, kept)
        else:
            remove_folder(path)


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
        until = time.monotonic() + ENDING
        self._end()
        while not self._done.wait(AGAIN):
            if time.monotonic() > until:
                self._process.kill()
                self._done.wait()
            else:
                self._end()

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
