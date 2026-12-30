"""A stand-in for Docker: a job is an ordinary process group on this machine, with its variables and its folder.

A container is a folder and a mark that all processes of its jobs have. A program that gives up its variables isn't
found, so what only a real container can show is in tests/docker/test_containers.py.

It has the commands of the image: `swarm` is the real one, and `acpx` a stand-in too (acpx.py).
"""

import os
import shutil
import signal
import sys
import tempfile
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from swarm_cafe.home import remove_folder
from swarm_cafe.inside.end import MARK as JOB
from swarm_cafe.inside.end import kill
from swarm_cafe.runner import image
from swarm_cafe.runner.containers import (
    Containers,
    ContainersFailed,
    Image,
    Job,
    Mount,
    Process,
    create_own,
    empty_own,
)
from swarm_cafe.settings import Tools

MARK = "SWARM_CAFE_LOCAL"
ROOM = "SWARM_CAFE_ROOM"


class Local(Containers):
    """A copy that another process gets with `pickle` stands for the same Docker: it finds the same jobs."""

    def __init__(self) -> None:
        self.jobs: list[Job] = []
        self.running: dict[str, Process] = {}  # the last one with each name
        self.there: dict[str, Room] = {}
        self.begun: list[str] = []  # the names of all containers that there ever were
        self.rooms: list[Room] = []  # the containers themselves
        self.built: list[Tools] = []  # from which there is an image
        self.broken = False  # as when Docker isn't running
        self._mark = uuid.uuid4().hex[:12]
        self._older = processes()  # none of them is of a job, and reading them all each time takes long

    def __getstate__(self) -> dict[str, Any]:
        return {**self.__dict__, "jobs": [], "running": {}, "there": {}, "begun": [], "rooms": []}

    def problems(self) -> list[str]:
        return []

    def build(self, tools: Tools) -> Image:
        if tools not in self.built:
            self.built.append(tools)
        return Image(f"image-{self.built.index(tools) + 1}", tools)

    def begin(self, name: str, folder: Path, mounts: tuple[Mount, ...], image: Image) -> Room:
        if self.broken:
            raise ContainersFailed("it isn't running. Start Docker")
        assert name not in self.there, f"Docker refuses a second container with the name {name}"
        create_own(folder)
        self.begun.append(name)
        self.there[name] = room = Room(self, name, folder, mounts, image)
        self.rooms.append(room)
        return room

    def programs(self, mounts: tuple[Mount, ...]) -> tuple[Path, Callable[[str], str]]:
        """A folder with the commands of the image, and what turns a path in the container into one that is here."""
        home = Path(tempfile.mkdtemp(prefix=f"swarm-cafe-{self._mark}-"))  # short, as sockets need it
        here = {image.PYTHON: sys.executable, image.INSIDE: str(image.SOURCE)}
        for number, mount in enumerate(mounts):
            assert mount.source.exists(), f"Docker refuses {mount.source}, which isn't there"
            if mount.target is not None:  # with a short name, as in the container
                (home / f"m{number}").symlink_to(mount.source)
                here[str(mount.target)] = str(home / f"m{number}")
        for name, program in (("swarm", image.SOURCE / "swarm.py"), ("acpx", Path(__file__).with_name("acpx.py"))):
            (home / name).write_text(f'#!/bin/sh\nexec {sys.executable} {program} "$@"\n')
            (home / name).chmod(0o755)

        def translated(text: str) -> str:
            for there, instead in here.items():
                text = text.replace(there, instead)
            return text

        return home, translated

    def marked(self) -> dict[str, str]:
        return {MARK: self._mark}

    def left(self, **marks: str) -> list[int]:
        """All processes of its jobs that have these marks too, also of those that another process started."""
        wanted = {f"{name}={value}".encode() for name, value in {**self.marked(), **marks}.items()}
        found: list[int] = []
        for process in processes() - self._older:
            try:
                if wanted <= set(Path(f"/proc/{process}/environ").read_bytes().split(b"\0")):
                    found.append(process)
            except OSError:
                pass  # it has ended, or it's somebody else's
        return found

    def clean(self) -> list[str]:
        for process in self.running.values():
            process.kill()
        rooms = list(self.there)
        for room in list(self.there.values()):
            room.die()
        self.end()
        for home in Path(tempfile.gettempdir()).glob(f"swarm-cafe-{self._mark}-*"):
            shutil.rmtree(home, ignore_errors=True)
        return rooms

    def end(self, **marks: str) -> None:
        while left := self.left(**marks):  # one that is just being started is only found the next time
            kill(left)
            time.sleep(0.01)

    def remove_images(self) -> list[str]:
        gone = [f"image-{number}" for number, _ in enumerate(self.built, start=1)]
        self.built.clear()
        return gone


class Room:
    """A container."""

    def __init__(self, containers: Local, name: str, folder: Path, mounts: tuple[Mount, ...], its: Image):
        self.containers = containers
        self.name = name
        self.image = its
        self.folder = folder / "swarm"
        self.mounts = mounts
        self._all = folder
        own = (Mount(self.folder, target=Path(image.LIVES)), Mount(folder / "home", target=Path(image.HOME)))
        self._programs, self._translated = containers.programs((*own, *mounts))

    def run(self, job: Job, on_line: Callable[[str], None]) -> Process:
        self.containers.jobs.append(job)
        marks = {ROOM: str(self._all), JOB: job.name}
        variables = {"HOME": str(self._all / "home"), "TMPDIR": str(self._all / "tmp")}
        variables |= {name: self._translated(value) for name, value in job.variables.items()}
        variables |= {"PATH": f"{self._programs}:{os.environ['PATH']}", **self.containers.marked(), **marks}
        variables |= job.secrets
        command = [self._translated(word) for word in job.command]
        if not self.is_there():  # as `docker exec` says it
            command = ["sh", "-c", f"echo 'No such container: {self.name}'; exit 1"]
        folder = Path(self._translated(str(job.folder)))
        process = Process(command, on_line, lambda: self.containers.end(**marks), variables=variables, folder=folder)
        self.containers.running[job.name] = process
        return process

    def clear(self) -> None:
        if not self.is_there():
            raise ContainersFailed(f"No such container: {self.name}")
        self.containers.end(**{ROOM: str(self._all)})
        empty_own(self._all)

    def is_there(self) -> bool:
        return not self.containers.broken and self.containers.there.get(self.name) is self

    def die(self) -> None:
        """As when somebody else removes it. Its folders stay."""
        if self.containers.there.get(self.name) is self:
            del self.containers.there[self.name]
        self.containers.end(**{ROOM: str(self._all)})
        shutil.rmtree(self._programs, ignore_errors=True)

    def stop(self) -> None:
        self.die()
        if self._all.exists():
            remove_folder(self._all)


def processes() -> frozenset[int]:
    """All that run on this machine."""
    return (
        frozenset(int(name) for name in os.listdir("/proc") if name.isdigit())
        if os.path.isdir("/proc")
        else frozenset()
    )


def kill_group(group: int) -> None:
    try:
        os.killpg(group, signal.SIGKILL)
    except ProcessLookupError:
        pass
