"""One test for each assumption the database protects: data that breaks it, and the nearest change that's right."""

import re
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from checks import document, rules
from swarm_cafe.store.db import SCHEMA, Refused, Store
from tests.support.world import (
    DEV,
    MAIN,
    PM,
    SHA,
    WORKFLOW,
    World,
    agree,
    ask,
    begin_step,
    contents,
    create,
    create_in,
    defined_moves,
    end_step,
    event,
    finding,
    insert,
    move,
    passes,
    question,
    result,
    take,
    version,
)


@pytest.fixture
def store(tmp_path: Path) -> Generator[Store]:
    with Store.open(tmp_path / "swarm.db") as store:
        store.allow(defined_moves())
        yield store


@contextmanager
def refused(store: Store, name: str) -> Generator[sqlite3.Connection]:
    before = contents(store)
    with pytest.raises(Refused) as error, store.transaction() as con:
        yield con
    assert error.value.assumption == name
    assert contents(store) == before


def state(store: Store, ticket: int) -> str:
    with store.transaction() as con:
        return con.execute("SELECT state FROM ticket WHERE id = ?", (ticket,)).fetchone()[0]


# ---- a single row, and at most one ----------------------------------------------------------------------------------


def test_BlockedKnowsTheWayBack_is_refused(store: Store):
    world = World()
    task = world.task(world.story(world.epic()), "in_progress")
    world.save(store)
    with refused(store, "BlockedKnowsTheWayBack") as con:
        take(con, task, "ask", "blocked", question=question(con, task))
    with store.transaction() as con:
        ask(con, task)
    with refused(store, "BlockedKnowsTheWayBack") as con:  # and it only goes back to there
        take(con, task, "answered", "code_review")
    with store.transaction() as con:
        take(con, task, "answered", "in_progress")


def test_BlockedKnowsTheWayBack_is_the_state_it_really_left(store: Store):
    world = World()
    story = world.story(world.epic())
    task, waiting = world.task(story, "qa_review"), world.task(story)
    world.save(store)
    with refused(store, "BlockedKnowsTheWayBack") as con:
        take(con, waiting, "ask", "blocked", came_from="in_progress", question=question(con, waiting))
    with refused(store, "BlockedKnowsTheWayBack") as con:  # findings for the dev lead lead back to In Progress
        take(con, task, "qa-findings-to-lead", "blocked", came_from="qa_review", question=question(con, task))
    with store.transaction() as con:
        con.execute("DELETE FROM passed WHERE ticket = ?", (task,))
        take(con, task, "qa-findings-to-lead", "blocked", came_from="in_progress", question=question(con, task))


@pytest.mark.rule("R6.4-1")
def test_OneTaskPerWorktree_is_refused(store: Store):
    world = World()
    story = world.story(world.epic())
    first, second = world.task(story, "in_progress"), world.task(story)
    world.save(store)
    with refused(store, "OneTaskPerWorktree") as con:
        take(con, second, "take", "in_progress")
    with store.transaction() as con:
        ask(con, first)
        take(con, second, "take", "in_progress")


def test_OneEpicAtATime_is_refused(store: Store):
    world = World()
    first, second = world.epic("ci", turn=True), world.epic("ci")
    world.save(store)
    with refused(store, "OneEpicAtATime") as con:
        con.execute("UPDATE ticket SET turn = 1 WHERE id = ?", (second,))
    with refused(store, "OneEpicAtATime") as con:  # Release needs the turn
        passes(con, second, "ci")
        take(con, second, "ci-passed", "release")
    with refused(store, "OneEpicAtATime") as con:  # and In Progress gives it up
        con.execute("DELETE FROM passed WHERE ticket = ?", (first,))
        take(con, first, "ci-failed", "in_progress")
    with store.transaction() as con:
        con.execute("UPDATE ticket SET turn = 0 WHERE id = ?", (first,))
        con.execute("UPDATE ticket SET turn = 1 WHERE id = ?", (second,))
        passes(con, second, "ci")
        take(con, second, "ci-passed", "release")


def test_OneAgentAtATime_is_refused(store: Store):
    world = World()
    task = world.task(world.story(world.epic()), "in_progress")
    world.save(store)

    def work(con: sqlite3.Connection, employee: str) -> int:
        visit = con.execute("SELECT visit FROM ticket WHERE id = ?", (task,)).fetchone()[0]
        started = event(con)
        insert(con, "work", id=started, ticket=task, visit=visit, role="coder", employee=employee)
        return started

    with store.transaction() as con:
        first = work(con, "Ada")
    with refused(store, "OneAgentAtATime") as con:
        work(con, "Bob")
    with store.transaction() as con:
        con.execute("UPDATE work SET ended = ? WHERE id = ?", (event(con), first))
        work(con, "Bob")


# ---- moves ----------------------------------------------------------------------------------------------------------


def test_FinalStaysFinal_is_refused(store: Store):
    world = World()
    story = world.story(world.epic())
    done, open_ = world.task(story, "done"), world.task(story)
    world.save(store)
    with refused(store, "FinalStaysFinal") as con:
        con.execute("DELETE FROM passed WHERE ticket = ?", (done,))
        take(con, done, "take", "in_progress")
    with store.transaction() as con:
        take(con, open_, "take", "in_progress")


def test_EpicReleaseIsUndisturbed_is_refused(store: Store):
    world = World()
    epic = world.epic("release")
    world.save(store)
    with refused(store, "EpicReleaseIsUndisturbed") as con:
        take(con, epic, "cancel", "cancelled", turn=0)
    with store.transaction() as con:
        con.execute("DELETE FROM passed WHERE ticket = ? AND who = 'ci'", (epic,))
        take(con, epic, "main-moved", "ci")


def test_TaskReleaseIsUndisturbed_is_refused(store: Store):
    world = World()
    task = world.task(world.story(world.epic()), "release")
    world.save(store)
    with refused(store, "TaskReleaseIsUndisturbed") as con:
        take(con, task, "cancel", "cancelled")
    with store.transaction() as con:
        con.execute("DELETE FROM passed WHERE ticket = ?", (task,))
        take(con, task, "merge-failed", "in_progress")


# ---- several tickets ------------------------------------------------------------------------------------------------


def test_CancelledIsClosed_is_refused(store: Store):
    world = World()
    story = world.story(world.epic())
    task = world.task(story)
    world.save(store)
    with refused(store, "CancelledIsClosed") as con:
        take(con, story, "cancel", "cancelled")
    with store.transaction() as con:
        step = begin_step(con)
        move(con, step, story, "cancel", "cancelled")
        move(con, step, task, "cancel", "cancelled")
        end_step(con, step, story, "cancel")


def test_EpicNotStarted_is_refused(store: Store):
    world = World()
    epic = world.epic("ready")
    story = world.story(epic, "ready")
    world.save(store)
    with refused(store, "EpicNotStarted") as con:
        take(con, story, "started", "in_progress")
    with refused(store, "EpicNotStarted") as con:
        create(con, "task", epic)
    with store.transaction() as con:
        take(con, epic, "started", "in_progress")
        take(con, story, "started", "in_progress")


def test_NothingOpenInReview_is_refused(store: Store):
    world = World()
    epic = world.epic()
    follow_up = world.task(epic)
    world.save(store)
    with refused(store, "NothingOpenInReview") as con:
        take(con, epic, "built", "product_review")
    with store.transaction() as con:
        take(con, follow_up, "cancel", "cancelled")
        take(con, epic, "built", "product_review")


def test_StoriesBuiltForReview_is_refused(store: Store):
    world = World()
    epic = world.epic()
    story = world.story(epic)
    world.save(store)
    with refused(store, "StoriesBuiltForReview") as con:
        take(con, epic, "built", "product_review")
    with store.transaction() as con:
        take(con, story, "cancel", "cancelled")
        take(con, epic, "built", "product_review")


def test_StoriesSettledAfterReview_is_refused(store: Store):
    world = World()
    epic = world.epic("product_review")
    story = world.story(epic, "product_review")
    world.task(story, "done")
    world.save(store)
    with refused(store, "StoriesSettledAfterReview") as con:
        passes(con, epic, PM)
        take(con, epic, "product-approved", "code_review")
    with store.transaction() as con:
        passes(con, epic, PM)
        take(con, story, "product-approved", "done")
        take(con, epic, "product-approved", "code_review")


@pytest.mark.parametrize("fixed", ["open", "cancelled", "done", "accepted"])
def test_StoriesSettledAfterReview_counts_findings(store: Store, fixed: str):
    world = World()
    epic = world.epic("product_review")
    world.finding(epic, [world.task(epic, fixed)] if fixed in {"cancelled", "done"} else [])
    world.save(store)

    def approve(con: sqlite3.Connection) -> None:
        if fixed == "accepted":
            con.execute("UPDATE finding SET settled = 'accepted', settled_by = ?", (event(con),))
        passes(con, epic, PM)
        take(con, epic, "product-approved", "code_review")

    if fixed in {"open", "cancelled"}:
        with refused(store, "StoriesSettledAfterReview") as con:
            approve(con)
    else:
        with store.transaction() as con:
            approve(con)


