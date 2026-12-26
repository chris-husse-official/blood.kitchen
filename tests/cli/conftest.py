from collections.abc import Generator
from pathlib import Path

import pytest

from tests.repo.conftest import Project
from tests.support.commands import Commands
from tests.support.swarms import CHECK


@pytest.fixture
def project(tmp_path: Path) -> Project:
    there = Project(tmp_path / "project")
    there.save({"check.sh": CHECK}, "a check")
    return there


@pytest.fixture
def swarmcafe(tmp_path: Path) -> Generator[Commands]:
    """At the end, no job of any namespace may be left."""
    there = Commands(tmp_path / "home")
    try:
        yield there
        assert [machine.left() for machine in there.machines.values()] == [[] for _ in there.machines]
    finally:
        for machine in there.machines.values():
            machine.wrong = []
            machine.clean()
