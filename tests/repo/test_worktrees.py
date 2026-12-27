"""Which worktree a task gets, what's in it, and how work is handed in or kept."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.repo.git import GitFailed
from swarm_cafe.repo.worktrees import NotCheckedOut
from tests.repo.conftest import EPIC, OTHER_EPIC, Manager, Project, nest, read, write

NOTHING = ["nothing changed; ask if there is nothing to do"]


def test_two_tasks_use_one_worktree_and_keep_what_is_ignored(manager: Manager):
    first = manager.prepare(EPIC, 3)
    write(first.path, {"target/x": "built", "left.txt": "left"})
    second = manager.prepare(EPIC, 4)
    assert second.path == first.path
    assert read(second, "target/x") == "built"
    assert not (second.path / "left.txt").exists()


def test_two_epics_have_two_worktrees_and_a_free_one_is_reused(manager: Manager, project: Project):
    first, second = manager.prepare(EPIC, 3), manager.prepare(OTHER_EPIC, 4)
    assert first.path != second.path
    write(first.path, {"target/x": "built"})
    project.save({"new.txt": "new\n"}, "third")
    manager.release(EPIC)
    third = manager.prepare(5, 6)
    assert third.path == first.path
    assert read(third, "target/x") == "built"
    assert read(third, "new.txt") == "new\n"  # main is fetched when an epic starts
    assert not (second.path / "new.txt").exists()
    assert "swarm/epic-1" in manager.branches()


def test_a_worktree_that_was_never_finished_is_made_again(manager: Manager, restarted: Callable[[], Manager]):
    path = manager.prepare(EPIC, 3).path
    path.with_suffix(".epic").unlink()  # as after a crash right before it
    assert restarted().prepare(EPIC, 3).path == path


@pytest.mark.rule("R6.1-3")
def test_unfinished_work_of_a_task_isnt_in_the_next(manager: Manager):
    first = manager.prepare(EPIC, 3)
    write(first.path, {"a.txt": "changed\n", "new/b.txt": "b\n"})
    (first.path / "src/main.txt").unlink()
    saved = manager.save_unfinished(EPIC, 3, 30, "Ada", "the time was up")
    second = manager.prepare(EPIC, 4)
    assert read(second, "a.txt") == "one\ntwo\nthree\n"
    assert read(second, "src/main.txt") == "code\n"
    assert not (second.path / "new").exists()
    assert manager.refused(4) == NOTHING
    write(second.path, {"c.txt": "c\n"})
    manager.hand_in(4)
    merged = manager.finish(4)
    assert manager.files(merged) == [".gitignore", "a.txt", "c.txt", "docs/design/T1.md", "src/main.txt"]
    assert manager.show("rev-parse", "swarm/task-3") == saved


@pytest.mark.rule("R9.1-3")
def test_only_its_own_branches_and_none_after_the_merge(manager: Manager, project: Project):
    before = project.git("for-each-ref")
    manager.build(3, {"b.txt": "b\n"})
    assert manager.branches() == ["swarm/epic-1", "swarm/task-3"]
    manager.finish(3)
    assert manager.branches() == ["swarm/epic-1"]
    manager.drop_task(3)  # again, as after a crash
    manager.release(EPIC)
    assert project.git("for-each-ref") == before
    assert project.git("status", "--porcelain") == ""


def test_a_branch_that_was_removed_stays_away(manager: Manager):
    manager.build(3, {"b.txt": "b\n"})
    merge = manager.merge(EPIC, 3, "Task 3")
    assert merge.commit and manager.advance(EPIC, merge.onto, merge.commit)
    manager.drop_task(3)  # while its worktree still has it checked out
    manager.prepare(EPIC, 4)
    assert manager.branches() == ["swarm/epic-1", "swarm/task-4"]


@pytest.mark.parametrize("gone", [0, 1, 2])
def test_a_task_is_found_again_until_nothing_of_it_is_left(
    manager: Manager, restarted: Callable[[], Manager], monkeypatch: pytest.MonkeyPatch, gone: int
):
    """The swarm stops after so many of its refs are gone."""
    commit = manager.build(3, {"b.txt": "b\n"})
    for role in ("dev_lead", "qa_lead"):
        manager.keep_reviewed(3, role, commit)
    git, removed = manager.central.git, list[str]()
    run = git.run

    def stops(*args: str, **options: Any) -> bytes:
        if args[:2] == ("update-ref", "-d"):
            if len(removed) == gone:
                raise GitFailed("it stops here")
            removed.append(args[2])
        return run(*args, **options)

    with monkeypatch.context() as patched:
        patched.setattr(git, "run", stops)
        with pytest.raises(GitFailed, match="it stops here"):
            manager.drop_task(3)
    after = restarted()
    assert after.tasks() == [3]
    after.drop_task(3)
    assert after.tasks() == [] and after.show("for-each-ref", "refs/swarm") == ""


def test_unfinished_work_is_kept_and_found_again(manager: Manager, restarted: Callable[[], Manager]):
    checkout = manager.prepare(EPIC, 3)
    assert manager.save_unfinished(EPIC, 3, 30, "Ada", "it crashed") is None
    write(checkout.path, {"b.txt": "half\n", "copy/c.txt": "c\n"})
    nest(checkout.path / "copy")
    commit = manager.save_unfinished(EPIC, 3, 30, "Ada", "it crashed")
    assert commit is not None
    assert manager.save_unfinished(EPIC, 3, 30, "Ada", "it crashed") is None
    after = restarted()
    assert after.committed(3, 30) is None
    again = after.prepare(EPIC, 3)
    assert (read(again, "b.txt"), read(again, "copy/c.txt")) == ("half\n", "c\n")
    message = manager.show("log", "-1", "--format=%an <%ae>%n%B", commit)
    assert message == (
        "Ada <Ada@swarm.cafe.invalid>\nUnfinished: it crashed\n\nSwarm-Ticket: 3\nSwarm-Work: 30\nSwarm-Unfinished: yes"
    )
    # whoever comes next can find that it was finished after all
    assert after.refused(3) == []
    assert after.hand_in(3, work=31) != commit


def test_work_is_only_saved_for_the_task_that_is_checked_out(manager: Manager):
    assert manager.save_unfinished(EPIC, 3, 30, "Ada", "it crashed") is None
    commit = manager.build(3, {"b.txt": "b\n"})
    manager.prepare(EPIC, 4)
    with pytest.raises(NotCheckedOut, match="task 3 isn't checked out"):
        manager.commit(EPIC, 3, 99, "Ada", "late", manager.tree(EPIC))
    write(manager.check_out(EPIC, commit), {"c.txt": "c\n"})  # check on merged code can write files too
    assert manager.save_unfinished(EPIC, 4, 40, "Ada", "it crashed") is None


def test_a_failed_reviewer_leaves_nothing(manager: Manager):
    commit = manager.build(3, {"b.txt": "b\n"})
    checkout = manager.prepare(EPIC, 3, coder=False)
    write(checkout.path, {"b.txt": "changed\n", "note.txt": "note\n"})
    checkout = manager.prepare(EPIC, 3, coder=False)
    assert read(checkout, "b.txt") == "b\n"
    assert not (checkout.path / "note.txt").exists()
    assert manager.show("rev-parse", "swarm/task-3") == commit


def test_BranchIsFixedAfterBuilding_nobody_but_the_coder_moves_it(manager: Manager):
    commit = manager.build(3, {"b.txt": "b\n"})
    manager.build(4, {"c.txt": "c\n"})  # while the review of 3 is blocked
    manager.finish(4)
    checkout = manager.prepare(EPIC, 3, coder=False)
    write(checkout.path, {"b.txt": "changed\n"})
    write(manager.small("3", commit).path, {"b.txt": "changed\n"})
    manager.prepare(EPIC, 3, coder=False)
    manager.merge(EPIC, 3, "Task 3")
    assert manager.show("rev-parse", "swarm/task-3") == commit


def test_a_small_worktree_has_only_the_source(manager: Manager):
    commit = manager.build(3, {"b.txt": "b\n", "target/x": "built"})
    path = manager.small("3", commit).path
    write(path, {"target/y": "built"})
    assert manager.small("3", commit).path == path
    assert sorted(file.name for file in path.iterdir()) == [".git", ".gitignore", "a.txt", "b.txt", "docs", "src"]
    manager.drop_task(3)
    assert not path.exists()


def test_two_small_worktrees_of_one_ticket(manager: Manager):
    commit = manager.build(3, {"b.txt": "b\n"})
    first, second = manager.small("chat-1", commit), manager.small("chat-2", commit)
    write(first.path, {"b.txt": "changed\n"})
    assert first.path != second.path and read(second, "b.txt") == "b\n"
    manager.drop_small("chat-1")
    assert not first.path.exists() and second.path.exists()
    assert read(manager.small("chat-1", commit), "b.txt") == "b\n"


def test_a_small_worktree_with_the_files_of_somebody_who_is_working(manager: Manager):
    """What isn't committed is there as it is, but nothing that Git ignores."""
    commit = manager.build(3, {"b.txt": "b\n", "gone.txt": "g\n"})
    working = manager.prepare(EPIC, 3).path
    write(working, {"b.txt": "half\n", "new/c.txt": "c\n", "target/x": "built"})
    (working / "gone.txt").unlink()

    def status(path: Path) -> str:
        return manager.central.git.run("status", "--porcelain", "-uall", worktree=path).decode()

    before = status(working)
    copy = manager.small("chat-1", commit, files_of=working)
    assert (read(copy, "b.txt"), read(copy, "new/c.txt")) == ("half\n", "c\n")
    assert not (copy.path / "target").exists() and not (copy.path / "gone.txt").exists()
    assert status(copy.path) == before == " M b.txt\n D gone.txt\n?? new/c.txt\n"
    write(copy.path, {"b.txt": "tried out\n", "new/c.txt": "tried out\n", "d.txt": "d\n"})
    manager.drop_small("chat-1")
    assert status(working) == before and (working / "b.txt").read_text() == "half\n"
    assert (working / "target/x").read_text() == "built" and not (working / "d.txt").exists()


