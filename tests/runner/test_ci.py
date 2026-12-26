"""The way of an epic through CI and Release: the whole suite on the machine, and the merge into main."""

import json
import sqlite3
import threading
from collections.abc import Callable
from contextlib import closing, suppress
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.core.inputs import MainMoved, NotAllowed
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.runner.epic_work import latest_main
from swarm_cafe.runner.request import ticket
from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD
from tests.repo.conftest import CLEAN_UP, Project, write
from tests.runner.conftest import Opens, each_kill
from tests.support.containers import Local
from tests.support.swarms import APPROVE, HAND_IN, SwarmUnderTest, gives, says

FIXED = "swarm hand-in --message 'Put it right'"  # there is no rule in a follow-up
BREAKS = f"echo no > broken\n{HAND_IN}"  # check doesn't see that, but the whole suite does
PROBLEM = {"what": "It's broken", "tests": ["test_all"], "place": "broken", "fix": "Remove it", "check": "Look for it"}
PROBLEMS = f'{gives("problems.json", {"problems": [PROBLEM]})}\nswarm problems "$HOME/problems.json"'


def script(role: str, lines: str) -> str:
    return f"What it does\n\n```script {role}\n{lines}\n```\n"


def head(project: Project) -> str:
    return project.git("rev-parse", "main")


def results(there: SwarmUnderTest, epic: int) -> list[tuple[Any, ...]]:
    """What CI said, and what was fixed."""
    query = "SELECT ok, small_fixes FROM result WHERE ticket = ? AND kind = 'ci' ORDER BY id"
    return [(ok, json.loads(fixes)) for ok, fixes in there.all(query, epic)]


def until_done(there: SwarmUnderTest, epic: int) -> None:
    there.until(lambda: there.state(epic) == "done" and not there.tick())


# ---- a pass ---------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R7.3-1", "R9.1-2")
def test_an_epic_that_passes_is_merged_without_an_agent(running_swarm: SwarmUnderTest, project: Project):
    there, before = running_swarm, head(project)
    epic = there.agreed()
    until_done(there, epic)
    assert there.ends(epic, CI_AGENT) == [] and there.gates(epic, "verify") == [1]
    assert (there.home.slots / "verify" / "1.holder").read_text() == f"default, epic {epic}"
    assert project.git("rev-list", "--merges", "main").split() == [head(project)]
    main, passed = project.git("log", "-1", "--format=%P", "main").split()
    assert main == before and results(there, epic) == [(1, [])]
    assert there.one("SELECT sha FROM result WHERE ticket = ? AND kind = 'ci'", epic) == passed
    assert project.git("diff", "main", passed) == ""
    assert (project.path / f"built-{there.tasks(epic)[0]}").exists() and project.git("status", "--porcelain") == ""
    (request,) = there.service.opened()
    assert (request.epic, request.title, request.commit, request.merged) == (epic, "An epic", passed, head(project))
    sent = there.all("SELECT id, sent_at IS NOT NULL FROM outbox WHERE kind IN ('open', 'merge') ORDER BY event")
    query = "SELECT visit FROM result WHERE kind IN ('ci', 'merge') AND ticket = ? ORDER BY id"
    ci, release = (visit for (visit,) in there.all(query, epic))
    assert sent == [(f"epic-{epic}-visit-{ci}-open", 1), (f"epic-{epic}-visit-{release}-merge", 1)]


