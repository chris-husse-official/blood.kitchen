import os
import threading
import time
from pathlib import Path

import pytest

from swarm_cafe.home import Home
from swarm_cafe.repo.worktrees import Checkout
from swarm_cafe.runner import containers
from swarm_cafe.runner.containers import Job, Mount, read_lines, workplace
from swarm_cafe.settings import Tools
from tests.support.containers import Local


def lines(output: bytes) -> list[str]:
    there, back = os.pipe()
    os.write(back, output)
    os.close(back)
    found: list[str] = []
    with os.fdopen(there, "rb", buffering=0) as file:
        read_lines(file, found.append)
    return found


def test_lines_of_every_kind():
    assert lines("ä\r\n10%\r20%\r\n\nend".encode()) == ["ä", "10%", "20%", "", "end"]
    assert lines(b"\xff\n") == ["�"]
    assert lines(b"") == []


def test_a_line_that_isnt_ended_is_passed_on(monkeypatch: pytest.MonkeyPatch):
    """The dots of a test runner are a sign of life."""
    monkeypatch.setattr(containers, "UNENDED", 0.05)
    there, back = os.pipe()
    found: list[str] = []
    with os.fdopen(there, "rb", buffering=0) as file:
        reader = threading.Thread(target=read_lines, args=(file, found.append))
        reader.start()
        os.write(back, b"...")
        until = time.monotonic() + 10
        while not found and time.monotonic() < until:
            time.sleep(0.01)
        os.write(back, b"..\n")
        os.close(back)
        reader.join(10)
    assert found == ["...", ".."]


def test_package_folders_are_at_the_same_path(tmp_path: Path):
    home = Home(tmp_path, "default")
    checkout = Checkout(home.worktrees / "1", home.worktrees / "1" / ".git", ())
    mounts, variables = workplace(checkout, home, Tools("debian", (), {"CARGO_HOME": "cargo", "OTHER": "cargo"}))
    cargo = home.caches / "cargo"
    assert cargo.is_dir() and variables == {"CARGO_HOME": str(cargo), "OTHER": str(cargo)}
    assert mounts[3:] == (Mount(cargo, writable=True),)


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_job_ends_when_nobody_can_take_its_output(tmp_path: Path):
    """Such as when the disk is full. It would wait for a reader forever."""

    def full(line: str) -> None:
        raise OSError("no space left")

    job = Job("one", ("sh", "-c", "echo begun; exec sleep 60"), tmp_path, (), {}, {})
    assert Local().start(job, full).wait(20) == -9


def test_secrets_arent_shown(tmp_path: Path):
    assert "hidden" not in repr(Job("one", (), tmp_path, (), {}, {"TOKEN": "hidden"}))
