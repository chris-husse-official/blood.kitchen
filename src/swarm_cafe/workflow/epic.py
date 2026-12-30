"""The machine of an epic: docs/implementation/workflow.md, "Epic"."""

from collections.abc import Callable

from swarm_cafe.workflow.plugins import Condition, code, llm, no, yes
from swarm_cafe.workflow.shared import (
    JUST_MERGED,
    TRIES,
    comes_first,
    import_or_drop,
    machine,
    on_latest_main,
    reopen,
    unbuilt,
    untested,
)
from swarm_cafe.workflow.types import (
    DEV_LEAD,
    FINAL,
    MERGE,
    OWNER,
    PRODUCT_MANAGER,
    QA_LEAD,
    SWARM,
    WAIT,
    Answer,
    Effect,
    Facts,
    Level,
    State,
    Transition,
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
    if facts.at_once:
        return no("it's Ready at once")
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


def _ready_at_once(facts: Facts) -> Answer:
    if not facts.at_once:
        return no("it doesn't come from an import")
    missing = unwritten(facts) or not_agreed(facts)
    return no(missing) if missing else yes("it comes from an import, and it's written")


def _started(facts: Facts) -> Answer:
    checked = facts.latest("main_checked")
    if facts.import_first is not None:
        return no(f"epic {facts.import_first} fixes the tests of an import first")
    if facts.latest("room") is None:
        return no("the swarm hasn't said that there is room")
    if checked is None or not checked.ok:
        return no("the product manager hasn't compared it with main, or found a problem")
    missing = not_agreed(facts)
    return no(missing) if missing else yes("there is room, and it still makes sense on the latest main")


# ---- building and reviews -------------------------------------------------------------------------------------------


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
    if facts.unsorted:
        return no(_unsorted(facts))
    if not on_latest_main(facts, ci.base):
        return no("main has moved since the suite passed")
    return yes("the suite passed on top of the latest main")


def _ci_failed(facts: Facts) -> Answer:
    ci = facts.latest("ci")
    if ci is None:
        return no("the suite hasn't run")
    return no("the suite passed") if ci.ok else yes("the CI agent found a real problem")


MERGE_FIRST = "a merge is finished first"
NOBODY_ASKED = "nobody asked for a change on the merge request"


def _change_asked_for(facts: Facts) -> Answer:
    return yes("somebody wrote on the merge request") if facts.requests else no(NOBODY_ASKED)


def _changes_requested(facts: Facts) -> Answer:
    says = [review.author for review in facts.requested]
    return yes(f"{says[0]} requests changes on the merge request") if says else no(NOBODY_ASKED)


def _needs_explanation(facts: Facts) -> Answer:
    silent = facts.unexplained
    return yes(f"{silent[0].author} requests changes, and doesn't say which") if silent else no(NOBODY_ASKED)


def _main_moved(facts: Facts) -> Answer:
    passed, merge = facts.passed.get("ci"), facts.latest("merge")
    if facts.half_way or facts.just_merged:
        return no("a part of it is merged already")
    if facts.release_tasks and facts.merging and merge is None and not facts.counts.tries:
        return no(MERGE_FIRST)  # it can be in main already, and has to be saved as that
    if facts.ticket.id in facts.cancelling and facts.worker is None:
        return yes("it's being cancelled, and no merge has begun")
    if passed is not None and not on_latest_main(facts, passed.base):
        return yes("main has moved")
    if facts.release_tasks and facts.unexplained and not facts.merge_begun:  # CI is where that is asked about
        return yes(_unexplained(facts))
    if merge is not None and not merge.ok:
        return yes("the merge is blocked")
    if facts.counts.tries >= TRIES:
        return yes(f"the merge failed {facts.counts.tries} times")
    return no("main hasn't moved, and nothing blocks the merge")


def _unexplained(facts: Facts) -> str:
    return f"{facts.unexplained[0].author} requests changes, and hasn't said which"


def _unsorted(facts: Facts) -> str:
    return f"a model hasn't said yet how much {facts.unsorted[0].author} wants changed"


def _asks_for_approval(facts: Facts) -> Answer:
    """Half way it asks only you, and only once nothing else is missing. For colleagues it waits in Release."""
    if facts.just_merged:
        return no(JUST_MERGED)
    if not facts.half_way:
        return _needs_approval(facts)
    if facts.epic.approval != "owner":
        return no("the approval isn't yours")
    if facts.next_change is not None:
        return no(f"task {facts.next_change.id} isn't done yet")
    first = untested(facts)
    return no(first) if first else _needs_approval(facts)


def _needs_approval(facts: Facts) -> Answer:
    if facts.epic.approval == "none":
        return no("the project doesn't require an approval")
    if "approval" in facts.passed:
        return no("it's approved")
    return yes("it needs an approval, and there is none that counts")


def _half_way(condition: Condition) -> Condition:
    """For an epic that stays in Release, since a part of it is merged already."""

    def there(facts: Facts) -> Answer:
        return condition(facts) if facts.half_way else no("nothing of it is merged yet")

    return there


def _not_half_way(condition: Condition) -> Condition:
    def not_there(facts: Facts) -> Answer:
        return no("a part of it is merged already") if facts.half_way else condition(facts)

    return not_there


def missing(facts: Facts, *, landed: bool = False) -> str | None:
    """What the next merge of a repository still needs. What came in after it began doesn't hold it up any more.

    `landed`: that merge is in main now. So it doesn't matter either that another main has moved meanwhile.
    """
    if facts.epic.state != S.RELEASE:
        return "the epic isn't in Release"
    if facts.open_change is not None:
        return f"task {facts.open_change.id} isn't done yet"
    untested_ = untested(facts)
    if untested_ and not (landed and "ci" in facts.passed):
        return untested_
    if facts.epic.approval != "none" and "approval" not in facts.passed:
        return "it needs an approval, and there is none that counts"
    if facts.merging:
        return None
    if facts.to_decide:
        return f"you haven't decided yet on what {facts.to_decide[0].author} wants changed"
    theirs = [one.by for one in facts.interference if not one.asked]
    if theirs:
        return f"you haven't been asked yet about what {theirs[0]} did"
    if facts.unexplained:
        return _unexplained(facts)
    if facts.unsorted:
        return _unsorted(facts)
    if facts.half_way and (
        facts.requests or facts.reviews or facts.wanted
    ):  # before that, it's taken up after the first merge
        return "somebody wrote on the merge request, and that isn't dealt with yet"
    return None


def waits_outside(facts: Facts) -> str | None:
    """What an epic in Release waits for, so that others go first. None: it has something to do itself."""
    if facts.ticket.state != S.RELEASE or facts.all_merged:
        return None
    if facts.merging or facts.worker is not None:  # what comes of it only counts in its turn
        return None
    open_ = [task for task in facts.release_tasks if task.state not in FINAL]
    next_ = [task for task in open_ if all(facts.tickets[on].state == S.DONE for on in task.builds_on)]
    next_ = [task for task in next_ if comes_first(facts, task) is None]
    # no merge can begin before what was asked for is done, or while the suite or colleagues wait for a change
    there = "approval" in facts.passed or facts.on_merge_request is not None and facts.on_merge_request.ok
    held = untested(facts) or facts.unexplained or facts.epic.approval != "none" and not there
    if facts.open_change is not None or facts.next_change is not None and held:
        next_ = [task for task in next_ if task.kind != MERGE]
    if next_ and all(task.kind == WAIT or task.id in facts.asks_you for task in next_):
        asks = next_[0].id in facts.asks_you
        return f"your answer on task {next_[0].id}" if asks else f"what task {next_[0].id} waits for"
    if not facts.half_way or facts.next_change is not None:
        return None
    if facts.unexplained:
        return "what a review wants changed"
    if facts.epic.approval == "merge_request" and untested(facts) is None and not there:
        return "an approval on the merge request"
    return None


def _ci_passed_half_way(facts: Facts) -> Answer:
    if facts.merging:
        return no(MERGE_FIRST)
    if facts.next_change is not None:
        return no(f"task {facts.next_change.id} isn't done yet")
    return _ci_passed(facts)


def _ci_failed_half_way(facts: Facts) -> Answer:
    return no(MERGE_FIRST) if facts.merging else _ci_failed(facts)


def _no_merge_runs(condition: Condition) -> Condition:
    def waiting(facts: Facts) -> Answer:
        return no(MERGE_FIRST) if facts.merge_begun else condition(facts)

    return waiting


def _merged(facts: Facts) -> Answer:
    if facts.release_tasks:
        if not facts.all_merged:
            return no("not all of its repositories are merged yet")
        if facts.unmerged:  # the plan makes sure of a merge for each
            return no(f"what it changed in {min(facts.unmerged)} isn't in main")
        return yes("all of its repositories are merged into main")
    if not any(result.kind == "merge" and result.ok for result in facts.results):
        return no("it isn't merged")
    if _needs_approval(facts).applies:
        return no("it was merged without the approval it needs")
    return yes("it's merged into main")


# ---- what somebody else did -----------------------------------------------------------------------------------------


def _merged_by_hand(facts: Facts) -> Answer:
    if facts.merged_by_hand is None:
        return no("nobody else merged it")
    if any(result.kind == "merge" and result.ok for result in facts.results):
        return no("the swarm has merged it already")
    merging = [task.id for task in facts.tasks if task.state == S.RELEASE]
    if merging:
        return no(f"the merge of task {merging[0]} is finished first")
    return yes(f"{facts.merged_by_hand} merged it")


def _wants_a_decision(facts: Facts) -> bool:
    """Whether somebody asks for a change that isn't small, and you haven't been asked about it yet.

    It waits until you've decided on what somebody did, or said what you want changed yourself."""
    me, yours = facts.ticket, ("changes-wanted", "changes-wanted-half-way")
    if facts.interference or all(one.asked for one in facts.to_decide) or any(map(facts.answers.get, yours)):
        return False
    waits = me.blocked_by in (None, "needs-approval", "needs-explanation", "interfered")
    return me.counts_as in (S.CI, S.RELEASE) and waits


def _interfered(facts: Facts) -> Answer:
    new = [one for one in facts.interference if not one.asked]
    if not new and not _wants_a_decision(facts):
        return no("nobody else has changed its branch or closed its merge request, or wants more than a small change")
    if facts.ticket.counts_as in (S.BACKLOG, S.READY):
        return no("it hasn't started")
    if facts.merge_begun or any(result.kind == "merge" and result.ok for result in facts.results):
        return no("its merge has begun")
    if facts.all_merged:
        return no("all of it is merged")
    if facts.just_merged:
        return no(JUST_MERGED)
    if not new:
        return yes(f"{facts.to_decide[0].author} wants more than a small change")
    return yes(f"{new[0].by} changed its branch or its merge request")


# ---- blocked --------------------------------------------------------------------------------------------------------


def _waiting_for_approval(facts: Facts, condition: Callable[[Facts], Answer]) -> Answer:
    if facts.ticket.blocked_by != "needs-approval":
        return no("it doesn't wait for an approval")
    return condition(facts)


def _while_waiting(condition: Condition) -> Condition:
    """For a change that is asked for while the epic waits for an approval, or for what should change."""

    def waiting(facts: Facts) -> Answer:
        if facts.ticket.blocked_by not in ("needs-approval", "needs-explanation"):
            return no("it waits neither for an approval nor for what should change")
        return condition(facts)

    return waiting


def _review_withdrawn(facts: Facts) -> Answer:
    if facts.ticket.blocked_by != "needs-explanation":
        return no("it doesn't wait for what should change")
    silent = facts.unexplained
    return no(f"{silent[0].author} still requests changes") if silent else yes("the review was withdrawn")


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


def _mr_approved_half_way(facts: Facts) -> Answer:
    """Also when you were asked before approvals were required there."""
    if facts.ticket.state == S.BLOCKED and facts.ticket.blocked_by != "needs-approval":
        return no("it doesn't wait for an approval")
    if facts.epic.approval != "merge_request":
        return no("the merge isn't approved on the merge request")
    if "approval" in facts.passed:
        return no("it's approved")
    there = facts.on_merge_request is not None and facts.on_merge_request.ok
    return yes("all approvals are there") if there else no("approvals are missing on the merge request")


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
CHANGED = (E.LOSE_CI, E.LOSE_APPROVAL, E.PLAN_CHANGES)  # half way: it stays in Release, and a task is planned at once
STARTED = (S.IN_PROGRESS, S.PRODUCT_REVIEW, S.CODE_REVIEW, S.QA_REVIEW, S.CI, S.RELEASE, S.BLOCKED)


def _in_order(*names: str | tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    """Each before all that follow. Nothing decides between those that stand together."""
    groups = [(name,) if isinstance(name, str) else name for name in names]
    return tuple(
        (name, other)
        for at, group in enumerate(groups)
        for name in group
        for later in groups[at + 1 :]
        for other in later
    )


def _by_somebody_else() -> list[Transition]:
    """They leave every state they can happen in."""
    asked = (E.QUESTION, E.DROP_REVIEW, E.LOSE_CI)
    return [
        *(code("merged-by-hand", state, S.DONE, _merged_by_hand, E.CANCEL_OPEN) for state in S if state not in FINAL),
        *(code("interfered", state, S.BLOCKED, _interfered, *asked, new_visit=False) for state in STARTED),
    ]


EPIC = machine(
    Level.EPIC,
    tuple(S),
    (
        *_by_somebody_else(),
        llm("agreed", S.BACKLOG, S.READY, _agreed, E.AGREE),
        code("proposal-approved", S.BACKLOG, S.READY, _proposal_approved),
        code("ready-at-once", S.BACKLOG, S.READY, _ready_at_once),
        code("started", S.READY, S.IN_PROGRESS, _started),
        code("built", S.IN_PROGRESS, S.PRODUCT_REVIEW, _built),
        code("product-approved", S.PRODUCT_REVIEW, S.CODE_REVIEW, _product_approved, E.PASS),
        code("product-findings", S.PRODUCT_REVIEW, S.IN_PROGRESS, _findings_of(PRODUCT_MANAGER), *BACK),
        code("code-approved", S.CODE_REVIEW, S.QA_REVIEW, _approved_by(DEV_LEAD), E.PASS),
        code("code-findings", S.CODE_REVIEW, S.IN_PROGRESS, _findings_of(DEV_LEAD), *BACK),
        code("qa-approved", S.QA_REVIEW, S.CI, _approved_by(QA_LEAD), E.PASS),
        code("qa-findings", S.QA_REVIEW, S.IN_PROGRESS, _findings_of(QA_LEAD), *BACK),
        code("ci-passed", S.CI, S.RELEASE, _ci_passed, E.PASS, E.LOSE_APPROVAL_IF_FIXED, E.PLAN_MERGES),
        code("ci-failed", S.CI, S.IN_PROGRESS, _ci_failed, *BACK),
        llm("mr-findings", S.CI, S.IN_PROGRESS, _change_asked_for, *BACK, E.FINDINGS_FROM_REQUESTS),
        code("mr-changes-requested", S.CI, S.IN_PROGRESS, _changes_requested, *BACK, E.FINDINGS_FROM_REQUESTS),
        code("needs-explanation", S.CI, S.BLOCKED, _needs_explanation, E.QUESTION, new_visit=False),
        code("main-moved", S.RELEASE, S.CI, _main_moved, E.LOSE_CI),
        code("merged", S.RELEASE, S.DONE, _merged),
        code("needs-approval", S.RELEASE, S.BLOCKED, _asks_for_approval, E.QUESTION, new_visit=False),
        code(
            "ci-passed-half-way",
            S.RELEASE,
            S.RELEASE,
            _half_way(_ci_passed_half_way),
            E.LOSE_CI,
            E.PASS,
            E.LOSE_APPROVAL_IF_FIXED,
        ),
        code("ci-failed-half-way", S.RELEASE, S.RELEASE, _half_way(_ci_failed_half_way), *CHANGED),
        llm(
            "mr-findings-half-way",
            S.RELEASE,
            S.RELEASE,
            _half_way(_no_merge_runs(_change_asked_for)),
            E.FINDINGS_FROM_REQUESTS,
            *CHANGED,
        ),
        code(
            "mr-changes-requested-half-way",
            S.RELEASE,
            S.RELEASE,
            _half_way(_no_merge_runs(_changes_requested)),
            E.FINDINGS_FROM_REQUESTS,
            *CHANGED,
        ),
        *(
            code("mr-approved-half-way", state, S.RELEASE, _half_way(_mr_approved_half_way), E.APPROVE)
            for state in (S.RELEASE, S.BLOCKED)
        ),
        llm("approved-half-way", S.BLOCKED, S.RELEASE, _half_way(_you_replied), E.APPROVE),
        llm(
            "changes-wanted-half-way",
            S.BLOCKED,
            S.RELEASE,
            _half_way(_you_replied),
            E.FINDING_FROM_REPLY,
            E.FINDINGS_FROM_REQUESTS,
            *CHANGED,
        ),
        llm("import-wanted-half-way", S.BLOCKED, S.RELEASE, _half_way(import_or_drop), E.FINDING_FROM_THEIRS, *CHANGED),
        llm("approved", S.BLOCKED, S.CI, _not_half_way(_you_replied), E.LOSE_CI, E.APPROVE),
        code("mr-approved", S.BLOCKED, S.CI, _not_half_way(_mr_approved), E.LOSE_CI, E.APPROVE),
        llm(
            "changes-wanted",
            S.BLOCKED,
            S.IN_PROGRESS,
            _not_half_way(_you_replied),
            *BACK,
            E.FINDING_FROM_REPLY,
            E.FINDINGS_FROM_REQUESTS,
        ),
        llm(
            "mr-findings-while-waiting",
            S.BLOCKED,
            S.IN_PROGRESS,
            _not_half_way(_while_waiting(_change_asked_for)),
            *BACK,
            E.FINDINGS_FROM_REQUESTS,
        ),
        code(
            "mr-changes-requested-while-waiting",
            S.BLOCKED,
            S.IN_PROGRESS,
            _not_half_way(_while_waiting(_changes_requested)),
            *BACK,
            E.FINDINGS_FROM_REQUESTS,
        ),
        code("review-withdrawn", S.BLOCKED, S.CI, _review_withdrawn),
        llm("import-wanted", S.BLOCKED, S.IN_PROGRESS, _not_half_way(import_or_drop), *BACK),
        llm("drop-wanted", S.BLOCKED, None, import_or_drop),
        llm("reopen-wanted", S.BLOCKED, None, reopen),
        llm("findings-accepted", S.BLOCKED, S.IN_PROGRESS, _findings_accepted, E.ACCEPT_FINDINGS),
    ),
    {
        S.CI: _in_order("mr-changes-requested", "mr-findings", "ci-failed", "needs-explanation", "ci-passed"),
        S.RELEASE: _in_order(
            "merged",
            "mr-changes-requested-half-way",
            "mr-findings-half-way",
            "ci-failed-half-way",
            "mr-approved-half-way",
            "ci-passed-half-way",
            "main-moved",
            "needs-approval",
        ),
        S.BLOCKED: (
            *_in_order(
                "changes-wanted",
                "mr-changes-requested-while-waiting",
                "mr-findings-while-waiting",
                ("approved", "mr-approved", "review-withdrawn"),
            ),
            ("import-wanted", "drop-wanted"),
            ("import-wanted-half-way", "drop-wanted"),
            *_in_order("changes-wanted-half-way", ("approved-half-way", "mr-approved-half-way")),
            ("answered", "findings-accepted"),
        ),
    },
)
