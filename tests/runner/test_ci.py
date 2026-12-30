"""The way of an epic through CI and Release: the whole suite on the machine, and the merge into main."""

import json
import re
import sqlite3
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.connectors.merge_requests import Blocked
from swarm_cafe.core.inputs import MainMoved, NotAllowed, StoryText
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.runner.epic_work import latest_main
from swarm_cafe.runner.request import ticket
from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD
from tests.repo.conftest import CLEAN_UP, Project
from tests.runner.conftest import Opens, each_kill
from tests.support.containers import Local
from tests.support.git_daemon import daemon
from tests.support.swarms import APPROVE, HAND_IN, ONLY_CHECK, SwarmUnderTest, gives, says

FIXED = "swarm hand-in --message 'Put it right'"  # there is no rule in a follow-up
BREAKS = f"echo no > broken\n{HAND_IN}"  # check doesn't see that, but the whole suite does
PROBLEM = {"what": "It's broken", "tests": ["test_all"], "place": "broken", "fix": "Remove it", "check": "Look for it"}
PROBLEMS = f'{gives("problems.json", {"problems": [PROBLEM]})}\nswarm problems "$HOME/problems.json"'


def script(role: str, lines: str) -> str:
    return f"What it does\n\n```script {role}\n{lines}\n```\n"


def head(project: Project) -> str:
    return project.git("rev-parse", "main")


def landed(project: Project) -> list[str]:
    """The epics in main, the last one first. Each is there with one commit."""
    return project.git("log", "--first-parent", "--format=%(trailers:key=Swarm-Ticket,valueonly)", "main").split()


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
    assert (there.home.holders / "verify" / "1.holder").read_text() == f"default, shop, epic {epic}"
    passed = there.one("SELECT sha FROM result WHERE ticket = ? AND kind = 'ci'", epic)
    assert head(project) == passed and project.git("log", "-1", "--format=%P", "main") == before
    assert results(there, epic) == [(1, [])]
    assert (project.path / f"built-{there.tasks(epic)[0]}").exists() and project.git("status", "--porcelain") == ""
    (request,) = there.service.opened()
    assert (request.epic, request.title, request.commit, request.merged) == (epic, "An epic", passed, head(project))
    sent = there.all("SELECT id, sent_at IS NOT NULL FROM outbox WHERE kind IN ('open', 'merge') ORDER BY event")
    query = "SELECT visit FROM result WHERE kind IN ('ci', 'merge') AND ticket = ? ORDER BY id"
    ci, release = (visit for (visit,) in there.all(query, epic))
    assert sent == [(f"epic-{epic}-visit-{ci}-open", 1), (f"epic-{epic}-visit-{release}-merge", 1)]


@pytest.mark.rule("R7.4-1", "R7.4-2")
def test_main_has_one_commit_for_an_epic(running_swarm: SwarmUnderTest, project: Project):
    there, before = running_swarm, head(project)
    epic = there.agreed(stories=[StoryText(title, "What it does", {1: "It works"}) for title in ("One", "Two")])
    until_done(there, epic)
    assert len(there.tasks(epic)) == 2 and landed(project) == [str(epic)]
    assert project.git("log", "-1", "--format=%P", "main") == before
    assert there.one("SELECT sha FROM result WHERE ticket = ? AND kind = 'ci'", epic) == head(project)
    titles = [there.core.shown(task).title for task in there.tasks(epic)]  # pyright: ignore[reportOptionalMemberAccess]
    lines = project.git("log", "-1", "--format=%B", "main").splitlines()
    assert lines[0] == "An epic" and lines[2:4] == [f"- {title}" for title in titles]


@pytest.mark.rule("R7.4-1")
def test_with_merge_commit_main_has_both(opens: Opens, project: Project):
    with opens(merge="commit") as there:
        before, epic = head(project), there.agreed()
        until_done(there, epic)
        passed = there.one("SELECT sha FROM result WHERE ticket = ? AND kind = 'ci'", epic)
    assert project.git("log", "-1", "--format=%P", "main") == f"{before} {passed}"
    assert project.git("log", "-1", "--format=%P", passed) == before and project.git("diff", "main", passed) == ""