def test_a_finding_can_be_settled_by_a_task_that_is_done(store: Store):
    world = World()
    epic, other = world.epic("product_review"), world.epic()
    done, cancelled, elsewhere = world.task(epic, "done"), world.task(epic, "cancelled"), world.task(other, "done")
    building = world.task(other)
    world.finding(epic)
    world.save(store)

    def settle(con: sqlite3.Connection, task: int | None, how: str = "covered") -> None:
        values = (how, task, event(con))
        con.execute("UPDATE finding SET settled = ?, covered_by = ?, settled_by = ?", values)

    for task in (cancelled, elsewhere, building):
        with refused(store, "finding-is-covered-by-a-done-task") as con:
            settle(con, task)
    for how, task in (("covered", None), ("accepted", done)):  # it names the task, and nothing else does
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"), store.transaction() as con:
            settle(con, task, how)
    with store.transaction() as con:
        settle(con, done)
        passes(con, epic, PM)
        take(con, epic, "product-approved", "code_review")


def test_only_protected_files_are_solved_and_only_once(store: Store):
    world = World()
    epic = world.epic()
    world.save(store)
    with store.transaction() as con:
        came_in = result(con, epic, "main_in", ok=0, base=MAIN)
        plain = finding(con, epic, came_in, conflicts='["a"]')
        guarded = finding(con, epic, came_in, conflicts='["a", "b"]', protected='["b"]')
    solve = "UPDATE finding SET solution = ? WHERE id = ?"
    settle = "UPDATE finding SET settled = 'solved', settled_by = event WHERE id = ?"
    with pytest.raises(sqlite3.IntegrityError, match="protected"), store.transaction() as con:
        con.execute(solve, ("s1", plain))
    with pytest.raises(sqlite3.IntegrityError, match="solution"), store.transaction() as con:
        con.execute(settle, (guarded,))
    with store.transaction() as con:
        con.execute(solve, ("s1", guarded))
        con.execute(settle, (guarded,))
    with refused(store, "what-was-handed-in-stays") as con:
        con.execute(solve, ("s2", guarded))
    for column in ("conflicts", "protected"):
        with refused(store, "what-was-handed-in-stays") as con:
            con.execute(f"UPDATE finding SET {column} = '[]' WHERE id = ?", (guarded,))


def test_main_that_came_in_has_a_commit(store: Store):
    world = World()
    epic = world.epic()
    world.save(store)
    with pytest.raises(sqlite3.IntegrityError), store.transaction() as con:
        result(con, epic, "main_in", ok=1, base=MAIN)
    with store.transaction() as con:
        result(con, epic, "main_in", ok=1, base=MAIN, sha=SHA)


def test_a_question_is_passed_on_and_never_comes_back(store: Store):
    world = World()
    task = world.task(world.story(world.epic()), "blocked", came_from="in_progress")
    world.save(store)
    with store.transaction() as con:
        asked = con.execute("SELECT question FROM ticket WHERE id = ?", (task,)).fetchone()[0]

    def pass_on(con: sqlite3.Connection, by: str, to: str, question: int = asked) -> None:
        insert(con, "passed_on", id=event(con), question=question, by_role=by, to_role=to, text="Not mine")

    with refused(store, "only-a-question-is-passed-on") as con:
        pass_on(con, DEV, PM, result(con, task, "failure", text="No connection"))
    with store.transaction() as con:
        pass_on(con, "owner", DEV)
        pass_on(con, DEV, PM)
    with refused(store, "a-question-never-comes-back") as con:
        pass_on(con, PM, DEV)
    with store.transaction() as con:
        pass_on(con, PM, "owner")  # but you can always be asked
        pass_on(con, "owner", DEV)  # and ask anybody
        pass_on(con, DEV, "owner")


def test_what_was_noted_or_seen_stays(store: Store):
    world = World()
    epic = world.epic("product_review")
    task = world.task(world.story(world.epic()), "blocked", came_from="in_progress")
    world.save(store)
    with store.transaction() as con:
        asked = con.execute("SELECT question FROM ticket WHERE id = ?", (task,)).fetchone()[0]
        visit = con.execute("SELECT visit FROM ticket WHERE id = ?", (epic,)).fetchone()[0]
        work = event(con)
        insert(con, "work", id=work, ticket=epic, visit=visit, role=PM, employee="Pia")
        insert(con, "protected_change", id=event(con), ticket=epic, work=work, sha=SHA, files='["a"]')
        insert(con, "passed_on", id=event(con), question=asked, by_role=DEV, to_role=PM, text="Not mine")
        insert(con, "note", id=event(con), ticket=epic, role=PM, text="It's slow")
        insert(con, "project_folder", id=event(con), files='["a"]')
    for table in ("protected_change", "passed_on", "note", "project_folder"):
        for change in (f"DELETE FROM {table}", f"UPDATE {table} SET id = id"):
            with refused(store, "what-was-handed-in-stays") as con:
                con.execute(change)


def test_what_is_noted_passed_on_or_changed_says_what(store: Store):
    world = World()
    epic = world.epic("product_review")
    task = world.task(world.story(world.epic()), "blocked", came_from="in_progress")
    world.save(store)
    with store.transaction() as con:
        asked = con.execute("SELECT question FROM ticket WHERE id = ?", (task,)).fetchone()[0]
        visit = con.execute("SELECT visit FROM ticket WHERE id = ?", (epic,)).fetchone()[0]
        work = event(con)
        insert(con, "work", id=work, ticket=epic, visit=visit, role=PM, employee="Pia")
    note = {"ticket": epic, "role": PM, "text": "It's slow"}
    passed = {"question": asked, "by_role": DEV, "to_role": PM, "text": "Not mine"}
    changed = {"ticket": epic, "work": work, "sha": SHA, "files": '["a"]'}
    for table, right, wrong, check in (
        ("note", note, {"text": ""}, "text <> ''"),
        ("passed_on", passed, {"text": ""}, "text <> ''"),
        ("passed_on", passed, {"to_role": DEV}, "by_role <> to_role"),
        ("protected_change", changed, {"files": "[]"}, "files <> '[]'"),
    ):
        with pytest.raises(sqlite3.IntegrityError, match=re.escape(check)), store.transaction() as con:
            insert(con, table, id=event(con), **right | wrong)
    with store.transaction() as con:
        for table, right in (("note", note), ("passed_on", passed), ("protected_change", changed)):
            insert(con, table, id=event(con), **right)


def test_a_finding_that_comes_in_settled_is_checked_too(store: Store):
    world = World()
    epic, other = world.epic("product_review"), world.epic()
    done, cancelled, elsewhere = world.task(epic, "done"), world.task(epic, "cancelled"), world.task(other, "done")
    building = world.task(other)
    world.save(store)

    def settled(con: sqlite3.Connection, task: int) -> None:
        now = event(con)
        con.execute(
            """INSERT INTO finding (event, ticket, what, place, fix, settled, covered_by, settled_by)
              VALUES (?, ?, 'wrong', 'here', 'so', 'covered', ?, ?)""",
            (now, epic, task, now),
        )

    for task in (cancelled, elsewhere, building):
        with refused(store, "finding-is-covered-by-a-done-task") as con:
            settled(con, task)
    with store.transaction() as con:
        settled(con, done)


def test_StoryNotStarted_is_refused(store: Store):
    world = World()
    story = world.story(world.epic(), "ready")
    world.save(store)
    with refused(store, "StoryNotStarted") as con:
        create(con, "task", story, covers=[1])
    with store.transaction() as con:
        take(con, story, "started", "in_progress")
        create(con, "task", story, covers=[1])


def test_StoryBuildsInItsEpic_is_refused(store: Store):
    world = World()
    epic = world.epic("product_review")
    story = world.story(epic, "product_review")
    world.task(story, "done")
    world.save(store)
    with refused(store, "StoryBuildsInItsEpic") as con:
        take(con, story, "product-findings", "in_progress")
    with store.transaction() as con:
        take(con, epic, "product-findings", "in_progress")
        take(con, story, "product-findings", "in_progress")


def test_StoryBuiltIsClosed_is_refused(store: Store):
    world = World()
    story = world.story(world.epic())
    world.task(story, "done")
    task = world.task(story)
    world.save(store)
    with refused(store, "StoryBuiltIsClosed") as con:
        take(con, story, "built", "product_review")
    with store.transaction() as con:
        take(con, task, "cancel", "cancelled")
        take(con, story, "built", "product_review")


def test_TaskBuildsInItsStory_is_refused(store: Store):
    world = World()
    epic = world.epic()
    built, building = world.story(epic, "product_review"), world.story(epic)
    world.task(built, "done")
    world.save(store)
    with refused(store, "TaskBuildsInItsStory") as con:
        create(con, "task", built, covers=[1])
    with store.transaction() as con:
        create(con, "task", building, covers=[1])


def test_DependencyIsMerged_is_refused(store: Store):
    world = World()
    story = world.story(world.epic())
    first = world.task(story)
    second = world.task(story, builds_on=[first])
    world.save(store)
    with refused(store, "DependencyIsMerged") as con:
        take(con, second, "take", "in_progress")
    with store.transaction() as con:
        take(con, first, "take", "in_progress")


def test_a_task_can_be_taken_once_what_it_builds_on_is_done(store: Store):
    world = World()
    story = world.story(world.epic())
    first = world.task(story, "done")
    second = world.task(story, builds_on=[first])
    world.save(store)
    with store.transaction() as con:
        take(con, second, "take", "in_progress")
    assert state(store, second) == "in_progress"


