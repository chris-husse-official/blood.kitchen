"""How an epic follows main, from its beginning until it's merged or cancelled."""

import pytest

from swarm_cafe.repo.epics import BroughtIn, Misfits
from swarm_cafe.repo.git import GitFailed
from tests.repo.conftest import EPIC, OTHER_EPIC, Manager, Project, nest, read, write

PAGE = "docs/design/T1.md"
PROTECTED = ("docs/design/**",)
FINDING = 9


def moved(project: Project, files: dict[str, str], message: str = "On main") -> str:
    """You commit something on main."""
    project.save(files, message)
    return project.git("rev-parse", "main")


def protect(manager: Manager, text: str) -> str:
    """The product manager changes the protected page before anything is built."""
    onto = manager.follow.begin(EPIC)
    write(manager.review(EPIC, onto).path, {PAGE: text})
    commit = manager.commit_protected(EPIC, 7, "Pam", "A rule", manager.tree(EPIC))
    assert manager.advance(EPIC, onto, commit)
    return commit


def comes_in(manager: Manager) -> BroughtIn:
    """The latest main, without a conflict."""
    there = manager.follow.bring_in(EPIC, manager.follow.main())
    assert there.commit is not None and there.conflicts == ()
    assert manager.advance(EPIC, there.onto, there.commit, replayed=there.replayed)
    return there


def subjects(manager: Manager) -> list[str]:
    return manager.show("log", "--reverse", "--first-parent", "--format=%an %s", "origin/main..swarm/epic-1").split(
        "\n"
    )


def solved_by_a_task(manager: Manager, project: Project) -> None:
    """Main and the epic have both changed a line, and task 4 has put that right."""
    manager.build(3, {"a.txt": "one\nthree's\nthree\n"})
    manager.finish(3)
    base = moved(project, {"a.txt": "one\nmain's\nthree\n", "main.txt": "1\n"})
    assert manager.follow.bring_in(EPIC, manager.follow.main()).conflicts == ("a.txt",)
    checkout = manager.prepare(EPIC, 4, main=base)
    assert checkout.conflicts == ("a.txt",) and read(checkout, "main.txt") == "1\n"
    write(checkout.path, {"a.txt": "one\nboth\nthree\n"})
    manager.hand_in(4)
    manager.finish(4)


# ---- the beginning --------------------------------------------------------------------------------------------------


def test_until_something_is_built_the_epic_moves_with_main(manager: Manager, project: Project):
    first = protect(manager, "another rule\n")
    main = moved(project, {"c.txt": "c\n"})
    now = manager.follow.begin(EPIC)
    assert now != first and manager.show("log", "-1", "--format=%P %an %s", now) == f"{main} Pam A rule"
    assert manager.show("show", f"{now}:{PAGE}") == "another rule"
    assert "Swarm-Work: 7" in manager.show("log", "-1", "--format=%B", now)
    assert manager.follow.begin(EPIC) == now
    manager.build(3, {"b.txt": "b\n"})
    built = manager.finish(3)
    moved(project, {"d.txt": "d\n"})
    assert manager.follow.begin(EPIC) == built


def test_what_doesnt_fit_with_a_newer_main_stays_as_it_was(manager: Manager, project: Project):
    first = protect(manager, "mine\n")
    assert manager.follow.misfits(EPIC) is None
    main = moved(project, {PAGE: "theirs\n"})
    assert manager.follow.begin(EPIC) == first
    assert manager.follow.misfits(EPIC) == Misfits(main, (PAGE,))
    assert manager.follow.bring_in(EPIC, manager.follow.main()).conflicts == (PAGE,)


# ---- bringing in main -----------------------------------------------------------------------------------------------


def test_replaying_keeps_one_commit_for_each_task(manager: Manager, project: Project):
    for task in (3, 4):
        manager.build(task, {f"{task}.txt": "x\n"})
        manager.finish(task)
    before = manager.tip(EPIC)
    main = moved(project, {"main.txt": "1\n"})
    there = manager.follow.bring_in(EPIC, manager.follow.main())
    assert there.replayed and there.commit and manager.tip(EPIC) == there.onto == before
    with pytest.raises(GitFailed, match="doesn't have everything"):
        manager.advance(EPIC, before, there.commit)
    assert manager.advance(EPIC, before, there.commit, replayed=True)
    assert subjects(manager) == ["Ada Task 3", "Ada Task 4"]
    assert manager.show("merge-base", main, there.commit) == main
    assert manager.show("rev-parse", f"{there.commit}^{{tree}}") == there.tree
    assert {"3.txt", "4.txt", "main.txt"} <= set(manager.files(there.commit))
    assert manager.merged(EPIC, 3) is not None and manager.merged(EPIC, 4) == there.commit
    # again, as after a crash
    again = manager.follow.bring_in(EPIC, main)
    assert (again.commit, again.onto, again.replayed) == (there.commit, there.commit, False)


