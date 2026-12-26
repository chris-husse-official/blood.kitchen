"""What the swarm itself does for an epic: its branch, the latest main in it, and the project's folder."""

import pytest

from swarm_cafe.repo.git import GitFailed
from swarm_cafe.workflow.types import CODER, DEV_LEAD, PRODUCT_MANAGER, SWARM
from tests.repo.conftest import Project, write
from tests.runner.conftest import Opens, each_kill
from tests.support.containers import Local
from tests.support.swarms import APPROVE, HAND_IN, SwarmUnderTest, finds

START = "swarm start"
FIXED = "swarm hand-in --message 'Put it right'"  # there is no rule in a follow-up


def script(role: str, lines: str) -> str:
    return f"What it does\n\n```script {role}\n{lines}\n```\n"


def writes(name: str, text: str = "epic's") -> str:
    return f'echo "{text}" > {name}\n{HAND_IN}'


def main_moves(there: SwarmUnderTest, project: Project, epic: int, files: dict[str, str]) -> str:
    """You commit on main while the epic is being built."""
    there.until(lambda: there.state(epic) == "in_progress")
    project.save(files, "On main")
    return project.git("rev-parse", "main")


def brought_in(there: SwarmUnderTest, epic: int) -> list[tuple[object, ...]]:
    query = "SELECT ok, sha, base, output FROM result WHERE ticket = ? AND kind = 'main_in' ORDER BY id"
    return there.all(query, epic)


def refs(there: SwarmUnderTest) -> list[str]:
    return there.git("for-each-ref", "--format=%(refname)", "refs/heads", "refs/swarm").split()


# ---- the beginning --------------------------------------------------------------------------------------------------


@pytest.mark.rule("R4.6-3")
def test_an_epic_starts_on_the_latest_main(running_swarm: SwarmUnderTest, project: Project):
    """The product manager looks at that, also when main moved again while a question was open."""
    there = running_swarm
    lines = f"cat main.txt\nswarm ask owner Still?\nnext run\ncat main.txt\n{START}"
    epic = there.agreed(text=script(PRODUCT_MANAGER, lines))
    project.save({"main.txt": "first\n"}, "On main")
    there.until(lambda: there.state(epic) == "blocked" and not there.tick())
    assert "$ cat main.txt\nfirst\n" in there.heard(epic, role=PRODUCT_MANAGER)
    project.save({"main.txt": "second\n"}, "On main")
    there.answer(epic, "Yes")
    there.until(lambda: there.state(epic) == "in_progress")
    assert "$ cat main.txt\nsecond\n" in there.heard(epic, role=PRODUCT_MANAGER)
    assert there.worktrees.tip(epic) == project.git("rev-parse", "main")
    assert there.results(epic, "failure") == []


def test_the_product_manager_is_told_what_doesnt_fit_on_a_newer_main(running_swarm: SwarmUnderTest, project: Project):
    there, page = running_swarm, "docs/design/T1.md"
    lines = f"echo mine > {page}\nswarm protect --message Mine\nswarm ask owner Still?\nnext run\n{START}"
    epic = there.agreed(text=script(PRODUCT_MANAGER, lines))
    there.until(lambda: there.state(epic) == "blocked" and not there.tick())
    assert "doesn't fit" not in there.requests(epic, role=PRODUCT_MANAGER)[0]
    project.save({page: "theirs\n"}, "On main")
    there.answer(epic, "Yes")
    there.until(lambda: there.state(epic) == "in_progress")
    told = there.requests(epic, role=PRODUCT_MANAGER)[0]
    assert "## Main doesn't fit" in told and f"- {page}\n" in told and project.git("rev-parse", "main") in told


def test_when_the_branch_cant_be_made_you_are_asked(running_swarm: SwarmUnderTest, monkeypatch: pytest.MonkeyPatch):
    there = running_swarm

    def breaks(epic: int) -> str:
        raise GitFailed("no space left")

    with monkeypatch.context() as patched:
        patched.setattr(there.swarm._epics, "begin", breaks)
        epic = there.agreed()
        for _ in range(3):
            there.until(lambda: not there.tick())
            there.move_clock(60)
        there.until(lambda: there.state(epic) == "blocked")
    assert [text for _, text in there.results(epic, "failure")] == ["no space left"] * 3
    assert there.ends(epic, PRODUCT_MANAGER) == []
    assert f"epic {epic}: making its branch failed, no space left" in there.says
    there.answer(epic, "Go on")
    there.until(lambda: there.state(epic) == "in_progress")


# ---- main comes in --------------------------------------------------------------------------------------------------


def test_main_comes_in_by_itself(running_swarm: SwarmUnderTest, project: Project):
    there = running_swarm
    epic = there.agreed(story=script(CODER, writes("one")))
    main = main_moves(there, project, epic, {"main.txt": "main's\n"})
    there.until(lambda: there.state(epic) == "ci")
    (tip,) = there.built(epic)
    assert brought_in(there, epic) == [(1, tip, main, None)]
    assert there.git("log", "-1", "--format=%P %an", tip) == f"{main} Ada"
    assert {"one", "main.txt"} <= set(there.files(tip))
    assert there.one("SELECT sha FROM main_version ORDER BY id DESC LIMIT 1") == main


