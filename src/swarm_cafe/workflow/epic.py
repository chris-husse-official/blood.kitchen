"""The machine of an epic: docs/implementation/workflow.md, "Epic"."""

from collections.abc import Callable

from swarm_cafe.workflow.plugins import Condition, code, llm, no, yes
from swarm_cafe.workflow.shared import TRIES, machine, unbuilt
from swarm_cafe.workflow.types import (
    DEV_LEAD,
    FINAL,
    OWNER,
    PRODUCT_MANAGER,
    QA_LEAD,
    SWARM,
    Answer,
    Effect,
    Facts,
    Level,
    State,
)

S, E = State, Effect


def unwritten(facts: Facts) -> str | None:
    """What an epic lacks before anybody can agree to it."""
    if not facts.stories:
        return "it has no stories"
    if all(story.state == S.CANCELLED for story in facts.stories):
        return "all its stories are cancelled"
    for story in facts.stories:
        if story.state != S.CANCELLED and not story.rules:
            return f"story {story.id} has no rules"
    return None


def not_agreed(facts: Facts) -> str | None:
    missing = [
        f"{ticket.level} {ticket.id}"
        for ticket in [facts.epic, *facts.stories]
        if ticket.state != S.CANCELLED and not ticket.agreed
    ]
    return f"you haven't agreed to the current version of {', '.join(missing)}" if missing else None


# ---- before it starts -----------------------------------------------------------------------------------------------


def _agreed(facts: Facts) -> Answer:
    said = facts.latest("agreement")
    if facts.epic.from_improvement:
        return no("it comes from an improvement you approved")
    if said is None:
        return no("you haven't said anything about it yet")
    if said.id < facts.written:
        return no("it changed after what you said about it")
    missing = unwritten(facts)
    return no(missing) if missing else yes("you said something about it and its stories")


def _proposal_approved(facts: Facts) -> Answer:
    if not facts.epic.from_improvement:
        return no("it doesn't come from an improvement")
    missing = unwritten(facts) or not_agreed(facts)
    return no(missing) if missing else yes("you approved the improvement, and it's written")


def _started(facts: Facts) -> Answer:
    checked = facts.latest("main_checked")
    if facts.latest("room") is None:
        return no("the swarm hasn't said that there is room")
    if checked is None or not checked.ok:
        return no("the product manager hasn't compared it with main, or found a problem")
    missing = not_agreed(facts)
    return no(missing) if missing else yes("there is room, and it still makes sense on the latest main")


# ---- building and reviews -------------------------------------------------------------------------------------------


def on_latest_main(facts: Facts, base: str | None) -> bool:
    return facts.main is None or base == facts.main


def _built(facts: Facts) -> Answer:
    missing = unbuilt(facts)
    if missing:
        return no(missing)
    brought_in = facts.latest("main_in")
    if brought_in is None or not brought_in.ok:
        return no("main hasn't been brought in")
    if not on_latest_main(facts, brought_in.base):
        return no("main has moved since it was brought in")
    return yes("everything is built, and the latest main is in")


def _approved_by(role: str) -> Condition:
    def condition(facts: Facts) -> Answer:
        review = facts.latest("review", role=role)
        if review is None:
            return no(f"the {role} hasn't reviewed it")
        return yes(f"the {role} has no findings") if review.ok else no(f"the {role} has findings")

    return condition


def _findings_of(role: str) -> Condition:
    def condition(facts: Facts) -> Answer:
        review = facts.latest("review", role=role)
        if review is None:
            return no(f"the {role} hasn't reviewed it")
        return no(f"the {role} has no findings") if review.ok else yes(f"the {role} has findings")

    return condition


def _product_approved(facts: Facts) -> Answer:
    review = _approved_by(PRODUCT_MANAGER)(facts)
    waiting = [story.id for story in facts.stories if story.state not in FINAL]
    return no(f"story {waiting[0]} isn't done yet") if review.applies and waiting else review


# ---- CI and Release -------------------------------------------------------------------------------------------------


def _ci_passed(facts: Facts) -> Answer:
    ci = facts.latest("ci")
    if not facts.epic.turn:
        return no("it's not its turn")
    if ci is None or not ci.ok:
        return no("the suite hasn't passed")
    if not on_latest_main(facts, ci.base):
        return no("main has moved since the suite passed")
    return yes("the suite passed on top of the latest main")


def _ci_failed(facts: Facts) -> Answer:
    ci = facts.latest("ci")
    if ci is None:
        return no("the suite hasn't run")
    return no("the suite passed") if ci.ok else yes("the CI agent found a real problem")


def _change_asked_for(facts: Facts) -> Answer:
    if not facts.requests:
        return no("nobody asked for a change on the merge request")
    return yes("somebody wrote on the merge request")


def _main_moved(facts: Facts) -> Answer:
    passed, merge = facts.passed.get("ci"), facts.latest("merge")
    if facts.ticket.id in facts.cancelling and facts.worker is None:
        return yes("it's being cancelled, and no merge has begun")
    if passed is not None and not on_latest_main(facts, passed.base):
        return yes("main has moved")
    if merge is not None and not merge.ok:
        return yes("the merge is blocked")
    if facts.counts.tries >= TRIES:
        return yes(f"the merge failed {facts.counts.tries} times")
    return no("main hasn't moved, and nothing blocks the merge")


def _needs_approval(facts: Facts) -> Answer:
    if facts.epic.approval == "none":
        return no("the project doesn't require an approval")
    if "approval" in facts.passed:
        return no("it's approved")
    return yes("it needs an approval, and there is none that counts")