@pytest.mark.rule("R7.3-1")
def test_the_request_is_opened_after_the_pass(running_swarm: SwarmUnderTest, project: Project):
    """The suite fails first, and then a fix makes it pass."""
    there, seen = running_swarm, list[tuple[str, int]]()
    there.at = lambda point: seen.append((point, len(there.service.opened())))
    epic = there.agreed(story=script(CODER, BREAKS))
    until_done(there, epic)
    assert there.gates(epic, "verify") == [0, 1]
    opened = next(at for at, (_, count) in enumerate(seen) if count)
    assert seen[opened] == ("epic is open", 1) and ("fix committed", 0) in seen[:opened]
    assert ("suite passed", 0) in seen[:opened]
    (request,) = there.service.opened()
    assert request.commit == head(project)


def test_a_fix_of_the_ci_agent_is_in_the_one_commit(running_swarm: SwarmUnderTest, project: Project):
    there, before = running_swarm, head(project)
    epic = there.agreed(story=script(CODER, BREAKS))
    until_done(there, epic)
    assert project.git("rev-list", f"{before}..main").split() == [head(project)]
    assert results(there, epic) == [(1, ["Removed what was broken"])] and not (project.path / "broken").exists()


def test_check_of_a_fix_has_the_package_folders_of_ci(running_swarm: SwarmUnderTest, containers: Local):
    """It runs in the CI agent's container, which sees no others."""
    there = running_swarm
    epic = there.agreed(story=script(CODER, BREAKS))
    until_done(there, epic)
    checks = [job for job in containers.jobs if job.name.startswith("check-")]
    in_ci = {job.variables["SCRIPTED"] for job in checks if job.folder == there.home.ci_worktree / "shop"}
    others = {job.variables["SCRIPTED"] for job in checks if job.folder != there.home.ci_worktree / "shop"}
    assert in_ci == {str(there.home.ci_caches / "scripted")} and others == {str(there.home.caches / "scripted")}


