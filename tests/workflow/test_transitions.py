"""Every transition of the real machines, once when it applies and once when it doesn't."""

from collections.abc import Mapping
from pathlib import Path

import pytest

from checks import coverage
from swarm_cafe.core.handin import NotAllowed
from swarm_cafe.core.inputs import (
    Agree,
    Approval,
    Ask,
    Cancel,
    CheckedAgainstMain,
    CheckResult,
    CiResult,
    Commit,
    FailedTry,
    MainBroughtIn,
    MainMoved,
    MergeResult,
    MrApprovals,
    MrChangesRequested,
    MrComment,
    MrInterfered,
    MrMergedByHand,
    MrReviewWithdrawn,
    Problem,
    ReadyFromImport,
    Reply,
    RepositoryMerged,
    Review,
    RoomForEpic,
    StoryText,
    TakeWork,
    WaitOver,
    WriteEpic,
)
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.types import FINAL, Level
from tests.support.running import Running, without_priority
from tests.support.world import DEV, MAIN, PM, QA, SHA, World, result

WRONG = Problem("wrong", "here", "so")
CI = "ci_agent"


def an_epic(running: Running, state: str = "in_progress", **values: object) -> int:
    """An epic with one story in the state that belongs to it, and a finished task when it's built."""
    world = World()
    epic = world.epic(state, **values)  # pyright: ignore[reportArgumentType]
    before = state if state in ("backlog", "ready", "in_progress", "product_review") else "done"
    story = world.story(epic, "in_progress" if values.get("came_from") == "in_progress" else before)
    if before in ("product_review", "done", "in_progress"):
        world.task(story, "done")
    running.save(world)
    return epic


def a_story(running: Running, state: str = "in_progress", epic: str = "in_progress", **values: object) -> int:
    world = World()
    story = world.story(world.epic(epic), state, **values)  # pyright: ignore[reportArgumentType]
    if state == "product_review":
        world.task(story, "done")
    running.save(world)
    return story


def a_task(running: Running, state: str = "ready", **values: object) -> int:
    world = World()
    task = world.task(world.story(world.epic()), state, **values)  # pyright: ignore[reportArgumentType]
    running.save(world)
    return task


def asks(running: Running, ticket: int, role: str) -> None:
    running.hand(Ask, ticket, role=role, asked="owner", text="Which one?")


def test_every_transition_has_both_tests():
    assert coverage.untested(MACHINES, Path(__file__).read_text()) == []


@pytest.mark.parametrize("name", ["test_epic_ci_passed_does_not_apply", "test_task_qa_findings_to_lead_applies"])
def test_a_transition_without_a_test_is_found(name: str):
    text = Path(__file__).read_text().replace(f"def {name}(", "def test_something_else(")
    assert coverage.untested(MACHINES, text) == [f"there is no {name}"]


# ---- epic: the shared ones ------------------------------------------------------------------------------------------


def test_epic_cancel_applies(running: Running):
    epic = an_epic(running)
    running.hand(Cancel, epic)
    assert running.applies(epic, "cancel")


def test_epic_cancel_does_not_apply(running: Running):
    epic = an_epic(running, "release")
    assert not running.applies(epic, "cancel")
    running.hand(Cancel, epic)
    assert not running.applies(epic, "cancel")  # the merge is finished first


def test_epic_ask_applies(running: Running):
    epic = an_epic(running, "ready")
    asks(running, epic, PM)
    assert running.applies(epic, "ask")


def test_epic_ask_does_not_apply(running: Running):
    epic = an_epic(running, "ready")
    assert not running.applies(epic, "ask")
    asks(running, epic, PM)
    running.run()
    running.hand(Reply, epic, role="owner", text="This one")
    running.run()
    assert running.state(epic) == "ready"
    assert not running.applies(epic, "ask")  # the question was answered


def test_epic_clash_applies(tmp_path: Path):
    running = Running(tmp_path / "clash.db", machines=without_priority(Level.EPIC, "cancel", "ask"))
    epic = an_epic(running)
    asks(running, epic, DEV)
    running.hand(Cancel, epic)
    choice = running.choice(epic)
    assert choice.asked["clash"].applies and choice.clash == ("cancel", "ask")
    running.store.close()


def test_epic_clash_does_not_apply(running: Running):
    epic = an_epic(running)
    asks(running, epic, DEV)
    running.hand(Cancel, epic)
    assert not running.applies(epic, "clash")


def test_epic_answered_applies(running: Running):
    epic = an_epic(running, "blocked", came_from="in_progress")
    running.hand(Reply, epic, role="owner", text="This one")
    assert running.applies(epic, "answered") is None  # a model has to say so first
    assert (epic, "answered") in running.names()  # its story doesn't wait for the model


def test_epic_answered_does_not_apply(running: Running):
    epic = an_epic(running, "blocked", came_from="in_progress")
    assert running.applies(epic, "answered") is False
    running.script.says["answered"] = False
    running.hand(Reply, epic, role="owner", text="Let me check with Ada")
    running.run()
    assert running.state(epic) == "blocked"


# ---- epic: before it starts -----------------------------------------------------------------------------------------


def test_epic_agreed_applies(running: Running):
    epic = an_epic(running, "backlog", agreed=False)
    running.hand(Agree, epic, text="Yes, build it like that")
    assert running.names()[0] == (epic, "agreed")


def test_epic_agreed_does_not_apply(running: Running):
    epic = an_epic(running, "backlog", agreed=False)
    assert running.applies(epic, "agreed") is False
    running.script.says["agreed"] = False
    running.hand(Agree, epic, text="Drop the second story")
    assert running.names() == []
    running.script.says["agreed"] = True
    running.hand(Agree, epic, text="Yes")
    running.hand(WriteEpic, epic, title="Another title", text="What to do")
    assert running.applies(epic, "agreed") is False  # it changed after the yes


def test_epic_proposal_approved_applies(running: Running):
    story = StoryText("A story", "Text", {1: "A rule"})
    event = running.hand(WriteEpic, title="Faster", text="Text", stories=(story,), from_improvement=True)
    assert running.applies(running.core.created(event)[0], "proposal-approved")


def test_epic_proposal_approved_does_not_apply(running: Running):
    epic = an_epic(running, "backlog")
    assert not running.applies(epic, "proposal-approved")
    event = running.hand(WriteEpic, title="Faster", text="Text", from_improvement=True)
    assert not running.applies(running.core.created(event)[0], "proposal-approved")  # it has no stories yet
    story = StoryText("A story", "Text", {1: "A rule"})
    event = running.hand(WriteEpic, title="Smaller", text="Text", stories=(story,), from_improvement=True)
    epic, cancelled = running.core.created(event)
    running.hand(Cancel, cancelled)
    assert running.core.step_once(cancelled)
    assert not running.applies(epic, "proposal-approved")  # its only story is cancelled


def test_epic_started_applies(running: Running):
    epic = an_epic(running, "ready")
    running.hand(RoomForEpic, epic)
    running.hand(CheckedAgainstMain, epic)
    assert running.applies(epic, "started")