def test_a_conflict_moves_nothing_and_names_the_files(manager: Manager, project: Project):
    manager.build(3, {"a.txt": "three's\n", "b.txt": "b\n"})
    before = manager.finish(3)
    moved(project, {"a.txt": "main's\n"})
    there = manager.follow.bring_in(EPIC, manager.follow.main())
    assert there == BroughtIn(None, None, before, ("a.txt",), False)
    assert manager.tip(EPIC) == before


def test_after_a_solved_conflict_main_is_merged(manager: Manager, project: Project):
    """Main moves twice after it, and the conflict doesn't come back."""
    solved_by_a_task(manager, project)
    assert manager.follow.bring_in(EPIC, manager.follow.main()).commit == manager.tip(EPIC)  # main is in already
    for number in (2, 3):
        main = moved(project, {"main.txt": f"{number}\n"})
        there = comes_in(manager)
        assert not there.replayed and there.commit
        assert manager.show("log", "-1", "--format=%P", there.commit) == f"{there.onto} {main}"
        assert manager.show("show", "swarm/epic-1:a.txt") == "one\nboth\nthree"
        assert manager.show("show", "swarm/epic-1:main.txt") == str(number)
    assert subjects(manager)[:2] == ["Ada Task 3", "Ada Task 4"]


def test_the_task_that_solves_it_makes_main_a_part_of_the_epic(manager: Manager, project: Project):
    solved_by_a_task(manager, project)
    main = project.git("rev-parse", "main")
    assert manager.show("log", "-1", "--format=%P", "swarm/epic-1").split()[1] == main
    write(manager.prepare(EPIC, 5, main=main).path, {"five.txt": "5\n"})  # another one for the same conflict
    manager.hand_in(5)
    manager.finish(5)
    assert len(manager.show("log", "-1", "--format=%P", "swarm/epic-1").split()) == 1


def test_protected_files_from_main_arent_the_coders(manager: Manager, project: Project):
    """Neither those that only main changed, nor those where Git put both sides together."""
    lines = [f"{number}\n" for number in range(9)]
    moved(project, {"docs/design/T2.md": "".join(lines)})
    onto = manager.follow.begin(EPIC)
    write(manager.review(EPIC, onto).path, {"docs/design/T2.md": "".join(["mine\n", *lines[1:]])})
    assert manager.advance(EPIC, onto, manager.commit_protected(EPIC, 7, "Pam", "A rule", manager.tree(EPIC)))
    manager.build(3, {"a.txt": "one\nthree's\nthree\n"})
    manager.finish(3)
    others = {"docs/design/T2.md": "".join([*lines[:-1], "main's\n"]), PAGE: "main's\n"}
    base = moved(project, {"a.txt": "one\nmain's\nthree\n", **others})
    manager.sync()

    path = manager.prepare(EPIC, 4, main=base).path
    assert manager.refused(4, PROTECTED) == ["a.txt still has conflict marks. Solve the conflict and remove them"]
    write(path, {"a.txt": "one\nboth\nthree\n"})
    assert manager.refused(4, PROTECTED) == []
    write(path, {PAGE: "a coder's\n"})
    (wrong,) = manager.refused(4, PROTECTED)
    assert wrong.startswith(f"{PAGE} is protected")
    write(path, {PAGE: "main's\n"})
    manager.save_unfinished(EPIC, 4, 40, "Ada", "it crashed")  # main is in the task's branch from then on
    assert manager.prepare(EPIC, 4, main=base).conflicts == ()
    assert manager.refused(4, PROTECTED) == []
    write(path, {"docs/design/T2.md": "a coder's\n"})
    (wrong,) = manager.refused(4, PROTECTED)
    assert wrong.startswith("docs/design/T2.md is protected")


