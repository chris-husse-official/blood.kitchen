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
from tests.crash.run_epic import AFTER, BEFORE, BUILDS, SCRIPTS, THERE, Crashes, crashes, end, on_github
from tests.repo.conftest import Project
from tests.support import team
from tests.support.fake_github import FakeGitHub
from tests.support.played import Played, check, saved
from tests.support.scripts import DETOURS, MAIN, MAIN_NAME
from tests.support.swarms import SwarmUnderTest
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


# ---- on GitHub ------------------------------------------------------------------------------------------------------


def is_merged_once(there: SwarmUnderTest, github: FakeGitHub, project: Project, epic: int, before: str) -> None:
    there.until(lambda: there.state(epic) == "done" and not there.tick())
    (request,) = github.requests.values()
    assert request.merged_as == project.git("rev-parse", "main") and request.merged_by == github.me
    assert project.git("rev-list", f"{before}..main").split() == [request.merged_as]
    asked = [one for one in github.asked if (one.verb, one.status) == ("PUT", 200) and one.path.endswith("/merge")]
    assert len(asked) <= 1  # none when it was killed before it heard the answer
    assert github.at(request.branch) is None
    assert there.git("for-each-ref", "--format=%(refname)", "refs/heads", "refs/swarm") == ""
    assert there.all("SELECT ticket, text FROM result WHERE kind = 'failure'") == []
    assert there.one("SELECT count(*) FROM result WHERE kind = 'merge' AND ticket = ?", epic) == 1
    assert there.core.sending("merge") == [] and there.core.open_work() == []
    assert len([text for _, text in there.said(f"#{epic}") if "is merged into main" in text]) == 1


@pytest.mark.parametrize("point", [*THERE, *(pytest.param(one, marks=pytest.mark.slow) for one in (*BEFORE, *AFTER))])
@pytest.mark.rule("R11.1-3")
def test_killed_on_the_way_to_github(tmp_path: Path, point: str):
    """There is always one pull request and one merge."""
    with on_github(tmp_path) as (there, github, project):
        before, epic = project.git("rev-parse", "main"), there.epic(BUILDS)
        there.kill(point)
        there.restart()
        is_merged_once(there, github, project, epic, before)


def test_the_way_to_github_has_no_other_points(tmp_path: Path):
    with on_github(tmp_path) as (there, github, project):
        reached: list[str] = []
        there.at = reached.append
        before, epic = project.git("rev-parse", "main"), there.epic(BUILDS)
        is_merged_once(there, github, project, epic, before)
        assert set(reached) == {*BEFORE, *THERE, *AFTER}


@pytest.mark.parametrize("point", ["asked github to merge", "github has merged", "main has it"])
def test_killed_at_the_merge_and_github_is_away_at_the_next_start(tmp_path: Path, point: str):
    """Until GitHub says what became of it, nobody can cancel the epic."""
    with on_github(tmp_path) as (there, github, project):
        before, epic = project.git("rev-parse", "main"), there.epic(BUILDS)
        there.kill(point)
        github.away = True
        there.restart()
        there.cancel(epic)
        for _ in range(10):
            there.tick()
        there.close()  # and once more, which changes nothing
        there.restart()
        for _ in range(10):
            there.tick()
        assert there.state(epic) == "release"
        github.away = False
        if point == "asked github to merge":  # it never got there
            there.until(lambda: there.state(epic) == "cancelled" and not there.tick())
            (request,) = github.requests.values()
            assert not request.open and request.merged_as is None and github.at(request.branch) is None
            assert project.git("rev-parse", "main") == before
        else:
            is_merged_once(there, github, project, epic, before)