def test_epic_started_does_not_apply(running: Running):
    epic = an_epic(running, "ready")
    running.hand(CheckedAgainstMain, epic)
    assert not running.applies(epic, "started")
    running.hand(RoomForEpic, epic)
    running.hand(CheckedAgainstMain, epic, ok=False, text="It's built already")
    assert not running.applies(epic, "started")


# ---- epic: building and reviews -------------------------------------------------------------------------------------


def built(running: Running) -> int:
    world = World()
    epic = world.epic()
    world.task(world.story(epic, "product_review"), "done")
    running.save(world)
    return epic


@pytest.mark.rule("R7.1-1")
def test_epic_built_applies(running: Running):
    epic = built(running)
    running.hand(MainMoved, sha=MAIN)
    running.hand(MainBroughtIn, epic, ok=True, base=MAIN, sha=SHA)
    assert running.applies(epic, "built")


def test_epic_built_does_not_apply(running: Running):
    epic = built(running)
    assert not running.applies(epic, "built")
    running.hand(MainBroughtIn, epic, ok=True, base=MAIN, sha=SHA)
    running.hand(MainMoved, sha="m2")
    assert not running.applies(epic, "built")
    running.hand(MainBroughtIn, epic, ok=False, base="m2", text="A conflict")
    assert not running.applies(epic, "built")


def review(running: Running, ticket: int, role: str, *findings: Problem) -> None:
    running.hand(Review, ticket, role=role, sha=SHA, findings=findings)


def test_epic_product_approved_applies(running: Running):
    epic = an_epic(running, "product_review")
    review(running, epic, PM)
    assert [name for _, name in running.names()] == ["product-approved", "product-approved"]
    assert running.state(epic) == "code_review"


def test_epic_product_approved_does_not_apply(running: Running):
    epic = an_epic(running, "product_review")
    assert not running.applies(epic, "product-approved")
    review(running, epic, PM)
    assert not running.applies(epic, "product-approved")  # its story isn't done yet


def test_epic_product_findings_applies(running: Running):
    epic = an_epic(running, "product_review")
    review(running, epic, PM, WRONG)
    assert running.applies(epic, "product-findings")


def test_epic_product_findings_does_not_apply(running: Running):
    epic = an_epic(running, "product_review")
    assert not running.applies(epic, "product-findings")
    review(running, epic, PM)
    assert not running.applies(epic, "product-findings")


def test_epic_code_approved_applies(running: Running):
    epic = an_epic(running, "code_review")
    review(running, epic, DEV)
    assert running.applies(epic, "code-approved")


def test_epic_code_approved_does_not_apply(running: Running):
    epic = an_epic(running, "code_review")
    assert not running.applies(epic, "code-approved")
    review(running, epic, DEV, WRONG)
    assert not running.applies(epic, "code-approved")


def test_epic_code_findings_applies(running: Running):
    epic = an_epic(running, "code_review")
    review(running, epic, DEV, WRONG)
    assert running.applies(epic, "code-findings")


def test_epic_code_findings_does_not_apply(running: Running):
    epic = an_epic(running, "code_review")
    assert not running.applies(epic, "code-findings")
    review(running, epic, DEV)
    assert not running.applies(epic, "code-findings")


def test_epic_qa_approved_applies(running: Running):
    epic = an_epic(running, "qa_review")
    review(running, epic, QA)
    assert running.applies(epic, "qa-approved")


def test_epic_qa_approved_does_not_apply(running: Running):
    epic = an_epic(running, "qa_review")
    assert not running.applies(epic, "qa-approved")
    review(running, epic, QA, WRONG)
    assert not running.applies(epic, "qa-approved")


def test_epic_qa_findings_applies(running: Running):
    epic = an_epic(running, "qa_review")
    review(running, epic, QA, WRONG)
    assert running.applies(epic, "qa-findings")


def test_epic_qa_findings_does_not_apply(running: Running):
    epic = an_epic(running, "qa_review")
    assert not running.applies(epic, "qa-findings")
    review(running, epic, QA)
    assert not running.applies(epic, "qa-findings")


# ---- epic: CI and Release -------------------------------------------------------------------------------------------


def test_epic_ci_passed_applies(running: Running):
    epic = an_epic(running, "ci", turn=True)
    running.hand(CiResult, epic, ok=True, sha=SHA, base=MAIN)
    assert running.applies(epic, "ci-passed")


def test_epic_ci_passed_does_not_apply(running: Running):
    epic = an_epic(running, "ci", turn=True)
    assert not running.applies(epic, "ci-passed")
    running.hand(CiResult, epic, ok=True, sha=SHA, base=MAIN)
    running.hand(MainMoved, sha="m2")
    assert not running.applies(epic, "ci-passed")
    running.hand(CiResult, epic, ok=True, sha=SHA, base="m2")
    running.change("UPDATE ticket SET turn = 0 WHERE id = ?", epic)
    assert not running.applies(epic, "ci-passed")


@pytest.mark.rule("R7.4-3")
def test_epic_ci_failed_applies(running: Running):
    epic = an_epic(running, "ci", turn=True)
    running.hand(CiResult, epic, ok=False, sha=SHA, base=MAIN, findings=(WRONG,))
    assert running.applies(epic, "ci-failed")


def test_epic_ci_failed_does_not_apply(running: Running):
    epic = an_epic(running, "ci", turn=True)
    assert not running.applies(epic, "ci-failed")
    running.hand(CiResult, epic, ok=True, sha=SHA, base=MAIN)
    assert not running.applies(epic, "ci-failed")


@pytest.mark.rule("R7.4-7")
def test_epic_mr_findings_applies(running: Running):
    epic = an_epic(running, "ci")
    running.hand(MrComment, epic, author="Eve", text="This breaks for empty carts")
    assert running.applies(epic, "mr-findings") is None
    assert running.names() == [(epic, "mr-findings")]


def test_epic_mr_findings_does_not_apply(running: Running):
    epic = an_epic(running, "ci")
    assert running.applies(epic, "mr-findings") is False
    running.script.says["mr-findings"] = False
    running.hand(MrComment, epic, author="Eve", text="Why a queue?")
    assert running.names() == []


@pytest.mark.rule("R7.4-7")
def test_epic_mr_changes_requested_applies(running: Running):
    epic = an_epic(running, "ci")
    running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts")
    assert running.applies(epic, "mr-changes-requested")
    assert running.names() == [(epic, "mr-changes-requested")]


def test_epic_mr_changes_requested_does_not_apply(running: Running):
    epic = an_epic(running, "ci")
    assert not running.applies(epic, "mr-changes-requested")
    running.hand(MrChangesRequested, epic, author="Eve", text=" ")  # it says nothing
    assert not running.applies(epic, "mr-changes-requested")
    running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts")
    running.hand(MrReviewWithdrawn, epic, author="Eve")
    assert not running.applies(epic, "mr-changes-requested")