def test_the_solution_of_the_product_manager_is_there_for_the_coder(manager: Manager, project: Project):
    protect(manager, "mine\n")
    manager.build(3, {"a.txt": "one\nthree's\nthree\n"})
    manager.finish(3)
    base = moved(project, {PAGE: "theirs\n", "a.txt": "one\nmain's\nthree\n"})
    manager.sync()
    checkout = manager.follow.solve(EPIC, base)
    assert checkout.conflicts == ("a.txt", PAGE)
    write(checkout.path, {PAGE: "both\n"})
    tree = manager.tree(EPIC)
    assert manager.follow.refusals(EPIC, base, tree, (PAGE,)) == []
    solution = manager.follow.solved(EPIC, FINDING, base, 8, "Pam", "Both", tree)
    manager.put_back(EPIC)

    there = {"solution": solution, "solved": (PAGE,)}
    task = manager.prepare(EPIC, 4, main=base, **there)
    assert task.conflicts == ("a.txt",) and read(task, PAGE) == "both\n"
    write(task.path, {"a.txt": "one\nboth\nthree\n"})
    assert manager.refused(4, PROTECTED, **there) == []
    for text in ("a coder's\n", "mine\n", "theirs\n"):  # the epic's and main's would drop the solution too
        write(task.path, {PAGE: text})
        (wrong,) = manager.refused(4, PROTECTED, **there)
        assert wrong.startswith(f"{PAGE} is protected") and solution in wrong
    (task.path / PAGE).unlink()
    assert len(manager.refused(4, PROTECTED, **there)) == 1
    write(task.path, {PAGE: "both\n"})
    manager.hand_in(4)
    merged = manager.finish(4)
    assert manager.show("show", f"{merged}:{PAGE}") == "both"
    assert manager.follow.bring_in(EPIC, base).commit == merged


def test_a_deleted_protected_file_can_be_the_solution(manager: Manager, project: Project):
    protect(manager, "mine\n")
    manager.build(3, {"a.txt": "one\nthree's\nthree\n"})
    manager.finish(3)
    (project.path / PAGE).unlink()
    base = moved(project, {"a.txt": "one\nmain's\nthree\n"})
    manager.sync()
    checkout = manager.follow.solve(EPIC, base)
    (checkout.path / PAGE).unlink()
    solution = manager.follow.solved(EPIC, FINDING, base, 8, "Pam", "It goes", manager.tree(EPIC))
    there = {"solution": solution, "solved": (PAGE,)}
    task = manager.prepare(EPIC, 4, main=base, **there)
    assert task.conflicts == ("a.txt",) and not (task.path / PAGE).exists()
    write(task.path, {"a.txt": "one\nboth\nthree\n"})
    assert manager.refused(4, PROTECTED, **there) == []
    write(task.path, {PAGE: "mine\n"})
    assert len(manager.refused(4, PROTECTED, **there)) == 1


def test_when_only_the_replay_has_a_conflict_the_task_can_be_handed_in_unchanged(manager: Manager, project: Project):
    """The epic changed a line and changed it back, so Git can merge what it can't replay."""
    manager.build(3, {"a.txt": "one\nthree's\nthree\n"})
    manager.finish(3)
    manager.build(4, {"a.txt": "one\ntwo\nthree\n"})
    manager.finish(4)
    base = moved(project, {"a.txt": "one\nmain's\nthree\n"})
    assert manager.follow.bring_in(EPIC, manager.follow.main()).conflicts == ("a.txt",)
    assert manager.prepare(EPIC, 5, main=base).conflicts == ()
    manager.hand_in(5)
    manager.finish(5)
    assert manager.show("show", "swarm/epic-1:a.txt") == "one\nmain's\nthree"
    assert manager.follow.bring_in(EPIC, base).commit == manager.tip(EPIC)


def test_a_conflict_with_main_can_be_solved_with_either_side(manager: Manager, project: Project):
    manager.build(3, {"a.txt": "epic's\n"})
    manager.finish(3)
    base = moved(project, {"a.txt": "main's\n"})
    manager.sync()
    for task, side in ((4, "epic's\n"), (5, "main's\n")):
        write(manager.prepare(EPIC, task, main=base).path, {"a.txt": side})
        assert len(manager.show("log", "-1", "--format=%P", manager.hand_in(task)).split()) == 2