@pytest.mark.rule("R7.1-3")
def test_EpicReviewedInOrder_is_refused(store: Store):
    world = World()
    epic = world.epic("code_review")
    world.save(store)
    with refused(store, "EpicReviewedInOrder") as con:
        take(con, epic, "code-approved", "qa_review")
    with store.transaction() as con:
        passes(con, epic, DEV)
        take(con, epic, "code-approved", "qa_review")


def test_TaskReviewedInOrder_is_refused(store: Store):
    world = World()
    task = world.task(world.story(world.epic()), "code_review")
    world.save(store)
    with refused(store, "TaskReviewedInOrder") as con:
        take(con, task, "code-approved", "qa_review")
    with store.transaction() as con:
        passes(con, task, DEV)
        take(con, task, "code-approved", "qa_review")


@pytest.mark.rule("R6.5-2")
def test_TaskReviewedInOrder_includes_CI_where_it_is_required(store: Store):
    world = World()
    task = world.task(world.story(world.epic()), "ci", requires_ci=True)
    world.save(store)
    with refused(store, "TaskReviewedInOrder") as con:
        take(con, task, "ci-passed", "release")
    with store.transaction() as con:
        passes(con, task, "ci")
        take(con, task, "ci-passed", "release")


@pytest.mark.rule("R7.4-3")
def test_OldApprovalsAreGone_is_refused(store: Store):
    world = World()
    epic = world.epic("code_review")
    world.save(store)
    with refused(store, "OldApprovalsAreGone") as con:
        take(con, epic, "code-findings", "in_progress")
    with store.transaction() as con:
        con.execute("DELETE FROM passed WHERE ticket = ?", (epic,))
        take(con, epic, "code-findings", "in_progress")


@pytest.mark.rule("R7.4-4")
def test_ManualNeedsApproval_is_refused(store: Store):
    world = World()
    epic = world.epic("release", approval="owner")
    world.save(store)
    with refused(store, "ManualNeedsApproval") as con:
        result(con, epic, "merge", ok=1, sha=SHA, base=MAIN)
        take(con, epic, "merged", "done", turn=0)
    with store.transaction() as con:
        passes(con, epic, "approval")
        result(con, epic, "merge", ok=1, sha=SHA, base=MAIN)
        take(con, epic, "merged", "done", turn=0)


def test_PlanCoversTheStory_is_refused(store: Store):
    world = World()
    story = world.story(world.epic(), rules=2)
    task = world.task(story, covers=[1])
    world.save(store)
    with refused(store, "PlanCoversTheStory") as con:
        take(con, task, "take", "in_progress")
    with store.transaction() as con:
        create(con, "task", story, covers=[2])
        take(con, task, "take", "in_progress")


def test_EveryRuleHasATest_is_refused(store: Store):
    world = World()
    story = world.story(world.epic(), rules=2)
    task = world.task(story, "done", tested=False)
    world.save(store)

    def tested(con: sqlite3.Connection, *rules: int) -> None:
        commit = result(con, task, "commit", sha=SHA, branch="task")
        for rule in rules:
            insert(con, "rule_test", result=commit, story=story, rule=rule, test=f"test_{rule}")

    with refused(store, "EveryRuleHasATest") as con:
        tested(con, 1)
        take(con, story, "built", "product_review")
    with store.transaction() as con:
        tested(con, 1, 2)
        take(con, story, "built", "product_review")


def test_EveryRuleHasATest_waits_for_a_rule_that_came_in_the_review(store: Store):
    world = World()
    epic = world.epic("product_review")
    story = world.story(epic, "product_review")
    world.task(story, "done")
    world.save(store)
    with store.transaction() as con:
        agree(con, story, version(con, story, rules=[1, 2]))
        take(con, epic, "product-findings", "in_progress")
        take(con, story, "product-findings", "in_progress")
    with refused(store, "EveryRuleHasATest") as con:
        take(con, story, "built", "product_review")


def test_EveryRuleHasATest_holds_back_a_story_that_got_a_rule_in_the_review(store: Store):
    world = World()
    story = world.story(world.epic("product_review"), "product_review")
    world.task(story, "done")
    world.save(store)
    with store.transaction() as con:
        agree(con, story, version(con, story, rules=[1, 2]))
    with refused(store, "EveryRuleHasATest") as con:
        take(con, story, "product-approved", "done")
    with store.transaction() as con:
        agree(con, story, version(con, story, rules=[1]))
        take(con, story, "product-approved", "done")


def test_YouAgreedToThisVersion_is_refused(store: Store):
    world = World()
    story = world.story(world.epic(), "ready", agreed=False)
    world.save(store)
    with refused(store, "YouAgreedToThisVersion") as con:
        take(con, story, "started", "in_progress")
    with store.transaction() as con:
        agree(con, story)
        take(con, story, "started", "in_progress")


def test_YouAgreedToThisVersion_needs_a_new_yes_for_a_new_version(store: Store):
    world = World()
    epic = world.epic("ready")
    world.save(store)
    with refused(store, "YouAgreedToThisVersion") as con:
        version(con, epic)
        take(con, epic, "started", "in_progress")
    with store.transaction() as con:
        agree(con, epic, version(con, epic))
        take(con, epic, "started", "in_progress")


@pytest.mark.rule("R4.4-6")
def test_EveryWaitHasAReason_is_refused(store: Store):
    world = World()
    task = world.task(world.story(world.epic()))
    world.save(store)
    nothing = {"waits_for": None, "waits_since": None}
    with refused(store, "EveryWaitHasAReason") as con:
        take(con, task, "take", "in_progress", **nothing)
    with refused(store, "EveryWaitHasAReason") as con:  # Blocked waits for a question
        take(con, task, "ask", "blocked", came_from="ready")
    with store.transaction() as con:  # or somebody is working on it
        step = begin_step(con)
        move(con, step, task, "take", "in_progress", **nothing)
        insert(con, "work", id=step, ticket=task, visit=step, role="coder", employee="Ada")
        end_step(con, step, task, "take")


# ---- content --------------------------------------------------------------------------------------------------------


def test_StoryChangesOnlyInReview_is_refused(store: Store):
    world = World()
    building, reviewed = world.epic(), world.epic("product_review")
    story, in_review = world.story(building), world.story(reviewed, "product_review")
    done = world.story(reviewed, "done")
    for built in (in_review, done):
        world.task(built, "done")
    world.save(store)
    for fixed in (building, story, done):
        with refused(store, "StoryChangesOnlyInReview") as con:
            version(con, fixed, rules=[1])
    with refused(store, "StoryChangesOnlyInReview") as con:  # a new story is a change too
        create(con, "story", building, rules=[1])
    with store.transaction() as con:
        version(con, in_review, rules=[1])


@pytest.mark.rule("R4.2-7")
def test_StoryChangesOnlyInReview_but_after_a_large_change_that_you_agreed_to(store: Store):
    world = World()
    epic = world.epic()
    building, done = world.story(epic), world.story(epic, "done")
    world.task(done, "done")
    world.save(store)
    with store.transaction() as con:
        there = event(con)
        insert(con, "change_request", id=there, epic=epic, author="Eve", text="Use a database", size="large")
    with refused(store, "StoryChangesOnlyInReview") as con:  # you haven't agreed to it
        version(con, done, rules=[1])
    with store.transaction() as con:
        con.execute("UPDATE change_request SET answered = ?", (event(con),))
        agree(con, done, version(con, done, rules=[1]))
        agree(con, epic, version(con, epic))
        create(con, "story", epic, rules=[1])
    with refused(store, "StoryChangesOnlyInReview") as con:  # what is being built has its plan
        version(con, building, rules=[1])


def test_you_are_only_asked_about_what_isnt_small(store: Store):
    world = World()
    epic = world.epic("ci")
    world.save(store)
    with store.transaction() as con:
        asked = question(con, epic, "owner")
        insert(con, "change_request", id=event(con), epic=epic, author="Eve", text="Rename it", size="small")
    declined, stories = "state = 'declined', size = 'large'", "state = 'stories', size = 'large'"
    for wrong in (f"question = {asked}", declined, stories):
        with pytest.raises((sqlite3.IntegrityError, Refused)), store.transaction() as con:
            con.execute(f"UPDATE change_request SET {wrong}")


def test_PlanIsFixed_is_refused(store: Store):
    world = World()
    story = world.story(world.epic())
    task = world.task(story, "in_progress")
    asks_owner = world.task(story, "blocked", came_from="in_progress", asked="owner")
    waiting = world.task(story)
    world.save(store)
    for fixed in (task, asks_owner, waiting):
        with refused(store, "PlanIsFixed") as con:
            version(con, fixed, covers=[1])
    with store.transaction() as con:
        ask(con, task)
        version(con, task, covers=[1])


def test_PlanIsFixed_looks_at_who_has_the_question_now(store: Store):
    world = World()
    story = world.story(world.epic())
    task = world.task(story, "blocked", came_from="in_progress", asked="owner")
    world.save(store)

    def pass_on(by: str, to: str) -> None:
        with store.transaction() as con:
            asked = con.execute("SELECT question FROM ticket WHERE id = ?", (task,)).fetchone()[0]
            insert(con, "passed_on", id=event(con), question=asked, by_role=by, to_role=to, text="Not mine")

    pass_on("owner", DEV)
    with store.transaction() as con:
        version(con, task, covers=[1])
    pass_on(DEV, PM)
    with refused(store, "PlanIsFixed") as con:
        version(con, task, covers=[1])