def test_epic_needs_explanation_applies(running: Running):
    epic = an_epic(running, "ci", turn=True)
    running.hand(MrChangesRequested, epic, author="Eve", text="")
    running.hand(CiResult, epic, ok=True, sha=SHA, base=MAIN)  # it isn't merged like that
    assert running.applies(epic, "needs-explanation")
    assert running.names() == [(epic, "needs-explanation")]


def test_epic_needs_explanation_does_not_apply(running: Running):
    epic = an_epic(running, "ci")
    assert not running.applies(epic, "needs-explanation")
    running.hand(MrChangesRequested, epic, author="Eve", text="")
    running.hand(MrReviewWithdrawn, epic, author="Ben")
    assert running.applies(epic, "needs-explanation")
    running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts")  # now it's said
    assert not running.applies(epic, "needs-explanation")


@pytest.mark.rule("R7.4-2")
def test_epic_main_moved_applies(running: Running):
    epic = an_epic(running, "release")
    running.hand(MainMoved, sha="m2")
    assert running.applies(epic, "main-moved")


@pytest.mark.rule("R7.4-2")
def test_epic_main_moved_applies_when_the_merge_is_blocked(running: Running):
    epic = an_epic(running, "release")
    running.hand(MergeResult, epic, ok=False, text="A required status is missing")
    assert running.applies(epic, "main-moved")


def test_epic_main_moved_does_not_apply(running: Running):
    epic = an_epic(running, "release")
    assert not running.applies(epic, "main-moved")
    running.hand(MainMoved, sha=MAIN)
    assert not running.applies(epic, "main-moved")


@pytest.mark.rule("R4.4-5")
def test_epic_merged_applies(running: Running):
    epic = an_epic(running, "release")
    running.hand(MergeResult, epic, ok=True, sha=SHA, base=MAIN)
    assert running.applies(epic, "merged")
    assert running.names() == [(epic, "merged")]


def test_epic_merged_does_not_apply(running: Running):
    epic = an_epic(running, "release")
    assert not running.applies(epic, "merged")
    running.hand(MergeResult, epic, ok=False, text="Refused")
    assert not running.applies(epic, "merged")


@pytest.mark.rule("R7.4-4")
def test_epic_needs_approval_applies(running: Running):
    epic = an_epic(running, "release", approval="owner")
    assert running.applies(epic, "needs-approval")


def test_epic_needs_approval_does_not_apply(running: Running):
    epic = an_epic(running, "release", approval="owner", approved=True)
    assert not running.applies(epic, "needs-approval")


# ---- epic: blocked --------------------------------------------------------------------------------------------------


def waiting_for(running: Running, approval: str) -> int:
    epic = an_epic(running, "release", approval=approval)
    assert running.names() == [(epic, "needs-approval")]
    return epic


@pytest.mark.rule("R7.4-4")
def test_epic_approved_applies(running: Running):
    epic = waiting_for(running, "owner")
    running.script.says["changes-wanted"] = False
    running.hand(Approval, epic, text="Ok, merge it")
    assert running.applies(epic, "approved") is None
    assert running.names() == [(epic, "approved")]


def test_epic_approved_does_not_apply(running: Running):
    epic = waiting_for(running, "owner")
    assert running.applies(epic, "approved") is False
    running.script.says |= {"approved": False, "changes-wanted": False}
    running.hand(Approval, epic, text="What happens to the old settings?")
    assert running.names() == []


@pytest.mark.rule("R7.4-4")
def test_epic_mr_approved_applies(running: Running):
    epic = waiting_for(running, "merge_request")
    running.hand(MrApprovals, epic, sha=SHA)
    assert running.applies(epic, "mr-approved")


def test_epic_mr_approved_does_not_apply(running: Running):
    epic = waiting_for(running, "merge_request")
    assert not running.applies(epic, "mr-approved")
    running.hand(MrApprovals, epic, sha=SHA)
    running.hand(MrApprovals, epic, sha=SHA, ok=False)
    assert not running.applies(epic, "mr-approved")


def test_epic_changes_wanted_applies(running: Running):
    epic = waiting_for(running, "owner")
    running.hand(Approval, epic, text="Not yet, the button has to go first")
    assert running.applies(epic, "changes-wanted") is None
    assert running.names() == [(epic, "changes-wanted")]


def test_epic_changes_wanted_does_not_apply(running: Running):
    epic = waiting_for(running, "owner")
    assert running.applies(epic, "changes-wanted") is False
    running.script.says["changes-wanted"] = False
    running.hand(Approval, epic, text="Merge it. Next I'd like a dark theme")
    assert running.names() == [(epic, "approved")]


@pytest.mark.rule("R7.4-7")
def test_epic_mr_findings_while_waiting_applies(running: Running):
    epic = waiting_for(running, "merge_request")
    running.hand(MrComment, epic, author="Eve", text="Please handle empty carts")
    assert running.names() == [(epic, "mr-findings-while-waiting")]


def test_epic_mr_findings_while_waiting_does_not_apply(running: Running):
    epic = waiting_for(running, "merge_request")
    assert running.applies(epic, "mr-findings-while-waiting") is False
    running.script.says["mr-findings-while-waiting"] = False
    running.hand(MrComment, epic, author="Eve", text="Nice")
    assert running.names() == []


@pytest.mark.rule("R7.4-7")
@pytest.mark.parametrize("waits_for", ["approval", "explanation"])
def test_epic_mr_changes_requested_while_waiting_applies(running: Running, waits_for: str):
    epic = waiting_for(running, "merge_request") if waits_for == "approval" else unexplained(running)
    running.hand(MrChangesRequested, epic, author="Ben", text="Handle empty carts")
    assert running.applies(epic, "mr-changes-requested-while-waiting")
    assert running.names() == [(epic, "mr-changes-requested-while-waiting")]
    assert running.script.asked == []


def test_epic_mr_changes_requested_while_waiting_does_not_apply(running: Running):
    epic = waiting_for(running, "merge_request")
    assert not running.applies(epic, "mr-changes-requested-while-waiting")
    running.hand(MrChangesRequested, epic, author="Ben", text="")
    assert not running.applies(epic, "mr-changes-requested-while-waiting")


def test_a_change_isnt_asked_for_while_the_epic_waits_for_an_answer(running: Running):
    epic = an_epic(running, "blocked", came_from="ci")
    running.hand(MrChangesRequested, epic, author="Ben", text="Handle empty carts")
    assert not running.applies(epic, "mr-changes-requested-while-waiting")


def unexplained(running: Running) -> int:
    """An epic that waits for what a review wants changed."""
    epic = an_epic(running, "ci", turn=True)
    running.hand(MrChangesRequested, epic, author="Eve", text="")
    assert running.names() == [(epic, "needs-explanation")]
    return epic


def test_epic_review_withdrawn_applies(running: Running):
    epic = unexplained(running)
    running.hand(MrReviewWithdrawn, epic, author="Eve")
    assert running.applies(epic, "review-withdrawn")
    assert running.names() == [(epic, "review-withdrawn")]
    assert running.state(epic) == "ci"


