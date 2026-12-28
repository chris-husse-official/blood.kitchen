"""The project's folder: what is in the way there, and how main gets into it without losing anything of yours."""

import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from swarm_cafe.repo.folder import InTheWay, ProjectFolder
from swarm_cafe.repo.git import GitFailed
from tests.repo.conftest import CLEAN_UP, EPIC, Manager, Project, write

POINTS = ("looked", "compared", "fetched", "noted", "merged")


class Killed(BaseException):
    pass


class Folder(ProjectFolder):
    at: Callable[[str], None] = staticmethod(lambda point: None)

    def reached(self, point: str) -> None:
        self.at(point)


@pytest.fixture
def opened(tmp_path: Path, project: Project, manager: Manager) -> Callable[[], Folder]:
    """The folder as each start of the swarm sees it."""
    manager.sync()
    return lambda: Folder(project.path, "main", manager.central.git, tmp_path / "namespace" / "note.json")


@pytest.fixture
def folder(opened: Callable[[], Folder]) -> Folder:
    return opened()


def content(project: Project) -> dict[str, bytes]:
    there = (path for path in project.path.rglob("*") if path.is_file() and ".git" not in path.parts)
    return {str(path.relative_to(project.path)): path.read_bytes() for path in there}


def merged(manager: Manager, project: Project) -> tuple[str, str]:
    """An epic that changed, added and removed a file: what main becomes with it, and what it was."""
    old = project.git("rev-parse", "main")
    path = manager.prepare(EPIC, 3).path
    write(path, {"a.txt": "one\n2\nthree\n", "new/b.txt": "b\n"})
    (path / "src/main.txt").unlink()
    manager.hand_in(3)
    return manager.follow.to_land(EPIC, manager.finish(3), old, "An epic", "commit"), old


# ---- looking --------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R9.1-4", "R9.1-5")
def test_a_clean_folder_on_another_branch_is_switched(project: Project, folder: Folder):
    assert folder.look() == ()
    project.git("switch", "--quiet", "--create", "mine")
    project.save({"mine.txt": "mine\n", "a.txt": "mine\n"}, "mine")
    commit = project.git("rev-parse", "mine")
    assert folder.look() == ()
    assert project.git("symbolic-ref", "HEAD") == "refs/heads/main" and project.git("status", "--porcelain") == ""
    assert "mine.txt" not in content(project)
    assert project.git("rev-parse", "mine") == commit  # the other branch is still there


def test_a_commit_that_a_branch_has_is_switched_too(project: Project, folder: Folder):
    project.git("checkout", "--quiet", "--detach", "HEAD~1")
    assert folder.look() == () and project.git("symbolic-ref", "HEAD") == "refs/heads/main"


@pytest.mark.parametrize("branch", ["main", "mine"])
@pytest.mark.parametrize("what", ["changed", "staged", "new", "deleted"])
def test_uncommitted_changes_are_in_the_way(project: Project, folder: Folder, what: str, branch: str):
    if branch != "main":
        project.git("switch", "--quiet", "--create", branch)
    name = "mine.txt" if what == "new" else "a.txt"
    if what == "deleted":
        (project.path / name).unlink()
    else:
        write(project.path, {name: "mine\n"})
    if what == "staged":
        project.git("add", name)
    before, said = content(project), project.git("status", "--porcelain")
    assert folder.look() == (name,)
    old = project.git("rev-parse", "main")
    with pytest.raises(InTheWay, match=name):
        folder.take(old, old)
    assert (content(project), project.git("status", "--porcelain")) == (before, said)
    assert project.git("symbolic-ref", "--short", "HEAD") == branch


