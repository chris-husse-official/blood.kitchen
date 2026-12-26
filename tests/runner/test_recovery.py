"""The swarm is killed, and the next one goes on."""

import pytest

from tests.runner.conftest import Opens
from tests.support.containers import Local
from tests.support.swarms import HAND_IN, SwarmUnderTest


def test_NothingIsOnlyInASession_after_a_crash_another_coder_goes_on(running_swarm: SwarmUnderTest, containers: Local):
    there = running_swarm
    (task,) = there.tasks(there.epic(f"echo half > half\nsleep 1\nnext run\ncat half\n{HAND_IN}"))
    there.kill("agent works")
    assert containers.left() != []  # nobody could stop it
    there.restart()
    assert containers.left() == []
    assert there.ends(task) == ["interrupted"]
    there.until_done(task)
    assert "$ cat half\nhalf\n" in there.heard(task)
    assert "before anything was handed in: the swarm ended unexpectedly" in there.requests(task)[0]


POINTS = [
    "taken",
    "container started",
    "agent works",
    "gate runs",
    "tree checked",
    "committed",
    "merge computed",
    "merge checked",
    "branch moved",
    "result handed in",
]


@pytest.mark.parametrize("point", POINTS)
def test_killed_at(running_swarm: SwarmUnderTest, containers: Local, point: str):
    """Each task is merged once, and it doesn't count as a try."""
    there = running_swarm
    epic = there.epic(f"echo one > one\n{HAND_IN}", f"echo two > two\n{HAND_IN}")
    tasks = there.tasks(epic)
    there.kill(point)
    there.restart()
    assert containers.left() == []
    there.until_done(*tasks)
    there.until(lambda: not there.tick())
    commits = there.built(epic)
    assert there.git("log", "--reverse", "--format=%s", f"origin/main..swarm/epic-{epic}") == "Task 0\nTask 1"
    merged = [there.one("SELECT merged FROM result WHERE ticket = ? AND kind = 'merge'", task) for task in tasks]
    assert merged == commits and {"one", "two"} <= set(there.files(commits[-1]))
    assert there.all("SELECT id FROM result WHERE kind = 'failure'") == []
    assert len(there.all("SELECT id FROM result WHERE kind = 'commit'")) == 2
    assert there.git("for-each-ref", "--format=%(refname:short)", "refs/heads") == f"swarm/epic-{epic}"
    if point in ("committed", "merge computed", "merge checked", "branch moved", "result handed in"):
        assert there.ends(tasks[0]) == ["handed_in"]  # what was finished isn't done again


def test_killed_again_while_it_recovers(running_swarm: SwarmUnderTest):
    there = running_swarm
    (task,) = there.tasks(there.epic(f"echo one > one\n{HAND_IN}"))
    there.kill("committed")
    there.kill("branch moved")
    there.restart()
    there.until_done(task)
    assert there.ends(task) == ["handed_in"] and len(there.gates(task)) == 1


def test_killed_after_a_question(running_swarm: SwarmUnderTest):
    """The task has moved on, but its run is still open."""
    there = running_swarm
    (task,) = there.tasks(there.epic(f"echo half > half\nswarm ask dev_lead Well\nnext run\ncat half\n{HAND_IN}"))
    there.kill("asked")
    there.restart()
    assert there.state(task) == "blocked" and there.ends(task) == ["interrupted"]
    there.answer(task)
    there.until_done(task)
    assert "$ cat half\nhalf\n" in there.heard(task)


def test_a_restart_goes_on_with_what_was_stopped(opens: Opens):
    with opens() as there:
        (task,) = there.tasks(there.epic(f"echo half > half\ntouch begun; sleep 60\nnext run\nrm begun\n{HAND_IN}"))
        there.until(lambda: list(there.home.worktrees.glob("*/begun")))
        there.close()
        there.restart()
        assert there.ends(task) == ["interrupted"]
        there.until_done(task)
        assert there.all("SELECT id FROM result WHERE kind = 'failure'") == []
