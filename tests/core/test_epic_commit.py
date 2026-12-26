"""The commit an epic stands at: what is reviewed is that one, and how `main` comes into it."""

import pytest

from swarm_cafe.core.handin import NotAllowed
from swarm_cafe.core.inputs import (
    CiResult,
    ConflictSolved,
    Interrupted,
    MainBroughtIn,
    MainMoved,
    MergeResult,
    Plan,
    Problem,
    ProtectedChanged,
    Review,
    TakeWork,
    TaskPlan,
)
from tests.support.running import Running
from tests.support.world import DEV, MAIN, PM, QA, SHA, World, contents

CART, RULES = "src/cart.py", "docs/design/cart.md"


def refused(running: Running, reason: str, kind: type, ticket: int, **values: object) -> None:
    before = contents(running.store)
    with pytest.raises(NotAllowed, match=reason):
        running.hand(kind, ticket, **values)
    assert contents(running.store) == before


def built(running: Running) -> int:
    """An epic whose stories are all built, so that `main` can come in."""
    world = World()
    epic = world.epic()
    world.task(world.story(epic, "product_review"), "done")
    running.save(world)
    return epic


def in_review(running: Running, state: str = "product_review") -> int:
    world = World()
    epic = world.epic(state)
    world.task(world.story(epic, "product_review" if state == "product_review" else "done"), "done")
    running.save(world)
    return epic


def acts(running: Running, ticket: int) -> str | None:
    return {there.ticket: there.role for there in running.core.waiting()}[ticket]


def conflict(running: Running, epic: int, *files: str) -> int:
    """`main` doesn't fit, in these files. Gives back the number of the finding."""
    protected = tuple(file for file in files if file.startswith("docs/"))
    running.hand(MainBroughtIn, epic, ok=False, base="m2", conflicts=files, protected=protected)
    assert running.run() == []
    (finding,) = running.facts(epic).findings
    return finding.id


# ---- the commit -----------------------------------------------------------------------------------------------------


def test_a_review_of_an_older_commit_is_refused(running: Running):
    epic = built(running)
    assert running.core.epic_commit(epic) is None
    running.hand(MainBroughtIn, epic, ok=True, base=MAIN, sha="e1")
    assert running.names() == [(epic, "built")]
    assert running.core.epic_commit(epic) == "e1"
    refused(running, "e0 isn't the commit of epic 1, which is e1", Review, epic, role=PM, sha="e0")
    running.hand(Review, epic, role=PM, sha="e1")


def test_a_merged_task_moves_the_epics_commit(running: Running):
    world = World()
    epic = world.epic()
    task = world.task(world.story(epic), "release")
    running.save(world)
    running.hand(MergeResult, task, role="swarm", ok=True, sha=SHA, merged="e1")
    assert running.core.epic_commit(epic) == "e1"
    running.run()
    running.hand(MainBroughtIn, epic, ok=True, base=MAIN, sha="e2")
    assert running.core.epic_commit(epic) == "e2"


def test_ci_says_the_epics_commit(running: Running):
    world = World()
    epic = world.epic("ci", turn=True)
    running.save(world)
    running.hand(CiResult, epic, ok=True, sha="e1", base=MAIN)  # with the main that CI brought in
    assert running.core.epic_commit(epic) == "e1"
    running.hand(CiResult, epic, ok=True, sha="e2", base=MAIN, small_fixes=("An import was missing",))
    assert running.core.epic_commit(epic) == "e2"


def test_problems_in_ci_say_the_epics_commit(running: Running):
    world = World()
    epic = world.epic("ci", turn=True)
    running.save(world)
    running.hand(CiResult, epic, ok=False, sha="e1", base=MAIN, findings=(Problem("wrong", "here", "so"),))
    assert running.core.epic_commit(epic) == "e1"


@pytest.mark.parametrize("fixes", [(), ("An import was missing",)])
def test_a_late_ci_result_only_says_it_with_a_fix(running: Running, fixes: tuple[str, ...]):
    world = World()
    epic = world.epic("ci", turn=True)
    running.save(world)
    work = running.hand(TakeWork, epic, role="ci_agent", employee="Cy")
    running.hand(Interrupted, epic, role="ci_agent", work=work, reason="stopped", text="stopped")
    running.hand(CiResult, epic, role="ci_agent", work=work, ok=True, sha="e1", base=MAIN, small_fixes=fixes)
    assert running.core.epic_commit(epic) == ("e1" if fixes else None)