@pytest.mark.rule("R7.4-12")
def test_PlanIsFixed_during_a_release_until_you_have_a_say(store: Store):
    world = World()
    there = an_epic(world)
    values: dict[str, Any] = {"kind": "change", "repository": "web", "covers": []}
    task = world.task(there["epic"], "blocked", came_from="in_progress", **values)
    world.save(store)
    place = ("change", "web")

    def pass_on(by: str, to: str) -> None:
        with store.transaction() as con:
            asked = con.execute("SELECT question FROM ticket WHERE id = ?", (task,)).fetchone()[0]
            insert(con, "passed_on", id=event(con), question=asked, by_role=by, to_role=to, text="It needs more")

    with refused(store, "PlanIsFixed") as con:
        version(con, task, place=place)
    pass_on(DEV, "owner")
    pass_on("owner", DEV)
    for other in (("change", "api"), ("merge", "web"), ("work", "web")):
        with refused(store, "PlanIsFixed") as con:
            version(con, task, place=other)
    with store.transaction() as con:
        version(con, task, place=place)
    with refused(store, "PlanIsFixed") as con:  # you had a say about that one plan
        version(con, task, place=place)


def test_PlanIsFixed_from_the_step_that_creates_the_task(store: Store):
    world = World()
    epic = world.epic()
    world.save(store)
    with store.transaction() as con:
        bare = create(con, "task", epic, plan=False)
    with refused(store, "PlanIsFixed") as con:
        version(con, bare)
    with store.transaction() as con:
        create(con, "task", epic)


def test_PlanHasNoCycle_is_refused(store: Store):
    world = World()
    story = world.story(world.epic())
    first = world.task(story, "blocked", came_from="in_progress")
    second = world.task(story, builds_on=[first])
    third = world.task(story, builds_on=[second])
    other = world.task(story, "done")
    world.save(store)
    for circle in (first, second, third):
        with refused(store, "PlanHasNoCycle") as con:
            version(con, first, covers=[1], builds_on=[circle])
    with store.transaction() as con:
        version(con, first, covers=[1], builds_on=[other])


def test_MergedIsWhatPassed_is_refused(store: Store):
    world = World()
    story = world.story(world.epic())
    task = world.task(story, "release")
    world.save(store)
    with refused(store, "MergedIsWhatPassed") as con:
        result(con, task, "merge", ok=1, sha="another")
    with refused(store, "MergedIsWhatPassed") as con:  # nothing is done without its merge
        take(con, task, "merged", "done")
    with store.transaction() as con:
        result(con, task, "merge", ok=1, sha=SHA)
        take(con, task, "merged", "done")


def test_MergedOnLatestMain_is_refused(store: Store):
    world = World()
    epic = world.epic("release")
    world.save(store)
    with refused(store, "MergedOnLatestMain") as con:
        result(con, epic, "merge", ok=1, sha=SHA, base="m2")
    with store.transaction() as con:
        result(con, epic, "merge", ok=1, sha=SHA, base=MAIN)


def test_MergedOnLatestMain_also_counts_for_a_merge_of_another_visit(store: Store):
    world = World()
    epic = world.epic("release")
    world.save(store)
    with store.transaction() as con:  # it's only kept
        old = con.execute("SELECT min(id) FROM step").fetchone()[0]
        result(con, epic, "merge", visit=old, ok=1, sha=SHA, base="m2")
    with refused(store, "MergedOnLatestMain") as con:
        take(con, epic, "merged", "done", turn=0)
    with store.transaction() as con:
        result(con, epic, "merge", ok=1, sha=SHA, base=MAIN)
        take(con, epic, "merged", "done", turn=0)


@pytest.mark.rule("R7.4-2")
def test_MergedOnLatestMain_lets_main_move_in_the_moment_of_the_merge(store: Store):
    world = World()
    epic = world.epic("release")
    world.save(store)
    with refused(store, "MergedOnLatestMain") as con:
        result(con, epic, "merge", ok=1, sha=SHA, base="m2", other_main=0)
    with refused(store, "MergedIsWhatPassed") as con:  # it's still the commit that passed
        result(con, epic, "merge", ok=1, sha="another", base="m2", other_main=1)
    with store.transaction() as con:
        result(con, epic, "merge", ok=1, sha=SHA, base="m2", other_main=1)
        take(con, epic, "merged", "done", turn=0)


# ---- what somebody else does to a merge request ---------------------------------------------------------------------


def by_hand(con: sqlite3.Connection, epic: int, *below: int, known: bool = True) -> None:
    """Somebody else has merged the epic, and what is open below it is cancelled."""
    if known:
        insert(con, "merged_by_hand", id=event(con), epic=epic, who="Ben", sha="m2", passed_ci=0)
    step = begin_step(con)
    for ticket in below:
        move(con, step, ticket, "cancel", "cancelled")
    move(con, step, epic, "merged-by-hand", "done", turn=0)
    end_step(con, step, epic, "merged-by-hand")


def merged(con: sqlite3.Connection, epic: int, *below: int, name: str = "merged") -> None:
    """The same as the swarm's own merge would write it."""
    result(con, epic, "merge", ok=1, sha=SHA, base=MAIN)
    step = begin_step(con)
    for ticket in below:
        move(con, step, ticket, "cancel", "cancelled")
    move(con, step, epic, name, "done", turn=0)
    end_step(con, step, epic, name)


@pytest.mark.rule("R9.1-2")
def test_an_epic_is_only_merged_by_hand_when_somebody_did_it(store: Store):
    world = World()
    epic = world.epic()
    world.save(store)
    with refused(store, "somebody-merged-it") as con:
        by_hand(con, epic, known=False)
    with store.transaction() as con:
        by_hand(con, epic)
    with refused(store, "FinalStaysFinal") as con:
        take(con, epic, "ask", "blocked", came_from="done", question=question(con, epic))


@pytest.mark.parametrize(
    ("broken", "epic_has"),
    [
        ("EpicReviewedInOrder", {"passed": [PM, DEV]}),
        ("ManualNeedsApproval", {"approval": "owner"}),
        ("MergedOnLatestMain", {}),
        ("MergedIsWhatPassed", {}),
        ("StoriesSettledAfterReview", {}),
    ],
)
def test_what_somebody_else_merged_is_done_as_it_was(store: Store, broken: str, epic_has: dict[str, Any]):
    """From the state in which the swarm's own merge breaks this and nothing else."""
    world = World()
    epic = world.epic("release", **{key: value for key, value in epic_has.items() if key != "passed"})
    world.task(world.story(epic, "done"), "done")
    world.save(store)

    def breaks(con: sqlite3.Connection) -> None:
        match broken:
            case "EpicReviewedInOrder":
                con.execute("DELETE FROM passed WHERE ticket = ? AND who = 'qa_lead'", (epic,))
            case "StoriesSettledAfterReview":
                old = con.execute("SELECT min(id) FROM step").fetchone()[0]
                finding(con, epic, result(con, epic, "review", visit=old, role=PM, ok=0, sha=SHA, changed_tests="[]"))
            case "MergedIsWhatPassed":
                take(con, epic, "merged", "done", turn=0)
            case "MergedOnLatestMain":
                result(con, epic, "merge", ok=1, sha=SHA, base="m2")
            case _:
                pass

    with refused(store, broken) as con:
        breaks(con)
        merged(con, epic)
    with store.transaction() as con:
        if broken not in ("MergedIsWhatPassed", "MergedOnLatestMain"):  # there the swarm's own merge is what is wrong
            breaks(con)
        by_hand(con, epic)
    assert state(store, epic) == "done"


def test_an_epic_that_you_never_agreed_to_can_be_merged_by_hand(store: Store):
    world = World()
    epic = world.epic("backlog", agreed=False)
    story = world.story(epic, "backlog", agreed=False)
    world.save(store)
    with refused(store, "YouAgreedToThisVersion") as con:
        take(con, epic, "agreed", "ready")
        take(con, epic, "started", "in_progress")
    with store.transaction() as con:
        by_hand(con, epic, story)


@pytest.mark.rule("R4.8-1")
def test_what_is_open_below_an_epic_that_is_merged_by_hand_is_closed(store: Store):
    world = World()
    epic = world.epic()
    story = world.story(epic)
    task = world.task(story)
    world.save(store)
    with refused(store, "NothingOpenInReview") as con:
        by_hand(con, epic)
    with refused(store, "CancelledIsClosed") as con:
        by_hand(con, epic, story)
    with refused(store, "StoriesSettledAfterReview") as con:
        by_hand(con, epic, task)
    with store.transaction() as con:
        by_hand(con, epic, story, task)


def test_a_merge_of_a_task_is_finished_before_its_epic_is_merged_by_hand(store: Store):
    world = World()
    epic = world.epic()
    story = world.story(epic)
    task = world.task(story, "release")
    world.save(store)
    with refused(store, "TaskReleaseIsUndisturbed") as con:
        by_hand(con, epic, task, story)


def interfere(con: sqlite3.Connection, epic: int, came_from: str, **columns: Any) -> int:
    there = {"came_from": came_from, "question": question(con, epic, "owner"), "turn": 0} | columns
    con.execute("DELETE FROM passed WHERE ticket = ? AND who = 'ci'", (epic,))
    return take(con, epic, "interfered", "blocked", **there)


