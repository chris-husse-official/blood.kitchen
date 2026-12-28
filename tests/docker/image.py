"""The image that the tests with real containers share: `python -m tests.docker.image` builds it before they start.

There is one for the machine, whichever checkout the tests are in. Those that no test has used for a day are removed.
"""

import fcntl
import os
import subprocess
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from typing import override

from swarm_cafe.runner import image
from swarm_cafe.runner.containers import BuildFailed
from swarm_cafe.runner.docker import LABEL, Docker
from swarm_cafe.settings import Tools

NAMESPACE = "tests"
TOOLS = Tools("debian:trixie-slim", (), {"CARGO_HOME": "cargo"})
USER = (os.getuid(), os.getgid())
USED = Path.home() / ".cache/swarm-cafe-tests/images"  # a file for each image, as old as its last use
DAY = 24 * 60 * 60


@contextmanager
def _alone() -> Generator[None]:
    """Only one process on the machine builds or removes them at a time."""
    USED.mkdir(parents=True, exist_ok=True)
    with USED.with_suffix(".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # until the file is closed
        yield


@cache
def shared() -> str:
    """Its name. It's built when it isn't there."""
    name = image.name(NAMESPACE, TOOLS)
    with _alone():
        Docker(NAMESPACE, USER).build(TOOLS)
        (USED / name).touch()
    return name


def remove_old() -> None:
    """One that a container still uses stays."""
    with _alone():
        listing = ["docker", "image", "ls", "--format={{.Repository}}:{{.Tag}}", f"--filter=label={LABEL}={NAMESPACE}"]
        for name in subprocess.run(listing, check=True, capture_output=True, text=True).stdout.splitlines():
            used = USED / name
            if used.exists() and time.time() - used.stat().st_mtime < DAY:
                continue
            if subprocess.run(["docker", "image", "rm", name], capture_output=True).returncode == 0:
                used.unlink(missing_ok=True)


class Sharing(Docker):
    """Containers of a namespace of its own, with the shared image. Only for other tools it builds one."""

    @override
    def build(self, tools: Tools) -> None:
        if image.name(NAMESPACE, tools) != image.name(NAMESPACE, TOOLS):
            super().build(tools)
        else:
            self._image, self._volumes = shared(), []


if __name__ == "__main__":
    try:
        print(shared())
    except BuildFailed as failed:
        sys.exit(str(failed))
    remove_old()