@pytest.mark.rule("R9.1-1")
def test_nothing_of_the_epic_is_left_after_the_merge(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.agreed()
    until_done(there, epic)
    assert there.git("for-each-ref", "--format=%(refname)", "refs/heads", "refs/swarm") == ""
    assert there.worktrees.epics() == []
    (worktree,) = there.home.owners.glob("*.epic")
    second = there.agreed()
    there.until(lambda: there.state(second) == "in_progress")
    assert [file.read_text() for file in there.home.owners.glob("*.epic")] == [str(second)]
    assert worktree.read_text() == str(second)


@pytest.mark.rule("R9.1-8")
def test_your_own_clone_is_never_touched(running_swarm: SwarmUnderTest, project: Project, tmp_path: Path):
    """The swarm has its own, in its own folder. Yours only gets what you pull."""
    there, yours = running_swarm, tmp_path / "yours"
    project.git("clone", "--quiet", project.address, str(yours))
    (yours / "notes.txt").write_text("half done\n")
    before = {path: path.read_bytes() for path in yours.rglob("*") if path.is_file()}
    epic = there.agreed()
    until_done(there, epic)
    assert {path: path.read_bytes() for path in yours.rglob("*") if path.is_file()} == before
    assert landed(project) == [str(epic)]
    home = there.home.of.root
    assert all(place.is_relative_to(home) for place in (there.home.repo, there.home.worktrees, there.home.ci_worktree))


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
    assert landed(project) == [str(epic)]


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
    assert "Swarm-Fix: Removed what was broken" in project.git("log", "-1", "--format=%B", "main").splitlines()
    assert there.service.opened()[0].commit == head(project)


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
    shows = "swarm run 'echo begun at $(git rev-parse HEAD HEAD^{tree})'"
    lines = f"{shows}\nrm broken\nswarm run '{moves}'\n{hand_in}\nswarm run '{back}'\n{hand_in}"
    epic = there.agreed(story=script(CODER, BREAKS), text=script(CI_AGENT, lines))
    until_done(there, epic)
    tested = there.one("SELECT tree FROM gate_run WHERE ticket = ? AND gate = 'verify' ORDER BY id", epic)
    said = there.heard(epic, role=CI_AGENT)
    begun = re.search(r"begun at (\w{40}) (\w{40})", said)
    assert begun is not None and begun[2] == tested
    assert f'`swarm run "git update-ref refs/heads/swarm/epic-{epic} {begun[1]}"`, and hand in again' in said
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
    after = {"problems": PROBLEMS, "nothing": "true"}.get(ends, "sleep 1000")
    agent = f"swarm run 'echo mine > mine; {moves}'\n{after}\nnext run\n{PROBLEMS}"
    text = script(CI_AGENT, agent) + script(CODER, f"rm broken\n{FIXED}")
    epic = there.agreed(story=script(CODER, BREAKS), text=text)
    there.until(lambda: there.state(epic) == "ci")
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
    before = re.search(r"at commit (\w{40})", there.requests(epic, 0, role=CI_AGENT)[0])  # where it began
    assert before is not None and there.worktrees.tip(epic) == before[1]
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


def test_a_suite_that_passes_the_second_time_needs_no_fix(opens: Opens):
    flaky = 'test -e "$SCRIPTED/again" || { touch "$SCRIPTED/again"; echo "not yet"; exit 1; }'
    with opens(gates={**ONLY_CHECK, "verify": {"command": flaky}}) as there:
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
    away = "nohup setsid sleep 1000 >/dev/null 2>&1 & echo $! > pid; env; pwd; exit 4"
    lines = f"swarm run '{away}'\nswarm run\n{PROBLEMS}"
    epic = there.agreed(story=script(CODER, BREAKS), text=script(CI_AGENT, lines))
    there.until(lambda: there.ends(epic, CI_AGENT) == ["handed_in"])
    said = there.heard(epic, role=CI_AGENT)
    assert f"SCRIPTED={there.home.ci_caches / 'scripted'}\n" in said and f"\n{there.home.ci_worktree}/shop\n" in said
    assert "exit code 4" in said and "SCRIPTED_SIGN_IN" not in said and "Use `swarm run" in said
    (ran,) = [line for line in there.lines(epic, role=CI_AGENT) if line.get("swarm") == "run"]
    assert ran["command"] == away and ran["code"] == 4 and str(there.home.ci_worktree) in Path(ran["file"]).read_text()
    process = Path("/proc", (there.home.ci_worktree / "shop/pid").read_text().strip())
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


WRITES = {"check": {"command": "sh check.sh"}, "verify": {"command": "sh verify.sh && ls > files.lock"}}
TAKES_IT_IN = "swarm verify\nswarm hand-in --fix 'Brought files.lock up to date'"


@pytest.mark.rule("R7.3-2")
def test_what_the_suite_writes_on_purpose_is_a_small_fix(opens: Opens, project: Project):
    """The CI agent lets the suite write it again and hands it in. On that, the suite changes nothing any more."""
    with opens(gates=WRITES) as there:
        epic = there.agreed(text=script(CI_AGENT, TAKES_IT_IN))
        until_done(there, epic)
        changed = "These files changed while verify ran, so its pass doesn't count: files.lock"
        assert changed in there.requests(epic, role=CI_AGENT)[0] and changed in there.heard(epic, role=CI_AGENT)
        assert there.ends(epic, CI_AGENT) == ["handed_in"] and there.gates(epic, "verify") == [0, 0, 1]
        assert results(there, epic) == [(1, ["Brought files.lock up to date"])]
        built = f"built-{there.tasks(epic)[0]}"
    assert built in (project.path / "files.lock").read_text().split() and landed(project) == [str(epic)]


@pytest.mark.rule("R7.4-3")
def test_two_versions_of_what_the_suite_writes_are_a_conflict(opens: Opens, project: Project):
    """A coder solves it like any other, the epic is reviewed again, and then the suite writes the file anew."""
    project.save({"files.lock": "old\n"}, "Written")
    with opens(gates=WRITES) as there:
        before = head(project)
        solves = script(CODER, f"cat files.lock\necho either > files.lock\n{FIXED}")
        epic = there.agreed(text=f"{solves}\n{script(CI_AGENT, TAKES_IT_IN)}")
        there.at = lambda point: (
            project.save({"files.lock": "of another epic\n", "yours": "yours\n"}, "Yours")
            if point == "merge begins" and head(project) == before
            else None
        )
        until_done(there, epic)
        first, solving = there.tasks(epic)
        asked = there.requests(solving)[0]
        assert "Main comes in with this task" in asked and "files.lock" in asked
        assert "ci-failed" in there.moves(epic) and there.gates(epic, "verify") == [0, 0, 1] * 2
        assert there.ends(epic, CI_AGENT) == ["handed_in"] * 2
    assert {f"built-{first}", "yours"} <= {*(project.path / "files.lock").read_text().split()}
    assert landed(project) == [str(epic)]


@pytest.mark.rule("R6.5-2")
def test_what_the_suite_writes_for_a_task(opens: Opens, project: Project):
    """It passes without that. The epic has the same content, and its own suite still runs and decides."""
    with opens(gates=WRITES) as there:
        epic = there.epic(f"echo one > one\n{HAND_IN} --require-ci", text=script(CI_AGENT, TAKES_IT_IN))
        until_done(there, epic)
        (task,) = there.tasks(epic)
        assert there.all("SELECT ok, sha FROM result WHERE ticket = ? AND kind = 'ci'", task) == [
            (1, there.commit_of(task))
        ]
        assert "files.lock" in there.one("SELECT output FROM result WHERE ticket = ? AND kind = 'ci'", task)
        assert there.gates(task, "verify") == [] and len(there.requests(task)) == 1
        assert there.gates(epic, "verify") == [0, 0, 1] and there.ends(epic, CI_AGENT) == ["handed_in"]
    assert "one" in (project.path / "files.lock").read_text().split()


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
    waits = threading.Event()

    def at(point: str) -> None:
        if point == "merge begins":
            waits.wait(60)

    there.at = at
    try:
        there.until(lambda: there.state(first) == "release")
        there.let_go()
        (task,) = there.tasks(second)
        there.until_done(task)
        assert there.state(first) == "release" and there.gates(task, "verify") == [1]
    finally:
        waits.set()


# ---- the remote -----------------------------------------------------------------------------------------------------


@contextmanager
def away(project: Project) -> Generator[None]:
    """Nobody answers there."""
    there = str(project.path / ".git")
    daemon().gone.add(there)
    try:
        yield
    finally:
        daemon().gone.discard(there)


@pytest.mark.parametrize("cancelled", [False, True])
def test_an_epic_waits_in_release_while_the_remote_is_away(
    running_swarm: SwarmUnderTest, project: Project, cancelled: bool
):
    """You're told once. Nobody knows whether main has it, so until then it can't be cancelled either."""
    there, before = running_swarm, head(project)
    epic, gone = there.agreed(), away(project)

    def at(point: str) -> None:
        if point == "merge begins":
            there.at = lambda _: None
            gone.__enter__()

    there.at = at
    there.until(lambda: there.swarm._service.contact.outage("away") is not None)  # pyright: ignore[reportPrivateUsage]
    there.move_clock(11)
    there.until(lambda: any("127.0.0.1 can't be reached since" in line for line in there.says))
    if cancelled:
        there.cancel(epic)
        for _ in range(3):
            there.tick()
    assert there.state(epic) == "release" and head(project) == before
    gone.__exit__(None, None, None)
    if cancelled:
        there.until(lambda: there.state(epic) == "cancelled" and not there.tick())
        assert head(project) == before
    else:
        until_done(there, epic)
        assert landed(project) == [str(epic)] and there.gates(epic, "verify") == [1]
        assert any("127.0.0.1 can be reached again" in line for line in there.says)
    assert len([line for line in there.says if "can't be reached since" in line]) == 1
    assert there.results(epic, "failure") == []


@pytest.mark.rule("R7.4-13")
def test_a_remote_that_refuses_the_push(running_swarm: SwarmUnderTest, project: Project):
    """Such as for a protected branch. You're asked with what it said, and after your answer it's tried again."""
    there = running_swarm
    epic, hook = there.agreed(), project.path / ".git/hooks/pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho 'only the release team may push to main' >&2\nexit 1\n")
    hook.chmod(0o755)
    there.until(lambda: any("only the release team may push to main" in text for _, text in there.said(f"#{epic}")))
    there.until(lambda: not there.tick())
    assert landed(project) == [] and there.results(epic, "failure") == [] and there.state(epic) == "blocked"
    (asked,) = [text for _, text in there.said(f"#{epic}") if "waits for your answer" in text]
    assert "into main" in asked
    hook.unlink()
    there.answer(epic, "It may push now")
    until_done(there, epic)
    assert landed(project) == [str(epic)]