def test_a_git_repository_left_in_a_folder_of_the_project_is_removed(manager: Manager):
    checkout = manager.prepare(EPIC, 3)
    nest(checkout.path / "src")
    nest(checkout.path / "target/dep")
    checkout = manager.prepare(EPIC, 4)
    assert not (checkout.path / "src/.git").exists()
    assert (checkout.path / "target/dep/.git").exists()


# ---- handing in -----------------------------------------------------------------------------------------------------


def test_names_with_spaces_line_breaks_and_umlauts(manager: Manager):
    names = ["with space.txt", "line\nbreak.txt", "Grüße.txt", "-x", ":(top)y", "\udcff.txt"]
    write(manager.prepare(EPIC, 3).path, dict.fromkeys(names, "x\n"))
    said = manager.refused(3, ("*.txt",))
    manager.hand_in(3)
    assert set(names) <= set(manager.files("swarm/task-3"))
    shown = {line.split(" is protected")[0] for line in said}
    assert shown == {"with space.txt", "Grüße.txt", r"'line\nbreak.txt'", r"'\udcff.txt'"}


def test_what_a_hand_in_refuses(manager: Manager, project: Project):
    project.save({"docs/design/T2.md": "two\n", "docs/design/T3.md": "three\n", "docs/other.md": "x\n"}, "third")
    path = manager.prepare(EPIC, 3).path
    assert manager.refused(3) == NOTHING
    write(path, {"target/x": "built"})
    assert manager.refused(3) == NOTHING

    write(path, {"docs/design/T1.md": "changed\n", "docs/design/new/T4.md": "new\n", "docs/other.md": "y\n"})
    (path / "docs/design/T2.md").unlink()
    (path / "docs/design/T3.md").rename(path / "docs/T3.md")
    protected = [
        f"docs/design/{name} is protected, and only the product manager changes it. Put it back as it was"
        for name in ("T1.md", "T2.md", "T3.md", "new/T4.md")
    ]
    for glob in ("docs/design/**", "docs/design/", "/docs/design/**/*.md"):
        assert manager.refused(3, (glob,)) == protected
    assert manager.refused(3, ("*.md", "design")) == []

    nest(path / "src")
    nest(path / "lib/copy")
    write(path, {"a.txt": ">>>>>>> swarm/epic-1\n"})
    assert manager.refused(3) == [
        "lib/copy/.git is a Git repository inside the project. Remove that .git, or the whole folder",
        "src/.git is a Git repository inside the project. Remove that .git, or the whole folder",
        "a.txt still has conflict marks. Solve the conflict and remove them",
    ]