@pytest.mark.rule("R9.1-1")
def test_nothing_of_the_epic_is_left_after_the_merge(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.agreed()
    until_done(there, epic)
    assert there.git("for-each-ref", "--format=%(refname)", "refs/heads", "refs/swarm") == ""
    assert there.worktrees.epics() == []
    (worktree,) = there.home.worktrees.glob("*.epic")
    second = there.agreed()
    there.until(lambda: there.state(second) == "in_progress")
    assert [file.read_text() for file in there.home.worktrees.glob("*.epic")] == [str(second)]
    assert worktree.read_text() == str(second)


def test_main_that_moved_meanwhile_is_tested_too(running_swarm: SwarmUnderTest, project: Project):
    """You commit while the suite runs on the epic."""
    there = running_swarm
    epic = there.agreed()

    def at(point: str) -> None:
        if point == "suite passed" and not (project.path / "yours").exists():
            project.save({"yours": "yours\n"}, "Yours")

    there.at = at
    until_done(there, epic)
    assert there.moves(epic).count("main-moved") == 1 and there.gates(epic, "verify") == [1, 1]
    assert (project.path / "yours").exists() and (project.path / f"built-{there.tasks(epic)[0]}").exists()
    assert len(project.git("rev-list", "--merges", "main").split()) == 1


def test_your_commit_in_the_moment_of_the_merge_stays(running_swarm: SwarmUnderTest, project: Project):
    there = running_swarm
    epic, yours = there.agreed(), list[str]()

    def at(point: str) -> None:
        if point == "merge begins" and not yours:
            project.save({"yours": "yours\n"}, "Yours")
            yours.append(head(project))

    there.at = at
    until_done(there, epic)
    assert there.moves(epic).count("main-moved") == 1
    assert project.git("log", "-1", "--format=%P", "main").split()[0] == yours[0]


def test_a_conflict_with_main_in_ci_goes_back(running_swarm: SwarmUnderTest, project: Project):
    there = running_swarm
    solves = f"echo both > one\n{FIXED}"
    epic = there.agreed(story=script(CODER, f"echo mine > one\n{HAND_IN}"), text=script(CODER, solves))
    there.at = lambda point: (
        project.save({"one": "yours\n"}, "Yours") if point == "merge begins" and head(project) == before else None
    )
    before = head(project)
    until_done(there, epic)
    assert "ci-failed" in there.moves(epic) and there.ends(epic, CI_AGENT) == []
    assert (project.path / "one").read_text() == "both\n"
    assert "Main comes in with this task" in there.requests(there.tasks(epic)[-1])[0]


# ---- the CI agent ---------------------------------------------------------------------------------------------------


@pytest.mark.rule("R7.3-2")
def test_a_minor_fix_is_listed_and_the_suite_runs_again(running_swarm: SwarmUnderTest, project: Project):
    there = running_swarm
    epic = there.agreed(story=script(CODER, BREAKS))
    until_done(there, epic)
    assert there.ends(epic, CI_AGENT) == ["handed_in"] and there.gates(epic, "verify") == [0, 1]
    assert "broken is there" in there.requests(epic, role=CI_AGENT)[0]
    assert results(there, epic) == [(1, ["Removed what was broken"])]
    shown = there.core.shown(epic)
    assert shown is not None and "- Removed what was broken" in ticket(shown)
    assert not (project.path / "broken").exists()
    fixed = project.git("rev-parse", "main^2")
    assert project.git("log", "-1", "--format=%an %s", fixed) == "Cy Removed what was broken"
    assert there.service.opened()[0].commit == fixed


def test_a_fix_ends_an_approval(opens: Opens, project: Project):
    """You're asked again. Without a fix, your yes still counts."""
    with opens(approval="owner") as there:
        yes = f"Yes\n\n{says({'changes-wanted': False})}"
        first = there.agreed()
        there.until(lambda: there.state(first) == "blocked" and not there.tick())
        there.approve(first, yes)
        until_done(there, first)
        assert there.moves(first).count("needs-approval") == 1 and there.gates(first, "verify") == [1]
        epic = there.agreed()
        there.until(lambda: there.state(epic) == "blocked" and not there.tick())
        project.save({"broken": "no\n"}, "Yours")
        there.approve(epic, yes)
        there.until(lambda: there.moves(epic).count("needs-approval") == 2 and not there.tick())
        assert there.state(epic) == "blocked" and results(there, epic)[-1] == (1, ["Removed what was broken"])
        there.approve(epic, yes)
        until_done(there, epic)
        assert not (project.path / "broken").exists()


def tries(number: int) -> str:
    return f"echo {number} > try-{number}\nswarm hand-in --fix 'Try {number}'"


def test_after_three_failed_fixes_problems_are_all_that_is_left(running_swarm: SwarmUnderTest, project: Project):
    there = running_swarm
    lines = "\n".join([*map(tries, range(1, 5)), PROBLEMS])
    text = script(CI_AGENT, lines) + script(CODER, f"rm broken\n{FIXED}")
    epic = there.agreed(story=script(CODER, BREAKS), text=text)
    until_done(there, epic)
    said = there.heard(epic, role=CI_AGENT).split("$ swarm ")[1:]
    assert all("broken is there" in one for one in said[:3])
    assert ["Hand in what is left with `swarm problems`" in one for one in said[:4]] == [False, False, True, True]
    assert there.gates(epic, "verify") == [0, 0, 0, 0, 1] and "It's handed in" in said[4]
    # what was handed in before stays, but not the fourth try. It's listed once
    assert [(project.path / f"try-{number}").exists() for number in range(1, 5)] == [True, True, True, False]
    assert results(there, epic) == [(0, ["Try 1", "Try 2", "Try 3"]), (1, [])]
    asked = there.requests(there.tasks(epic)[-1])[0]
    assert "It's broken" in asked and "test_all" in asked and "Look for it" in asked and "CI found this" in asked


@pytest.mark.rule("R7.3-4")
def test_follow_ups_run_check_and_the_named_tests_only(running_swarm: SwarmUnderTest):
    there = running_swarm
    text = script(CI_AGENT, PROBLEMS) + script(CODER, f"rm broken\n{FIXED}")
    epic = there.agreed(story=script(CODER, BREAKS), text=text)
    until_done(there, epic)
    gates = [gate for (gate,) in there.all("SELECT gate FROM gate_run ORDER BY id")]
    first, last = (at for at, gate in enumerate(gates) if gate == "verify")
    assert "check" in gates[first:last] and last == len(gates) - 1
    follow_up = there.tasks(epic)[-1]
    assert "Run the tests it names too" in there.requests(follow_up)[0] and "test_all" in there.requests(follow_up)[0]


def test_problems_are_planned_on_the_main_that_ci_brought_in(running_swarm: SwarmUnderTest, project: Project):
    there = running_swarm
    text = script(CI_AGENT, PROBLEMS) + script(DEV_LEAD, f"{APPROVE}\nnext run\ncat yours")
    epic = there.agreed(story=script(CODER, BREAKS), text=text)

    def at(point: str) -> None:
        if point == "main is in" and not (project.path / "yours").exists():
            project.save({"yours": "yours\n"}, "Yours")

    there.at = at
    there.until(lambda: len(ends := there.ends(epic, DEV_LEAD)) == 2 and ends[-1] is not None)
    assert results(there, epic) == [(0, [])]
    assert "$ cat yours\nyours\n" in there.heard(epic, role=DEV_LEAD)
    assert there.core.epic_commit(epic) == there.worktrees.tip(epic)


def test_an_agent_cant_claim_a_pass(running_swarm: SwarmUnderTest):
    there = running_swarm
    claims = (
        "swarm run true\nswarm hand-in\nswarm hand-in --fix 'It passes now'\n"
        "echo x > x\nswarm hand-in\nswarm hand-in --fix 'It passes now'\nswarm verify"
    )
    epic = there.agreed(story=script(CODER, BREAKS), text=script(CI_AGENT, f"{claims}\n{PROBLEMS}\nnext run\n{claims}"))
    there.until(lambda: there.ends(epic, CI_AGENT) == ["handed_in"])
    said = there.heard(epic, role=CI_AGENT).split("$ ")
    assert "hasn't passed" in said[2] and "nothing changed" in said[3] and "--fix" in said[5]
    assert "broken is there" in said[6] and "The suite failed" in said[7]
    assert results(there, epic) == [(0, ["It passes now"])]
    assert there.one("SELECT count(*) FROM gate_run WHERE gate = 'verify' AND ok = 1") == 0


COMMIT = "git add --all && git -c user.name=Cy -c user.email=cy@example.com commit --quiet -m Mine"


def test_what_the_agent_committed_itself_is_part_of_its_fix(running_swarm: SwarmUnderTest, project: Project):
    there = running_swarm
    lines = f"rm broken\nswarm run '{COMMIT}'\nswarm hand-in --fix 'Removed what was broken'"
    epic = there.agreed(story=script(CODER, BREAKS), text=script(CI_AGENT, lines))
    until_done(there, epic)
    assert there.ends(epic, CI_AGENT) == ["handed_in"] and results(there, epic) == [(1, ["Removed what was broken"])]
    assert not (project.path / "broken").exists()
    assert "Mine" not in project.git("log", "--format=%s", "main").split("\n")


def test_a_fix_on_a_branch_that_moved_says_how_to_put_it_back(running_swarm: SwarmUnderTest, project: Project):
    """Only the agent itself can have moved it, with Git on the machine."""
    there = running_swarm
    branch = '$(git for-each-ref --format="%(refname)" "refs/heads/swarm/epic-*")'
    hand_in = "swarm hand-in --fix 'Removed what was broken'"
    moves, back = f"{COMMIT}; git update-ref {branch} HEAD", f"git update-ref {branch} HEAD^"
    lines = f"rm broken\nswarm run '{moves}'\n{hand_in}\nswarm run '{back}'\n{hand_in}"
    epic = there.agreed(story=script(CODER, BREAKS), text=script(CI_AGENT, lines))
    until_done(there, epic)
    tested = there.one("SELECT tree FROM gate_run WHERE ticket = ? AND gate = 'verify' ORDER BY id", epic)
    before = project.git("rev-parse", "main^2^")
    assert project.git("rev-parse", f"{before}^{{tree}}") == tested
    said = there.heard(epic, role=CI_AGENT)
    assert f'`swarm run "git update-ref refs/heads/swarm/epic-{epic} {before}"`, and hand in again' in said
    assert results(there, epic) == [(1, ["Removed what was broken"])]


@pytest.mark.parametrize("how", ["moved", "gone"])
@pytest.mark.parametrize("ends", ["problems", "nothing", "a stop", "a crash"])
def test_a_branch_that_the_agent_moved_is_where_the_swarm_had_it(
    running_swarm: SwarmUnderTest, containers: Local, ends: str, how: str
):
    """Whatever comes after that, nothing of it is in what the coders get."""
    there = running_swarm
    branch = '$(git for-each-ref --format="%(refname)" "refs/heads/swarm/epic-*")'
    moves = f"{COMMIT}; git update-ref {'-d ' if how == 'gone' else ''}{branch}{'' if how == 'gone' else ' HEAD'}"
    after = {"problems": PROBLEMS, "nothing": "true"}.get(ends, "sleep 60")
    agent = f"swarm run 'echo mine > mine; {moves}'\n{after}\nnext run\n{PROBLEMS}"
    text = script(CI_AGENT, agent) + script(CODER, f"rm broken\n{FIXED}")
    epic = there.agreed(story=script(CODER, BREAKS), text=text)
    there.until(lambda: there.state(epic) == "ci")
    before = there.worktrees.tip(epic)
    if ends == "a crash":
        there.kill("agent works")
        there.restart()
        assert containers.left() == []
    elif ends == "a stop":
        there.until(lambda: "mine" in there.heard(epic, role=CI_AGENT) if there.ends(epic, CI_AGENT) else False)
        there.close()
        there.restart()
    else:
        there.until(lambda: there.ends(epic, CI_AGENT) and there.ends(epic, CI_AGENT) != [None])
    assert there.worktrees.tip(epic) == before
    there.move_clock(1)
    until_done(there, epic)
    assert "mine" not in there.files(there.git("rev-parse", "origin/main"))


def test_a_fix_of_a_killed_agent_stays(running_swarm: SwarmUnderTest):
    """The branch has it, and nothing else says so yet."""
    there = running_swarm
    epic = there.agreed(story=script(CODER, BREAKS))
    there.kill("fix committed")
    there.restart()
    until_done(there, epic)
    assert [fixes for ok, fixes in results(there, epic) if ok] == [["Removed what was broken"]]
    assert there.ends(epic, CI_AGENT) == ["interrupted"]


def test_a_suite_that_passes_the_second_time_needs_no_fix(running_swarm: SwarmUnderTest):
    there = running_swarm
    flaky = 'test -e "$SCRIPTED/again" || { touch "$SCRIPTED/again"; echo "not yet"; exit 1; }'
    there.close()
    config = there.home.config
    config.write_text(config.read_text().replace("sh verify.sh", json.dumps(flaky)))
    there.restart()
    epic = there.agreed(text=script(CI_AGENT, "swarm hand-in\nswarm verify\nswarm hand-in"))
    until_done(there, epic)
    assert there.gates(epic, "verify") == [0, 1] and results(there, epic) == [(1, [])]


def test_a_protected_file_isnt_for_the_ci_agent(running_swarm: SwarmUnderTest):
    there = running_swarm
    lines = f"rm broken; echo no > docs/design/T1.md\nswarm hand-in --fix Both\n{PROBLEMS}"
    epic = there.agreed(story=script(CODER, BREAKS), text=script(CI_AGENT, lines))
    there.until(lambda: there.ends(epic, CI_AGENT) == ["handed_in"])
    assert "docs/design/T1.md is protected" in there.heard(epic, role=CI_AGENT)
    assert results(there, epic) == [(0, [])]


def test_problems_are_refused_with_all_that_is_wrong(running_swarm: SwarmUnderTest):
    there = running_swarm
    wrong = {"problems": [{"what": "", "tests": [], "place": "x", "fix": "y", "ticket": 3}]}
    lines = f'{gives("w.json", wrong)}\nswarm problems "$HOME/w.json"\nswarm problems\n{PROBLEMS}'
    epic = there.agreed(story=script(CODER, BREAKS), text=script(CI_AGENT, lines))
    there.until(lambda: there.ends(epic, CI_AGENT) == ["handed_in"])
    said = there.heard(epic, role=CI_AGENT)
    for problem in ("problems[0].what: is empty", "problems[0].tests: ", "problems[0].check: is missing"):
        assert problem in said
    assert "problems[0].ticket: there is no such key" in said and "Use `swarm problems <file>`" in said


def test_a_command_runs_on_the_machine_and_is_recorded(running_swarm: SwarmUnderTest, containers: Local):
    """In CI's worktree with CI's package folders, and nothing of it is left."""
    there = running_swarm
    away = "nohup setsid sleep 60 >/dev/null 2>&1 & echo $! > pid; env; pwd; exit 4"
    lines = f"swarm run '{away}'\nswarm run\n{PROBLEMS}"
    epic = there.agreed(story=script(CODER, BREAKS), text=script(CI_AGENT, lines))
    there.until(lambda: there.ends(epic, CI_AGENT) == ["handed_in"])
    said = there.heard(epic, role=CI_AGENT)
    assert f"SCRIPTED={there.home.ci_caches / 'scripted'}\n" in said and f"\n{there.home.ci_worktree}\n" in said
    assert "exit code 4" in said and "SCRIPTED_SIGN_IN" not in said and "Use `swarm run" in said
    (ran,) = [line for line in there.lines(epic, role=CI_AGENT) if line.get("swarm") == "run"]
    assert ran["command"] == away and ran["code"] == 4 and str(there.home.ci_worktree) in Path(ran["file"]).read_text()
    process = Path("/proc", (there.home.ci_worktree / "pid").read_text().strip())
    assert not process.exists()
    assert all("SWARM_CAFE_JOB" not in job.variables and "env;" not in str(job.command) for job in containers.jobs)


# ---- what counts ----------------------------------------------------------------------------------------------------


def test_a_pass_on_changed_files_doesnt_count(opens: Opens):
    gates = {"check": {"command": "sh check.sh"}, "verify": {"command": "echo more >> a.txt; echo fine"}}
    with opens(gates=gates) as there:
        epic = there.agreed(text=script(CI_AGENT, PROBLEMS))
        there.until(lambda: there.ends(epic, CI_AGENT) == ["handed_in"])
        assert there.gates(epic, "verify") == [0] and results(there, epic) == [(0, [])]
        told = there.requests(epic, role=CI_AGENT)[0]
        assert "These files changed while verify ran, so its pass doesn't count: a.txt" in told and "fine" in told


def test_nothing_of_a_coders_build_is_in_ci(opens: Opens):
    """An ignored file in the epic's worktree isn't in CI's."""
    gates = {"check": {"command": "test -e target/out"}, "verify": {"command": "test ! -e target"}}
    with opens(gates=gates) as there:
        epic = there.agreed(story=script(CODER, f"mkdir target; echo built > target/out; echo one > one\n{HAND_IN}"))
        until_done(there, epic)
        assert there.gates(epic, "verify") == [1]


def test_the_cis_build_output_stays_for_the_next_epic(opens: Opens):
    verify = "mkdir -p target; echo built >> target/out; echo it was built $(wc -l < target/out) times"
    with opens(gates={"check": {"command": "sh check.sh"}, "verify": {"command": verify}}) as there:
        for times in (1, 2):
            epic = there.agreed()
            until_done(there, epic)
            log = there.one("SELECT file FROM gate_run WHERE ticket = ? AND gate = 'verify'", epic)
            assert f"it was built {times} times" in Path(log).read_text()


# ---- tagged tasks ---------------------------------------------------------------------------------------------------

TAGGED = f"{HAND_IN} --require-ci"


def test_a_tagged_task_is_tested_without_an_agent(running_swarm: SwarmUnderTest):
    """A failure goes to its coder with the output."""
    there = running_swarm
    epic = there.epic(f"echo no > broken\n{TAGGED}\nnext run\nrm broken; echo one > one\n{HAND_IN}")
    (task,) = there.tasks(epic)
    there.until_done(task)
    assert there.gates(task, "verify") == [0, 1] and there.ends(task, CI_AGENT) == []
    assert "broken is there" in there.requests(task)[0]
    commits = there.all("SELECT ok, sha FROM result WHERE ticket = ? AND kind = 'ci' ORDER BY id", task)
    assert [ok for ok, _ in commits] == [0, 1] and commits[1][1] == there.commit_of(task)
    until_done(there, epic)


def test_a_tagged_task_doesnt_wait_for_an_epic_in_release(running_swarm: SwarmUnderTest, project: Project):
    there = running_swarm
    first = there.epic(HAND_IN.join(["echo one > one\n", ""]))
    second = there.epic(f'until [ -e "$SCRIPTED/go" ]; do sleep 0.02; done; echo two > two\n{TAGGED}')
    write(project.path, {"mine.txt": "mine\n"})
    there.until(lambda: there.state(first) == "release")
    there.let_go()
    (task,) = there.tasks(second)
    there.until_done(task)
    assert there.state(first) == "release" and there.gates(task, "verify") == [1]


# ---- something is in the way ----------------------------------------------------------------------------------------


@pytest.mark.rule("R7.4-8")
def test_an_epic_waits_in_release_while_something_is_in_the_way(running_swarm: SwarmUnderTest, project: Project):
    there = running_swarm
    epic = there.agreed()
    there.until(lambda: there.state(epic) == "in_progress")
    write(project.path, {"mine.txt": "mine\n"})
    there.until(lambda: there.state(epic) == "release" and not there.tick())
    before = there.all("SELECT visit, turn FROM ticket WHERE id = ?", epic)
    for _ in range(4):
        there.move_clock(5)
        there.until(lambda: not there.tick())
    assert there.all("SELECT visit, turn FROM ticket WHERE id = ?", epic) == before and before[0][1] == 1
    assert there.results(epic, "failure") == there.results(epic, "merge") == []
    (waiting,) = [one for one in there.core.waiting() if one.ticket == epic]
    assert waiting.reason == "uncommitted changes in the project's folder: mine.txt"
    assert len([line for line in there.says if "mine.txt" in line]) == 1
    (project.path / "mine.txt").unlink()
    there.move_clock(1)
    until_done(there, epic)
    assert there.gates(epic, "verify") == [1]


def test_an_ignored_file_that_the_merge_would_overwrite(running_swarm: SwarmUnderTest, project: Project):
    """Nothing else sees it. You're told once, however often the swarm looks."""
    there = running_swarm
    lines = f"echo epics > notes.log; sed -i /notes/d .gitignore\n{HAND_IN}"
    project.save({".gitignore": "target/\nnotes.log\n"}, "Ignore it")
    epic = there.agreed(story=script(CODER, lines))
    there.until(lambda: there.state(epic) == "in_progress")
    write(project.path, {"notes.log": "mine\n"})
    there.until(lambda: there.state(epic) == "release" and there.core.in_the_way() and not there.tick())
    for _ in range(3):
        there.move_clock(1)
        there.until(lambda: not there.tick())
    assert there.results(epic, "failure") == [] and there.core.in_the_way().files == ("notes.log",)
    assert len([line for line in there.says if "notes.log" in line]) == 1
    assert (project.path / "notes.log").read_text() == "mine\n"
    (project.path / "notes.log").unlink()
    there.move_clock(1)
    until_done(there, epic)
    assert (project.path / "notes.log").read_text() == "epics\n"


def test_a_leftover_lock_is_named_and_stays(running_swarm: SwarmUnderTest, project: Project):
    there = running_swarm
    epic = there.agreed()
    there.until(lambda: there.state(epic) == "in_progress")
    lock = project.path / ".git" / "index.lock"
    lock.touch()
    there.until(lambda: there.state(epic) == "release" and not there.tick())
    (said,) = [line for line in there.says if line.startswith("engineering manager: ")]
    assert said.startswith(f"engineering manager: In the way in {project.path}: ")
    assert f"remove {lock}" in said and "uncommitted" not in said
    assert lock.exists() and there.results(epic, "failure") == []
    lock.unlink()
    there.move_clock(1)
    until_done(there, epic)


def test_a_waiting_epic_can_be_cancelled(running_swarm: SwarmUnderTest, project: Project):
    there, before = running_swarm, head(project)
    epic = there.agreed()
    there.until(lambda: there.state(epic) == "in_progress")
    write(project.path, {"mine.txt": "mine\n"})
    there.until(lambda: there.state(epic) == "release" and not there.tick())
    there.cancel(epic)
    there.until(lambda: there.state(epic) == "cancelled" and not there.tick())
    assert head(project) == before
    assert there.git("for-each-ref", "refs/heads", "refs/swarm") == ""


def test_a_merge_that_fails_three_times_goes_back_to_ci(
    running_swarm: SwarmUnderTest, monkeypatch: pytest.MonkeyPatch, project: Project
):
    """It's tried again first. The suite has passed on exactly this before, so it doesn't run again."""
    there = running_swarm
    epic, failed = there.agreed(), list[str]()
    take: Callable[[str, str], bool] = there.swarm._folder.take  # pyright: ignore[reportPrivateUsage]

    def fails(new: str, old: str) -> bool:
        if len(failed) < 3:
            failed.append(new)
            raise GitFailed("no space left")
        return take(new, old)

    monkeypatch.setattr(there.swarm._folder, "take", fails)  # pyright: ignore[reportPrivateUsage]
    for number in range(1, 4):
        there.until(lambda number=number: len(failed) == number and not there.tick())
        there.move_clock(10)
    until_done(there, epic)
    assert [text for _, text in there.results(epic, "failure")] == ["no space left"] * 3
    assert there.moves(epic).count("main-moved") == 1 and there.gates(epic, "verify") == [1]
    assert len(set(failed)) == 1 and len(project.git("rev-list", "--merges", "main").split()) == 1


# ---- a merge that is given up ---------------------------------------------------------------------------------------


def merges(there: SwarmUnderTest) -> list[tuple[int, int]]:
    """Whether each has arrived, and whether it was given up."""
    query = "SELECT sent_at IS NOT NULL, given_up IS NOT NULL FROM outbox WHERE kind = 'merge' ORDER BY event"
    return [(sent, given_up) for sent, given_up in there.all(query)]


@pytest.mark.parametrize("way", ["failed", "cancelled", "blocked"])
def test_no_merge_is_left_unsent_after_release(
    running_swarm: SwarmUnderTest, monkeypatch: pytest.MonkeyPatch, project: Project, way: str
):
    there = running_swarm
    epic, begun = there.agreed(), list[str]()
    take: Callable[[str, str], bool] = there.swarm._folder.take  # pyright: ignore[reportPrivateUsage]

    def takes(new: str, old: str) -> bool:
        begun.append(new)
        if way == "blocked" and len(begun) == 1:
            project.save({"yours": "yours\n"}, "Yours")
        if way != "blocked" and len(begun) <= 3:
            raise GitFailed("no space left")
        return take(new, old)

    monkeypatch.setattr(there.swarm._folder, "take", takes)  # pyright: ignore[reportPrivateUsage]
    there.until(lambda: begun and not there.tick())
    if way == "cancelled":
        assert merges(there) == [(0, 0)]  # it's tried again
        there.cancel(epic)
        there.until(lambda: there.state(epic) == "cancelled" and not there.tick())
        assert merges(there) == [(0, 1)] and there.git("for-each-ref", "refs/swarm") == ""
    else:
        while there.state(epic) != "done":
            there.move_clock(10)
            there.until(lambda: not there.tick())
        assert merges(there) == [(0, 1), (1, 0)] and there.moves(epic).count("main-moved") == 1
    assert there.core.sending("merge") == []


def test_a_merge_doesnt_begin_once_the_epic_has_left(
    running_swarm: SwarmUnderTest, monkeypatch: pytest.MonkeyPatch, project: Project
):
    """Main moves in the last moment before the merge is saved. Nobody would give it up afterwards."""
    there = running_swarm
    epic, swarm = there.agreed(), there.swarm
    merge_commit: Callable[..., str] = swarm._epics.merge_commit  # pyright: ignore[reportPrivateUsage]

    def moves_first(*given: Any) -> str:
        if not (project.path / "yours").exists():
            project.save({"yours": "yours\n"}, "Yours")
            moved = MainMoved(id="yours", sha=head(project))
            swarm._desk.ask(lambda core: (core.hand_in(moved), core.run_until_quiet()))  # pyright: ignore[reportPrivateUsage]
        return merge_commit(*given)

    monkeypatch.setattr(swarm._epics, "merge_commit", moves_first)  # pyright: ignore[reportPrivateUsage]
    until_done(there, epic)
    assert merges(there) == [(1, 0)] and there.moves(epic).count("main-moved") == 1


def test_an_unsent_merge_whose_commit_is_gone(running_swarm: SwarmUnderTest):
    """Neither a start nor CI fails on it, also not for another epic."""
    there = running_swarm
    first, second = there.epic(f"echo one > one\n{HAND_IN}"), there.agreed()
    there.core.send(f"epic-{first}-visit-1-merge", "merge", first, commit="1" * 40, base="2" * 40)
    there.close()
    there.restart()
    assert len(there.core.sending("merge")) == 1
    until_done(there, second)
    until_done(there, first)
    assert there.results(first, "failure") == there.results(second, "failure") == []


def test_a_merge_that_waits_for_weeks_is_still_there(running_swarm: SwarmUnderTest, project: Project):
    """Git removes what no branch has, in the central copy and in your folder."""
    there = running_swarm
    project.save({".gitignore": "target/\nnotes.log\n"}, "Ignore it")
    epic = there.agreed(story=script(CODER, f"echo epics > notes.log; sed -i /notes/d .gitignore\n{HAND_IN}"))
    there.until(lambda: there.state(epic) == "in_progress")
    write(project.path, {"notes.log": "mine\n"})
    there.until(lambda: there.state(epic) == "release" and there.core.in_the_way() and not there.tick())
    (merge,) = there.core.sending("merge")
    there.git(*CLEAN_UP)
    project.git(*CLEAN_UP)
    (project.path / "notes.log").unlink()
    there.move_clock(1)
    until_done(there, epic)
    assert head(project) == merge.payload["commit"] and there.results(epic, "failure") == []


# ---- the merge request ----------------------------------------------------------------------------------------------


def test_a_comment_on_the_merge_request_becomes_a_finding(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic, asked = there.agreed(text=script(CODER, f"echo two > two\n{FIXED}")), list[int]()

    def at(point: str) -> None:
        if point == "suite passed" and not asked:
            asked.append(epic)
            there.service.comment(epic, "bob", "Name it two")

    there.at = at
    until_done(there, epic)
    assert "mr-findings" in there.moves(epic)
    assert "Name it two" in there.requests(there.tasks(epic)[-1])[0]
    assert there.one("SELECT count(*) FROM change_request") == 1


def test_news_is_taken_once_also_when_killed_in_between(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.agreed()
    there.until(lambda: there.service.opened())
    for text in ("Why one?", "Why two?"):
        there.service.comment(epic, "bob", text)
    there.kill("news saved")
    there.restart()
    comments, read = "SELECT text FROM change_request ORDER BY id", "SELECT number FROM connector_position"
    assert (there.all(comments), there.all(read)) == ([("Why one?",)], [(1,)])
    there.tick()
    assert there.all(comments) == [("Why one?",), ("Why two?",)] and there.one(read) >= 2


def test_refused_news_isnt_repeated_after_a_restart(running_swarm: SwarmUnderTest):
    """An approval that came too early would count later otherwise."""
    there = running_swarm
    epic = there.agreed(approval="merge_request")
    there.service.open("early", epic, "An epic", "", "1" * 40, "2" * 40)
    there.service.approve(epic, "1" * 40)
    refused = f"epic {epic}: what came from its merge request doesn't count now"
    there.until(lambda: any(refused in line for line in there.says))
    there.until(lambda: there.state(epic) == "blocked" and not there.tick())
    there.close()
    there.restart()
    there.until(lambda: not there.tick())
    assert len([line for line in there.says if refused in line]) == 1
    assert there.results(epic, "approval") == [] and there.state(epic) == "blocked"


# ---- killed ---------------------------------------------------------------------------------------------------------

POINTS = ["epic is open", "suite passed", "fix committed", "merge begins", "main has it", "merge handed in"]


@pytest.mark.parametrize("point", each_kill(POINTS, "suite passed", "fix committed"))
def test_killed_at(running_swarm: SwarmUnderTest, containers: Local, project: Project, point: str):
    """It's done once, and that isn't a try."""
    there, before = running_swarm, head(project)
    epic = there.agreed(story=script(CODER, BREAKS))
    there.kill(point)
    there.restart()
    assert containers.left() == [] and there.swarm._machine.clean() == []  # pyright: ignore[reportPrivateUsage]
    until_done(there, epic)
    assert project.git("log", "-1", "--format=%P", "main").split()[0] == before
    assert len(project.git("rev-list", "--merges", "main").split()) == 1 and len(there.service.opened()) == 1
    assert [fixes for ok, fixes in results(there, epic) if ok] == [["Removed what was broken"]]
    assert there.all("SELECT id FROM result WHERE kind = 'failure'") == []


@pytest.mark.parametrize("cancelled", ["never", "before", "after"])
def test_a_merge_that_was_done_counts_first(running_swarm: SwarmUnderTest, project: Project, cancelled: str):
    """It was killed right after the merge, and then you committed. Whether you cancel it doesn't matter any more."""
    there = running_swarm
    epic = there.epic(f"echo one > one\n{HAND_IN}")
    there.kill("main has it", cancel=("merge begins", epic) if cancelled == "before" else None)
    merged = head(project)
    project.save({"yours": "yours\n"}, "Yours")
    write(project.path, {"mine.txt": "mine\n"})  # so its own merge can't look again
    there.restart()
    if cancelled == "after":
        with pytest.raises(NotAllowed):
            there.cancel(epic)
    there.until(lambda: not there.tick())
    assert there.state(epic) == "done" and "main-moved" not in there.moves(epic)
    assert there.all("SELECT sha FROM main_version ORDER BY id DESC LIMIT 1") == [(merged,)]
    assert [request.merged for request in there.service.opened()] == [merged]
    assert there.core.sending("merge") == []


def test_a_merge_counts_while_nobody_can_look_at_the_folder(running_swarm: SwarmUnderTest, project: Project):
    """The main branch is checked out in another worktree, so the folder can't be switched to it."""
    there = running_swarm
    epic = there.epic(f"echo one > one\n{HAND_IN}")
    there.kill("main has it", cancel=("merge begins", epic))
    project.git("switch", "--quiet", "--create", "other")
    project.git("worktree", "add", "--quiet", str(project.path.with_name("elsewhere")), "main")
    there.restart()
    assert there.core.in_the_way().error is not None and there.state(epic) == "done"


def half_done(there: SwarmUnderTest, project: Project) -> str:
    """As if it was killed between the files and the branch. Gives back what main becomes."""
    with closing(sqlite3.connect(there.home.database)) as con:
        ((payload,),) = con.execute("SELECT payload FROM outbox WHERE kind = 'merge'").fetchall()
    commit = json.loads(payload)["commit"]
    project.git("fetch", "--quiet", str(there.home.repo), commit)
    there.home.folder_update.write_text(json.dumps({"old": head(project), "new": commit}))
    project.git("read-tree", "-m", "-u", head(project), commit)
    return commit


def test_a_half_done_update_of_the_folder_counts_as_a_merge(running_swarm: SwarmUnderTest, project: Project):
    """It's killed between the files and the branch, and it was cancelled just before."""
    there, before = running_swarm, head(project)
    epic = there.epic(f"echo one > one\n{HAND_IN}")
    there.kill("merge begins", cancel=("merge begins", epic))
    commit = half_done(there, project)
    assert head(project) == before
    there.restart()
    assert head(project) == commit and project.git("status", "--porcelain") == ""
    assert there.state(epic) == "done"


@pytest.mark.parametrize("cancelled", ["before", "after"])
@pytest.mark.parametrize("what", ["edit", "lock"])
def test_a_half_done_update_is_finished_before_a_cancel(
    running_swarm: SwarmUnderTest, project: Project, what: str, cancelled: str
):
    """The start can't finish it, since something of yours is in the way."""
    there = running_swarm
    epic = there.epic(f"echo one > one\n{HAND_IN}")
    there.kill("merge begins", cancel=("merge begins", epic) if cancelled == "before" else None)
    commit = half_done(there, project)
    yours = project.path / ("mine.txt" if what == "edit" else ".git/index.lock")
    yours.write_text("mine\n")
    there.restart()
    if cancelled == "after":
        there.cancel(epic)
    there.until(lambda: not there.tick())
    there.close()
    there.restart()  # which changes nothing
    there.move_clock(1)
    there.until(lambda: not there.tick())
    assert there.state(epic) == "release" and head(project) != commit and yours.read_text() == "mine\n"
    yours.unlink()
    there.move_clock(1)
    until_done(there, epic)
    assert head(project) == commit and project.git("status", "--porcelain") == ""
    assert len(project.git("rev-list", "--merges", "main").split()) == 1 and "main-moved" not in there.moves(epic)
    assert there.results(epic, "failure") == [] and there.core.sending("merge") == []


def test_a_half_done_update_that_cant_be_finished_any_more(running_swarm: SwarmUnderTest, project: Project):
    """You commit, so main isn't what the epic was tested with. Then it can be cancelled."""
    there = running_swarm
    epic = there.epic(f"echo one > one\n{HAND_IN}")
    there.kill("merge begins")
    commit = half_done(there, project)
    write(project.path, {"mine.txt": "mine\n"})
    there.restart()
    there.cancel(epic)
    there.until(lambda: not there.tick())
    assert there.state(epic) == "release"
    project.git("reset", "--quiet")
    project.save({"mine.txt": "mine\n"}, "Yours")
    yours = head(project)
    there.move_clock(1)
    there.until(lambda: there.state(epic) == "cancelled" and not there.tick())
    assert head(project) == yours != commit and not there.home.folder_update.exists()


@pytest.mark.parametrize("why", ["edit", "disk"])
def test_an_update_that_stops_half_way_is_finished_before_a_cancel(
    running_swarm: SwarmUnderTest, monkeypatch: pytest.MonkeyPatch, project: Project, why: str
):
    """Without any crash: Git fails between the files, and can't go on yet."""
    there, before = running_swarm, head(project)
    epic, broken = there.epic(f"echo one > one\n{HAND_IN}"), [True]
    folder = there.swarm._folder  # pyright: ignore[reportPrivateUsage]
    git: Callable[..., bytes] = folder._git  # pyright: ignore[reportPrivateUsage]

    def fails(*args: str, **options: Any) -> bytes:
        if broken and args[0] == "merge":
            project.git("read-tree", "-m", "-u", before, args[-1])
            if why == "edit":
                write(project.path, {"mine.txt": "mine\n"})
            raise GitFailed("no space left")
        if broken and why == "disk" and args[:2] == ("read-tree", "--reset"):
            raise GitFailed("no space left")
        return git(*args, **options)

    monkeypatch.setattr(folder, "_git", fails)
    there.until(lambda: there.home.folder_update.exists() and not there.tick())
    there.cancel(epic)
    for _ in range(4):
        there.move_clock(10)
        there.until(lambda: not there.tick())
    assert there.state(epic) == "release" and head(project) == before
    assert ("mine.txt" if why == "edit" else "no space left") in str(there.core.in_the_way())
    broken.clear()
    (project.path / "mine.txt").unlink(missing_ok=True)
    there.move_clock(1)
    until_done(there, epic)
    assert len(project.git("rev-list", "--merges", "main").split()) == 1 and there.results(epic, "failure") == []


@pytest.mark.parametrize("fails", ["git", "the merge request", "git, and main can't be read"])
def test_a_merge_that_is_done_counts_whatever_error_it_reported(
    running_swarm: SwarmUnderTest, monkeypatch: pytest.MonkeyPatch, project: Project, fails: str
):
    """You cancel the epic before it's tried again, but main has it."""
    there = running_swarm
    epic, broken = there.epic(f"echo one > one\n{HAND_IN}"), [True]
    swarm = there.swarm
    take: Callable[[str, str], bool] = swarm._folder.take  # pyright: ignore[reportPrivateUsage]
    main = swarm._epics.main  # pyright: ignore[reportPrivateUsage]
    merged: list[str] = []

    def takes(new: str, old: str) -> bool:
        done = take(new, old)
        merged.append(head(project))
        if fails != "the merge request":
            raise GitFailed("no space left")
        return done

    def writes(*_: object) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    def reads() -> str:
        if merged and broken and fails.endswith("read"):
            raise GitFailed("no space left")
        return main()

    monkeypatch.setattr(swarm._folder, "take", takes)  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(swarm._epics, "main", reads)  # pyright: ignore[reportPrivateUsage]
    if fails == "the merge request":
        monkeypatch.setattr(there.service, "merged", writes)
    there.until(lambda: merged and not there.tick())
    with suppress(NotAllowed):  # it can be done already
        there.cancel(epic)
    there.until(lambda: not there.tick())
    broken.clear()
    there.move_clock(1)
    until_done(there, epic)
    assert merged == [head(project)]
    assert there.results(epic, "failure") == [] and there.core.sending("merge") == []


def test_the_loop_goes_on_during_a_merge_and_no_epic_gets_room(
    running_swarm: SwarmUnderTest, monkeypatch: pytest.MonkeyPatch, project: Project
):
    """Git has its lock in the folder meanwhile, which isn't in anybody's way."""
    there = running_swarm
    epic, merges, go_on = there.epic(f"echo one > one\n{HAND_IN}"), threading.Event(), threading.Event()
    folder, lock = there.swarm._folder, project.path / ".git/index.lock"  # pyright: ignore[reportPrivateUsage]
    git: Callable[..., bytes] = folder._git  # pyright: ignore[reportPrivateUsage]

    def slow(*args: str, **options: Any) -> bytes:
        if args[0] == "merge":
            lock.touch()
            merges.set()
            go_on.wait(20)
            lock.unlink()
        return git(*args, **options)

    monkeypatch.setattr(folder, "_git", slow)
    try:
        there.until(merges.is_set)
        second = there.agreed()
        for _ in range(5):
            there.tick()
        assert lock.exists()  # so no turn has waited for it
        assert there.state(second) == "ready" and not there.core.in_the_way()
        assert there.all("SELECT 1 FROM project_folder WHERE files <> '[]' OR error IS NOT NULL") == []
        (needs_room,) = [one.needs_room for one in there.core.open_epics() if one.id == second]
        assert needs_room
    finally:
        go_on.set()
    there.until(lambda: there.state(epic) == "done" and there.state(second) == "in_progress")
    assert there.results(epic, "failure") == [] and "main-moved" not in there.moves(epic)
    assert not [line for line in there.says if "In the way" in line]


def test_a_merge_that_was_done_counts_before_another_epic_sees_it(
    running_swarm: SwarmUnderTest, monkeypatch: pytest.MonkeyPatch, project: Project
):
    """Main has it, but there was an error, and nobody could look. Then you committed, and another epic sees that."""
    there = running_swarm
    epic, broken = there.epic(f"echo one > one\n{HAND_IN}"), list[bool]()
    take: Callable[[str, str], bool] = there.swarm._folder.take  # pyright: ignore[reportPrivateUsage]
    main = there.swarm._epics.main  # pyright: ignore[reportPrivateUsage]

    def takes(new: str, old: str) -> bool:
        take(new, old)
        broken.append(True)
        raise GitFailed("no space left")

    def reads() -> str:
        if broken:
            raise GitFailed("no space left")
        return main()

    monkeypatch.setattr(there.swarm._folder, "take", takes)  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(there.swarm._epics, "main", reads)  # pyright: ignore[reportPrivateUsage]
    there.until(lambda: broken and not there.tick())
    broken.clear()
    merged = head(project)
    project.save({"yours": "yours\n"}, "Yours")
    assert there.state(epic) == "release"
    seen: list[str] = []
    shop = there.swarm._shop  # pyright: ignore[reportPrivateUsage]
    thread = threading.Thread(target=lambda: seen.append(latest_main(shop)))
    thread.start()
    there.until(lambda: seen and there.state(epic) == "done")
    thread.join()
    assert seen == [head(project)] and "main-moved" not in there.moves(epic)
    assert there.all("SELECT sha FROM main_version ORDER BY id DESC LIMIT 2") == [(seen[0],), (merged,)]
    assert [request.merged for request in there.service.opened()] == [merged]