@pytest.mark.rule("R9.1-7")
def test_an_epic_that_somebody_interfered_with_goes_on_where_it_was(store: Store):
    world = World()
    epic = world.epic("qa_review")
    world.save(store)
    with refused(store, "BlockedKnowsTheWayBack") as con:
        interfere(con, epic, "ci")
    with store.transaction() as con:
        interfere(con, epic, "qa_review")
    with refused(store, "BlockedKnowsTheWayBack") as con:  # also when it was blocked already
        interfere(con, epic, "blocked")
    with refused(store, "BlockedKnowsTheWayBack") as con:
        interfere(con, epic, "ci")
    with store.transaction() as con:
        interfere(con, epic, "qa_review")
    with refused(store, "BlockedKnowsTheWayBack") as con:
        take(con, epic, "drop-wanted", "ci")
    with store.transaction() as con:
        take(con, epic, "drop-wanted", "qa_review")


@pytest.mark.parametrize("came_from", [None, "release"])
def test_an_epic_that_was_to_be_merged_goes_through_CI_again(store: Store, came_from: str | None):
    world = World()
    epic = world.epic("blocked" if came_from else "release", came_from=came_from, approval="owner")
    world.save(store)
    with refused(store, "BlockedKnowsTheWayBack") as con:
        interfere(con, epic, "release")
    with store.transaction() as con:
        interfere(con, epic, "ci")
        take(con, epic, "drop-wanted", "ci")


def test_a_blocked_ticket_is_only_blocked_again_when_somebody_interferes(store: Store):
    world = World()
    epic, other = world.epic("blocked", came_from="ci"), world.epic("qa_review")
    world.save(store)
    with refused(store, "a-move-changes-the-state") as con:
        take(con, epic, "ask", "blocked", came_from="ci", question=question(con, epic))
    with refused(store, "a-move-changes-the-state") as con:  # and no other state is entered again
        take(con, other, "interfered", "qa_review")
    with store.transaction() as con:
        interfere(con, epic, "ci")


def test_what_is_known_of_the_merge_request_stays(store: Store):
    world = World()
    epic = world.epic("ci")
    world.save(store)
    with store.transaction() as con:
        what = {"what": "commits", "who": "Ben", "sha": "b1", "commits": '["Fix"]'}
        insert(con, "interference", id=event(con), ticket=epic, **what)
        insert(con, "merged_by_hand", id=event(con), epic=epic, who="Ben", sha="m2", passed_ci=1)
        insert(con, "approval_needed", id=event(con), epic=epic, instead_of="owner")
        insert(con, "change_request", id=event(con), epic=epic, kind="review", author="Eve", text="")
    changes = {"interference": "who", "merged_by_hand": "who", "approval_needed": "epic", "change_request": "kind"}
    for table, column in changes.items():
        for change in (f"DELETE FROM {table}", f"UPDATE {table} SET {column} = {column}"):
            with refused(store, "what-was-handed-in-stays") as con:
                con.execute(change)
    with store.transaction() as con:  # but not how it ended
        con.execute("UPDATE interference SET question = ?", (question(con, epic, "owner"),))
        con.execute("UPDATE change_request SET state = 'withdrawn'")
    for change in ("UPDATE change_request SET state = 'no_change'", "UPDATE interference SET sha = NULL"):
        with pytest.raises((sqlite3.IntegrityError, Refused)), store.transaction() as con:
            con.execute(change)


@pytest.mark.rule("R7.1-4")
def test_FindingsAreComplete_is_refused(store: Store):
    world = World()
    epic = world.epic("code_review")
    world.save(store)

    def review(con: sqlite3.Connection) -> int:
        return result(con, epic, "review", role=DEV, ok=0, sha=SHA, changed_tests="[]")

    with refused(store, "FindingsAreComplete") as con:  # it has findings, and doesn't say which
        review(con)
        con.execute("DELETE FROM passed WHERE ticket = ?", (epic,))
        take(con, epic, "code-findings", "in_progress")
    with store.transaction() as con:
        reviewed = review(con)
        finding(con, epic, reviewed)
        finding(con, epic, reviewed)
        con.execute("DELETE FROM passed WHERE ticket = ?", (epic,))
        take(con, epic, "code-findings", "in_progress")
    with refused(store, "FindingsAreComplete") as con:  # and none comes later
        finding(con, epic, reviewed)


# ---- steps and history ----------------------------------------------------------------------------------------------


def test_a_state_change_without_history_is_refused(store: Store):
    world = World()
    task = world.task(world.story(world.epic()))
    world.save(store)
    with refused(store, "no-state-without-a-step") as con:
        con.execute("UPDATE ticket SET state = 'in_progress' WHERE id = ?", (task,))
    with refused(store, "no-state-without-history") as con:
        step = begin_step(con)
        con.execute("UPDATE ticket SET state = 'in_progress', step = ?, visit = ? WHERE id = ?", (step, step, task))
    with refused(store, "history-is-what-happened") as con:
        step = begin_step(con)
        insert(con, "move", step=step, ticket=task, name="take", from_state="ready", to_state="in_progress")
        end_step(con, step, task, "take")
    before = contents(store)
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"), store.transaction() as con:
        move(con, begin_step(con), task, "take", "in_progress")  # the row of the step is missing
    assert contents(store) == before


def test_a_line_that_did_not_happen_is_refused(store: Store):
    world = World()
    task = world.task(world.story(world.epic()))
    world.save(store)
    for made_up in ("in_progress", ""):
        with refused(store, "history-is-what-happened") as con:
            step = begin_step(con)
            insert(con, "move", step=step, ticket=task, name="x", from_state=made_up, to_state="code_review")
            move(con, step, task, "take", "in_progress")
            end_step(con, step, task, "take")
    with refused(store, "history-is-what-happened") as con:  # a new ticket comes from nowhere
        insert(con, "move", step=begin_step(con), ticket=99, name="take", from_state="ready", to_state="in_progress")


def test_a_question_to_a_model_asks_something(store: Store):
    world = World()
    epic = world.epic("ci")
    world.save(store)

    def asks(con: sqlite3.Connection, transitions: str, comment: int | None = None) -> None:
        visit = con.execute("SELECT visit FROM ticket WHERE id = ?", (epic,)).fetchone()[0]
        about = {"about": visit, "transitions": transitions, "given": "{}", "comment": comment}
        insert(con, "llm_question", id=event(con), ticket=epic, visit=visit, **about)

    with refused(store, "a-question-asks-something") as con:
        asks(con, "[]")
    with store.transaction() as con:
        comment = event(con)
        insert(con, "change_request", id=comment, epic=epic, author="ann", text="Why?")
        asks(con, "[]", comment)
        asks(con, '["mr-findings"]')
    for change in ("UPDATE llm_question SET comment = NULL", "UPDATE llm_question SET transitions = '[]'"):
        with refused(store, "history-only-grows") as con:
            con.execute(change)


def test_a_step_is_over_once_it_is_written(store: Store):
    world = World()
    task = world.task(world.story(world.epic()))
    world.save(store)
    with refused(store, "history-only-grows") as con:
        step = begin_step(con)
        move(con, step, task, "take", "in_progress")
        end_step(con, step, task, "take")
        move(con, step, task, "built", "code_review")


def test_a_step_moves_a_ticket_by_its_own_name(store: Store):
    world = World()
    task = world.task(world.story(world.epic()))
    world.save(store)
    with refused(store, "history-is-what-happened") as con:  # nothing moved
        end_step(con, begin_step(con), task, "take")
    with refused(store, "history-is-what-happened") as con:
        step = begin_step(con)
        move(con, step, task, "take", "in_progress")
        end_step(con, step, task, "built")


def test_a_step_moves_only_tickets_of_its_epic(store: Store):
    world = World()
    first, second = world.epic("ready"), world.epic("ready")
    world.save(store)
    with refused(store, "one-epic-in-a-step") as con:
        step = begin_step(con)
        move(con, step, first, "started", "in_progress")
        end_step(con, step, second, "started")


@pytest.mark.rule("R4.8-1")
def test_history_cannot_be_changed_or_removed(store: Store):
    world = World()
    epic = world.epic("code_review")
    world.save(store)
    for table in ("step", "move", "event"):
        with refused(store, "history-only-grows") as con:
            con.execute(f"DELETE FROM {table}")
    for change in ("UPDATE step SET name = 'x'", "UPDATE move SET name = 'x'", "UPDATE event SET at = 'x'"):
        with refused(store, "history-only-grows") as con:
            con.execute(change)
    with store.transaction() as con:
        insert(con, "turn", id=event(con), epic=epic)
        insert(con, "reorder", id=event(con), role=PM, old_order="[1]", new_order="[1]")
    for change in (
        "DELETE FROM turn",
        "UPDATE turn SET id = 1",
        "DELETE FROM reorder",
        "UPDATE reorder SET role = 'x'",
    ):
        with refused(store, "history-only-grows") as con:
            con.execute(change)
    with refused(store, "history-only-grows") as con:
        con.execute("REPLACE INTO step SELECT * FROM step")
    for change in ("DELETE FROM result", "UPDATE result SET ok = 0", "UPDATE version SET text = 'x'"):
        with refused(store, "what-was-handed-in-stays") as con:
            con.execute(change)
    with refused(store, "tickets-are-kept") as con:
        con.execute("DELETE FROM ticket WHERE id = ?", (epic,))