def test_epic_review_withdrawn_does_not_apply(running: Running):
    epic = unexplained(running)
    assert not running.applies(epic, "review-withdrawn")
    running.hand(MrChangesRequested, epic, author="Ben", text="")
    running.hand(MrReviewWithdrawn, epic, author="Eve")
    assert not running.applies(epic, "review-withdrawn")  # Ben hasn't said it either


# ---- epic: what somebody else does to its merge request -------------------------------------------------------------


PUSHED = {"what": "commits", "by": "Ben", "commit": "b1", "commits": ("Fix the button",)}
CLOSED = {"what": "closed", "by": "Ben", "commit": None, "commits": ()}


def interfered_with(running: Running, what: Mapping[str, object], state: str = "ci") -> int:
    epic = an_epic(running, state)
    running.hand(MrInterfered, epic, **what)
    assert (epic, "interfered") in running.names()
    return epic


@pytest.mark.rule("R9.1-7")
@pytest.mark.parametrize("state", ["in_progress", "product_review", "code_review", "qa_review", "ci", "release"])
def test_epic_interfered_applies(running: Running, state: str):
    epic = an_epic(running, state)
    running.hand(MrInterfered, epic, **PUSHED)
    assert running.applies(epic, "interfered")
    assert running.step(epic) is not None and running.state(epic) == "blocked"
    assert running.facts(epic).ticket.came_from == ("ci" if state == "release" else state)


@pytest.mark.parametrize("blocked_by", ["ask", "needs-approval", "needs-explanation", "interfered"])
def test_epic_interfered_applies_while_it_is_blocked(running: Running, blocked_by: str):
    match blocked_by:
        case "ask":
            epic = an_epic(running, "blocked", came_from="qa_review")
        case "needs-approval":
            epic = waiting_for(running, "owner")
        case "needs-explanation":
            epic = unexplained(running)
        case _:
            epic = interfered_with(running, CLOSED)
    assert running.facts(epic).ticket.blocked_by == blocked_by
    before = running.facts(epic).ticket.question
    running.hand(MrInterfered, epic, **PUSHED)
    assert running.applies(epic, "interfered")
    assert running.names() == [(epic, "interfered")]
    now = running.facts(epic).ticket
    assert now.came_from == ("qa_review" if blocked_by == "ask" else "ci") and now.question != before


def test_epic_interfered_does_not_apply(running: Running):
    epic = an_epic(running, "release")
    assert not running.applies(epic, "interfered")
    running.hand(TakeWork, epic, role="swarm", employee="swarm")
    running.hand(MrInterfered, epic, **PUSHED)
    assert not running.applies(epic, "interfered")  # the merge has begun
    running.hand(MergeResult, epic, ok=True, sha=SHA, base=MAIN)
    assert not running.applies(epic, "interfered")
    assert running.names() == [(epic, "merged")]


def test_epic_interfered_does_not_apply_twice(running: Running):
    epic = interfered_with(running, PUSHED)
    assert not running.applies(epic, "interfered")
    running.hand(Reply, epic, role="owner", text="Throw them away")
    running.script.says["import-wanted"] = False
    assert running.names() == [(epic, "drop-wanted")]
    assert not running.applies(epic, "interfered")


@pytest.mark.rule("R9.1-7")
def test_epic_import_wanted_applies(running: Running):
    epic = interfered_with(running, PUSHED)
    running.hand(Reply, epic, role="owner", text="Keep them")
    assert running.applies(epic, "import-wanted") is None
    assert running.names()[0] == (epic, "import-wanted")
    assert running.state(epic) == "in_progress"


def test_epic_import_wanted_does_not_apply(running: Running):
    epic = interfered_with(running, CLOSED)
    running.hand(Reply, epic, role="owner", text="Keep it")
    assert running.applies(epic, "import-wanted") is False  # there are no commits


@pytest.mark.rule("R9.1-7")
@pytest.mark.parametrize("state", ["product_review", "code_review", "qa_review", "ci", "release"])
def test_epic_drop_wanted_applies(running: Running, state: str):
    epic = interfered_with(running, PUSHED, state)
    running.script.says["import-wanted"] = False
    running.hand(Reply, epic, role="owner", text="Throw them away")
    assert running.applies(epic, "drop-wanted") is None
    assert running.names() == [(epic, "drop-wanted")]
    assert running.state(epic) == ("ci" if state == "release" else state)


def test_epic_drop_wanted_does_not_apply(running: Running):
    epic = interfered_with(running, PUSHED)
    assert running.applies(epic, "drop-wanted") is False  # you haven't said anything
    running.script.says |= {"import-wanted": False, "drop-wanted": False}
    running.hand(Reply, epic, role="owner", text="What did he change?")
    assert running.names() == [] and running.state(epic) == "blocked"


@pytest.mark.parametrize("what", ["closed", "branch_deleted"])
def test_epic_reopen_wanted_applies(running: Running, what: str):
    epic = interfered_with(running, CLOSED | {"what": what})
    running.hand(Reply, epic, role="owner", text="Open it again")
    assert running.applies(epic, "reopen-wanted") is None
    assert running.names() == [(epic, "reopen-wanted")]
    assert running.state(epic) == "ci"


def test_epic_reopen_wanted_does_not_apply(running: Running):
    epic = interfered_with(running, PUSHED)
    running.hand(Reply, epic, role="owner", text="Go on")
    assert running.applies(epic, "reopen-wanted") is False
    assert running.applies(epic, "answered") is False


@pytest.mark.rule("R9.1-2")
@pytest.mark.parametrize("state", [state.value for state in MACHINES[Level.EPIC].states if state not in FINAL])
def test_epic_merged_by_hand_applies(running: Running, state: str):
    epic = an_epic(running, state, **({"came_from": "in_progress"} if state == "blocked" else {}))
    running.hand(Cancel, epic)  # that comes too late
    running.hand(MrInterfered, epic, **PUSHED) if state not in ("backlog", "ready") else None
    running.hand(MrMergedByHand, epic, by="Ben", commit="m2", passed_ci=False)
    assert running.applies(epic, "merged-by-hand")
    assert running.step(epic) is not None and running.state(epic) == "done"


def test_epic_merged_by_hand_does_not_apply(running: Running):
    world = World()
    epic = world.epic()
    task = world.task(world.story(epic), "release")
    running.save(world)
    assert not running.applies(epic, "merged-by-hand")
    running.hand(MrMergedByHand, epic, by="Ben", commit="m2", passed_ci=True)
    assert not running.applies(epic, "merged-by-hand")  # the task's merge is finished first
    running.hand(MergeResult, task, role="swarm", ok=True, sha=SHA, merged="m1")
    assert running.step(task) is not None
    assert running.applies(epic, "merged-by-hand")