def test_protected_changes_move_the_epics_commit(running: Running):
    epic = in_review(running)
    work = running.hand(TakeWork, epic, role=PM, employee="Pia")
    running.hand(ProtectedChanged, epic, work=work, sha="e2", files=(RULES,), check_failed="R1 has no test")
    assert running.core.epic_commit(epic) == "e2"
    assert running.core.work(epic) is not None  # it goes on
    refused(running, "isn't the commit of epic", Review, epic, role=PM, sha=SHA)
    running.hand(Review, epic, role=PM, sha="e2")
    refused(running, "has ended", ProtectedChanged, epic, work=work, sha="e3", files=(RULES,))


def test_protected_files_only_change_where_stories_do(running: Running):
    epic = in_review(running, "code_review")
    work = running.hand(TakeWork, epic, role=DEV, employee="Lea")
    refused(running, "doesn't belong there", ProtectedChanged, epic, work=work, sha="e2", files=(RULES,))
    refused(running, "no work 999", ProtectedChanged, epic, work=999, sha="e2", files=(RULES,))


# ---- main comes in --------------------------------------------------------------------------------------------------


def test_main_that_came_in_says_the_commit(running: Running):
    epic = built(running)
    refused(running, "which commit the epic is", MainBroughtIn, epic, ok=True, base=MAIN)
    both = {"conflicts": (CART,), "sha": "e1"}
    refused(running, "no conflict when it came in", MainBroughtIn, epic, ok=True, base=MAIN, **both)
    refused(running, "only runs once main is in", MainBroughtIn, epic, ok=False, base=MAIN, check_failed="red")
    refused(running, "is among the conflicts", MainBroughtIn, epic, ok=False, base=MAIN, protected=(RULES,))


def test_check_that_fails_with_main_is_a_finding_and_no_conflict(running: Running):
    epic = built(running)
    running.hand(MainMoved, sha="m2")
    running.hand(MainBroughtIn, epic, ok=True, base="m2", sha="e1", check_failed="test_cart is red")
    assert running.run() == []
    assert running.core.epic_commit(epic) == "e1"  # the next coder has the code that fails
    ((what, place, fix, conflicts),) = running.all("SELECT what, place, fix, conflicts FROM finding")
    assert what.startswith("Check fails with the latest main") and "test_cart is red" in what
    assert (place, fix, conflicts) == ("main at m2", "Make check pass again", "[]")
    assert acts(running, epic) == DEV


def test_a_conflict_that_nobody_protects_is_for_the_dev_lead(running: Running):
    epic = built(running)
    finding = conflict(running, epic, CART)
    assert running.all("SELECT conflicts, protected FROM finding") == [(f'["{CART}"]', "[]")]
    assert acts(running, epic) == DEV
    refused(running, "no conflict", ConflictSolved, epic, finding=finding, solution="s1", main_is_in=False)


def test_protected_conflicts_go_to_the_product_manager_first(running: Running):
    epic = built(running)
    finding = conflict(running, epic, CART, RULES)
    assert acts(running, epic) == PM
    follow_up = (TaskPlan("Bring main in", "", fixes=(finding,)),)
    refused(running, "for the dev_lead", Plan, epic, tasks=follow_up)
    refused(running, "for the dev_lead", TakeWork, epic, role=DEV, employee="Lea")
    running.hand(TakeWork, epic, role=PM, employee="Pia")
    refused(running, "no conflict 99", ConflictSolved, epic, finding=99, solution="s1", main_is_in=False)
    running.hand(ConflictSolved, epic, finding=finding, solution="s1", main_is_in=False)
    assert running.all("SELECT solution, settled FROM finding") == [("s1", None)]
    assert running.core.work(epic) is None and running.run() == []
    assert acts(running, epic) == DEV
    running.hand(Plan, epic, tasks=follow_up)
    assert running.facts(epic).findings == ()