def test_when_check_fails_with_main_the_branch_has_it(opens: Opens, project: Project):
    """So the coder who puts it right has main."""
    with opens(limits={"coders": 1}) as there:
        epic = there.agreed(story=script(CODER, writes("left")), text=script(CODER, f"ls\nrm -f left\n{FIXED}"))
        main = main_moves(there, project, epic, {"right": "main's\n"})
        there.until(lambda: brought_in(there, epic))
        ((_, tip, base, failed),) = brought_in(there, epic)
        assert base == main and "left and right are there" in str(failed)
        assert there.git("merge-base", main, str(tip)) == main
        there.until(lambda: there.state(epic) == "ci")
        assert "left" not in there.files(there.worktrees.tip(epic))
        assert "right" in there.files(there.worktrees.tip(epic))
        assert "left and right are there" in "".join(there.requests(there.tasks(epic)[-1]))


def test_a_conflict_with_main_goes_to_a_coder_who_has_main(opens: Opens, project: Project):
    with opens(limits={"coders": 1}) as there:
        solves = f"cat one\nls\necho both > one\n{FIXED}"
        epic = there.agreed(story=script(CODER, writes("one")), text=script(CODER, solves))
        main = main_moves(there, project, epic, {"one": "main's\n", "main.txt": "main's\n"})
        there.until(lambda: there.state(epic) == "ci")
        first, last = there.tasks(epic)
        assert "<<<<<<< " in there.heard(last) and "main.txt" in there.heard(last)
        assert "## Main comes in with this task" in there.requests(last)[0]
        assert "## Main comes in" not in there.requests(first)[0]
        tip = there.worktrees.tip(epic)
        assert there.git("show", f"{tip}:one") == "both" and there.git("merge-base", main, tip) == main
        assert [ok for ok, *_ in brought_in(there, epic)] == [0, 1]


@pytest.mark.rule("R9.2-2")
def test_a_coder_cant_drop_what_the_product_manager_solved(opens: Opens, project: Project):
    page = "docs/design/T1.md"
    protect = "swarm protect --message"
    solves = f"echo both > {page}\n{protect} Both"
    manager = f"echo mine > {page}\n{protect} Mine\n{START}\nnext run\n{solves}\nnext run\n{APPROVE}"
    coder = f"echo both > one; echo mine > {page}\n{FIXED}\necho both > {page}\n{FIXED}"
    with opens(limits={"coders": 1}) as there:
        text = script(PRODUCT_MANAGER, manager) + script(CODER, coder)
        epic = there.agreed(story=script(CODER, writes("one")), text=text)
        main_moves(there, project, epic, {"one": "main's\n", page: "theirs\n"})
        there.until(lambda: there.state(epic) == "ci")
        first, second = there.heard(there.tasks(epic)[-1]).split(f"$ {FIXED}\n")[1:]
        assert f"{page} is protected, and the product manager has solved its conflict" in first
        assert "It's handed in" in second
        assert there.git("show", f"{there.worktrees.tip(epic)}:{page}") == "both"


def test_what_moves_meanwhile_is_looked_at_again(running_swarm: SwarmUnderTest, project: Project):
    """The epic's branch moves while check runs, so check runs on both together."""
    there = running_swarm
    epic = there.agreed(story=script(CODER, writes("one")))
    main_moves(there, project, epic, {"main.txt": "main's\n"})
    moved: list[str] = []

    def at(point: str) -> None:
        if point == "main checked" and not moved:
            tip = there.worktrees.tip(epic)
            who = ("-c", "user.name=bob", "-c", "user.email=bob@example.com")
            moved.append(there.git(*who, "commit-tree", f"{tip}^{{tree}}", "-p", tip, "-m", "Another"))
            assert there.worktrees.advance(epic, tip, moved[0])

    there.at = at
    there.until(lambda: there.state(epic) == "ci")
    assert len(brought_in(there, epic)) == 1 and len(moved) == 1
    assert there.git("log", "--reverse", "--format=%s", f"origin/main..swarm/epic-{epic}").split("\n")[1] == "Another"


POINTS = ["epic work taken", "epic begun", "main computed", "main checked", "main is in"]


@pytest.mark.parametrize("point", each_kill(POINTS, "epic begun", "main is in"))
def test_killed_at(running_swarm: SwarmUnderTest, containers: Local, project: Project, point: str):
    """It's done once, and that isn't a try."""
    there = running_swarm
    epic = there.agreed(story=script(CODER, writes("one")))
    if point.startswith("main"):
        main_moves(there, project, epic, {"main.txt": "main's\n"})
    there.kill(point)
    there.restart()
    assert containers.left() == []
    there.until(lambda: there.state(epic) == "ci")
    (tip,) = there.built(epic)
    assert there.git("log", "-1", "--format=%P", tip) == project.git("rev-parse", "main")
    assert [ok for ok, *_ in brought_in(there, epic)] == [1]
    assert there.all("SELECT id FROM result WHERE kind = 'failure'") == []


# ---- the end --------------------------------------------------------------------------------------------------------