def _merged(facts: Facts) -> Answer:
    if not any(result.kind == "merge" and result.ok for result in facts.results):
        return no("it isn't merged")
    if _needs_approval(facts).applies:
        return no("it was merged without the approval it needs")
    return yes("it's merged into main")


# ---- blocked --------------------------------------------------------------------------------------------------------


def _waiting_for_approval(facts: Facts, condition: Callable[[Facts], Answer]) -> Answer:
    if facts.ticket.blocked_by != "needs-approval":
        return no("it doesn't wait for an approval")
    return condition(facts)


def _you_replied(facts: Facts) -> Answer:
    def replied(facts: Facts) -> Answer:
        if facts.epic.approval != "owner":
            return no("the approval is given on the merge request")
        return yes("you replied") if facts.replies else no("you haven't replied yet")

    return _waiting_for_approval(facts, replied)


def _mr_approved(facts: Facts) -> Answer:
    def approved(facts: Facts) -> Answer:
        if facts.epic.approval != "merge_request":
            return no("the approval is yours, in the chat")
        there = facts.on_merge_request is not None and facts.on_merge_request.ok
        return yes("all approvals are there") if there else no("approvals are missing on the merge request")

    return _waiting_for_approval(facts, approved)


def _change_asked_for_while_waiting(facts: Facts) -> Answer:
    return _waiting_for_approval(facts, _change_asked_for)


def _findings_accepted(facts: Facts) -> Answer:
    question = facts.question
    after_follow_ups = question is not None and (question.role, question.asked) == (SWARM, OWNER)
    after_follow_ups = after_follow_ups and not facts.passed_on
    if facts.ticket.blocked_by != "ask" or facts.ticket.came_from != S.IN_PROGRESS or not after_follow_ups:
        return no("it wasn't blocked after too many follow-ups")
    if not any(reply.role == OWNER for reply in facts.replies):
        return no("you haven't replied yet")
    if not facts.findings:
        return no("there is no open finding")
    for finding in facts.findings:
        tasks = facts.tasks if finding.ticket == facts.epic.id else facts.tasks_of(finding.ticket)
        if finding.lost or not any(task.state == S.DONE for task in tasks):
            return no(f"what is missing on ticket {finding.ticket} still has to be built")
    return yes("you replied, and every open finding is one that can stay as it is")


# ---- the machine ----------------------------------------------------------------------------------------------------

BACK = (E.LOSE_APPROVALS,)

EPIC = machine(
    Level.EPIC,
    tuple(S),
    (
        llm("agreed", S.BACKLOG, S.READY, _agreed, E.AGREE),
        code("proposal-approved", S.BACKLOG, S.READY, _proposal_approved),
        code("started", S.READY, S.IN_PROGRESS, _started),
        code("built", S.IN_PROGRESS, S.PRODUCT_REVIEW, _built),
        code("product-approved", S.PRODUCT_REVIEW, S.CODE_REVIEW, _product_approved, E.PASS),
        code("product-findings", S.PRODUCT_REVIEW, S.IN_PROGRESS, _findings_of(PRODUCT_MANAGER), *BACK),
        code("code-approved", S.CODE_REVIEW, S.QA_REVIEW, _approved_by(DEV_LEAD), E.PASS),
        code("code-findings", S.CODE_REVIEW, S.IN_PROGRESS, _findings_of(DEV_LEAD), *BACK),
        code("qa-approved", S.QA_REVIEW, S.CI, _approved_by(QA_LEAD), E.PASS),
        code("qa-findings", S.QA_REVIEW, S.IN_PROGRESS, _findings_of(QA_LEAD), *BACK),
        code("ci-passed", S.CI, S.RELEASE, _ci_passed, E.PASS, E.LOSE_APPROVAL_IF_FIXED),
        code("ci-failed", S.CI, S.IN_PROGRESS, _ci_failed, *BACK),
        llm("mr-findings", S.CI, S.IN_PROGRESS, _change_asked_for, *BACK, E.FINDINGS_FROM_REQUESTS),
        code("main-moved", S.RELEASE, S.CI, _main_moved, E.LOSE_CI),
        code("merged", S.RELEASE, S.DONE, _merged),
        code("needs-approval", S.RELEASE, S.BLOCKED, _needs_approval, E.QUESTION, new_visit=False),
        llm("approved", S.BLOCKED, S.CI, _you_replied, E.LOSE_CI, E.APPROVE),
        code("mr-approved", S.BLOCKED, S.CI, _mr_approved, E.LOSE_CI, E.APPROVE),
        llm(
            "changes-wanted",
            S.BLOCKED,
            S.IN_PROGRESS,
            _you_replied,
            *BACK,
            E.FINDING_FROM_REPLY,
            E.FINDINGS_FROM_REQUESTS,
        ),
        llm(
            "mr-findings-while-waiting",
            S.BLOCKED,
            S.IN_PROGRESS,
            _change_asked_for_while_waiting,
            *BACK,
            E.FINDINGS_FROM_REQUESTS,
        ),
        llm("findings-accepted", S.BLOCKED, S.IN_PROGRESS, _findings_accepted, E.ACCEPT_FINDINGS),
    ),
    {
        S.CI: (("mr-findings", "ci-failed"), ("mr-findings", "ci-passed"), ("ci-failed", "ci-passed")),
        S.RELEASE: (("merged", "main-moved"), ("merged", "needs-approval"), ("main-moved", "needs-approval")),
        S.BLOCKED: (
            ("changes-wanted", "mr-findings-while-waiting"),
            ("changes-wanted", "approved"),
            ("changes-wanted", "mr-approved"),
            ("mr-findings-while-waiting", "approved"),
            ("mr-findings-while-waiting", "mr-approved"),
            ("answered", "findings-accepted"),
        ),
    },
)