def after_follow_ups(running: Running, role: str = "swarm") -> int:
    """An epic that is asked about its open findings. The question of a role is one of its own."""
    world = World()
    epic = world.epic()
    world.task(world.story(epic), "done")
    world.finding(epic)
    running.save(world)
    with running.store.transaction() as con:
        result(con, epic, "question", role=role, asked="owner", text="How does it go on?")
    assert running.names()[0] == (epic, "ask")
    return epic


@pytest.mark.rule("R7.5-2")
def test_epic_findings_accepted_applies(running: Running):
    epic = after_follow_ups(running)
    running.script.says["answered"] = False
    running.hand(Reply, epic, role="owner", text="Leave those")
    assert running.applies(epic, "findings-accepted") is None
    assert (epic, "findings-accepted") in running.names()


def test_epic_findings_accepted_does_not_apply(running: Running):
    epic = after_follow_ups(running, role=DEV)
    running.hand(Reply, epic, role="owner", text="Leave those")
    assert running.applies(epic, "findings-accepted") is False  # it was only a question of the dev lead


# ---- epic: a part of it is merged ------------------------------------------------------------------------------------


def half_way(running: Running, state: str = "release", *, change: bool = False, **values: object) -> int:
    """An epic that has merged one of its two repositories."""
    world = World()
    epic = world.epic(state, **values)  # pyright: ignore[reportArgumentType]
    story = world.story(epic, "done")
    for repository in ("api", "web"):
        world.task(story, "done", repository=repository)
    first = world.task(epic, "done", kind="merge", repository="api")
    world.task(epic, kind="merge", repository="web", builds_on=[first])
    running.save(world)
    if change:
        running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts", repository="web")
        assert running.step(epic) is not None
    return epic


def test_epic_ready_at_once_applies(running: Running):
    epic = written(running)
    running.hand(ReadyFromImport, epic)
    assert running.applies(epic, "ready-at-once")
    assert running.step(epic) is not None and running.state(epic) == "ready"


def test_epic_ready_at_once_does_not_apply(running: Running):
    epic = written(running)
    assert not running.applies(epic, "ready-at-once")


def written(running: Running) -> int:
    given = running.hand(WriteEpic, title="Fix", text="Text", stories=(StoryText("A story", "Text", {1: "A rule"}),))
    return running.core.created(given)[0]


@pytest.mark.rule("R7.4-2")
def test_epic_ci_passed_half_way_applies(running: Running):
    epic = half_way(running)
    running.hand(MainMoved, sha="m2")
    running.hand(CiResult, epic, ok=True, sha=SHA, base="m2")
    assert running.applies(epic, "ci-passed-half-way")
    assert running.names() == [(epic, "ci-passed-half-way")]
    assert running.facts(epic).passed["ci"].base == "m2"


def test_epic_ci_passed_half_way_does_not_apply(running: Running):
    epic = half_way(running)
    assert not running.applies(epic, "ci-passed-half-way")  # there is nothing to test
    running.hand(MainMoved, sha="m2")
    running.hand(CiResult, epic, ok=False, sha=SHA, base="m2", findings=(WRONG,))
    assert not running.applies(epic, "ci-passed-half-way")


@pytest.mark.rule("R7.4-3")
def test_epic_ci_failed_half_way_applies(running: Running):
    epic = half_way(running)
    running.hand(MainMoved, sha="m2")
    running.hand(CiResult, epic, ok=False, sha=SHA, base="m2", findings=(WRONG,))
    assert running.applies(epic, "ci-failed-half-way")
    assert running.step(epic) is not None and running.state(epic) == "release"


def test_epic_ci_failed_half_way_does_not_apply(running: Running):
    epic = half_way(running)
    running.hand(MainMoved, sha="m2")
    running.hand(CiResult, epic, ok=True, sha=SHA, base="m2")
    assert not running.applies(epic, "ci-failed-half-way")


@pytest.mark.rule("R7.4-7")
def test_epic_mr_findings_half_way_applies(running: Running):
    epic = half_way(running)
    running.hand(MrComment, epic, author="Eve", text="This breaks for empty carts", repository="web")
    assert running.applies(epic, "mr-findings-half-way") is None
    assert running.step(epic) is not None and running.state(epic) == "release"


def test_epic_mr_findings_half_way_does_not_apply(running: Running):
    epic = half_way(running)
    assert running.applies(epic, "mr-findings-half-way") is False
    running.script.says["mr-findings-half-way"] = False
    running.hand(MrComment, epic, author="Eve", text="Why a queue?", repository="web")
    assert running.names() == []


@pytest.mark.rule("R7.4-7")
def test_epic_mr_changes_requested_half_way_applies(running: Running):
    epic = half_way(running)
    running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts", repository="web")
    assert running.applies(epic, "mr-changes-requested-half-way")
    assert running.step(epic) is not None and running.state(epic) == "release"


def test_epic_mr_changes_requested_half_way_does_not_apply(running: Running):
    epic = half_way(running)
    running.hand(TakeWork, epic, role="swarm", employee="swarm")
    running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts", repository="web")
    assert not running.applies(epic, "mr-changes-requested-half-way")  # the merge has begun


@pytest.mark.rule("R7.4-4")
def test_epic_mr_approved_half_way_applies(running: Running):
    epic = half_way(running, approval="merge_request")
    running.hand(MrApprovals, epic, sha=SHA)
    assert running.applies(epic, "mr-approved-half-way")
    assert running.names() == [(epic, "mr-approved-half-way")]


def test_epic_mr_approved_half_way_does_not_apply(running: Running):
    epic = half_way(running, approval="merge_request")
    assert not running.applies(epic, "mr-approved-half-way")
    running.hand(MrApprovals, epic, sha=SHA, ok=False)
    assert not running.applies(epic, "mr-approved-half-way")


def asked_half_way(running: Running) -> int:
    epic = half_way(running, approval="owner")
    assert running.names() == [(epic, "needs-approval")]
    return epic


@pytest.mark.rule("R7.4-4")
def test_epic_approved_half_way_applies(running: Running):
    epic = asked_half_way(running)
    running.script.says["changes-wanted-half-way"] = False
    running.hand(Approval, epic, text="Ok, merge the rest")
    assert running.applies(epic, "approved-half-way") is None
    assert running.names() == [(epic, "approved-half-way")]
    assert running.state(epic) == "release" and "ci" in running.facts(epic).passed


def test_epic_approved_half_way_does_not_apply(running: Running):
    epic = asked_half_way(running)
    assert running.applies(epic, "approved-half-way") is False
    running.script.says |= {"approved-half-way": False, "changes-wanted-half-way": False}
    running.hand(Approval, epic, text="What is still missing?")
    assert running.names() == [] and running.state(epic) == "blocked"


def test_epic_changes_wanted_half_way_applies(running: Running):
    epic = asked_half_way(running)
    running.hand(Approval, epic, text="Not yet, the button has to go first")
    assert running.applies(epic, "changes-wanted-half-way") is None
    assert running.step(epic) is not None and running.state(epic) == "release"
    assert running.facts(epic).open_change is not None