def test_a_version_is_written_at_once(store: Store):
    world = World()
    story = world.story(world.epic("backlog"), "backlog")
    world.save(store)
    with refused(store, "what-was-handed-in-stays") as con:
        event(con)
        insert(con, "rule", story=story, version=1, number=2, text="One more")


def test_a_move_that_is_not_defined_is_refused(store: Store):
    world = World()
    task = world.task(world.story(world.epic()))
    world.save(store)
    with refused(store, "move-is-defined") as con:
        take(con, task, "take", "code_review")
    with refused(store, "move-is-defined") as con:
        take(con, task, "built", "in_progress")
    with store.transaction() as con:
        take(con, task, "take", "in_progress")


def test_a_new_state_is_a_new_visit(store: Store):
    world = World()
    task = world.task(world.story(world.epic()))
    world.save(store)
    with store.transaction() as con:
        old = con.execute("SELECT visit FROM ticket WHERE id = ?", (task,)).fetchone()[0]
    with refused(store, "a-new-state-is-a-new-visit") as con:
        take(con, task, "take", "in_progress", visit=old)
    with store.transaction() as con:
        ask(con, task)
        take(con, task, "answered", "ready", visit=old)


def test_an_approval_needs_its_result(store: Store):
    world = World()
    task = world.task(world.story(world.epic()), "code_review")
    world.save(store)
    with refused(store, "approval-has-a-result") as con:
        reviewed = result(con, task, "review", role=DEV, ok=0, sha=SHA, changed_tests="[]")
        insert(con, "passed", ticket=task, who=DEV, result=reviewed)
    with refused(store, "approval-has-a-result") as con:
        before = passes(con, task, DEV)
        passes(con, task, "ci")
        con.execute("UPDATE passed SET result = ? WHERE who = 'ci'", (before,))


def test_a_new_ticket_starts_in_a_step_and_at_the_beginning(store: Store):
    world = World()
    epic = world.epic()
    world.save(store)

    def ticket(con: sqlite3.Connection, step: int, **values: int | str) -> None:
        there = {"id": 9, "level": "task", "parent": epic, "epic": epic, "state": "ready", "visit": step, "step": step}
        insert(con, "ticket", **there | values)

    def line(con: sqlite3.Connection, step: int, to: str = "ready") -> None:
        insert(con, "move", step=step, ticket=9, name="created", from_state="", to_state=to)

    with store.transaction() as con:
        old = con.execute("SELECT max(id) FROM step").fetchone()[0]
    with refused(store, "no-state-without-a-step") as con:
        ticket(con, old)
    with refused(store, "no-state-without-history") as con:
        ticket(con, begin_step(con))
    with refused(store, "move-is-defined") as con:
        step = begin_step(con)
        line(con, step, "in_progress")
        ticket(con, step, state="in_progress")
    with refused(store, "a-new-state-is-a-new-visit") as con:
        step = begin_step(con)
        line(con, step)
        ticket(con, step, visit=old)


def test_a_ticket_stays_in_its_epic(store: Store):
    world = World()
    first, second = world.epic(), world.epic()
    story, other = world.story(first), world.story(second)
    task, foreign = world.task(story), world.task(other)
    world.save(store)
    with refused(store, "ticket-is-in-its-epic") as con:
        create(con, "story", story)
    with refused(store, "ticket-is-in-its-epic") as con:
        create(con, "task", task)
    with refused(store, "ticket-is-in-its-epic") as con:
        create(con, "task", story, covers=[1], builds_on=[foreign])
    with refused(store, "ticket-is-in-its-epic") as con:
        con.execute("UPDATE ticket SET parent = ? WHERE id = ?", (other, task))
    with store.transaction() as con:
        create(con, "task", story, covers=[1], builds_on=[task])


def test_versions_count_up(store: Store):
    world = World()
    epic = world.epic("backlog")
    world.save(store)
    with refused(store, "versions-count-up") as con:
        insert(con, "version", ticket=epic, number=3, event=event(con), title="Third", text="after the first")


def test_a_whole_epic_is_cancelled_in_one_step(store: Store):
    world = World()
    epic = world.epic()
    first, second = world.story(epic), world.story(epic)
    done = world.task(first, "done")
    tasks = [world.task(first, "in_progress"), world.task(second), world.task(epic, "blocked", came_from="ready")]
    world.save(store)
    with store.transaction() as con:
        step = begin_step(con)
        for ticket in (epic, first, second, *tasks):
            move(con, step, ticket, "cancel", "cancelled")
        end_step(con, step, epic, "cancel")
    assert {state(store, ticket) for ticket in (epic, first, second, *tasks)} == {"cancelled"}
    assert state(store, done) == "done"


@pytest.mark.parametrize("level", ["epic", "story", "task"])
def test_a_world_can_have_a_ticket_in_every_state(tmp_path: Path, level: str):
    machine = document.read(WORKFLOW).machines[level]  # pyright: ignore[reportArgumentType]
    places = [(at, None) for at in machine.states if at != "blocked"]
    # a ticket is only blocked in a state that leads there; from Release, that's an epic waiting for its approval
    places += [
        ("blocked", at) for of, at, _, to in sorted(defined_moves()) if (of, to) == (level, "blocked") and at != to
    ]
    places = list(dict.fromkeys(places))
    for number, (at, came_from) in enumerate(places):
        world = World()
        if level == "epic":
            world.epic(at, came_from=came_from)
        else:
            before = {"backlog", "ready"} if level == "story" else set[str]()
            epic = world.epic("ready" if (came_from or at) in before else "in_progress")
            if level == "story":
                story = world.story(epic, at, came_from=came_from)
                if (came_from or at) in {"product_review", "done"}:
                    world.task(story, "done")
            else:
                world.task(world.story(epic), at, came_from=came_from)
        with Store.open(tmp_path / f"{number}.db") as store:
            store.allow(defined_moves())
            world.save(store)


# ---- the chat -------------------------------------------------------------------------------------------------------


def message(con: sqlite3.Connection, author: str = "human", **where: Any) -> int:
    """In a thread of its own in #dev, unless `where` says otherwise."""
    number = event(con)
    there = {"channel": "dev", "thread": number} if not where.keys() & {"channel", "thread", "ticket"} else {}
    insert(con, "chat_message", id=number, author=author, text="Hello", **there | where)
    return number


def test_a_message_stays(store: Store):
    with store.transaction() as con:
        one = message(con)
        insert(con, "chat_tag", message=one, employee="coder", wakes=1)
        insert(con, "chat_reaction", message=one, author="coder", emoji="👍")
    for change in (
        "UPDATE chat_message SET text = 'x'",
        "UPDATE chat_message SET used_as = 'answer'",
        "DELETE FROM chat_message",
        "UPDATE chat_tag SET wakes = 0",
        "DELETE FROM chat_tag",
        "UPDATE chat_reaction SET emoji = 'x'",
        "DELETE FROM chat_reaction",
        "REPLACE INTO chat_reaction SELECT * FROM chat_reaction",
    ):
        with refused(store, "a-message-stays") as con:
            con.execute(change)
    with refused(store, "a-message-stays") as con:  # a tag is written together with its message
        event(con)
        insert(con, "chat_tag", message=one, employee="dev lead", wakes=1)


def test_a_message_has_one_place(store: Store):
    world = World()
    epic = world.epic()
    world.save(store)
    with store.transaction() as con:
        thread = message(con)
        message(con, channel="dev", thread=thread)
        message(con, ticket=epic)
    wrong: list[dict[str, Any]] = [
        {"channel": "dev", "thread": thread, "ticket": epic},
        {"channel": "dev"},
        {"ticket": epic, "channel": "dev"},
        {"ticket": None},
    ]
    for where in wrong:
        with refused(store, "a-message-has-one-place") as con:
            message(con, **where)


def test_a_thread_stays_in_its_channel(store: Store):
    with store.transaction() as con:
        thread = message(con)
        answer = message(con, channel="dev", thread=thread)
    with refused(store, "a-thread-stays-in-its-channel") as con:
        message(con, channel="general", thread=thread)
    with refused(store, "a-thread-stays-in-its-channel") as con:  # and it's named after its first message
        message(con, channel="dev", thread=answer)


def test_a_correction_is_by_the_same_author(store: Store):
    world = World()
    epic, other = world.epic(), world.epic()
    world.save(store)
    with store.transaction() as con:
        thread, on_ticket = message(con), message(con, ticket=epic)
        message(con, channel="dev", thread=thread, replaces=thread)
        message(con, ticket=epic, replaces=on_ticket)
    cases: list[tuple[str, dict[str, Any], int]] = [
        ("coder", {"channel": "dev", "thread": thread}, thread),
        ("human", {}, thread),
        ("human", {"ticket": epic}, thread),
        ("human", {"ticket": other}, on_ticket),
    ]
    for author, where, replaces in cases:
        with refused(store, "a-correction-is-by-the-same-author") as con:
            message(con, author, **where, replaces=replaces)


def a_run(con: sqlite3.Connection, chat: str = "session", **more: Any) -> int:
    number = event(con)
    who = {"employee": "coder", "role": "coder", "provider": "claude", "model": "sonnet"}
    insert(con, "run", id=number, chat=chat, **who, file="run.ndjson", started="2026-01-01T00:00:00+00:00", **more)
    return number


