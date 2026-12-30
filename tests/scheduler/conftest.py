"""Snapshots of plain values: one employee of each role, and nothing that limits anything unless a test says so."""

from datetime import UTC, datetime

from swarm_cafe.scheduler.plan import Busy, Group, Person, Plan, Snapshot, Wait
from swarm_cafe.workflow.types import CODER, DEV_LEAD, PRODUCT_MANAGER, QA_LEAD, SWARM

NOW = datetime(2026, 12, 26, 12, tzinfo=UTC)
TEAM = tuple(Person(role, role, True) for role in (PRODUCT_MANAGER, DEV_LEAD, CODER, QA_LEAD))
ROLES = {
    Group.HALTED: CODER,
    Group.ANSWER: PRODUCT_MANAGER,
    Group.MODEL: SWARM,
    Group.CI: SWARM,
    Group.REVIEW: QA_LEAD,
    Group.RETURNED: CODER,
    Group.NEW: CODER,
    Group.PLAN: DEV_LEAD,
    Group.START: PRODUCT_MANAGER,
}


def wait(ticket: int, group: Group = Group.NEW, *, place: int = 0, worktree: int | None = None) -> Wait:
    return Wait(str(ticket), group, ROLES[group], place, ticket, None, worktree, None)


def there(*waits: Wait, busy: tuple[Busy, ...] = (), people: tuple[Person, ...] = TEAM, coders: int = 9) -> Snapshot:
    return Snapshot(NOW, waits, busy, people, coders, ready=(), starting=False, can_decide=True)


def started(plan: Plan) -> list[int]:
    return [start.wait.ticket for start in plan.starts]