def test_a_merge_that_fails_three_times_goes_back_to_ci(
    running_swarm: SwarmUnderTest, monkeypatch: pytest.MonkeyPatch, project: Project
):
    """It's tried again first. The suite has passed on exactly this before, so it doesn't run again."""
    there = running_swarm
    epic, failed = there.agreed(), list[str]()
    land = there.service._land  # pyright: ignore[reportPrivateUsage]

    def fails(new: str, old: str) -> Blocked | None:
        if len(failed) < 3:
            failed.append(new)
            raise GitFailed("no space left")
        return land(new, old)

    monkeypatch.setattr(there.service, "_land", fails)
    for number in range(1, 4):
        there.until(lambda number=number: len(failed) == number and not there.tick())
        there.move_clock(10)
    until_done(there, epic)
    assert [text for _, text in there.results(epic, "failure")] == ["no space left"] * 3
    assert there.moves(epic).count("main-moved") == 1 and there.gates(epic, "verify") == [1]
    assert len(set(failed)) == 1 and landed(project) == [str(epic)]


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
    land = there.service._land  # pyright: ignore[reportPrivateUsage]

    def lands(new: str, old: str) -> Blocked | None:
        begun.append(new)
        if way == "blocked" and len(begun) == 1:
            project.save({"yours": "yours\n"}, "Yours")
        if way != "blocked" and len(begun) <= 3:
            raise GitFailed("no space left")
        return land(new, old)

    monkeypatch.setattr(there.service, "_land", lands)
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
    to_land: Callable[..., str] = swarm._epics.to_land  # pyright: ignore[reportPrivateUsage]

    def moves_first(*given: Any) -> str:
        if not (project.path / "yours").exists():
            project.save({"yours": "yours\n"}, "Yours")
            moved = MainMoved(id="yours", sha=head(project))
            swarm._desk.ask(lambda core: (core.hand_in(moved), core.run_until_quiet()))  # pyright: ignore[reportPrivateUsage]
        return to_land(*given)

    monkeypatch.setattr(swarm._epics, "to_land", moves_first)  # pyright: ignore[reportPrivateUsage]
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
    """Git removes what no branch has."""
    there = running_swarm
    epic = there.epic(f"echo one > one\n{HAND_IN}")
    there.kill("merge begins")
    there.git(*CLEAN_UP)
    there.restart()
    (merge,) = there.core.sending("merge")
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