def test_the_epic_comes_in_too_once_the_conflict_with_main_is_solved(manager: Manager, project: Project):
    manager.build(3, {"a.txt": "epic's\n"})
    manager.finish(3)
    base = moved(project, {"a.txt": "main's\n"})
    manager.sync()
    write(manager.prepare(EPIC, 4, main=base).path, {"half.txt": "half\n"})
    manager.save_unfinished(EPIC, 4, 40, "Ada", "it asked something")
    manager.build(5, {"five.txt": "5\n"})
    manager.finish(5)
    checkout = manager.prepare(EPIC, 4, main=base)
    assert checkout.conflicts == ("a.txt",) and read(checkout, "five.txt") == "5\n"
    write(checkout.path, {"a.txt": "both\n"})
    manager.hand_in(4, work=41)
    assert manager.merge(EPIC, 4, "Task 4").conflicts == ()


# ---- what no branch has any more ------------------------------------------------------------------------------------


def test_the_main_of_a_conflict_stays_when_you_rewrite_main(manager: Manager, project: Project):
    manager.build(3, {"a.txt": "epic's\n"})
    manager.finish(3)
    before = project.git("rev-parse", "main")
    base = moved(project, {"a.txt": "main's\n"})
    assert manager.follow.bring_in(EPIC, manager.follow.main()).conflicts == ("a.txt",)
    project.git("reset", "--quiet", "--hard", before)
    assert manager.follow.main() == before
    manager.clean_up()
    assert manager.prepare(EPIC, 4, main=base).conflicts == ("a.txt",)


def test_a_protected_change_stays_until_the_branch_has_it(manager: Manager):
    onto = manager.follow.begin(EPIC)
    write(manager.review(EPIC, onto).path, {PAGE: "mine\n"})
    commit = manager.commit_protected(EPIC, 7, "Pam", "A rule", manager.tree(EPIC))
    manager.clean_up()
    assert manager.advance(EPIC, onto, commit)


def test_a_commit_that_is_gone_is_in_no_branch(manager: Manager, project: Project):
    main = manager.follow.main()
    assert manager.central.has(main, main) and not manager.central.has(main, "1" * 40)


# ---- the end --------------------------------------------------------------------------------------------------------


def test_the_merge_commit_has_exactly_what_passed(manager: Manager, project: Project):
    manager.build(3, {"b.txt": "b\n"})
    commit = manager.finish(3)
    base = project.git("rev-parse", "main")
    merged = manager.follow.merge_commit(EPIC, commit, base, "Say hello")
    assert manager.show("log", "-1", "--format=%P", merged) == f"{base} {commit}"
    assert manager.show("rev-parse", f"{merged}^{{tree}}") == manager.show("rev-parse", f"{commit}^{{tree}}")
    assert manager.show("log", "-1", "--format=%s", merged) == "Say hello"
    assert manager.tip(EPIC) == commit


@pytest.mark.rule("R9.1-3")
def test_only_the_swarms_branches_go(manager: Manager, project: Project):
    before = project.git("for-each-ref")
    base = project.git("rev-parse", "main")
    others = manager.build(8, {"c.txt": "c\n"}, epic=OTHER_EPIC)
    commit = manager.build(3, {"b.txt": "b\n"})
    manager.keep_reviewed(3, "dev_lead", commit)
    manager.keep_reviewed(EPIC, "qa_lead", commit)
    for finding, epic in ((FINDING, EPIC), (10, OTHER_EPIC)):
        manager.follow.solved(epic, finding, base, 8, "Pam", "Both", manager.tree(epic))
        manager.central.keep(epic, base)
    assert manager.follow.known() == [EPIC, OTHER_EPIC]
    for _ in range(2):  # the second time as after a crash
        manager.follow.end(EPIC, tasks=(3,))
    left = manager.show("for-each-ref", "--format=%(refname)").split()
    assert left == [
        "refs/heads/swarm/epic-2",
        "refs/heads/swarm/task-8",
        "refs/remotes/origin/main",
        f"refs/swarm/kept/2/{base}",
        "refs/swarm/solved/10",
        "refs/tags/v1",
    ]
    assert manager.epics() == manager.follow.known() == [OTHER_EPIC]
    assert manager.show("rev-parse", "swarm/task-8") == others
    assert project.git("for-each-ref") == before


def test_a_repository_inside_doesnt_stop_the_end(manager: Manager):
    nest(manager.prepare(EPIC, 3).path / "copy")
    manager.follow.end(EPIC, tasks=(3,))
    assert manager.branches() == []