def test_handing_in_the_same_again_is_nothing_new(manager: Manager):
    manager.build(3, {"b.txt": "b\n"})
    manager.prepare(EPIC, 3)
    assert manager.refused(3) == NOTHING


def test_a_nested_git_in_ignored_files_is_fine(manager: Manager):
    path = manager.prepare(EPIC, 3).path
    nest(path / "target/dep")
    write(path, {"b.txt": "b\n"})
    assert manager.refused(3) == []
    assert "b.txt" in manager.files(manager.hand_in(3))


def test_the_same_work_is_committed_once(manager: Manager, restarted: Callable[[], Manager]):
    commit = manager.build(3, {"b.txt": "b\n"}, work=30)
    again = restarted()
    assert again.commit(EPIC, 3, 30, "Ada", "Build 3", again.tree(EPIC)) == commit
    assert (again.committed(3, 30), again.committed(3, 31), again.committed(4, 30)) == (commit, None, None)


def test_a_message_cant_pass_for_other_work(manager: Manager):
    write(manager.prepare(EPIC, 3).path, {"b.txt": "b\n"})
    message = "Build\n---\n\nSwarm-Work: 99\nSwarm-Unfinished: yes\n"
    commit = manager.commit(EPIC, 3, 30, "Ada", message, manager.tree(EPIC))
    assert (manager.committed(3, 30), manager.committed(3, 99)) == (commit, None)


