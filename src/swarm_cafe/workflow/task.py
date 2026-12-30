"""The machine of a task: docs/implementation/workflow.md, "Task"."""

from swarm_cafe.workflow.plugins import code, llm, no, yes
from swarm_cafe.workflow.shared import (
    TRIES,
    builds_on_done,
    can_go_back,
    change_left,
    import_or_drop,
    machine,
    reopen,
    too_early,
    worktree,
)
from swarm_cafe.workflow.types import (
    CHANGE,
    CODER,
    DEV_LEAD,
    MERGE,
    QA_LEAD,
    WAIT,
    Answer,
    Effect,
    Facts,
    Level,
    Result,
    State,
)

S, E = State, Effect


def _take(facts: Facts) -> Answer:
    if facts.ticket.kind in (MERGE, WAIT):
        return no("no coder works on it")
    if not builds_on_done(facts):
        return no("a task it builds on isn't merged yet")
    early = too_early(facts)
    if early:
        return no(early)
    taken = worktree(facts)
    if taken:
        return no(taken)
    return yes("a coder is free, and so is the worktree") if facts.worker == CODER else no("no coder has taken it")


def _in_release(facts: Facts, kind: str) -> str | None:
    """Why something that no agent works on can't be over yet."""
    if facts.ticket.kind != kind:
        return f"it's no task of the kind {kind}"
    return None if facts.epic.state == S.RELEASE else "its epic isn't in Release"


def _in_its_turn(facts: Facts) -> str | None:
    return None if builds_on_done(facts) else "a task it builds on isn't done yet"


def _repository_merged(facts: Facts) -> Answer:
    """Somebody else can merge it in another order. That counts, unless the release still changes it."""
    early = _in_release(facts, MERGE)
    if early:
        return no(early)
    where = facts.ticket.repository
    if where not in facts.in_main:
        return no(f"{where} isn't merged yet")
    change = change_left(facts, where)
    if change is not None:
        return no(f"task {change.id} still changes {where}, so it's merged again after that")
    if where in facts.in_order:
        return yes(f"{where} is in main")
    early = _in_its_turn(facts)
    if early:
        return no(early)
    if facts.missing:
        return no(facts.missing)
    return yes(f"{where} is in main")


def _wait_over(facts: Facts) -> Answer:
    early = _in_release(facts, WAIT) or _in_its_turn(facts)
    if early:
        return no(early)
    return yes("what it waits for has happened") if facts.latest("waited") else no("what it waits for hasn't happened")


def _said_over(facts: Facts) -> Answer:
    early = _in_release(facts, WAIT) or _in_its_turn(facts)
    if early:
        return no(early)
    return yes("you said something about it") if facts.latest("agreement") else no("you haven't said that it's there")


def _built(facts: Facts) -> Answer:
    commit, check = facts.latest("commit"), facts.latest("check")
    if commit is None:
        return no("the coder isn't finished")
    if commit.version not in (None, facts.ticket.version):
        return no("the plan changed after the commit")
    if check is None or check.id < commit.id:
        return no("check hasn't run on the commit")
    return yes("the coder is finished, and check passes") if check.ok else no("check failed")


def _review(facts: Facts, role: str) -> tuple[Result | None, str]:
    review = facts.latest("review", role=role)
    if review is None:
        return None, f"the {role} hasn't reviewed it"
    return review, f"the {role} has no findings" if review.ok else f"the {role} has findings"


def _code_approved(facts: Facts) -> Answer:
    review, reason = _review(facts, DEV_LEAD)
    return Answer(review is not None and bool(review.ok), reason)


def _code_findings(facts: Facts) -> Answer:
    review, reason = _review(facts, DEV_LEAD)
    return Answer(review is not None and not review.ok, reason)


def _qa_approved(facts: Facts) -> Answer:
    review, reason = _review(facts, QA_LEAD)
    if review is None or not review.ok:
        return no(reason)
    return no("it requires CI") if facts.ticket.requires_ci else yes(reason)


def _qa_approved_to_ci(facts: Facts) -> Answer:
    review, reason = _review(facts, QA_LEAD)
    if review is None or not review.ok:
        return no(reason)
    return yes(f"{reason}, and it requires CI") if facts.ticket.requires_ci else no("it doesn't require CI")


def _qa_findings(facts: Facts) -> Answer:
    review, reason = _review(facts, QA_LEAD)
    if review is None or review.ok:
        return no(reason)
    return no("a finding needs a new plan") if review.needs_plan else yes(f"{reason}, all within the plan")


