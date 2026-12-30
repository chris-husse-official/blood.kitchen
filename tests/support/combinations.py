"""Facts about a ticket in every combination that its transitions can tell apart, also those that never happen."""

import itertools
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.shared import REVIEWERS
from swarm_cafe.workflow.types import (
    CHANGE,
    CI_AGENT,
    CODER,
    DEV_LEAD,
    MERGE,
    OWNER,
    SWARM,
    WAIT,
    WORK,
    ChangeReview,
    Counts,
    Facts,
    Finding,
    Interference,
    Judgement,
    Level,
    Result,
    State,
    Ticket,
    WantedChange,
)

S = State
EPIC, STORY, TASK, EARLIER, MERGED, LAST, OPEN = range(1, 8)  # the numbers of the tickets
TICKET = Ticket(
    id=EPIC,
    level=Level.EPIC,
    parent=None,
    epic=EPIC,
    state=S.BACKLOG,
    came_from=None,
    blocked_by=None,
    question=None,
    visit=10,
    step=10,
    entered=10,
    priority=1,
    from_improvement=False,
    approval="none",
    turn=True,
    requires_ci=False,
    version=1,
    agreed=True,
    rules=frozenset(),
    builds_on=frozenset(),
    covers=frozenset(),
    fixes=frozenset(),
)
RESULT = Result(20, "commit", 1, None, None, "c1", None, None, None, None, None, False)
FINDING = Finding(1, EPIC, "wrong", lost=False)
YES = {t.name: True for machine in MACHINES.values() for t in machine.transitions if t.kind == "llm"}

type Results = tuple[Result, ...]


def _made(kind: str, ok: bool | None = True, role: str | None = None, *, needs_plan: bool = False) -> Result:
    return replace(RESULT, kind=kind, ok=ok, role=role, needs_plan=needs_plan)


def _handed_in(level: Level, state: State) -> list[Results]:
    """What the work of a state can leave behind, one after the other."""
    match state:
        case S.BACKLOG:
            return [(), (_made("agreement", None, OWNER),)]
        case S.READY if level == Level.TASK:
            waited, said = _made("waited", None, SWARM), _made("agreement", None, OWNER)
            return [(), (waited,), (said,), (said, waited)]
        case S.READY:
            room, checked = _made("room", None), _made("main_checked")
            return [(), (room,), (checked,), (room, checked), (room, replace(checked, ok=False))]
        case S.IN_PROGRESS:
            came_in = [(), (_made("main_in"),), (_made("main_in", False),)]
            commit = _made("commit", None, CODER)
            return [*came_in, (commit,), (commit, _made("check")), (commit, _made("check", False))]
        case S.CI:
            passed, failed = _made("ci", True, CI_AGENT), _made("ci", False, CI_AGENT)
            return [(), (passed,), (failed,), (passed, failed), (failed, passed)]
        case S.RELEASE:
            merged, blocked = _made("merge"), _made("merge", False)
            tested = [(_made("ci", ok, CI_AGENT),) for ok in (True, False)] if level == Level.EPIC else []
            return [(), (merged,), (blocked,), (merged, blocked), (blocked, merged), *tested]
        case state if state in REVIEWERS:
            fine, found = _made("review", True, REVIEWERS[state]), _made("review", False, REVIEWERS[state])
            return [(), (fine,), (found,), (replace(found, needs_plan=True),), (fine, found), (found, fine)]
        case _:
            return [()]


def _numbered(results: Results) -> Results:
    return tuple(replace(result, id=20 + place) for place, result in enumerate(results))


def _places(state: State) -> list[tuple[str | None, State | None]]:
    """What blocked a ticket, and where it came from."""
    if state != S.BLOCKED:
        return [(None, None)]
    return [("ask", S.IN_PROGRESS), ("clash", S.IN_PROGRESS), ("needs-approval", S.RELEASE)]


def _common(ticket: Ticket) -> Iterator[Facts]:
    """What every ticket can have: a request to cancel it, a question, failed tries, and a reply with every answer."""
    asked = replace(RESULT, id=30, kind="question", ok=None, role=SWARM, asked=OWNER)
    reply = replace(RESULT, id=31, kind="reply", ok=None, role=OWNER, text="Yes")
    replies = [(), (reply,)] if ticket.state == S.BLOCKED else [()]
    for results, cancelled, question, tries, said in itertools.product(
        _handed_in(ticket.level, ticket.state), (False, True), (False, True), (0, 3), replies
    ):
        yield Facts(
            ticket,
            {ticket.id: ticket},
            results=(*_numbered(results), *([asked] if question else [])),
            question=asked if ticket.state == S.BLOCKED else None,
            replies=said,
            cancelling=frozenset({ticket.id}) if cancelled else frozenset(),
            answers=YES,
            counts=Counts(tries=tries),
        )


def _by_somebody_else(state: State) -> list[dict[str, Any]]:
    """What somebody can have done to an epic's merge request, each as facts."""
    pushed, closed = Interference(50, "commits", "Ben", ("Fix",), False), Interference(51, "closed", "Ben", (), False)
    large = WantedChange(43, "Eve", "please", "large", asked=False, decided=None)
    decided = {S.IN_PROGRESS: [replace(large, decided=60)], S.BLOCKED: [replace(large, asked=True)]}.get(state, [])
    asked = [(replace(pushed, asked=True),), (replace(closed, asked=True),)] if state == S.BLOCKED else []
    return [
        {},
        {"reviews": (ChangeReview(41, "Eve", "please", "small"),)},
        {"reviews": (ChangeReview(41, "Eve", ""),)},
        {"reviews": (ChangeReview(41, "Eve", "please"),)},  # nobody has sorted it yet
        *({"wanted": (one,)} for one in (large, *decided)),
        *({"interference": there} for there in ((pushed,), *asked)),
        {"interference": (pushed,), "merged_by_hand": "Ben", "reviews": (ChangeReview(41, "Eve", "please", "small"),)},
    ]


