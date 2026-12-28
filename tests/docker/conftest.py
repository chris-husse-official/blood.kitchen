"""Real containers, in a namespace that only these tests have."""

import secrets
import subprocess
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.home import Home
from swarm_cafe.providers import REAL
from swarm_cafe.repo.worktrees import Checkout
from swarm_cafe.runner.containers import Job, package_folders
from swarm_cafe.runner.crew import Crew, what_it_sees
from swarm_cafe.runner.docker import LABEL, Docker
from swarm_cafe.settings import read
from tests.docker.image import TOOLS, USER, Sharing, shared
from tests.repo.conftest import EPIC, Manager, Project
from tests.support.swarms import SwarmUnderTest, swarm

pytest.register_assert_rewrite("tests.support.detours")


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
        self.docker = Sharing(self.name, USER)
        return self.docker, self.name

    def __exit__(self, *_: object) -> None:
        self.docker.clean()
        self.docker.remove_images()


@contextmanager
def real_swarm(tmp_path: Path, project: Project, **settings: Any) -> Generator[SwarmUnderTest]:
    """In a namespace of its own, with real containers."""
    with own_namespace() as (containers, name):
        with swarm(tmp_path, project, containers=containers, says=[], namespace=name, **settings) as there:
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
    there = Sharing(namespace, USER)
    assert there.problems() == []
    there.build(TOOLS)
    yield there
    there.clean()


@pytest.fixture(scope="session")
def image() -> str:
    return shared()


class Place:
    """A worktree, and jobs in it, each of an agent that is a coder."""

    def __init__(self, real: Docker, folder: Path, namespace: str):
        self.home = Home(folder / "home", namespace)
        self.home.create()
        self.home.save_sign_in("claude", "a secret")
        project = Project(folder / "project")
        manager = Manager(self.home.folder, str(project.path))
        self.checkout: Checkout = manager.prepare(EPIC, 1)
        _, self.variables = package_folders(self.home.caches, TOOLS)
        caches = "{" + ", ".join(f"{variable}: {name}" for variable, name in TOOLS.caches.items()) + "}"
        self.crew = Crew(real, self.home, read(f"tools: {{caches: {caches}}}", REAL))
        self._number = 0

    def job(self, *command: str, secrets: Mapping[str, str] = {}) -> Job:  # noqa: B006
        self._number += 1
        return Job(f"run-{self._number}", command, self.checkout.path, self.variables, secrets)

    def run(self, *command: str) -> Ended:
        ended = Ended(None)
        with self.crew.agent("coder") as container:
            ended.code = container.run(self.job(*command), ended.lines.append).wait(60)
        return ended

    def unprotected(self, image: str, *command: str) -> Ended:
        """The same in an ordinary container, in which everything can be written."""
        mounts = what_it_sees(self.home, TOOLS)
        options = [f"--mount=type=bind,source={mount.source},target={mount.source}" for mount in mounts]
        user = f"--user={USER[0]}:{USER[1]}"
        asked = ["docker", "run", "--rm", user, *options, f"--workdir={self.checkout.path}", image, *command]
        done = subprocess.run(asked, capture_output=True, text=True, timeout=60)
        return Ended(done.returncode, (done.stdout + done.stderr).splitlines())


@pytest.fixture
def place(real: Docker, tmp_path: Path, namespace: str) -> Generator[Place]:
    there = Place(real, tmp_path, namespace)
    yield there
    there.crew.stop()