@pytest.mark.parametrize(
    "what", ["merge", "rebase", "cherry-pick", "detached with a commit of its own", "merge without a changed file"]
)
def test_unfinished_work_of_yours_is_in_the_way(project: Project, folder: Folder, what: str):
    project.git("switch", "--quiet", "--create", "mine")
    project.save({"a.txt": "mine\n"}, "mine")
    if what.startswith("detached"):
        project.git("checkout", "--quiet", "--detach")
        project.git("commit", "--quiet", "--allow-empty", "-m", "on no branch")
        named = "on no branch"
    elif what == "merge without a changed file":
        project.git("switch", "--quiet", "main")
        project.git("commit", "--quiet", "--allow-empty", "-m", "main's")
        project.git("merge", "--no-commit", "--strategy=ours", "mine")
        named = "an unfinished merge"
    else:
        project.git("switch", "--quiet", "main")
        project.save({"a.txt": "main's\n"}, "main's")
        command = {"merge": ["merge", "mine"], "rebase": ["rebase", "mine"], "cherry-pick": ["cherry-pick", "mine"]}
        with pytest.raises(subprocess.CalledProcessError):
            project.git(*command[what])
        named = f"an unfinished {what}"
    before, head = content(project), project.git("rev-parse", "HEAD")
    assert any(named in one for one in folder.look())
    assert (content(project), project.git("rev-parse", "HEAD")) == (before, head)


def test_an_ignored_file_isnt_in_the_way(manager: Manager, project: Project, folder: Folder):
    write(project.path, {"target/x": "built"})
    assert folder.look() == ()
    new, old = merged(manager, project)
    assert folder.take(new, old) and content(project)["target/x"] == b"built"


def test_an_ignored_file_that_would_be_overwritten_is_in_the_way(manager: Manager, project: Project, folder: Folder):
    """Main gets a file of its own where you have one that Git ignores."""
    old = project.git("rev-parse", "main")
    write(manager.prepare(EPIC, 3).path, {".gitignore": "nothing\n", "target/x": "main's\n"})
    manager.hand_in(3)
    new = manager.follow.to_land(EPIC, manager.finish(3), old, "An epic", "commit")
    write(project.path, {"target/x": "mine\n", "target/y": "mine\n"})
    with pytest.raises(InTheWay) as refused:
        folder.take(new, old)
    assert refused.value.files == ("target/x",)
    assert project.git("rev-parse", "main") == old and content(project)["target/x"] == b"mine\n"
    (project.path / "target/x").unlink()
    assert folder.look() == () and project.git("rev-parse", "main") == old  # nothing is finished by itself
    assert folder.take(new, old)


def test_what_you_have_checked_out_elsewhere_isnt_taken(tmp_path: Path, project: Project, folder: Folder):
    project.git("switch", "--quiet", "--create", "mine")
    project.git("worktree", "add", "--quiet", str(tmp_path / "elsewhere"), "main")
    for _ in range(2):
        with pytest.raises(GitFailed, match="elsewhere"):
            folder.look()
    assert project.git("symbolic-ref", "--short", "HEAD") == "mine"


# ---- taking an epic in ----------------------------------------------------------------------------------------------


def test_main_moves_together_with_its_files(manager: Manager, project: Project, folder: Folder):
    new, old = merged(manager, project)
    before = project.git("for-each-ref", "--format=%(refname)")
    assert folder.take(new, old)
    assert project.git("rev-parse", "main") == new and project.git("status", "--porcelain") == ""
    assert content(project)["a.txt"] == b"one\n2\nthree\n" and "src/main.txt" not in content(project)
    assert project.git("for-each-ref", "--format=%(refname)") == before
    assert not (project.path / ".git/FETCH_HEAD").exists()
    assert folder.take(new, old)  # again, as after a crash
    project.save({"mine.txt": "mine\n"}, "mine")
    assert folder.take(new, old)  # it's still merged


@pytest.mark.parametrize("point", ["before", "fetched", "noted"])
def test_a_commit_of_yours_in_the_same_moment_wins(manager: Manager, project: Project, folder: Folder, point: str):
    new, old = merged(manager, project)

    def commit(at: str) -> None:
        if at == point:
            project.save({"mine.txt": "mine\n"}, "mine")

    folder.at = commit
    commit("before")
    assert folder.take(new, old) is False
    assert project.git("log", "-1", "--format=%s", "main") == "mine" and content(project)["mine.txt"] == b"mine\n"
    folder.at = lambda point: None
    assert folder.look() == () and project.git("log", "-1", "--format=%s", "main") == "mine"