def _half_way(state: State) -> list[list[Ticket]]:
    """The release tasks an epic can have: none, or one repository is merged and another one isn't, or both are."""
    if state not in {S.RELEASE, S.BLOCKED}:
        return [[]]
    task = replace(TICKET, level=Level.TASK, parent=EPIC, state=S.READY)
    first = replace(task, id=MERGED, kind=MERGE, repository="api", state=S.DONE)
    last = replace(task, id=LAST, kind=MERGE, repository="web", builds_on=frozenset({MERGED}))
    change = replace(task, id=OPEN, kind=CHANGE, repository="web", fixes=frozenset({1}))
    return [[], [first, last], [first, last, change], [first, replace(last, state=S.DONE)]]


def _epics(state: State) -> Iterator[Facts]:
    task = replace(TICKET, id=TASK, level=Level.TASK, state=S.DONE)
    own = [("needs-explanation", S.CI), ("interfered", S.CI), ("interfered", S.RELEASE)] if state == S.BLOCKED else []
    for (blocked_by, came_from), approval, improvement, turn, story in itertools.product(
        [*_places(state), *own],
        ("none", "owner", "merge_request"),
        (False, True) if state == S.BACKLOG else (False,),  # only there it matters where an epic comes from
        (False, True) if state == S.CI else (True,),
        (S.PRODUCT_REVIEW, S.DONE, S.CANCELLED) if state == S.PRODUCT_REVIEW else (S.DONE, S.CANCELLED),
    ):
        epic = replace(TICKET, state=state, blocked_by=blocked_by, came_from=came_from)
        epic = replace(epic, approval=approval, from_improvement=improvement, turn=turn)
        below = replace(TICKET, id=STORY, level=Level.STORY, parent=EPIC, state=story, rules=frozenset({1}))
        for facts, found, asked_for, approved, main, others, steps in itertools.product(
            _common(epic),
            (False, True),
            (False, True),
            (False, True),
            (None, "m2"),
            _by_somebody_else(state),
            _half_way(state),
        ):
            there, half_way = _made("approval"), bool(steps)
            yield replace(
                facts,
                tickets={EPIC: epic, STORY: below, TASK: task} | {step.id: step for step in steps},
                findings=(FINDING,) if found else (),
                requests=((40, "please"),) if asked_for else (),
                passed={"ci": _made("ci")} | ({"approval": there} if approved else {}),
                on_merge_request=there if approved or half_way else None,
                main=main,
                at_once=state == S.BACKLOG and found and not improvement,
                **others,
            )


def _stories(state: State) -> Iterator[Facts]:
    judgements = (None, Judgement(20, frozenset()), Judgement(20, frozenset({STORY})))
    for (blocked_by, came_from), epic, task, judgement in itertools.product(
        _places(state)[:2], (S.BACKLOG, S.READY, S.IN_PROGRESS, S.PRODUCT_REVIEW), (S.READY, S.DONE), judgements
    ):
        story = replace(TICKET, id=STORY, level=Level.STORY, parent=EPIC, state=state)
        story = replace(story, blocked_by=blocked_by, came_from=came_from)
        above = replace(TICKET, state=epic)
        below = replace(TICKET, id=TASK, level=Level.TASK, parent=STORY, state=task)
        for facts in _common(story):
            yield replace(facts, tickets={EPIC: above, STORY: story, TASK: below}, judgement=judgement)


def _tasks(state: State) -> Iterator[Facts]:
    own = [("interfered", S.CI)] if state == S.BLOCKED else []
    pushed, closed = Interference(50, "commits", "Ben", ("Fix",), False), Interference(51, "closed", "Ben", (), False)
    asked = [(replace(pushed, asked=True),), (replace(closed, asked=True),)] if state == S.BLOCKED else []
    for (blocked_by, came_from), requires_ci, worker, earlier, others, kind in itertools.product(
        [*_places(state)[:2], *own],
        (False, True),
        (None, CODER),
        (S.READY, S.DONE),
        [(), (pushed,), *asked],
        (WORK, MERGE, WAIT, CHANGE) if state == S.READY else (WORK,),
    ):
        epic = replace(TICKET, state=S.IN_PROGRESS if kind == WORK else S.RELEASE)
        story = replace(TICKET, id=STORY, level=Level.STORY, parent=EPIC, state=S.IN_PROGRESS)
        task = replace(TICKET, id=TASK, level=Level.TASK, parent=STORY, state=state, builds_on=frozenset({EARLIER}))
        task = replace(task, blocked_by=blocked_by, came_from=came_from, requires_ci=requires_ci, kind=kind)
        task = replace(task, repository=None if kind in (WORK, WAIT) else "web")
        before = replace(TICKET, id=EARLIER, level=Level.TASK, parent=STORY, state=earlier)
        for facts in _common(task):
            there = {EPIC: epic, STORY: story, TASK: task, EARLIER: before}
            question = facts.question and replace(facts.question, asked=DEV_LEAD)
            of_task = {"tickets": there, "worker": worker, "question": question, "interference": others}
            for merged in ((), ("web",)) if kind == MERGE else ((),):
                yield replace(facts, **of_task, in_main=frozenset(merged))


def combinations(level: Level, state: State) -> Iterator[Facts]:
    match level:
        case Level.EPIC:
            return _epics(state)
        case Level.STORY:
            return _stories(state)
        case Level.TASK:
            return _tasks(state)