def test_epic_changes_wanted_half_way_does_not_apply(running: Running):
    epic = asked_half_way(running)
    assert running.applies(epic, "changes-wanted-half-way") is False
    assert running.applies(epic, "changes-wanted") is False


def pushed_half_way(running: Running, what: Mapping[str, object]) -> int:
    epic = half_way(running)
    running.hand(MrInterfered, epic, **what, repository="web")
    assert running.names() == [(epic, "interfered")]
    assert running.facts(epic).ticket.came_from == "release"
    return epic


@pytest.mark.rule("R9.1-7")
def test_epic_import_wanted_half_way_applies(running: Running):
    epic = pushed_half_way(running, PUSHED)
    running.hand(Reply, epic, role="owner", text="Keep them")
    assert running.applies(epic, "import-wanted-half-way") is None
    assert running.step(epic) is not None and running.state(epic) == "release"
    assert running.facts(epic).open_change is not None


def test_epic_import_wanted_half_way_does_not_apply(running: Running):
    epic = pushed_half_way(running, CLOSED)
    running.hand(Reply, epic, role="owner", text="Keep it")
    assert running.applies(epic, "import-wanted-half-way") is False  # there are no commits


# ---- story ----------------------------------------------------------------------------------------------------------


def test_story_cancel_applies(running: Running):
    story = a_story(running)
    running.hand(Cancel, story)
    assert running.applies(story, "cancel")


def test_story_cancel_does_not_apply(running: Running):
    world = World()
    story = world.story(world.epic())
    world.task(story, "release")
    running.save(world)
    assert not running.applies(story, "cancel")
    running.hand(Cancel, story)
    assert not running.applies(story, "cancel")


def test_story_ask_applies(running: Running):
    story = a_story(running)
    asks(running, story, DEV)
    assert running.applies(story, "ask")


def test_story_ask_does_not_apply(running: Running):
    story = a_story(running)
    running.hand(FailedTry, story, role=DEV, text="Lost the connection")
    assert not running.applies(story, "ask")


def test_story_clash_applies(tmp_path: Path):
    running = Running(tmp_path / "clash.db", machines=without_priority(Level.STORY, "cancel", "ask"))
    story = a_story(running)
    asks(running, story, DEV)
    running.hand(Cancel, story)
    assert running.applies(story, "clash")
    running.store.close()


def test_story_clash_does_not_apply(running: Running):
    story = a_story(running)
    asks(running, story, DEV)
    running.hand(Cancel, story)
    assert not running.applies(story, "clash")


def test_story_answered_applies(running: Running):
    story = a_story(running, "blocked", came_from="in_progress")
    running.hand(Reply, story, role="owner", text="This one")
    assert running.names() == [(story, "answered")]


def test_story_answered_does_not_apply(running: Running):
    story = a_story(running, "blocked", came_from="in_progress")
    assert running.applies(story, "answered") is False


def test_story_agreed_applies(running: Running):
    assert running.applies(a_story(running, "backlog", epic="ready"), "agreed")


def test_story_agreed_does_not_apply(running: Running):
    assert not running.applies(a_story(running, "backlog", epic="backlog"), "agreed")


def test_story_started_applies(running: Running):
    assert running.applies(a_story(running, "ready"), "started")


def test_story_started_does_not_apply(running: Running):
    assert not running.applies(a_story(running, "ready", epic="ready"), "started")


def test_story_built_applies(running: Running):
    world = World()
    story = world.story(world.epic(), rules=2)
    world.task(story, "done", covers=[1])
    world.task(story, "done", covers=[2])
    world.task(story, "cancelled")
    running.save(world)
    assert running.applies(story, "built")


@pytest.mark.parametrize("missing", ["plan", "task", "rule", "finding"])
@pytest.mark.rule("R4.4-2")
def test_story_built_does_not_apply(running: Running, missing: str):
    world = World()
    story = world.story(world.epic(), rules=2)
    if missing != "plan":
        world.task(story, "done", covers=[1])
        world.task(story, "ready" if missing == "task" else "done", covers=[1] if missing == "rule" else [2])
    if missing == "finding":
        world.finding(story)
    running.save(world)
    assert not running.applies(story, "built")


def reviewed(running: Running, *found: bool) -> list[int]:
    """The stories of an epic that the product manager reviewed, each with a finding or without."""
    world = World()
    epic = world.epic("product_review")
    stories = [world.story(epic, "product_review") for _ in found]
    for story in stories:
        world.task(story, "done")
    running.save(world)
    problems = [Problem("wrong", "here", "so", story) for story, bad in zip(stories, found, strict=True) if bad]
    review(running, epic, PM, *problems)
    return stories


def test_story_product_approved_applies(running: Running):
    fine, _ = reviewed(running, False, True)
    assert running.applies(fine, "product-approved")


def test_story_product_approved_does_not_apply(running: Running):
    assert not running.applies(a_story(running, "product_review", epic="product_review"), "product-approved")


def test_story_product_findings_applies(running: Running):
    fine, bad = reviewed(running, False, True)
    epic = running.facts(bad).epic.id
    assert running.core.step_once(epic)
    assert running.applies(bad, "product-findings") and not running.applies(bad, "product-approved")
    assert not running.applies(fine, "product-findings")


def test_story_product_findings_does_not_apply(running: Running):
    (bad,) = reviewed(running, True)
    assert not running.applies(bad, "product-findings")  # its epic isn't back in In Progress yet


# ---- task: the shared ones ------------------------------------------------------------------------------------------


def asked_to_cancel(running: Running, task: int) -> None:
    """What `ReplaceTask` saves before it asks the machine."""
    with running.store.transaction() as con:
        result(con, task, "cancel", role=DEV)


def test_task_cancel_applies(running: Running):
    task = a_task(running, "code_review")
    asked_to_cancel(running, task)
    assert running.applies(task, "cancel")


def test_task_cancel_does_not_apply(running: Running):
    task = a_task(running, "release")
    asked_to_cancel(running, task)
    assert not running.applies(task, "cancel")


def test_task_ask_applies(running: Running):
    task = a_task(running, "in_progress")
    asks(running, task, "coder")
    assert running.applies(task, "ask")


def test_task_ask_does_not_apply(running: Running):
    task = a_task(running, "in_progress")
    running.hand(FailedTry, task, role="coder", text="Lost the connection")
    assert not running.applies(task, "ask")


def test_task_clash_applies(tmp_path: Path):
    running = Running(tmp_path / "clash.db", machines=without_priority(Level.TASK, "cancel", "ask"))
    task = a_task(running, "in_progress")
    asks(running, task, "coder")
    asked_to_cancel(running, task)
    assert running.applies(task, "clash")
    running.store.close()


def test_task_clash_does_not_apply(running: Running):
    task = a_task(running, "in_progress")
    asks(running, task, "coder")
    asked_to_cancel(running, task)
    assert not running.applies(task, "clash")