POINTS = [
    *("fix committed", "fix is in", "epic is open", "suite passed"),
    *("merge begins", "main has it", "merge handed in"),
]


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
    assert landed(project) == [str(epic)] and len(there.service.opened()) == 1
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
    there.restart()
    if cancelled == "after":
        with suppress(NotAllowed):  # it can be known already
            there.cancel(epic)
    there.until(lambda: not there.tick())
    assert there.state(epic) == "done" and "main-moved" not in there.moves(epic)
    assert there.all("SELECT sha FROM main_version ORDER BY id DESC LIMIT 1") == [(merged,)]
    assert [request.merged for request in there.service.opened()] == [merged]
    assert there.core.sending("merge") == []


@pytest.mark.parametrize("fails", ["git", "the merge request", "git, and main can't be read"])
def test_a_merge_that_is_done_counts_whatever_error_it_reported(
    running_swarm: SwarmUnderTest, monkeypatch: pytest.MonkeyPatch, project: Project, fails: str
):
    """You cancel the epic before it's tried again, but main has it."""
    there = running_swarm
    epic, broken = there.epic(f"echo one > one\n{HAND_IN}"), [True]
    swarm = there.swarm
    land = there.service._land  # pyright: ignore[reportPrivateUsage]
    main = swarm._epics.main  # pyright: ignore[reportPrivateUsage]
    merged: list[str] = []

    def lands(new: str, old: str) -> Blocked | None:
        done = land(new, old)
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

    monkeypatch.setattr(there.service, "_land", lands)
    monkeypatch.setattr(swarm._epics, "main", reads)  # pyright: ignore[reportPrivateUsage]
    if fails == "the merge request":
        monkeypatch.setattr(there.service, "merged", writes)
    unknown = "whether it's merged isn't known yet"
    there.until(lambda: any(unknown in line for line in there.says) if fails.endswith("read") else merged)
    with suppress(NotAllowed):  # it can be done already
        there.cancel(epic)
    for _ in range(3):
        there.tick()
    broken.clear()
    there.move_clock(1)
    until_done(there, epic)
    assert merged == [head(project)]
    assert there.results(epic, "failure") == [] and there.core.sending("merge") == []


