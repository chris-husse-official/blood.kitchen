"""The swarm is killed, and the next one goes on."""

from pathlib import Path

import pytest

from swarm_cafe.workflow.types import CODER, DEV_LEAD, PRODUCT_MANAGER, QA_LEAD
from tests.repo.conftest import Project, write
from tests.runner.conftest import Opens, each_kill
from tests.support.containers import Local
from tests.support.swarms import APPROVE, HAND_IN, ONLY_CHECK, SwarmUnderTest, finds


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
    "commit known",  # and no branch has it yet
    "committed",
    "merge computed",
    "merge checked",
    "branch moved",
    "result handed in",
]


@pytest.mark.parametrize("point", each_kill(POINTS, "gate runs", "commit known", "committed", "branch moved"))
def test_killed_at(opens: Opens, containers: Local, point: str):
    """Each task is merged once, and it doesn't count as a try."""
    with opens(gates=ONLY_CHECK) as there:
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


@pytest.mark.parametrize("role", [CODER, DEV_LEAD])
def test_the_swarm_starts_although_a_worktree_became_a_link(running_swarm: SwarmUnderTest, tmp_path: Path, role: str):
    """Only this epic is held up, and nothing is touched where the link leads."""
    there, yours = running_swarm, tmp_path / "yours"
    write(yours, {"one": "yours\n"})
    waits = "touch held; sleep 1000\nnext run\necho again\nsleep 1000"
    scripts = {CODER: waits} if role == CODER else {CODER: f"echo one > one\n{HAND_IN}", DEV_LEAD: waits}
    (task,) = there.tasks(there.epic(scripts))
    there.until(lambda: list(there.home.worktrees.glob("*/shop/held")))
    there.kill("agent works")
    path = there.home.worktrees / "1"
    path.rename(tmp_path / "moved")
    path.symlink_to(yours)
    there.restart()
    assert there.ends(task, role)[-1] == "interrupted"
    assert any(f"{path} isn't a folder of the swarm any more" in line for line in there.says)
    there.until(lambda: "failed" in there.ends(task, role))
    assert [file.name for file in yours.iterdir()] == ["one"] and (yours / "one").read_text() == "yours\n"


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
    (task,) = there.tasks(there.epic(f"echo half > half\nswarm ask owner Well\nnext run\ncat half\n{HAND_IN}"))
    there.kill("asked")
    there.restart()
    assert there.state(task) == "blocked" and there.ends(task) == ["interrupted"]
    there.answer(task)
    there.until_done(task)
    assert "$ cat half\nhalf\n" in there.heard(task)


def test_a_restart_goes_on_with_what_was_stopped(opens: Opens):
    with opens() as there:
        (task,) = there.tasks(there.epic(f"echo half > half\ntouch begun; sleep 1000\nnext run\nrm begun\n{HAND_IN}"))
        there.until(lambda: list(there.home.worktrees.glob("*/shop/begun")))
        there.close()
        there.restart()
        assert there.ends(task) == ["interrupted"]
        there.until_done(task)
        assert there.all("SELECT id FROM result WHERE kind = 'failure'") == []


@pytest.mark.parametrize("role", [DEV_LEAD, QA_LEAD])
def test_killed_during_a_review(running_swarm: SwarmUnderTest, containers: Local, role: str):
    """Another one starts it again, on the same commit, without what the first one tried out."""
    there = running_swarm
    review = f"echo tried > one; echo new > new\ntouch held; sleep 1000\nnext run\ngit status --porcelain\n{APPROVE}"
    (task,) = there.tasks(there.epic({"coder": f"echo one > one\n{HAND_IN}", role: review}))
    there.until(lambda: list(there.home.worktrees.glob("*/shop/held")))
    there.kill("agent works")
    there.restart()
    assert containers.left() == []
    there.until_done(task)
    assert there.ends(task, role)[0] == "interrupted" and there.ends(task, role)[-1] == "handed_in"
    assert "$ git status --porcelain\n(exit code 0)" in there.heard(task, role=role)
    assert there.ends(task) == ["handed_in"] and "new" not in there.files(there.commit_of(task))


def test_killed_after_a_review(running_swarm: SwarmUnderTest):
    """Its commit is kept, although the run didn't get to that."""
    there = running_swarm
    lead = f"{finds('It is one', 'one', 'Make it two')}\nnext run\n{APPROVE}"
    coder = f"echo one > one\n{HAND_IN}\nnext run\necho two > one\n{HAND_IN}"
    (task,) = there.tasks(there.epic({"coder": coder, "dev_lead": lead}))
    there.kill("reviewed")
    there.restart()
    reviewed = there.one("SELECT sha FROM result WHERE kind = 'review'")
    assert there.git("rev-parse", f"refs/swarm/reviewed/{task}/dev_lead") == reviewed
    there.until_done(task)
    assert f"at commit {reviewed}. Only what was changed since" in there.requests(task, role=DEV_LEAD)[0]


def test_killed_after_a_protected_file_was_committed(running_swarm: SwarmUnderTest):
    there = running_swarm
    lines = "echo new > docs/design/T2.md\nswarm protect --message New\nswarm start\nnext run\nswarm start"
    epic = there.agreed(text=f"What it's for\n\n```script product_manager\n{lines}\n```\n")
    there.kill("protected committed")
    there.restart()
    commit = there.worktrees.tip(epic)
    assert there.all("SELECT sha, files FROM protected_change") == [(commit, '["docs/design/T2.md"]')]
    there.until(lambda: there.ends(epic, PRODUCT_MANAGER) == ["interrupted", "handed_in"])
    assert there.built(epic)[:1] == [commit]


@pytest.mark.parametrize("others", [(), ("one",)])
def test_killed_after_a_conflict_was_solved(opens: Opens, project: Project, others: tuple[str, ...]):
    """Whether main comes in with it, or a coder still has to solve the rest."""
    page = "docs/design/T1.md"
    start = f"echo mine > {page}\nswarm protect --message Mine\nswarm start"
    lines = f"{start}\nnext run\necho both > {page}\nswarm protect --message Both"
    story = f"What it does\n\n```script {CODER}\necho one > one\n{HAND_IN}\n```\n"
    with opens(limits={"coders": 1}) as there:
        epic = there.agreed(text=f"What it's for\n\n```script product_manager\n{lines}\n```\n", story=story)
        there.until(lambda: there.state(epic) == "in_progress")
        project.save({name: "from main\n" for name in (page, *others)}, "On main")
        there.kill("conflict solved")
        there.restart()
        assert there.ends(epic, PRODUCT_MANAGER) == ["handed_in", "handed_in"]  # it isn't solved again
        ((solution, settled),) = there.all("SELECT solution, settled FROM finding WHERE protected <> '[]'")
        assert there.git("show", f"{solution}:{page}") == "both"
        assert (there.worktrees.tip(epic) == solution, settled) == ((False, None) if others else (True, "solved"))