def _qa_findings_to_lead(facts: Facts) -> Answer:
    review, reason = _review(facts, QA_LEAD)
    if review is None or review.ok:
        return no(reason)
    return yes("a finding needs a new plan") if review.needs_plan else no("a coder can fix all findings")


def _ci_passed(facts: Facts) -> Answer:
    ci = facts.latest("ci")
    if ci is None:
        return no("CI hasn't run")
    return yes("CI passed") if ci.ok else no("CI failed")


def _ci_failed(facts: Facts) -> Answer:
    ci = facts.latest("ci")
    if ci is None:
        return no("CI hasn't run")
    return no("CI passed") if ci.ok else yes("CI failed")


def _merged(facts: Facts) -> Answer:
    if facts.ticket.kind == CHANGE and facts.merging:  # what is merged there now was tested without this
        return no("a merge of its epic is finished first")
    merged = any(result.kind == "merge" and result.ok for result in facts.results)
    return yes("it's merged into the epic's branch") if merged else no("it isn't merged")


def _merge_failed(facts: Facts) -> Answer:
    if any(result.kind == "merge" and not result.ok for result in facts.results):
        return yes("there was a conflict, or check failed on the merged code")
    if facts.counts.tries >= TRIES:
        return yes(f"the merge failed {facts.counts.tries} times")
    return no("the merge hasn't failed")


def _interfered(facts: Facts) -> Answer:
    """Its draft is only there for CI. What was pushed to it before is asked about once the task is in CI again."""
    new = [one for one in facts.interference if not one.asked]
    if not new:
        return no("nobody else has changed its branch or closed its merge request")
    if facts.ticket.counts_as != S.CI:
        return no("it isn't in CI")
    return yes(f"{new[0].by} changed its branch or its merge request")


_ASKED = (E.QUESTION, E.DROP_REVIEW, E.LOSE_CI)

TASK = machine(
    Level.TASK,
    (S.READY, S.IN_PROGRESS, S.CODE_REVIEW, S.QA_REVIEW, S.CI, S.RELEASE, S.BLOCKED, S.DONE, S.CANCELLED),
    (
        code("take", S.READY, S.IN_PROGRESS, _take, E.START_WORK),
        code("repository-merged", S.READY, S.DONE, _repository_merged),
        code("wait-over", S.READY, S.DONE, _wait_over),
        llm("said-over", S.READY, S.DONE, _said_over, E.WAITED),
        code("built", S.IN_PROGRESS, S.CODE_REVIEW, _built),
        code("code-approved", S.CODE_REVIEW, S.QA_REVIEW, _code_approved, E.PASS),
        code("code-findings", S.CODE_REVIEW, S.IN_PROGRESS, _code_findings, E.LOSE_APPROVALS),
        code("qa-approved", S.QA_REVIEW, S.RELEASE, _qa_approved, E.PASS),
        code("qa-approved-to-ci", S.QA_REVIEW, S.CI, _qa_approved_to_ci, E.PASS),
        code("qa-findings", S.QA_REVIEW, S.IN_PROGRESS, _qa_findings, E.LOSE_APPROVALS),
        code(
            "qa-findings-to-lead",
            S.QA_REVIEW,
            S.BLOCKED,
            _qa_findings_to_lead,
            E.LOSE_APPROVALS,
            E.QUESTION,
            new_visit=False,
        ),
        code("ci-passed", S.CI, S.RELEASE, _ci_passed, E.PASS),
        code("ci-failed", S.CI, S.IN_PROGRESS, _ci_failed, E.LOSE_APPROVALS),
        code("interfered", S.CI, S.BLOCKED, _interfered, *_ASKED, new_visit=False),
        code("interfered", S.BLOCKED, S.BLOCKED, _interfered, *_ASKED, new_visit=False),
        llm("import-wanted", S.BLOCKED, S.IN_PROGRESS, import_or_drop, E.LOSE_APPROVALS, free=can_go_back),
        llm("drop-wanted", S.BLOCKED, None, import_or_drop, free=can_go_back),
        llm("reopen-wanted", S.BLOCKED, None, reopen, free=can_go_back),
        code("merged", S.RELEASE, S.DONE, _merged, E.EPIC_CHANGED),
        code("merge-failed", S.RELEASE, S.IN_PROGRESS, _merge_failed, E.LOSE_APPROVALS),
    ),
    {
        S.READY: (("wait-over", "said-over"),),
        S.RELEASE: (("merged", "merge-failed"),),
        S.BLOCKED: (("import-wanted", "drop-wanted"),),
    },
)
