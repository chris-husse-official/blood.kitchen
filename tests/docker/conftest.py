"""Real containers, in a namespace that only these tests have."""

import os
import secrets
import subprocess
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.home import Home
from swarm_cafe.repo.worktrees import Checkout
from swarm_cafe.runner.containers import Job, Mount, workplace
from swarm_cafe.runner.docker import LABEL, Docker
from swarm_cafe.runner.network import name_servers
from swarm_cafe.settings import Tools
from tests.repo.conftest import EPIC, Manager, Project
from tests.support.swarms import SwarmUnderTest, swarm

pytest.register_assert_rewrite("tests.support.detours")

TOOLS = Tools("debian:trixie-slim", (), {"CARGO_HOME": "cargo"})
USER = (os.getuid(), os.getgid())


@dataclass
class Ended:
    code: int | None
    lines: list[str] = field(default_factory=list[str])


def docker(*arguments: str, ok: bool = True) -> str:
    done = subprocess.run(["docker", *arguments], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 or not ok, done.stderr
    return done.stdout.strip()


def containers_of(namespace: str) -> list[str]:
    return docker("ps", "--all", "--format={{.Names}}", f"--filter=label={LABEL}={namespace}").splitlines()


class own_namespace:
    """With nothing left of it afterwards."""

    def __enter__(self) -> tuple[Docker, str]:
        self.name = f"test-{secrets.token_hex(4)}"
        self.docker = Docker(self.name, name_servers(()), USER)
        return self.docker, self.name

    def __exit__(self, *_: object) -> None:
        self.docker.clean()
        self.docker.remove_images()


@contextmanager
def real_swarm(tmp_path: Path, project: Project, **settings: Any) -> Generator[SwarmUnderTest]:
    """In a namespace of its own, with real containers."""
    with own_namespace() as (containers, name):
        with swarm(
            tmp_path, project, containers=containers, says=[], namespace=name, patience=120, **settings
        ) as there:
            containers.build(there.settings.tools)
            yield there


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project(tmp_path / "project")


@pytest.fixture(scope="session")
def namespace() -> str:
    return f"test-{secrets.token_hex(4)}"


@pytest.fixture(scope="session")
def real(namespace: str) -> Generator[Docker]:
    there = Docker(namespace, name_servers(()), USER)
    assert there.problems() == []
    there.build(TOOLS)
    yield there
    there.clean()
    there.remove_images()


@pytest.fixture(scope="session")
def image(real: Docker, namespace: str) -> str:
    return docker("image", "ls", "--format={{.Repository}}:{{.Tag}}", f"--filter=label={LABEL}={namespace}")


class Place:
    """A worktree, and jobs in it."""

    def __init__(self, real: Docker, folder: Path, namespace: str):
        self.home = Home(folder / "home", namespace)
        self.home.create()
        self.home.save_sign_in("claude", "a secret")
        project = Project(folder / "project")
        manager = Manager(self.home.folder, str(project.path))
        self.checkout: Checkout = manager.prepare(EPIC, 1)
        self.mounts, self.variables = workplace(self.checkout, self.home, TOOLS)
        self._real = real
        self._number = 0

    def job(self, *command: str) -> Job:
        self._number += 1
        name = f"{self.home.folder.parent.parent.name}-{self._number}"
        return Job(name, command, self.checkout.path, self.mounts, self.variables, {})

    def run(self, *command: str) -> Ended:
        ended = Ended(None)
        ended.code = self._real.start(self.job(*command), ended.lines.append).wait(60)
        return ended

    def unprotected(self, image: str, *command: str) -> Ended:
        """The same in an ordinary container, in which everything can be written."""
        options = [f"--mount=type=bind,source={mount.source},target={mount.source}" for mount in self._all()]
        user = f"--user={USER[0]}:{USER[1]}"
        asked = ["docker", "run", "--rm", user, *options, f"--workdir={self.checkout.path}", image, *command]
        done = subprocess.run(asked, capture_output=True, text=True, timeout=60)
        return Ended(done.returncode, (done.stdout + done.stderr).splitlines())

    def _all(self) -> list[Mount]:
        return [mount for mount in self.mounts if mount.source != self.checkout.git_file]


@pytest.fixture
def place(real: Docker, tmp_path: Path, namespace: str) -> Place:
    return Place(real, tmp_path, namespace)
