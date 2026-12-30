"""What is wrong with a plan for an epic's release, and when one of its repositories may be merged."""

from collections.abc import Mapping, Sequence

from swarm_cafe.core.inputs import TaskPlan
from swarm_cafe.core.steps import Placed, changed, named
from swarm_cafe.workflow.order import Repositories, all_needed
from swarm_cafe.workflow.shared import all_before, change_left, comes_first
from swarm_cafe.workflow.types import CHANGE, CHANGES, FINAL, GATES, MERGE, WAIT, WORK, Facts, State, Ticket


def placed(task: TaskPlan, repositories: Sequence[str]) -> Placed:
    if task.kind == WAIT:
        return Placed(WAIT, None, task.command)
    return Placed(task.kind, named(task.repository, repositories) or None)


def wrong_places(tasks: Sequence[TaskPlan], repositories: Sequence[str], *, release: bool) -> list[str]:
    """Every task works in exactly one repository of the project, except one that waits."""
    wrong: list[str] = []
    for at, task in enumerate(tasks):
        name = task.title.strip() or f"tasks[{at}]"
        if release and task.kind == WORK:
            wrong.append(f"{name} can't be planned any more: only what is done during the release can be")
        if not release and task.kind != WORK:
            wrong.append(f"{name}: a {task.kind} belongs to the epic, and is planned when the epic is reviewed")
        if task.kind == WAIT:
            if task.repository:
                wrong.append(f"{name} only waits, so it works in no repository")
            if not task.text.strip():
                wrong.append(f"{name} has to say what it waits for")
            continue
        if task.command is not None:
            wrong.append(f"{name}: only a wait has a command")
        known = ", ".join(repositories)
        if not task.repository and (len(repositories) > 1 or release and not repositories):
            wrong.append(f"{name} has to say in which repository it works" + (f": {known}" if known else ""))
        elif task.repository and repositories and task.repository not in repositories:
            wrong.append(f"{name} works in {task.repository}, which is no repository of the project. It has {known}")
    return wrong


def wrong_release(facts: Facts, tasks: Sequence[TaskPlan], repositories: Repositories) -> list[str]:
    """What is wrong with the order of a release. The plan has no circle, and every task says where it works.

    `facts` are without the tasks that this plan replaces.
    """
    wrong: list[str] = []
    before = _before(tasks)
    where = [placed(task, repositories).repository for task in tasks]
    merges: dict[str, int] = {}
    for at, task in enumerate(tasks):
        repository = where[at]
        if task.covers or task.fixes:
            wrong.append(f"{task.title} is only for the release, so it covers no rule and fixes no finding")
        if task.kind == MERGE and repository is not None:
            if repository in merges:
                wrong.append(f"{task.title}: {repository} is merged twice")
            merges[repository] = at
    changes = {named(there, repositories): None for there in changed(facts, repositories)}
    changes |= {there: None for task, there in zip(tasks, where, strict=True) if task.kind == CHANGE and there}
    wrong += [f"no task merges {name}, and the epic changes it" for name in changes if name not in merges]
    wrong += [f"the epic doesn't change {name}, so there is nothing to merge" for name in merges if name not in changes]
    for at, task in enumerate(tasks):
        if task.kind != CHANGE:
            continue
        if not any(tasks[on].kind == MERGE for on in before[at]):
            wrong.append(f"{task.title} comes before every merge, so it belongs into a story")
        there = merges.get(where[at] or "")
        if there is not None and at not in before[there]:
            wrong.append(f"{tasks[there].title} has to come after {task.title}, which changes the same repository")
    gates = merges.get(GATES)
    if gates is not None and len(merges) > 1:
        first = [on for on in before[gates] if tasks[on].kind == MERGE]
        others = [at for at in merges.values() if at != gates and at not in first]
        waits = [on for on in before[gates] if on not in first and not (first and on in before[first[0]])]
        if len(first) != 1 or waits or any(gates not in before[at] for at in others):
            wrong.append(f"{GATES} has to be merged right after the first repository, and before all others")
    return wrong


def _before(tasks: Sequence[TaskPlan]) -> list[set[int]]:
    """What has to be done before each of them, all the way, by their places in the plan."""
    found: list[set[int]] = []
    for task in tasks:
        seen, following = set[int](), set(task.after)
        while following:
            seen |= following
            following = {on for other in following for on in tasks[other].after} - seen
        found.append(seen)
    return found


def left(facts: Facts, repositories: Repositories) -> list[str]:
    """The repositories that the epic still has to merge, in their order. Also one that is merged, and changes again."""
    open_ = {named(t.repository, repositories) for t in facts.tasks if t.kind in CHANGES and t.state not in FINAL}
    return [name for name in changed(facts, repositories) if name not in facts.in_main or name in open_]


def on_their_own(facts: Facts, repositories: Repositories) -> list[str]:
    """The repositories that need no other one that the epic still merges. So whatever is tested in one of them alone
    has to pass before anything is merged, and in all others only once it's their turn.

    What the dev lead has planned says it, and otherwise what the repositories need. Where nobody has said that, only
    the first one needs no other.
    """
    open_ = [t for t in facts.release_tasks if t.kind == MERGE and t.state not in FINAL]
    ids = {merge.id for merge in open_}
    free = [t for t in open_ if not all_before(facts, t) & ids and comes_first(facts, t) is None]
    first = [named(t.repository, repositories) for t in free]
    if facts.planned_merges:
        return first
    there = [named(t.repository, repositories) for t in open_] or changed(facts, repositories)
    first = first or there[:1]
    needs = repositories.needs
    return [name for name in there if (not all_needed(needs, name) & set(there) if name in needs else name in first)]


def not_yet(facts: Facts, repository: str, missing: str | None) -> str | None:
    """Why this repository of an epic can't be merged now. `missing`: what the epic lacks for any merge."""
    if missing is not None:
        return missing
    if not facts.epic.turn:
        return f"it's not the turn of epic {facts.epic.id}"
    merge = _merge_of(facts, repository)
    if merge is None:
        return f"no task merges {repository}"
    first = [on for on in sorted(merge.builds_on) if facts.tickets[on].state != State.DONE]
    if first:
        return f"task {first[0]} comes first"
    other = comes_first(facts, merge)
    return None if other is None else f"task {other.id} comes first"


def counts_by_hand(facts: Facts, repository: str, missing: str | None) -> bool:
    """Whether everything was ready for what somebody else merged. The order and the turn are only the swarm's own."""
    planned = _merge_of(facts, repository) is not None and change_left(facts, repository) is None
    return planned and missing is None and not facts.unexplained


def _merge_of(facts: Facts, repository: str) -> Ticket | None:
    return next(
        (t for t in facts.tasks if (t.kind, t.repository) == (MERGE, repository) and t.state not in FINAL), None
    )


def held_up(changes: Sequence[str], others: Mapping[int, Sequence[str]]) -> int | None:
    """The epic that has merged a part, and still has to merge a repository that is among these."""
    return next((epic for epic, there in others.items() if set(there) & set(changes)), None)


__all__ = ["counts_by_hand", "held_up", "left", "not_yet", "on_their_own", "placed", "wrong_places", "wrong_release"]
