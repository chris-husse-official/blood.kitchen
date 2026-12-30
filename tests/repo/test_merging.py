"""How a task becomes one commit of its epic, and what happens when the epic has moved."""

from collections.abc import Callable

import pytest

from tests.repo.conftest import EPIC, Manager, Project, read, write

MARK = ">>>>>>> swarm/epic-1"


@pytest.fixture
def conflict(manager: Manager) -> Manager:
    """Task 3 is blocked with unfinished work, and task 4 has changed the same line and is merged."""
    write(manager.prepare(EPIC, 3).path, {"a.txt": "one\nthree's\nthree\n"})
    manager.save_unfinished(EPIC, 3, 30, "Ada", "it asked something")
    manager.build(4, {"a.txt": "one\nfour's\nthree\n", "four.txt": "4\n"})
    manager.finish(4)
    return manager


def test_a_task_becomes_one_commit(manager: Manager):
    manager.prepare(EPIC, 3)
    start = manager.tip(EPIC)
    for work in (30, 31, 32):
        manager.build(3, {f"{work}.txt": "x\n"}, work=work)
    write(manager.prepare(EPIC, 3).path, {"half.txt": "half\n"})
    manager.save_unfinished(EPIC, 3, 33, "Bob", "it crashed")
    write(manager.prepare(EPIC, 3).path, {"half.txt": "whole\n"})
    manager.hand_in(3, work=34)

    merge = manager.merge(EPIC, 3, "Say hello")
    assert merge.commit is not None and merge.tree is not None
    assert (merge.onto, merge.conflicts, manager.tip(EPIC)) == (start, (), start)
    path = manager.check_out(EPIC, merge.commit).path
    assert (path / "half.txt").read_text() == "whole\n"
    assert manager.advance(EPIC, merge.onto, merge.commit)
    assert manager.show("rev-list", f"{start}..swarm/epic-1") == merge.commit
    assert manager.show("rev-parse", f"{merge.commit}^{{tree}}") == merge.tree
    assert manager.show("log", "-1", "--format=%an%n%B", merge.commit) == "Ada\nSay hello\n\nSwarm-Ticket: 3"


def test_a_merge_into_an_epic_that_hasnt_moved_has_the_content_that_was_checked(manager: Manager):
    write(manager.prepare(EPIC, 3).path, {"b.txt": "b\n"})
    checked = manager.tree(EPIC)
    manager.hand_in(3)
    assert manager.merge(EPIC, 3, "Task 3").tree == checked


def test_the_epics_branch_only_moves_from_where_it_was(manager: Manager):
    manager.build(3, {"b.txt": "b\n"})
    manager.build(4, {"c.txt": "c\n"})
    late = manager.merge(EPIC, 3, "Task 3")
    now = manager.finish(4)
    assert late.commit is not None
    assert manager.advance(EPIC, late.onto, late.commit) is False
    assert manager.tip(EPIC) == now
    assert manager.advance(EPIC, late.onto, now) is True  # it was done before a crash


def test_a_conflict_moves_nothing_and_names_the_files(manager: Manager):
    commit = manager.build(3, {"a.txt": "three's\n", "b.txt": "b\n"})
    manager.build(4, {"a.txt": "four's\n"})
    now = manager.finish(4)
    merge = manager.merge(EPIC, 3, "Task 3")
    assert (merge.commit, merge.tree, merge.onto, merge.conflicts) == (None, None, now, ("a.txt",))
    assert (manager.tip(EPIC), manager.show("rev-parse", "swarm/task-3")) == (now, commit)


def test_a_moved_epic_comes_into_the_task_first(manager: Manager):
    write(manager.prepare(EPIC, 3).path, {"b.txt": "b\n"})
    before = manager.save_unfinished(EPIC, 3, 30, "Ada", "it asked something")
    manager.prepare(EPIC, 5)  # has nothing of its own yet
    manager.build(4, {"c.txt": "c\n"})
    now = manager.finish(4)
    checkout = manager.prepare(EPIC, 3)
    assert (read(checkout, "b.txt"), read(checkout, "c.txt"), checkout.conflicts) == ("b\n", "c\n", ())
    assert manager.show("log", "-1", "--format=%P", "swarm/task-3") == f"{before} {now}"
    # only the task's own change counts, and what was left unfinished before it can be handed in
    assert manager.refused(3, ("c.txt",)) == []
    manager.prepare(EPIC, 5)
    assert manager.show("rev-parse", "swarm/task-5") == now