def test_when_only_protected_files_conflict_nobody_else_acts(running: Running):
    epic = built(running)
    running.hand(MainMoved, sha="m2")
    finding = conflict(running, epic, RULES)
    running.hand(ConflictSolved, epic, finding=finding, solution="s1", main_is_in=True)
    assert running.names() == [(epic, "built")]
    assert running.state(epic) == "product_review"
    assert running.all("SELECT solution, settled FROM finding") == [("s1", "solved")]
    assert running.core.epic_commit(epic) == "s1"


def test_main_is_not_in_while_other_files_conflict_too(running: Running):
    epic = built(running)
    finding = conflict(running, epic, CART, RULES)
    solved = {"finding": finding, "solution": "s1", "main_is_in": True}
    refused(running, f"these don't fit either: {CART}", ConflictSolved, epic, **solved)


def test_check_that_fails_with_the_solution_is_a_finding_and_no_conflict(running: Running):
    epic = built(running)
    running.hand(MainMoved, sha="m2")
    finding = conflict(running, epic, RULES)
    solved = {"finding": finding, "solution": "s1", "check_failed": "test_cart is red"}
    refused(running, "only runs once main is in", ConflictSolved, epic, **solved, main_is_in=False)
    running.hand(ConflictSolved, epic, **solved, main_is_in=True)
    assert running.run() == []
    assert running.core.epic_commit(epic) == "s1"  # the next coder has the code that fails
    assert running.all("SELECT ok, base, output FROM result WHERE sha = 's1'") == [(1, "m2", "test_cart is red")]
    old, (what, *others) = running.all("SELECT what, place, fix, conflicts, protected, settled FROM finding")
    assert old[-1] == "solved"
    assert what.startswith("Check fails with the latest main") and "test_cart is red" in what
    assert others == ["main at m2", "Make check pass again", "[]", "[]", None]
    assert acts(running, epic) == DEV


def test_main_that_moved_meanwhile_comes_in_once_more(running: Running):
    epic = built(running)
    finding = conflict(running, epic, RULES)
    running.hand(MainMoved, sha="m3")
    running.hand(ConflictSolved, epic, finding=finding, solution="s1", main_is_in=True)
    assert running.run() == []
    assert acts(running, epic) == "swarm"


def test_main_only_comes_in_with_a_solution_once_everything_is_built(running: Running):
    epic = built(running)
    finding = conflict(running, epic, RULES)
    running.change("INSERT INTO event (at) VALUES ('2026-01-01T00:00:00+00:00')")
    query = "INSERT INTO finding (event, ticket, what, place, fix) SELECT max(id), ?, 'w', 'h', 's' FROM event"
    running.change(query, epic)
    refused(running, "once everything is built", ConflictSolved, epic, finding=finding, solution="s1", main_is_in=True)


def test_a_conflict_in_ci_goes_the_same_way(running: Running):
    world = World()
    epic = world.epic("ci", turn=True)
    running.save(world)
    problem = Problem("There is a conflict with main", "main at m2", "Bring main in", None, False, (RULES,), (RULES,))
    running.hand(CiResult, epic, role="swarm", ok=False, sha=SHA, base="m2", findings=(problem,))
    assert running.names() == [(epic, "ci-failed")]
    assert acts(running, epic) == PM


def test_a_reviewer_finds_no_conflict(running: Running):
    epic = in_review(running)
    problem = Problem("wrong", "here", "so", conflicts=(CART,))
    refused(running, "only bringing main in", Review, epic, role=PM, sha=SHA, findings=(problem,))


# ---- what is shown --------------------------------------------------------------------------------------------------


def test_a_review_shows_the_commit_it_was_made_on(running: Running):
    epic = in_review(running, "code_review")
    running.hand(Review, epic, role=DEV, sha="e1")
    running.run()
    running.hand(Review, epic, role=QA, sha="e1")
    shown = running.core.shown(epic)
    assert shown is not None
    assert [(review.role, review.sha) for review in shown.reviews][-2:] == [(DEV, "e1"), (QA, "e1")]
    assert (shown.reviewed[DEV], shown.reviewed[QA]) == ("e1", "e1")