ENDED = "UPDATE run SET ended = '2026-01-01T01:00:00+00:00', how = 'handed_in' WHERE id = ?"


def test_one_call_at_a_time(store: Store):
    with store.transaction() as con:
        call = a_run(con, "call")
        a_run(con)
        a_run(con)
    with refused(store, "one-call-at-a-time") as con:
        a_run(con, "call")
    with store.transaction() as con:
        con.execute(ENDED, (call,))
        a_run(con, "call")


def test_one_session_in_a_thread(store: Store):
    with store.transaction() as con:
        run = a_run(con)
        insert(con, "chat_holds", employee="coder", place=1, run=run)
        insert(con, "chat_holds", employee="coder", place=-1, run=run)  # a ticket with the same number
        insert(con, "chat_holds", employee="dev lead", place=1, run=run)
    with refused(store, "one-session-in-a-thread") as con:
        insert(con, "chat_holds", employee="coder", place=1, run=a_run(con))
    with store.transaction() as con:
        con.execute(ENDED, (run,))
        insert(con, "chat_holds", employee="coder", place=1, run=a_run(con))


def test_a_run_in_the_chat_is_about_nothing_else(store: Store):
    world = World()
    epic = world.epic()
    world.save(store)
    with pytest.raises(sqlite3.IntegrityError), store.transaction() as con:
        a_run(con, ticket=epic)
    with pytest.raises(sqlite3.IntegrityError), store.transaction() as con:
        a_run(con, "talk")


def test_where_an_epic_comes_from_stays(store: Store):
    world = World()
    old = world.epic()
    world.save(store)
    with store.transaction() as con:
        wish = message(con)
        step, epic = begin_step(con), old + 1
        create_in(con, step, epic, "epic", None, epic, priority=9)
        version(con, epic, source=step)
        insert(con, "chat_epic", epic=epic, message=wish)
        end_step(con, step, epic, "created")
    with refused(store, "what-was-handed-in-stays") as con:  # it's written together with the epic
        insert(con, "chat_epic", epic=old, message=wish)
    for change in ("UPDATE chat_epic SET message = 0", "DELETE FROM chat_epic"):
        with refused(store, "what-was-handed-in-stays") as con:
            con.execute(change)


def test_who_woke_up_and_what_was_shown_stays(store: Store):
    with store.transaction() as con:
        one, run = message(con), a_run(con)
        insert(con, "chat_wake", message=one, employee="coder", why="tag")
        insert(con, "chat_shown", run=run, message=one)
        insert(con, "chat_called", run=run, message=one)
        insert(con, "chat_handled", employee="coder", message=one, run=run)
    for change in (
        "UPDATE chat_wake SET why = 'always'",
        "DELETE FROM chat_wake",
        "UPDATE chat_shown SET run = 0",
        "DELETE FROM chat_shown",
        "UPDATE chat_called SET run = 0",
        "DELETE FROM chat_called",
        "UPDATE chat_handled SET run = 0",
        "DELETE FROM chat_handled",
        "UPDATE run SET chat = 'call'",
    ):
        with refused(store, "history-only-grows") as con:
            con.execute(change)
    with store.transaction() as con:  # only dropping it is possible, and once
        con.execute("UPDATE chat_wake SET dropped = ?", (one,))
    with refused(store, "history-only-grows") as con:
        con.execute("UPDATE chat_wake SET dropped = ?", (run,))


def test_a_constraint_is_named_after_an_assumption_or_like_this():
    schema = SCHEMA.read_text()
    others = rules.refusals(schema) - rules.constraints(schema)
    assert all(re.fullmatch(r"[a-z-]+", name) for name in others)


# ---- an epic that changes several repositories ----------------------------------------------------------------------


def an_epic(world: World, state: str = "release", *more: str, half_way: bool = True, **values: Any) -> dict[str, int]:
    """It changes two repositories and has merged the first one. `more`: the kinds of what else is open."""
    there = {"epic": world.epic(state, **values)}
    there["story"] = world.story(there["epic"], "done")
    for repository in ("api", "web"):
        world.task(there["story"], "done", repository=repository)
    first = there["first"] = world.task(there["epic"], "done" if half_way else "ready", kind="merge", repository="api")
    for kind in more:
        where = None if kind == "wait" else "web"
        there[kind] = world.task(there["epic"], kind=kind, repository=where, builds_on=[first])
    there["last"] = world.task(there["epic"], kind="merge", repository="web", builds_on=[first])
    return there


def in_main(con: sqlite3.Connection, epic: int, repository: str = "web", **values: Any) -> None:
    there: dict[str, Any] = {"epic": epic, "repository": repository, "sha": f"{repository}-merged", "by_hand": 0}
    insert(con, "repository_merged", id=event(con), **there | values)


@pytest.mark.rule("R7.4-11")
def test_NothingMergedBeforeReady_is_refused(store: Store):
    world = World()
    epic = an_epic(world, approval="owner", half_way=False)["epic"]
    world.save(store)
    with refused(store, "NothingMergedBeforeReady") as con:
        in_main(con, epic, "api")
    for who in ("product_manager", "dev_lead", "qa_lead", "ci"):
        with refused(store, "NothingMergedBeforeReady") as con:
            passes(con, epic, "approval")
            con.execute("DELETE FROM passed WHERE ticket = ? AND who = ?", (epic, who))
            in_main(con, epic, "api")
    with store.transaction() as con:
        passes(con, epic, "approval")
        in_main(con, epic, "api")


def test_NothingMergedBeforeReady_only_writes_down_what_somebody_else_merged(store: Store):
    world = World()
    epic = an_epic(world, "qa_review", half_way=False)["epic"]
    world.save(store)
    with refused(store, "NothingMergedBeforeReady") as con:
        in_main(con, epic, "api")
    with store.transaction() as con:
        in_main(con, epic, "api", by_hand=1)


@pytest.mark.rule("R4.1-6")
def test_TaskWorksInOneRepository_is_refused(store: Store):
    world = World()
    epic = world.epic()
    story = world.story(epic)
    world.save(store)
    with refused(store, "TaskWorksInOneRepository") as con:
        create(con, "task", story, covers=[1], place=("work", None))
    with refused(store, "TaskWorksInOneRepository") as con:  # what only waits works in none
        create(con, "task", epic, place=("wait", "api"))
    with store.transaction() as con:
        create(con, "task", story, covers=[1], place=("work", "api"))
        create(con, "task", epic, place=("wait", None))


@pytest.mark.rule("R4.1-6")
@pytest.mark.parametrize("level", ["epic", "story"])
def test_TaskWorksInOneRepository_and_epics_and_stories_name_none(store: Store, level: str):
    world = World()
    epic = world.epic("backlog")
    ticket = {"epic": epic, "story": world.story(epic, "backlog")}[level]
    world.save(store)
    with refused(store, "TaskWorksInOneRepository") as con:
        version(con, ticket, rules=[1] if level == "story" else [])
        insert(con, "task_place", task=ticket, version=2, kind="work", repository="api")


def test_ticket_is_in_its_epic_and_so_are_its_release_tasks(store: Store):
    world = World()
    story = world.story(world.epic())
    world.save(store)
    with refused(store, "ticket-is-in-its-epic") as con:
        create(con, "task", story, covers=[1], place=("merge", "api"))


@pytest.mark.rule("R7.4-6")
def test_OneEpicAtATime_lets_an_epic_that_waits_half_way_give_up_its_turn(store: Store):
    world = World()
    waits, other, before = an_epic(world), world.epic("ci"), an_epic(world, "ci", half_way=False)
    world.save(store)
    with store.transaction() as con:
        con.execute("UPDATE ticket SET turn = 0 WHERE id = ?", (waits["epic"],))
        con.execute("UPDATE ticket SET turn = 1 WHERE id = ?", (other,))
    with refused(store, "OneEpicAtATime") as con:  # but there's still only one turn
        con.execute("UPDATE ticket SET turn = 1 WHERE id = ?", (waits["epic"],))
    with refused(store, "OneEpicAtATime") as con:  # and before its first merge it needs that
        passes(con, before["epic"], "ci")
        take(con, before["epic"], "ci-passed", "release")


def test_OneEpicAtATime_keeps_an_epic_without_release_tasks_to_its_turn(store: Store):
    world = World()
    epic = world.epic("release")
    world.save(store)
    with refused(store, "OneEpicAtATime") as con:
        con.execute("UPDATE ticket SET turn = 0 WHERE id = ?", (epic,))


@pytest.mark.rule("R7.4-14")
def test_EpicReleaseIsUndisturbed_keeps_an_epic_there_half_way(store: Store):
    world = World()
    epic = an_epic(world)["epic"]
    world.save(store)
    with refused(store, "EpicReleaseIsUndisturbed") as con:
        con.execute("DELETE FROM passed WHERE ticket = ? AND who = 'ci'", (epic,))
        take(con, epic, "main-moved", "ci")
    with store.transaction() as con:
        con.execute("DELETE FROM passed WHERE ticket = ? AND who = 'ci'", (epic,))
        take(con, epic, "ci-failed-half-way", "release")


def test_EpicReleaseIsUndisturbed_allows_cancel_half_way(store: Store):
    world = World()
    there = an_epic(world)
    world.save(store)
    with store.transaction() as con:
        step = begin_step(con)
        move(con, step, there["last"], "cancel", "cancelled")
        move(con, step, there["epic"], "cancel", "cancelled", turn=0)
        end_step(con, step, there["epic"], "cancel")