def test_nothing_is_left_of_what_was_cancelled(running_swarm: SwarmUnderTest):
    there = running_swarm
    coder = f"{writes('one')}\nnext run\nswarm ask owner Well"
    epic = there.epic({CODER: coder, DEV_LEAD: finds("It's wrong", "one", "Another one")})
    (task,) = there.tasks(epic)
    there.until(lambda: there.state(task) == "blocked" and not there.tick())
    assert refs(there) == [
        f"refs/heads/swarm/epic-{epic}",
        f"refs/heads/swarm/task-{task}",
        f"refs/swarm/reviewed/{task}/dev_lead",
    ]
    there.cancel(epic)
    there.until(lambda: there.state(epic) == "cancelled" and not there.tick())
    assert refs(there) == []


def test_what_was_cancelled_while_nothing_ran_goes_at_the_next_start(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.epic(f"echo one > one\nswarm ask owner Well\nnext run\n{HAND_IN}")
    there.until(lambda: there.state(there.tasks(epic)[0]) == "blocked" and not there.tick())
    there.close()
    there.open()
    there.cancel(epic)
    there.core.run_until_quiet()
    there.close()
    there.restart()
    there.until(lambda: not there.tick())
    assert there.state(epic) == "cancelled" and refs(there) == []


# ---- the project's folder -------------------------------------------------------------------------------------------


@pytest.mark.rule("R9.1-6")
def test_no_epic_starts_while_something_is_in_the_way(running_swarm: SwarmUnderTest, project: Project):
    """What was started goes on, and once it's gone the next one starts without a restart."""
    there = running_swarm
    first = there.agreed()
    there.until(lambda: there.state(first) == "in_progress")
    write(project.path, {"mine.txt": "mine\n"})
    second = there.agreed()
    there.until(lambda: there.state(first) == "release" and not there.tick())
    there.move_clock(5)
    there.until(lambda: not there.tick())
    assert there.state(second) == "ready" and there.ends(second, PRODUCT_MANAGER) == []
    said = f"engineering manager: There are uncommitted changes in {project.path}: mine.txt. "
    assert len([line for line in there.says if line.startswith(said)]) == 1
    assert there.core.in_the_way().files == ("mine.txt",)
    (project.path / "mine.txt").unlink()
    there.tick()
    assert there.core.in_the_way().files == ("mine.txt",)  # it only looks every now and then
    there.move_clock(0.6)
    there.until(lambda: there.state(second) == "in_progress")
    assert not there.core.in_the_way()
    assert any("Nothing is in the way" in line for line in there.says)


@pytest.mark.rule("R9.1-5")
def test_the_start_puts_the_folder_on_main_and_says_what_is_in_the_way(running_swarm: SwarmUnderTest, project: Project):
    there = running_swarm
    there.close()
    project.git("switch", "--quiet", "--create", "mine")
    there.restart()
    assert project.git("symbolic-ref", "--short", "HEAD") == "main" and not there.core.in_the_way()
    write(project.path, {"a.txt": "mine\n"})
    for number in (1, 2):  # each start says it, although nothing has changed
        there.close()
        there.restart()
        assert len([line for line in there.says if "uncommitted changes" in line and "a.txt" in line]) == number
    assert there.one("SELECT count(*) FROM project_folder WHERE files <> '[]'") == 1
    assert (project.path / "a.txt").read_text() == "mine\n"


def test_a_folder_that_cant_be_looked_at_is_in_the_way(running_swarm: SwarmUnderTest, project: Project):
    there = running_swarm
    there.agreed()
    aside = project.path.rename(project.path.with_name("aside"))
    epic = 1
    there.until(lambda: not there.tick())
    assert there.state(epic) == "ready" and there.core.in_the_way().error
    (said,) = [line for line in there.says if line.startswith("engineering manager: ")]
    assert f"In the way in {project.path}: " in said and "Make sure that the folder is there" in said
    assert "uncommitted" not in said
    aside.rename(project.path)
    there.move_clock(1)
    there.until(lambda: there.state(epic) == "in_progress")


def test_when_main_is_checked_out_somewhere_else_you_are_told_that(running_swarm: SwarmUnderTest, project: Project):
    there = running_swarm
    there.close()
    project.git("switch", "--quiet", "--create", "mine")
    other = project.path.with_name("other")
    project.git("worktree", "add", "--quiet", str(other), "main")
    there.restart()
    (said,) = [line for line in there.says if line.startswith("engineering manager: ")]
    assert str(other) in said and "main isn't checked out in another worktree" in said and "uncommitted" not in said
    project.git("worktree", "remove", str(other))
    epic = there.agreed()
    there.move_clock(1)
    there.until(lambda: there.state(epic) == "in_progress")
    assert project.git("symbolic-ref", "--short", "HEAD") == "main"


def test_the_swarm_is_who_makes_the_branch(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.agreed()
    there.until(lambda: there.state(epic) == "in_progress")
    who = there.all("SELECT role FROM work WHERE ticket = ? ORDER BY id", epic)
    assert who[:2] == [(SWARM,), (PRODUCT_MANAGER,)]