def test_the_loop_goes_on_during_a_merge(running_swarm: SwarmUnderTest, monkeypatch: pytest.MonkeyPatch):
    """A remote can take long to answer."""
    there = running_swarm
    epic, merges, go_on = there.epic(f"echo one > one\n{HAND_IN}"), threading.Event(), threading.Event()
    land = there.service._land  # pyright: ignore[reportPrivateUsage]

    def slow(new: str, old: str) -> Blocked | None:
        merges.set()
        go_on.wait(60)
        return land(new, old)

    monkeypatch.setattr(there.service, "_land", slow)
    try:
        there.until(merges.is_set)
        second = there.agreed()
        there.until(lambda: there.state(second) == "in_progress")
        assert there.state(epic) == "release"
    finally:
        go_on.set()
    there.until(lambda: there.state(epic) == "done")
    assert there.results(epic, "failure") == [] and "main-moved" not in there.moves(epic)


def test_a_merge_that_was_done_counts_before_another_epic_sees_it(
    running_swarm: SwarmUnderTest, monkeypatch: pytest.MonkeyPatch, project: Project
):
    """Main has it, but there was an error, and nobody could look. Then you committed, and another epic sees that."""
    there = running_swarm
    epic, broken = there.epic(f"echo one > one\n{HAND_IN}"), list[bool]()
    land = there.service._land  # pyright: ignore[reportPrivateUsage]
    main = there.swarm._epics.main  # pyright: ignore[reportPrivateUsage]

    def lands(new: str, old: str) -> Blocked | None:
        land(new, old)
        broken.append(True)
        raise GitFailed("no space left")

    def reads() -> str:
        if broken:
            raise GitFailed("no space left")
        return main()

    monkeypatch.setattr(there.service, "_land", lands)
    monkeypatch.setattr(there.swarm._epics, "main", reads)  # pyright: ignore[reportPrivateUsage]
    there.until(lambda: any("whether it's merged isn't known yet" in line for line in there.says))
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
