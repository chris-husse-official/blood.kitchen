"""What all three machines have: cancelling, questions and clashes, and the way back from Blocked."""

from swarm_cafe.workflow.plugins import code, llm, no, yes
from swarm_cafe.workflow.types import (
    CI_AGENT,
    CODER,
    CODING,
    DEV_LEAD,
    FINAL,
    FROM_OUTSIDE,
    OWN_WAYS_OUT,
    OWNER,
    PRODUCT_MANAGER,
    QA_LEAD,
    SWARM,
    Answer,
    Effect,
    Facts,
    Level,
    Machine,
    State,
    Ticket,
    Transition,
)

TRIES, CHECKS, REVIEWS, FOLLOW_UPS = 3, 10, 10, 3  # with so many, a ticket is stuck


# ---- cancelling -----------------------------------------------------------------------------------------------------


def below(facts: Facts, ticket: Ticket) -> list[Ticket]:
    """What stops when a ticket is cancelled: it, everything open below it, and what builds on that, all the way."""
    if ticket.level == Level.EPIC:
        return [t for t in facts.tickets.values() if t.state not in FINAL]
    open_tasks = [t for t in facts.tasks if t.state not in FINAL]
    going = {t.id for t in open_tasks if ticket.id in (t.id, t.parent)}
    while more := {t.id for t in open_tasks if t.builds_on & going} - going:
        going |= more
    return [t for t in facts.tickets.values() if t.id in going or t.id == ticket.id]


def _cancel(facts: Facts) -> Answer:
    ticket = facts.ticket
    why = "somebody asked to cancel it"
    if ticket.id not in facts.cancelling:
        if {ticket.parent, ticket.epic} & facts.cancelling:
            return no("it's cancelled together with the one above it")
        if not _lost_its_stories(facts):
            return no("nobody asked to cancel it")
        why = "all its stories are cancelled"
    merging = [t.id for t in below(facts, ticket) if t.state == State.RELEASE]
    if merging:
        return no(f"the merge of ticket {merging[0]} is finished first")
    return yes(why)


def _lost_its_stories(facts: Facts) -> bool:
    """Whether nothing is left of an epic that was agreed to. Before that, it only waits for new stories."""
    me, stories = facts.ticket, facts.stories
    if me.level != Level.EPIC or me.counts_as == State.BACKLOG or not stories:
        return False
    return all(story.state == State.CANCELLED or story.id in facts.cancelling for story in stories)


# ---- questions ------------------------------------------------------------------------------------------------------


def stuck(facts: Facts) -> tuple[str, str] | None:
    """Who is asked when work doesn't get anywhere, and why. It's asked in In Progress, or where the tries failed."""
    counts, at = facts.counts, (facts.ticket.level, facts.ticket.state)
    if at == (Level.EPIC, State.IN_PROGRESS) and counts.follow_ups >= FOLLOW_UPS and facts.findings:
        return OWNER, f"after {counts.follow_ups} rounds of follow-ups there are still findings"
    if at == (Level.TASK, State.IN_PROGRESS):
        if counts.merges >= TRIES:
            return DEV_LEAD, f"its merge failed {counts.merges} times"
        if counts.checks >= CHECKS:
            return DEV_LEAD, f"check failed {counts.checks} times in a row"
        if counts.reviews >= REVIEWS:
            return DEV_LEAD, f"it had {counts.reviews} rounds of review"
    if counts.tries >= TRIES and at == (Level.EPIC, State.READY):
        return OWNER, f"{counts.tries} tries to start it failed"  # nothing in it is for the dev lead yet
    if counts.tries >= TRIES:
        return DEV_LEAD, f"{counts.tries} tries failed"
    return None


def _ask(facts: Facts) -> Answer:
    question = facts.open_question
    if question is not None:
        return yes(f"the work left a question for the {question.asked}")
    why = stuck(facts)
    return no("there is no question") if why is None else yes(f"it's stuck: {why[1]}")


def _answered(facts: Facts) -> Answer:
    waits_for = OWN_WAYS_OUT.get(facts.ticket.blocked_by or "")
    if waits_for is not None:
        return no(f"it waits for {waits_for}")
    return yes("there is a reply") if facts.replies else no("nobody has replied yet")


def worktree(facts: Facts) -> str | None:
    """The reason why a task can't have the epic's worktree now. Tasks whose question is settled come first."""
    busy = [t.id for t in facts.tasks if t.state in CODING]
    if busy:
        return f"task {busy[0]} has the epic's worktree"
    first = min(facts.answered, default=None)
    if first is not None and first != facts.ticket.id:
        return f"task {first} was answered and goes on first"
    return None


def can_go_back(facts: Facts) -> Answer:
    if facts.ticket.level == Level.TASK and facts.ticket.came_from in CODING:
        taken = worktree(facts)
        if taken is not None:
            return no(f"the question is settled, but {taken}")
    return yes("nothing is in the way")


# ---- what somebody else did to a merge request ----------------------------------------------------------------------


