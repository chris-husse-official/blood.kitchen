"""A stand-in for Docker: a job is an ordinary process group on this machine, with its variables and its folder.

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

from swarm_cafe.runner import image
from swarm_cafe.runner.containers import Containers, ContainersFailed, Job, Process
from swarm_cafe.settings import Tools

MARK = "SWARM_CAFE_LOCAL"


class Local(Containers):
    """A copy that another process gets with `pickle` stands for the same Docker: it finds the same jobs."""

    def __init__(self) -> None:
        self.jobs: list[Job] = []
        self.running: dict[str, Process] = {}
        self.broken = False  # as when Docker isn't running
        self._mark = uuid.uuid4().hex[:12]

    def __getstate__(self) -> dict[str, Any]:
        return {**self.__dict__, "jobs": [], "running": {}}

    def problems(self) -> list[str]:
        return []

    def build(self, tools: Tools) -> None:
        pass

    def start(self, job: Job, on_line: Callable[[str], None]) -> Process:
        if self.broken:
            raise ContainersFailed("it isn't running. Start Docker")
        self.jobs.append(job)
        home = Path(tempfile.mkdtemp(prefix=f"swarm-cafe-{self._mark}-"))  # short, as sockets need it
        here = {image.PYTHON: sys.executable, image.INSIDE: str(image.SOURCE)}
        for number, mount in enumerate(job.mounts):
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

        variables = {name: translated(value) for name, value in job.variables.items()}
        variables |= {"PATH": f"{home}:{os.environ['PATH']}", "HOME": str(home), MARK: self._mark, **job.secrets}

        def end() -> None:
            if job.name in self.running:
                kill_group(self.running[job.name].pid)
            shutil.rmtree(home, ignore_errors=True)

        command = [translated(word) for word in job.command]
        process = self.running[job.name] = Process(command, on_line, end, variables=variables, folder=job.folder)
        return process

    def left(self) -> list[int]:
        """All processes of its jobs, also of those that another process started."""
        mark = f"{MARK}={self._mark}".encode()
        found: list[int] = []
        for folder in Path("/proc").glob("[0-9]*"):
            try:
                if mark in (folder / "environ").read_bytes().split(b"\0"):
                    found.append(int(folder.name))
            except OSError:
                pass  # it has ended, or it's somebody else's
        return found

    def clean(self) -> list[str]:
        for process in self.running.values():
            process.kill()
        while left := self.left():  # one that is just being started is only found the next time
            for process in left:
                try:
                    os.kill(process, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            time.sleep(0.01)
        for home in Path(tempfile.gettempdir()).glob(f"swarm-cafe-{self._mark}-*"):
            shutil.rmtree(home, ignore_errors=True)
        return list(self.running)

    def remove_images(self) -> list[str]:
        return []


def kill_group(group: int) -> None:
    try:
        os.killpg(group, signal.SIGKILL)
    except ProcessLookupError:
        pass