def test_a_change_of_yours_in_the_same_moment_stays(manager: Manager, project: Project, folder: Folder):
    new, old = merged(manager, project)
    folder.at = lambda point: write(project.path, {"a.txt": "mine\n"}) if point == "noted" else None
    with pytest.raises(InTheWay, match="a.txt"):
        folder.take(new, old)
    assert content(project)["a.txt"] == b"mine\n" and project.git("rev-parse", "main") == old
    project.git("restore", "a.txt")
    assert folder.look() == () and project.git("rev-parse", "main") == old  # what was refused isn't done later


def test_a_look_waits_for_the_swarms_own_merge(manager: Manager, project: Project, folder: Folder):
    new, old = merged(manager, project)
    noted, go_on = threading.Event(), threading.Event()
    took, looked = list[bool](), list[tuple[str, ...]]()

    def wait(point: str) -> None:
        if point == "noted":
            noted.set()
            assert go_on.wait(30)

    folder.at = wait
    takes = threading.Thread(target=lambda: took.append(folder.take(new, old)))
    looks = threading.Thread(target=lambda: looked.append(folder.look()))
    takes.start()
    try:
        assert noted.wait(30)
        looks.start()
        looks.join(0.5)
        assert looks.is_alive() and project.git("rev-parse", "main") == old  # it hasn't finished what isn't its own
        with folder.unless_busy() as free:
            assert not free
    finally:
        go_on.set()
        takes.join()
    looks.join()
    assert (took, looked) == ([True], [()])
    assert project.git("rev-parse", "main") == new and project.git("status", "--porcelain") == ""
    with folder.unless_busy() as free:
        assert free and folder.look() == ()


def test_what_is_in_the_way_is_worded_by_its_kind(manager: Manager, project: Project, folder: Folder):
    new, old = merged(manager, project)
    lock = project.path / ".git/index.lock"
    lock.touch()
    with pytest.raises(InTheWay) as refused:
        folder.take(new, old)
    assert str(refused.value).startswith("in the project's folder: a lock of Git.")
    write(project.path, {"mine.txt": "mine\n"})
    with pytest.raises(InTheWay) as refused:
        folder.take(new, old)
    said = "uncommitted changes in the project's folder: mine.txt; in the project's folder: a lock of Git."
    assert str(refused.value).startswith(said)


# ---- after a crash --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("after", range(5))
def test_an_interrupted_update_is_finished(
    manager: Manager, project: Project, opened: Callable[[], Folder], after: int
):
    new, old = merged(manager, project)
    first = opened()

    def die(point: str) -> None:
        if point == POINTS[after]:
            raise Killed

    first.at = die
    with pytest.raises(Killed):
        first.take(new, old)
    again = opened()
    assert again.look() == ()
    assert project.git("rev-parse", "main") == (new if after >= 3 else old)
    assert project.git("status", "--porcelain") == ""
    assert again.take(new, old) and project.git("rev-parse", "main") == new


def half_done(manager: Manager, project: Project, folder: Folder, files: dict[str, str]) -> str:
    """Git was killed between the files. These are new already, and one is gone."""
    new, old = merged(manager, project)

    def die(point: str) -> None:
        if point == "noted":
            raise Killed

    folder.at = die
    with pytest.raises(Killed):
        folder.take(new, old)
    write(project.path, files)
    (project.path / "src/main.txt").unlink()
    return new


def test_half_of_the_files_are_no_changes_of_yours(manager: Manager, project: Project, opened: Callable[[], Folder]):
    write(project.path, {"target/x": "built"})
    new = half_done(manager, project, opened(), {"new/b.txt": "b\n"})
    assert opened().look() == ()
    assert project.git("rev-parse", "main") == new and project.git("status", "--porcelain") == ""
    assert content(project)["target/x"] == b"built"