def _you_answered(facts: Facts, *, commits: bool) -> Answer:
    """Whether you've said what should happen, after commits or after something else."""
    if facts.ticket.blocked_by != "interfered":
        return no("nobody else has changed its branch or closed its merge request")
    pushed = any(one.what == "commits" for one in facts.interference if one.asked)
    if pushed is not commits:
        return no("commits were pushed to its branch" if pushed else "nobody else pushed commits to its branch")
    return yes("you replied") if facts.replies else no("you haven't replied yet")


def import_or_drop(facts: Facts) -> Answer:
    return _you_answered(facts, commits=True)


def reopen(facts: Facts) -> Answer:
    return _you_answered(facts, commits=False)


# ---- the machines ---------------------------------------------------------------------------------------------------


def machine(
    level: Level,
    states: tuple[State, ...],
    own: tuple[Transition, ...],
    priorities: dict[State, tuple[tuple[str, str], ...]],
) -> Machine:
    """A machine with the shared transitions, and their priorities: `cancel` before `ask` before everything else.

    Only what somebody else did to a merge request comes even before that.
    """
    transitions: list[Transition] = []
    every: dict[State, tuple[tuple[str, str], ...]] = {}
    for state in states:
        there: list[Transition] = []
        if state not in FINAL:
            there.append(code("cancel", state, State.CANCELLED, _cancel, Effect.CANCEL_BELOW))
        if state not in FINAL | {State.BLOCKED, State.RELEASE}:
            there.append(code("ask", state, State.BLOCKED, _ask, Effect.QUESTION, new_visit=False))
            # `choose` finds a clash, since only it knows what else applies
            effects = (Effect.QUESTION, Effect.DROP_REVIEW)
            there.append(code("clash", state, State.BLOCKED, lambda _: no("never asked"), *effects, new_visit=False))
        if state == State.BLOCKED:
            there.append(llm("answered", state, None, _answered, free=can_go_back, new_visit=False))
        there += [t for t in own if t.source == state]
        names = [t.name for t in there]
        first = [name for name in (*FROM_OUTSIDE, "cancel", "ask") if name in names]
        pairs = [(name, other) for at, name in enumerate(first) for other in names if other not in first[: at + 1]]
        every[state] = (*pairs, *priorities.get(state, ()))
        transitions += there
    return Machine(level, states, tuple(transitions), every)


# ---- waiting --------------------------------------------------------------------------------------------------------

REVIEWERS = {State.PRODUCT_REVIEW: PRODUCT_MANAGER, State.CODE_REVIEW: DEV_LEAD, State.QA_REVIEW: QA_LEAD}


def has_to_act(facts: Facts) -> str | None:
    """The role that brings a ticket forward, or the swarm itself. None: it waits for other tickets."""
    ticket = facts.ticket
    if ticket.state == State.BLOCKED:
        settled = ticket.id in facts.answered  # it only waits for the worktree
        return None if settled or facts.question is None else facts.question.asked
    if ticket.level == Level.STORY:
        plans = ticket.state == State.IN_PROGRESS and (not facts.tasks_of(ticket.id) or facts.findings_of(ticket.id))
        return DEV_LEAD if plans else None
    if ticket.state in REVIEWERS:
        return REVIEWERS[ticket.state]
    if ticket.state == State.RELEASE:
        return SWARM if ticket.level == Level.TASK else CI_AGENT
    if ticket.level == Level.TASK:
        if ticket.state == State.READY:
            return CODER if worktree(facts) is None and builds_on_done(facts) else None
        if ticket.state == State.CI:
            return CI_AGENT
        last = facts.latest("commit", "check")
        return SWARM if last is not None and last.kind == "commit" else CODER
    if ticket.state == State.CI:
        return CI_AGENT if ticket.turn else None
    if ticket.state == State.READY:
        return PRODUCT_MANAGER if facts.latest("room") else SWARM
    if ticket.state == State.IN_PROGRESS:
        if protected_conflict(facts):
            return PRODUCT_MANAGER
        if facts.findings_of(ticket.id):
            return DEV_LEAD
        return SWARM if unbuilt(facts) is None else None
    return PRODUCT_MANAGER


def protected_conflict(facts: Facts) -> bool:
    """Whether main and the epic both changed a protected file. Only the product manager solves that, and first."""
    return any(finding.unsolved for finding in facts.findings_of(facts.epic.id))


def builds_on_done(facts: Facts) -> bool:
    return all(facts.tickets[on].state == State.DONE for on in facts.ticket.builds_on)


def unbuilt(facts: Facts) -> str | None:
    """What is still missing before an epic is built and `main` can come in."""
    for story in facts.stories:
        if story.state not in FINAL | {State.PRODUCT_REVIEW}:
            return f"story {story.id} isn't built yet"
    if facts.findings:
        return f"a finding on ticket {facts.findings[0].ticket} isn't fixed yet"
    for task in facts.tasks_of(facts.epic.id):
        if task.state not in FINAL:
            return f"follow-up {task.id} isn't finished yet"
    return None