def test_task_answered_applies(running: Running):
    task = a_task(running, "blocked", came_from="in_progress")
    running.hand(Reply, task, role=DEV, text="Use the existing table")
    assert running.applies(task, "answered") is None
    assert running.names() == [(task, "answered")]


def test_task_answered_does_not_apply(running: Running):
    world = World()
    story = world.story(world.epic())
    busy, blocked = world.task(story, "in_progress"), world.task(story, "blocked", came_from="in_progress")
    running.save(world)
    assert running.applies(blocked, "answered") is False
    running.hand(Reply, blocked, role=DEV, text="Use the existing table")
    assert running.names() == []  # the answer is saved, and the worktree is taken
    assert running.applies(blocked, "answered") is False
    assert len(running.script.asked) == 1
    asks(running, busy, "coder")
    assert running.names() == [(busy, "ask"), (blocked, "answered")]


# ---- task -----------------------------------------------------------------------------------------------------------


def test_task_take_applies(running: Running):
    world = World()
    story = world.story(world.epic())
    task = world.task(story, builds_on=[world.task(story, "done")])
    running.save(world)
    running.hand(TakeWork, task, role="coder", employee="Ada")
    assert running.applies(task, "take")


def test_task_repository_merged_applies(running: Running):
    epic = half_way(running)
    (task,) = [task.id for task in running.facts(epic).release_tasks if task.state == "ready"]
    running.hand(RepositoryMerged, epic, repository="web", sha="web-merged")
    assert running.applies(task, "repository-merged")
    assert running.names() == [(task, "repository-merged"), (epic, "merged")]


def test_task_repository_merged_does_not_apply(running: Running):
    epic = half_way(running)
    (task,) = [task.id for task in running.facts(epic).release_tasks if task.state == "ready"]
    assert not running.applies(task, "repository-merged")
    with pytest.raises(NotAllowed):
        running.hand(RepositoryMerged, epic, repository="api", sha="api-again")
    assert not running.applies(task, "repository-merged")


def waiting_task(running: Running) -> int:
    world = World()
    epic = world.epic("release")
    world.task(world.story(epic, "done"), "done", repository="api")
    task = world.task(epic, kind="wait", builds_on=[world.task(epic, "done", kind="merge", repository="api")])
    running.save(world)
    return task


def test_task_wait_over_applies(running: Running):
    task = waiting_task(running)
    running.hand(WaitOver, task)
    assert running.applies(task, "wait-over")
    assert (task, "wait-over") in running.names()


def test_task_wait_over_does_not_apply(running: Running):
    assert not running.applies(waiting_task(running), "wait-over")


def test_task_said_over_applies(running: Running):
    task = waiting_task(running)
    running.hand(WaitOver, task, role="owner", text="It's there")
    assert running.applies(task, "said-over") is None  # a model decides
    assert (task, "said-over") in running.names()


def test_task_said_over_does_not_apply(running: Running):
    task = waiting_task(running)
    assert running.applies(task, "said-over") is False
    running.script.says["said-over"] = False
    running.hand(WaitOver, task, role="owner", text="Tomorrow")
    assert running.names() == []
    assert running.applies(task, "said-over") is False


def test_task_take_does_not_apply(running: Running):
    world = World()
    story = world.story(world.epic())
    first = world.task(story)
    second = world.task(story, builds_on=[first])
    third = world.task(story)
    running.save(world)
    assert not running.applies(first, "take")  # no coder is there
    for task in (second, third):
        with running.store.transaction() as con:
            con.execute("INSERT INTO event (at) VALUES ('now')")
            con.execute(
                """INSERT INTO work (id, ticket, visit, role, employee)
                  SELECT (SELECT max(id) FROM event), id, visit, 'coder', 'Ada' FROM ticket WHERE id = ?""",
                (task,),
            )
    assert not running.applies(second, "take")  # what it builds on isn't merged
    assert running.applies(third, "take")
    assert running.core.step_once(third)
    assert not running.applies(first, "take")  # and now the worktree is taken


def test_task_built_applies(running: Running):
    task = a_task(running, "in_progress")
    running.hand(Commit, task, sha=SHA, branch="b", tests={1: ("test_1",)})
    running.hand(CheckResult, task, sha=SHA, ok=True)
    assert running.applies(task, "built")


def test_task_built_does_not_apply(running: Running):
    task = a_task(running, "in_progress")
    assert not running.applies(task, "built")
    running.hand(Commit, task, sha=SHA, branch="b", tests={1: ("test_1",)})
    assert not running.applies(task, "built")
    running.hand(CheckResult, task, sha=SHA, ok=False)
    assert not running.applies(task, "built")
    running.hand(CheckResult, task, sha=SHA, ok=True)
    running.hand(Commit, task, sha="c2", branch="b")
    assert not running.applies(task, "built")  # check passed on another commit


def test_task_code_approved_applies(running: Running):
    task = a_task(running, "code_review")
    review(running, task, DEV)
    assert running.applies(task, "code-approved")


def test_task_code_approved_does_not_apply(running: Running):
    task = a_task(running, "code_review")
    assert not running.applies(task, "code-approved")
    review(running, task, DEV, WRONG)
    assert not running.applies(task, "code-approved")


def test_task_code_findings_applies(running: Running):
    task = a_task(running, "code_review")
    review(running, task, DEV, WRONG)
    assert running.applies(task, "code-findings")


def test_task_code_findings_does_not_apply(running: Running):
    task = a_task(running, "code_review")
    assert not running.applies(task, "code-findings")
    review(running, task, DEV)
    assert not running.applies(task, "code-findings")


def test_task_qa_approved_applies(running: Running):
    task = a_task(running, "qa_review")
    review(running, task, QA)
    assert running.applies(task, "qa-approved")


def test_task_qa_approved_does_not_apply(running: Running):
    task = a_task(running, "qa_review", requires_ci=True)
    assert not running.applies(task, "qa-approved")
    review(running, task, QA)
    assert not running.applies(task, "qa-approved")


@pytest.mark.rule("R6.5-2")
def test_task_qa_approved_to_ci_applies(running: Running):
    task = a_task(running, "qa_review", requires_ci=True)
    review(running, task, QA)
    assert running.applies(task, "qa-approved-to-ci")


def test_task_qa_approved_to_ci_does_not_apply(running: Running):
    task = a_task(running, "qa_review")
    review(running, task, QA)
    assert not running.applies(task, "qa-approved-to-ci")


NEEDS_PLAN = Problem("the plan is wrong", "here", "so", needs_plan=True)


@pytest.mark.rule("R6.2-4")
def test_task_qa_findings_applies(running: Running):
    task = a_task(running, "qa_review")
    review(running, task, QA, WRONG)
    assert running.applies(task, "qa-findings")


def test_task_qa_findings_does_not_apply(running: Running):
    task = a_task(running, "qa_review")
    assert not running.applies(task, "qa-findings")
    review(running, task, QA, WRONG, NEEDS_PLAN)
    assert not running.applies(task, "qa-findings")


