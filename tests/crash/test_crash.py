"""The process is killed after every saved transaction and started again, and the epic ends the same way each time."""

import json
import re
import signal
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from unittest import mock

import pytest

from checks import stamp
from tests.crash.run_epic import SCRIPTS, Crashes, crashes, end
from tests.support import team
from tests.support.played import Played, check, saved
from tests.support.scripts import DETOURS, MAIN, MAIN_NAME
from tests.support.team import open_core

pytestmark = pytest.mark.crash
SHARES = 4  # of the main epic, so that they run side by side


def in_a_process(folder: str, name: str, share: int, of: int, *, forgets: bool = False) -> None:
    if forgets:  # an interrupted turn isn't finished first, so the core moves a task before the question is there
        mock.patch.object(team._Team, "interrupted", lambda _: None).start()
    print(json.dumps(asdict(crashes(Path(folder), SCRIPTS[name], share, of))))


def crash_in_a_process(folder: Path, name: str, share: int = 0, of: int = 1, *, forgets: bool = False) -> Crashes:
    """In a process of its own, since pytest-xdist has threads, and a fork doesn't go with those."""
    call = f"in_a_process({str(folder / 'crashes')!r}, {name!r}, {share}, {of}, forgets={forgets})"
    command = [sys.executable, "-c", f"from tests.crash.test_crash import in_a_process; {call}"]
    done = subprocess.run(command, cwd=stamp.ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return Crashes(**json.loads(done.stdout))


def crash_everywhere(folder: Path, name: str, share: int = 0, of: int = 1) -> None:
    seen = crash_in_a_process(folder, name, share, of)
    assert seen.different == []
    assert len(seen.played) == len(range(share or of, seen.changes + 1, of))
    assert seen.commits > seen.changes > 15


@pytest.mark.parametrize("share", range(SHARES))
@pytest.mark.rule("R11.1-1", "R11.1-2")
def test_the_main_epic_ends_the_same_after_a_crash_at_any_commit(in_memory: Path, share: int):
    crash_everywhere(in_memory, MAIN_NAME, share, SHARES)


@pytest.mark.slow
@pytest.mark.parametrize("name", DETOURS)
@pytest.mark.rule("R11.1-1", "R11.1-2")
def test_every_detour_ends_the_same_after_a_crash_at_any_commit(in_memory: Path, name: str):
    crash_everywhere(in_memory, name)


def play(path: Path, n: int, *options: str) -> int:
    """A process of its own. Gives back how it ended."""
    command = [sys.executable, "-m", "tests.crash.run_epic", str(path), MAIN_NAME, str(n), *options]
    return subprocess.run(command, cwd=stamp.ROOT).returncode


@pytest.mark.parametrize("again", [("1",), ("1", "--changes")], ids=["at once", "after the first change"])
@pytest.mark.parametrize("n", [1, 20, 50, 80, 104])
@pytest.mark.rule("R11.1-2")
def test_a_crash_during_the_recovery(in_memory: Path, n: int, again: tuple[str, ...]):
    """Here real processes are started and killed, and nothing is copied."""
    expected = end(in_memory / "expected.db", MAIN)
    path = in_memory / "swarm.db"
    first, *options = again
    assert play(path, n, "--changes") == -signal.SIGKILL
    assert play(path, int(first), *options) == -signal.SIGKILL
    assert play(path, 0) == 0
    with open_core(path, MAIN) as core:
        check(Played(core, MAIN))
        assert saved(core._store) == expected


def test_a_crash_that_changes_the_end_is_found(in_memory: Path):
    seen = crash_in_a_process(in_memory, "a clash of a task", forgets=True)
    assert seen.different
    assert all(
        re.match(r"after commit \d+ it (ends with other rows in |doesn't go on: )", one) for one in seen.different
    )
    assert len(seen.different) < len(seen.played)