def test_an_update_is_finished_after_you_cleaned_up(manager: Manager, project: Project, opened: Callable[[], Folder]):
    """No branch of yours has the commit yet."""
    new = half_done(manager, project, opened(), {"new/b.txt": "b\n"})
    project.git(*CLEAN_UP)
    assert opened().look() == ()
    assert project.git("rev-parse", "main") == new and project.git("status", "--porcelain") == ""


@pytest.mark.parametrize("name", ["a.txt", "docs/design/T1.md", "mine.txt"])
def test_your_change_during_an_interrupted_update_stays(
    manager: Manager, project: Project, opened: Callable[[], Folder], name: str
):
    """In a file that the update changes, in another one, and a new one."""
    new = half_done(manager, project, opened(), {"new/b.txt": "b\n", name: "mine\n"})
    before = content(project)
    assert opened().look() == (name,)
    assert content(project) == before and project.git("rev-parse", "main") != new
    if name == "mine.txt":
        (project.path / name).unlink()
    else:
        project.git("restore", name)
    assert opened().look() == () and project.git("rev-parse", "main") == new


def test_what_you_staged_during_an_interrupted_update_stays(
    manager: Manager, project: Project, opened: Callable[[], Folder]
):
    half_done(manager, project, opened(), {"a.txt": "mine\n"})
    project.git("add", "a.txt")
    write(project.path, {"a.txt": "one\ntwo\nthree\n"})
    assert opened().look() == ("a.txt",)
    assert project.git("show", ":a.txt") == "mine"


def test_an_interrupted_switch_is_finished(project: Project, opened: Callable[[], Folder]):
    main = project.git("rev-parse", "main")
    project.git("switch", "--quiet", "--create", "mine")
    project.save({"mine.txt": "mine\n", "a.txt": "mine\n"}, "mine")
    commit, folder = project.git("rev-parse", "mine"), opened()
    folder._write_note(commit, main)  # and then it was killed between the files
    write(project.path, {"a.txt": "one\ntwo\nthree\n"})
    assert opened().look() == ()
    assert project.git("symbolic-ref", "--short", "HEAD") == "main" and project.git("status", "--porcelain") == ""
    assert (project.git("rev-parse", "main"), project.git("rev-parse", "mine")) == (main, commit)


def test_a_commit_of_yours_after_an_interrupted_update_stays(
    manager: Manager, project: Project, opened: Callable[[], Folder]
):
    new = half_done(manager, project, opened(), {"new/b.txt": "b\n"})
    project.save({"mine.txt": "mine\n"}, "mine")
    commit = project.git("rev-parse", "main")
    assert opened().look() == ()
    assert project.git("rev-parse", "main") == commit != new and "mine.txt" in content(project)


def test_no_hook_runs(tmp_path: Path, manager: Manager, project: Project, folder: Folder):
    ran = tmp_path / "ran"
    for name in ("post-merge", "post-checkout", "reference-transaction", "pre-auto-gc", "post-index-change"):
        hook = project.path / ".git/hooks" / name
        hook.parent.mkdir(exist_ok=True)
        hook.write_text(f"#!/bin/sh\necho {name} >> '{ran}'\n")
        hook.chmod(0o755)
    new, old = merged(manager, project)
    project.git("switch", "--quiet", "--create", "mine")
    assert ran.exists()  # yours do run them
    ran.unlink()
    assert folder.look() == () and folder.take(new, old)
    assert not ran.exists()


def test_a_repository_without_files_is_no_projects_folder(tmp_path: Path, manager: Manager, project: Project):
    assert ProjectFolder(project.path, "main", manager.central.git, tmp_path / "note").problems() == []
    manager.sync()
    (problem,) = ProjectFolder(manager.repo, "main", manager.central.git, tmp_path / "note").problems()
    assert "without any files" in problem and "Give the path" in problem
