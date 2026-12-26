from collections.abc import Generator, Sequence
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any, Protocol

import pytest

from tests.repo.conftest import Project
from tests.support.containers import Local
from tests.support.swarms import SwarmUnderTest, swarm


class Opens(Protocol):
    def __call__(self, **settings: Any) -> AbstractContextManager[SwarmUnderTest]: ...


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project(tmp_path / "project")


@pytest.fixture
def containers() -> Generator[Local]:
    """At the end, none of its jobs may be left."""
    there = Local()
    try:
        yield there
        assert there.left() == []
    finally:
        there.clean()


@pytest.fixture
def opens(tmp_path: Path, project: Project, containers: Local) -> Opens:
    """A swarm with other settings than usual."""
    return lambda **settings: swarm(tmp_path, project, containers=containers, says=[], **settings)


@pytest.fixture
def running_swarm(opens: Opens) -> Generator[SwarmUnderTest]:
    with opens() as there:
        yield there


def each_kill(points: Sequence[Any], *quick: Any) -> list[Any]:
    """The parameters of a test that is killed at each of these points. `check` only does the quick ones.

    Those are the points where something is done outside the database that isn't saved yet, one of each kind.
    """
    assert set(quick) <= set(points)
    slow = [point if isinstance(point, tuple) else (point,) for point in points if point not in quick]
    return [*quick, *(pytest.param(*point, marks=pytest.mark.slow) for point in slow)]