@pytest.mark.rule("R6.2-4")
def test_task_qa_findings_to_lead_applies(running: Running):
    task = a_task(running, "qa_review")
    review(running, task, QA, WRONG, NEEDS_PLAN)
    assert running.applies(task, "qa-findings-to-lead")


def test_task_qa_findings_to_lead_does_not_apply(running: Running):
    task = a_task(running, "qa_review")
    review(running, task, QA, WRONG)
    assert not running.applies(task, "qa-findings-to-lead")


def test_task_ci_passed_applies(running: Running):
    task = a_task(running, "ci", requires_ci=True)
    running.hand(CiResult, task, ok=True, sha=SHA)
    assert running.applies(task, "ci-passed")


def test_task_ci_passed_does_not_apply(running: Running):
    task = a_task(running, "ci", requires_ci=True)
    assert not running.applies(task, "ci-passed")
    running.hand(CiResult, task, ok=False, sha=SHA)
    assert not running.applies(task, "ci-passed")


@pytest.mark.rule("R6.5-3")
def test_task_ci_failed_applies(running: Running):
    task = a_task(running, "ci", requires_ci=True)
    running.hand(CiResult, task, ok=False, sha=SHA)
    assert running.applies(task, "ci-failed")


def test_task_ci_failed_does_not_apply(running: Running):
    task = a_task(running, "ci", requires_ci=True)
    assert not running.applies(task, "ci-failed")
    running.hand(CiResult, task, ok=True, sha=SHA)
    assert not running.applies(task, "ci-failed")


# ---- task: what somebody else does to its draft ---------------------------------------------------------------------


def draft_changed(running: Running, what: Mapping[str, object], *, busy: bool = False) -> int:
    """A task in CI, whose draft somebody else has changed. `busy`: meanwhile, another task has the worktree."""
    world = World()
    story = world.story(world.epic())
    task, other = world.task(story, "ci", requires_ci=True), world.task(story)
    running.save(world)
    running.hand(MrInterfered, task, **what)
    assert running.names() == [(task, "interfered")]
    if busy:
        running.hand(TakeWork, other, role="coder", employee="Ada")
        assert running.names() == [(other, "take")]
    return task


@pytest.mark.parametrize("what", [PUSHED, CLOSED])
def test_task_interfered_applies(running: Running, what: Mapping[str, object]):
    task = a_task(running, "ci", requires_ci=True)
    running.hand(CiResult, task, ok=True, sha=SHA)  # it would be merged otherwise
    running.hand(MrInterfered, task, **what)
    assert running.applies(task, "interfered")
    assert running.names() == [(task, "interfered")]
    now = running.facts(task).ticket
    assert (now.state, now.came_from) == ("blocked", "ci")


def test_task_interfered_applies_while_it_is_blocked(running: Running):
    task = draft_changed(running, CLOSED)
    before = running.facts(task).ticket.question
    running.hand(MrInterfered, task, **PUSHED)
    assert running.names() == [(task, "interfered")]
    now = running.facts(task).ticket
    assert now.came_from == "ci" and now.question != before


def test_task_interfered_does_not_apply(running: Running):
    task = a_task(running, "qa_review", requires_ci=True)
    running.hand(MrInterfered, task, **PUSHED)  # to the draft from before
    assert running.names() == []
    running.hand(Review, task, role=QA, sha=SHA)
    assert running.names() == [(task, "qa-approved-to-ci"), (task, "interfered")]
    assert not running.applies(task, "interfered")


@pytest.mark.parametrize("busy", [False, True])
def test_task_import_wanted_applies(running: Running, busy: bool):
    """It's built and reviewed again. That needs the worktree."""
    task = draft_changed(running, PUSHED, busy=busy)
    running.hand(Reply, task, role="owner", text="Keep them")
    assert running.applies(task, "import-wanted") is None
    if busy:
        assert running.names() == [] and running.facts(task).answered == {task}
        assert running.applies(task, "import-wanted") is False
        return
    assert running.names() == [(task, "import-wanted")]
    assert running.state(task) == "in_progress" and running.facts(task).passed == {}


def test_task_import_wanted_does_not_apply(running: Running):
    task = draft_changed(running, CLOSED)
    running.hand(Reply, task, role="owner", text="Keep it")
    assert running.applies(task, "import-wanted") is False


@pytest.mark.parametrize("busy", [False, True])
def test_task_drop_wanted_applies(running: Running, busy: bool):
    task = draft_changed(running, PUSHED, busy=busy)
    running.script.says["import-wanted"] = False
    running.hand(Reply, task, role="owner", text="Throw them away")
    assert running.applies(task, "drop-wanted") is None
    assert running.names() == ([] if busy else [(task, "drop-wanted")])
    assert running.state(task) == ("blocked" if busy else "ci")


def test_task_drop_wanted_does_not_apply(running: Running):
    task = draft_changed(running, PUSHED)
    assert running.applies(task, "drop-wanted") is False  # you haven't said anything
    running.script.says |= {"import-wanted": False, "drop-wanted": False}
    running.hand(Reply, task, role="owner", text="What did he change?")
    assert running.names() == [] and running.state(task) == "blocked"


@pytest.mark.parametrize("busy", [False, True])
def test_task_reopen_wanted_applies(running: Running, busy: bool):
    task = draft_changed(running, CLOSED, busy=busy)
    running.hand(Reply, task, role="owner", text="Open it again")
    assert running.applies(task, "reopen-wanted") is None
    assert running.names() == ([] if busy else [(task, "reopen-wanted")])


def test_task_reopen_wanted_does_not_apply(running: Running):
    task = draft_changed(running, PUSHED)
    running.hand(Reply, task, role="owner", text="Go on")
    assert running.applies(task, "reopen-wanted") is False
    assert running.applies(task, "answered") is False


@pytest.mark.rule("R4.4-5")
def test_task_merged_applies(running: Running):
    task = a_task(running, "release")
    running.hand(MergeResult, task, role="swarm", ok=True, sha=SHA, merged="m1")
    assert running.applies(task, "merged")


def test_task_merged_does_not_apply(running: Running):
    task = a_task(running, "release")
    assert not running.applies(task, "merged")
    running.hand(MergeResult, task, role="swarm", ok=False, text="A conflict")
    assert not running.applies(task, "merged")


@pytest.mark.rule("R6.4-1", "R6.4-2")
def test_task_merge_failed_applies(running: Running):
    task = a_task(running, "release")
    running.hand(MergeResult, task, role="swarm", ok=False, text="A conflict")
    assert running.applies(task, "merge-failed")


def test_task_merge_failed_applies_after_three_failed_tries(running: Running):
    task = a_task(running, "release")
    for number in range(3):
        assert not running.applies(task, "merge-failed"), number
        running.hand(FailedTry, task, role="swarm", text="No connection")
    assert running.applies(task, "merge-failed")


def test_task_merge_failed_does_not_apply(running: Running):
    task = a_task(running, "release")
    running.hand(MergeResult, task, role="swarm", ok=True, sha=SHA, merged="m1")
    assert not running.applies(task, "merge-failed")