def test_a_conflict_is_left_in_the_files(conflict: Manager):
    checkout = conflict.prepare(EPIC, 3)
    assert checkout.conflicts == ("a.txt",)
    assert read(checkout, "a.txt") == f"one\n<<<<<<< swarm/task-3\nthree's\n=======\nfour's\n{MARK}\nthree\n"
    assert read(checkout, "four.txt") == "4\n"
    assert conflict.refused(3) == ["a.txt still has conflict marks. Solve the conflict and remove them"]
    write(checkout.path, {"a.txt": "one\nboth\nthree\n"})
    commit = conflict.hand_in(3, work=31)
    assert conflict.show("log", "-1", "--format=%P", commit).split()[1] == conflict.tip(EPIC)
    assert conflict.merge(EPIC, 3, "Task 3").conflicts == ()
    assert conflict.prepare(EPIC, 3).conflicts == ()
    merged = conflict.finish(3)
    assert conflict.show("show", f"{merged}:a.txt") == "one\nboth\nthree"
    assert "four.txt" in conflict.files(merged)


def test_a_conflict_can_be_solved_with_the_tasks_own_side(conflict: Manager):
    path = conflict.prepare(EPIC, 3).path
    write(path, {"a.txt": "one\nthree's\nthree\n"})
    (path / "four.txt").unlink()  # exactly what the task's branch has
    commit = conflict.hand_in(3, work=31)
    assert len(conflict.show("log", "-1", "--format=%P", commit).split()) == 2


def test_an_unfinished_conflict_can_go_on(conflict: Manager, restarted: Callable[[], Manager]):
    conflict.prepare(EPIC, 3)
    after = restarted()
    saved = after.save_unfinished(EPIC, 3, 31, "Ada", "it crashed")
    checkout = after.prepare(EPIC, 3)
    assert after.show("rev-parse", "swarm/task-3") == saved  # no second merge
    assert (checkout.conflicts, read(checkout, "a.txt").count(MARK)) == (("a.txt",), 1)
    assert len(after.refused(3)) == 1
    write(checkout.path, {"a.txt": "one\nboth\nthree\n"})
    after.hand_in(3, work=32)
    assert after.merge(EPIC, 3, "Task 3").conflicts == ()


def test_an_unfinished_conflict_without_marks_is_named_again(manager: Manager, restarted: Callable[[], Manager]):
    manager.build(5, {"image": "\0", "sound": "\0", "gone.txt": "1\n", "left.txt": "1\n"})
    manager.finish(5)
    path = manager.prepare(EPIC, 3).path
    write(path, {"image": "\0three", "sound": "\0three", "gone.txt": "3\n"})
    (path / "left.txt").unlink()
    manager.hand_in(3)
    path = manager.prepare(EPIC, 4).path
    write(path, {"image": "\0four", "sound": "\0four", "left.txt": "4\n"})
    (path / "gone.txt").unlink()
    manager.hand_in(4)
    manager.finish(4)

    every = ("gone.txt", "image", "left.txt", "sound")
    assert manager.prepare(EPIC, 3).conflicts == every
    manager.save_unfinished(EPIC, 3, 31, "Ada", "it crashed")
    after = restarted()
    checkout = after.prepare(EPIC, 3)
    assert checkout.conflicts == every
    write(checkout.path, {"sound": "\0both"})
    (checkout.path / "gone.txt").unlink()
    after.save_unfinished(EPIC, 3, 32, "Bob", "it crashed")
    assert after.prepare(EPIC, 3).conflicts == ("image", "left.txt")  # the others are solved
    after.hand_in(3, work=33)
    assert after.prepare(EPIC, 3).conflicts == ()  # with the sides that are there


def test_a_conflict_that_was_never_worked_on_comes_again(conflict: Manager):
    before = conflict.show("rev-parse", "swarm/task-3")
    first = conflict.prepare(EPIC, 3)
    assert conflict.prepare(EPIC, 3) == first
    assert conflict.show("rev-parse", "swarm/task-3") == before


def test_merged_is_found_again_after_a_crash(manager: Manager, restarted: Callable[[], Manager]):
    assert manager.merged(EPIC, 3) is None
    manager.build(3, {"b.txt": "b\n"})
    merge = manager.merge(EPIC, 3, "Task 3")
    assert merge.commit is not None
    assert restarted().merged(EPIC, 3) is None
    manager.advance(EPIC, merge.onto, merge.commit)
    assert restarted().merged(EPIC, 3) == merge.commit
    manager.build(4, {"c.txt": "c\n"})
    manager.finish(4)
    assert restarted().merged(EPIC, 3) == merge.commit


def test_what_main_says_about_tickets_isnt_this_epics(manager: Manager, project: Project):
    project.save({"old.txt": "x\n"}, "old\n\nSwarm-Ticket: 3\nSwarm-Work: 30")
    manager.prepare(EPIC, 3)
    assert (manager.merged(EPIC, 3), manager.committed(3, 30)) == (None, None)
