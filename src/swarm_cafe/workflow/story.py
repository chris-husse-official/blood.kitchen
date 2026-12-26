"""The machine of a story: docs/implementation/workflow.md, "Story"."""

from swarm_cafe.workflow.plugins import code, no, yes
from swarm_cafe.workflow.shared import machine
from swarm_cafe.workflow.types import FINAL, Answer, Facts, Level, State

S = State


def _agreed(facts: Facts) -> Answer:
    return no("its epic isn't agreed yet") if facts.epic.counts_as == S.BACKLOG else yes("its epic is Ready")


def _started(facts: Facts) -> Answer:
    waiting = facts.epic.counts_as in (S.BACKLOG, S.READY)
    return no("its epic hasn't started") if waiting else yes("its epic has started")


def uncovered(facts: Facts, story: int) -> frozenset[int]:
    """The rules of a story that no task covers. Cancelled ones don't count."""
    covering = [task.covers for task in facts.tasks_of(story) if task.state != S.CANCELLED]
    return facts.tickets[story].rules.difference(*covering)


def _built(facts: Facts) -> Answer:
    tasks = facts.tasks_of(facts.ticket.id)
    if not tasks:
        return no("it isn't planned yet")
    for task in tasks:
        if task.state not in FINAL:
            return no(f"task {task.id} isn't finished yet")
    missing = uncovered(facts, facts.ticket.id)
    if missing:
        return no(f"no task covers rule {min(missing)}")
    if facts.findings_of(facts.ticket.id):
        return no("a finding isn't fixed yet")
    return yes("all its tasks are finished and cover everything")


def _product_approved(facts: Facts) -> Answer:
    if facts.judgement is None:
        return no("the product manager hasn't reviewed the epic")
    if facts.ticket.id in facts.judgement.found:
        return no("the product manager has findings on it")
    return yes("the product manager has no findings on it")


def _product_findings(facts: Facts) -> Answer:
    if facts.judgement is None:
        return no("the product manager hasn't reviewed the epic")
    if facts.ticket.id not in facts.judgement.found:
        return no("the product manager has no findings on it")
    if facts.epic.counts_as != S.IN_PROGRESS:
        return no("its epic isn't back in In Progress yet")
    return yes("the product manager has findings on it")


STORY = machine(
    Level.STORY,
    (S.BACKLOG, S.READY, S.IN_PROGRESS, S.PRODUCT_REVIEW, S.BLOCKED, S.DONE, S.CANCELLED),
    (
        code("agreed", S.BACKLOG, S.READY, _agreed),
        code("started", S.READY, S.IN_PROGRESS, _started),
        code("built", S.IN_PROGRESS, S.PRODUCT_REVIEW, _built),
        code("product-approved", S.PRODUCT_REVIEW, S.DONE, _product_approved),
        code("product-findings", S.PRODUCT_REVIEW, S.IN_PROGRESS, _product_findings),
    ),
    {},
)