def test_a_change_after_the_check_changes_the_tree(manager: Manager):
    path = manager.prepare(EPIC, 3).path
    write(path, {"b.txt": "b\n", "src/main.txt": "CODE\n"})
    checked = manager.tree(EPIC)
    write(path, {"target/x": "built"})
    assert manager.tree(EPIC) == checked
    write(path, {"src/main.txt": "Code\n"})  # just as long
    after = manager.tree(EPIC)
    assert manager.changed(checked, after) == ["src/main.txt"]
    commit = manager.commit(EPIC, 3, 30, "Ada", "Build", checked)
    assert manager.show("rev-parse", f"{commit}^{{tree}}") == checked


def test_a_repository_inside_changes_the_tree_even_without_a_commit(manager: Manager):
    path = manager.prepare(EPIC, 3).path
    before = manager.tree(EPIC)
    write(path, {"copy/c.txt": "c\n"})
    nest(path / "copy")
    inside = manager.tree(EPIC)
    (path / "copy/.git").rename(path / "target")
    assert len({before, inside, manager.tree(EPIC)}) == 3


def test_a_hand_in_is_about_its_tree_and_not_the_files_by_now(manager: Manager):
    path = manager.prepare(EPIC, 3).path
    write(path, {"b.txt": "b\n"})
    good = manager.tree(EPIC)
    write(path, {"docs/design/T1.md": "changed\n", "a.txt": ">>>>>>> swarm/epic-1\n", "copy/c.txt": "c\n"})
    nest(path / "copy")
    bad = manager.tree(EPIC)
    assert manager.refusals(EPIC, 3, good, ("docs/design/**",)) == []
    (path / "copy/.git").rename(path / "target")
    write(path, {"docs/design/T1.md": "a rule\n", "a.txt": "one\ntwo\nthree\n"})
    assert [line.split(" ")[0] for line in manager.refusals(EPIC, 3, bad, ("docs/design/**",))] == [
        "copy/.git",
        "docs/design/T1.md",
        "a.txt",
    ]


def test_an_agent_finds_an_ordinary_repository(manager: Manager, project: Project):
    checkout = manager.prepare(EPIC, 3)
    write(checkout.path, {"b.txt": "b\n"})
    project.path = checkout.path  # its `git` runs as an agent's would
    assert project.git("status", "--short", "--branch") == "## swarm/task-3\n?? b.txt"


# ---- the product manager and the reviewers --------------------------------------------------------------------------

PROTECTED = ("docs/design/**",)


def test_an_epic_begins_with_the_latest_main(manager: Manager, project: Project):
    project.save({"c.txt": "c\n"}, "later")
    assert manager.follow.begin(EPIC) == project.git("rev-parse", "main") == manager.newest(EPIC)
    project.save({"d.txt": "d\n"}, "even later")
    manager.sync()
    assert manager.newest(EPIC) == manager.newest(EPIC, 3) != project.git("rev-parse", "main")
    assert manager.newest(OTHER_EPIC) == project.git("rev-parse", "main")
    assert manager.follow.begin(EPIC) == manager.newest(EPIC, 3) == project.git("rev-parse", "main")
    assert manager.build(3, {"b.txt": "b\n"}) == manager.newest(EPIC, 3)