def test_BlockedKnowsTheWayBack_of_an_epic_in_Release(store: Store):
    world = World()
    before, half_way = world.epic("release"), an_epic(world, turn=False)["epic"]
    world.save(store)
    for epic, wrong, right in ((before, "release", "ci"), (half_way, "ci", "release")):
        name = "BlockedKnowsTheWayBack" if epic == before else "EpicReleaseIsUndisturbed"
        with refused(store, name) as con:
            con.execute("DELETE FROM passed WHERE ticket = ? AND who = 'ci'", (epic,))
            take(con, epic, "ask", "blocked", came_from=wrong, turn=0, question=question(con, epic))
        with store.transaction() as con:
            con.execute("DELETE FROM passed WHERE ticket = ? AND who = 'ci'", (epic,))
            take(con, epic, "ask", "blocked", came_from=right, turn=0, question=question(con, epic))


@pytest.mark.rule("R4.4-2")
def test_NothingOpenInReview_but_what_is_done_during_the_release(store: Store):
    world = World()
    epic = world.epic()
    world.task(epic, kind="merge", repository="api")
    follow_up = world.task(epic, repository="api")
    world.save(store)
    with refused(store, "NothingOpenInReview") as con:
        take(con, epic, "built", "product_review")
    with store.transaction() as con:
        take(con, follow_up, "cancel", "cancelled")
        take(con, epic, "built", "product_review")


def test_NothingOpenInReview_when_an_epic_is_done(store: Store):
    world = World()
    epic = an_epic(world)["epic"]
    world.save(store)
    with refused(store, "NothingOpenInReview") as con:
        take(con, epic, "merged", "done", turn=0)


@pytest.mark.rule("R7.4-12")
def test_TaskBuildsInItsStory_or_during_the_release(store: Store):
    world = World()
    early, there = an_epic(world, "ci", "change", half_way=False), an_epic(world, "release", "change", "wait")
    world.save(store)
    with refused(store, "TaskBuildsInItsStory") as con:
        con.execute("UPDATE ticket SET turn = 0")
        take(con, early["change"], "take", "in_progress")
    for kind in ("last", "wait"):  # no agent works on those
        with refused(store, "TaskBuildsInItsStory") as con:
            take(con, there[kind], "take", "in_progress")
    with store.transaction() as con:
        take(con, there["change"], "take", "in_progress")


def test_EpicReviewedInOrder_lets_the_suite_run_again_half_way(store: Store):
    world = World()
    epic = an_epic(world)["epic"]
    world.save(store)
    with refused(store, "EpicReviewedInOrder") as con:
        con.execute("DELETE FROM passed WHERE ticket = ? AND who IN ('ci', 'qa_lead')", (epic,))
        take(con, epic, "ci-failed-half-way", "release")
    with store.transaction() as con:
        con.execute("DELETE FROM passed WHERE ticket = ? AND who = 'ci'", (epic,))
        take(con, epic, "ci-failed-half-way", "release")


def test_TaskReviewedInOrder_but_nobody_reviews_a_merge_or_a_wait(store: Store):
    world = World()
    there = an_epic(world, "release", "wait")
    change = world.task(there["epic"], "code_review", kind="change", repository="web")
    world.save(store)
    with refused(store, "TaskReviewedInOrder") as con:
        take(con, change, "code-approved", "qa_review")
    with store.transaction() as con:
        result(con, there["wait"], "waited")
        take(con, there["wait"], "wait-over", "done")


def test_MergedIsWhatPassed_for_each_repository(store: Store):
    world = World()
    there = an_epic(world)
    world.save(store)
    with refused(store, "MergedIsWhatPassed") as con:
        take(con, there["last"], "repository-merged", "done")
    with refused(store, "MergedIsWhatPassed") as con:  # an epic is done with all of them
        take(con, there["last"], "cancel", "cancelled")
        take(con, there["epic"], "merged", "done", turn=0)
    with store.transaction() as con:
        in_main(con, there["epic"])
        take(con, there["last"], "repository-merged", "done")
        take(con, there["epic"], "merged", "done", turn=0)


@pytest.mark.rule("R7.4-14")
def test_MergedIsWhatPassed_with_the_last_change_of_each_repository(store: Store):
    """What was merged before that isn't all of it."""
    world = World()
    there = an_epic(world)
    change = world.task(there["epic"], "release", kind="change", repository="web")
    world.save(store)
    with store.transaction() as con:
        in_main(con, there["epic"], by_hand=1)
        result(con, change, "merge", ok=1, sha=SHA)
        take(con, change, "merged", "done")
    with refused(store, "MergedIsWhatPassed") as con:
        take(con, there["last"], "repository-merged", "done")
    with store.transaction() as con:
        in_main(con, there["epic"], by_hand=1)
        take(con, there["last"], "repository-merged", "done")


@pytest.mark.rule("R7.4-14")
@pytest.mark.parametrize("by_hand", [False, True])
def test_MergedIsWhatPassed_when_an_epic_is_done(store: Store, by_hand: bool):
    """`api` changed again after its merge. That `web` was merged by somebody else says nothing about it."""
    world = World()
    there = an_epic(world)
    change = world.task(there["epic"], "release", kind="change", repository="api")
    world.save(store)
    epic, name = there["epic"], "merged-by-hand" if by_hand else "merged"
    with store.transaction() as con:
        result(con, change, "merge", ok=1, sha=SHA)
        take(con, change, "merged", "done")
        in_main(con, epic, by_hand=1)
        take(con, there["last"], "repository-merged", "done")
        if by_hand:
            last = con.execute("SELECT max(id) FROM repository_merged").fetchone()[0]
            insert(con, "merged_by_hand", id=last, epic=epic, who="Ben", sha=SHA, passed_ci=1)
    with refused(store, "MergedIsWhatPassed") as con:
        take(con, epic, name, "done", turn=0)
    with store.transaction() as con:
        in_main(con, epic, "api", by_hand=1)
        take(con, epic, name, "done", turn=0)


@pytest.mark.rule("R7.4-14")
def test_MergedIsWhatPassed_with_a_task_that_does_not_say_where_it_works(store: Store):
    """It's from before there were several repositories, and only the code knows the first one. One was merged since."""
    world = World()
    epic = world.epic("release")
    world.task(world.story(epic, "done"), "done")
    world.task(epic, "done", kind="merge", repository="web")
    world.save(store)
    with store.transaction() as con:  # as if that merge had come before
        con.execute("DROP TRIGGER repository_merged_d")
        con.execute("DELETE FROM repository_merged")
    with refused(store, "MergedIsWhatPassed") as con:
        take(con, epic, "merged", "done", turn=0)
    with store.transaction() as con:
        in_main(con, epic, "api", by_hand=1)
        take(con, epic, "merged", "done", turn=0)


@pytest.mark.rule("R7.4-11", "R7.4-12")
def test_NothingMergedBeforeReady_with_a_change_that_the_suite_did_not_see(store: Store):
    world = World()
    there = an_epic(world)
    epic, change = there["epic"], world.task(there["epic"], "release", kind="change", repository="web")
    world.save(store)
    with refused(store, "NothingMergedBeforeReady") as con:  # it's still open
        in_main(con, epic)
    with store.transaction() as con:
        result(con, change, "merge", ok=1, sha=SHA)
        take(con, change, "merged", "done")
    with refused(store, "NothingMergedBeforeReady") as con:
        in_main(con, epic)
    with store.transaction() as con:
        con.execute("DELETE FROM passed WHERE ticket = ? AND who = 'ci'", (epic,))
        passes(con, epic, "ci")
        in_main(con, epic)


def test_nothing_is_over_by_itself(store: Store):
    world = World()
    task = an_epic(world, "release", "wait")["wait"]
    world.save(store)
    with refused(store, "nothing-is-over-by-itself") as con:
        take(con, task, "wait-over", "done")
    with store.transaction() as con:
        result(con, task, "waited")
        take(con, task, "wait-over", "done")


@pytest.mark.rule("R7.4-14")
def test_MergedOnLatestMain_but_for_what_the_epic_merged_itself(store: Store):
    world = World()
    epic = an_epic(world, half_way=False)["epic"]
    world.save(store)

    def main(con: sqlite3.Connection, sha: str) -> None:
        insert(con, "main_version", id=con.execute("SELECT max(id) FROM event").fetchone()[0], sha=sha)

    with store.transaction() as con:
        event(con)
        main(con, MAIN)
        in_main(con, epic, "api")
        main(con, "api-merged")
    with refused(store, "MergedOnLatestMain") as con:
        event(con)
        main(con, "theirs")
        in_main(con, epic)
    with store.transaction() as con:
        in_main(con, epic)


def test_StoryChangesOnlyInReview_whatever_is_done_during_the_release(store: Store):
    world = World()
    epic = world.epic("product_review")
    story = world.story(epic, "product_review")
    for repository in ("api", "web"):
        world.task(story, "done", repository=repository)
    world.task(epic, kind="merge", repository="api")
    world.save(store)
    with store.transaction() as con:
        version(con, story, rules=[1])
    with refused(store, "StoryChangesOnlyInReview") as con:
        create(con, "story", epic, rules=[1])