def test_only_protected_files_are_committed_for_the_product_manager(manager: Manager):
    onto = manager.follow.begin(EPIC)
    path = manager.review(EPIC, onto).path
    assert manager.refusals_of_protected(onto, manager.tree(EPIC), PROTECTED) == ["nothing changed"]
    write(path, {"docs/design/T1.md": "another rule\n", "a.txt": "mine\n"})
    (wrong,) = manager.refusals_of_protected(onto, manager.tree(EPIC), PROTECTED)
    assert "a.txt isn't protected" in wrong
    write(path, {"a.txt": "one\ntwo\nthree\n"})
    tree = manager.tree(EPIC)
    assert manager.refusals_of_protected(onto, tree, PROTECTED) == []
    assert manager.protected(onto, tree, PROTECTED) == ["docs/design/T1.md"]
    commit = manager.commit_protected(EPIC, 7, "Pam", "Another rule", tree)
    assert manager.tip(EPIC) == onto  # only `advance` moves it
    assert manager.advance(EPIC, onto, commit)
    manager.move_to(EPIC, commit)
    assert manager.protected(commit, manager.tree(EPIC), PROTECTED) == []


def test_what_is_changed_in_a_review_is_removed(manager: Manager):
    commit = manager.build(3, {"b.txt": "b\n", "target/x": "built"})
    path = manager.review(EPIC, commit).path
    write(path, {"b.txt": "changed\n", "new.txt": "new\n"})
    manager.put_back(EPIC)
    assert (path / "b.txt").read_text() == "b\n" and not (path / "new.txt").exists()
    assert (path / "target/x").exists()
    coder = manager.prepare(EPIC, 3)
    write(coder.path, {"half.txt": "half\n"})
    manager.put_back(EPIC)  # it's the coder's by now
    assert read(coder, "half.txt") == "half\n"


def test_a_conflict_in_protected_files_is_solved(manager: Manager, project: Project):
    onto = manager.follow.begin(EPIC)
    page = "docs/design/T1.md"
    write(manager.review(EPIC, onto).path, {page: "mine\n"})
    commit = manager.commit_protected(EPIC, 7, "Pam", "Mine", manager.tree(EPIC))
    assert manager.advance(EPIC, onto, commit)
    project.save({page: "theirs\n", "c.txt": "c\n"}, "On main")
    manager.sync()
    base = project.git("rev-parse", "main")
    checkout = manager.follow.solve(EPIC, base)
    assert checkout.conflicts == (page,) and read(checkout, "c.txt") == "c\n"
    (wrong,) = manager.follow.refusals(EPIC, base, manager.tree(EPIC), (page,))
    assert "still has conflict marks" in wrong
    write(checkout.path, {page: "both\n", "c.txt": "mine\n"})
    (wrong,) = manager.follow.refusals(EPIC, base, manager.tree(EPIC), (page,))
    assert wrong.startswith("c.txt isn't one of the protected files")
    write(checkout.path, {"c.txt": "c\n"})
    tree = manager.tree(EPIC)
    assert manager.follow.refusals(EPIC, base, tree, (page,)) == []
    solution = manager.follow.solved(EPIC, 9, base, 8, "Pam", "Both", tree)
    assert manager.show("log", "-1", "--format=%P", solution).split() == [commit, base]
    assert manager.show("rev-parse", "refs/swarm/solved/9") == solution and manager.tip(EPIC) == commit


def test_cis_worktree_works_after_a_git_was_killed_there(manager: Manager):
    manager.build(3, {"new.txt": "new\n"})
    path, commit = manager.folder / "ci", manager.newest(EPIC, 3)
    manager.ci(path, manager.newest(EPIC))
    for name in ("index.lock", "HEAD.lock"):
        (manager.repo / "worktrees" / "ci" / name).touch()
    assert read(manager.ci(path, commit), "new.txt") == "new\n"


def test_what_was_reviewed_is_kept_until_the_task_is_over(manager: Manager):
    first = manager.build(3, {"b.txt": "b\n", "same.txt": "same\n"})
    manager.keep_reviewed(3, "dev_lead", first)
    second = manager.build(3, {"b.txt": "better\n"}, work=31)
    assert manager.changed_since(EPIC, first, second, task=True) == ["b.txt"]
    assert manager.show("for-each-ref", "--format=%(objectname)", "refs/swarm/reviewed") == first
    manager.finish(3)
    assert manager.show("for-each-ref", "refs/swarm/reviewed") == ""


def test_a_copy_has_the_commit_and_the_files_of_whoever_is_working(manager: Manager):
    there = manager.prepare(EPIC, 3)
    write(there.path, {"a.txt": "changed\n", "new.txt": "new\n", "target/x": "built"})
    copy = manager.copy("chat-1", there.path)
    assert read(copy, "a.txt") == "changed\n" and read(copy, "new.txt") == "new\n"
    assert not (copy.path / "target").exists()  # nothing that Git ignores
    write(copy.path, {"a.txt": "mine\n"})
    assert read(there, "a.txt") == "changed\n"
