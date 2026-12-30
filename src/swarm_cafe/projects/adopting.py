"""Adopting a repository of a project: an epic with a fixed text moves its gates and tools into it.

From the commit that has its `swarm.yaml`, the repository counts as adopted. Nothing else says so.
"""

from collections.abc import Sequence
from dataclasses import replace
from itertools import count
from typing import Literal

from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import StoryText, WriteEpic
from swarm_cafe.projects.store import Refusal
from swarm_cafe.repo.central import ADOPTED
from swarm_cafe.repo.worktrees import Worktrees
from swarm_cafe.runner.commands import listed
from swarm_cafe.workflow.types import GATES, State


def adopting_epic(project: str, repository: str) -> WriteEpic:
    """The only kind of epic that names a repository, since it's about nothing else."""
    story = StoryText(
        f"{repository} has its own gates",
        f"Today, `{GATES}/check`, `{GATES}/verify` and `{GATES}/gates.yaml` beside the repositories say how "
        f"{repository} is checked. Afterwards it says so itself:\n\n"
        f"- `just check` and `just verify` in its folder do what its part of `{GATES}/check` and `{GATES}/verify` did. "
        f"What these need from `{GATES}/support` comes with them.\n"
        f"- `{ADOPTED}` at its top has the time limits and the tools that it needs from `{GATES}/gates.yaml`, written "
        "in the same way. `just` belongs to these tools: where the distribution of the image has no package for it, "
        "such as Debian bookworm, `setup` has to install it in another way.\n\n"
        f"This takes two tasks. The first one works in {repository} and adds all of it at once, because the swarm uses "
        f"its own gates from the first commit that has `{ADOPTED}`. The second one works in `{GATES}` and takes out "
        f"what is in {repository} now. When nothing is left for another repository, the two scripts are removed.\n\n"
        "It doesn't include any other change: not to what is tested, and not to the code.",
        {
            1: f"`just check` and `just verify` in {repository} run everything that was run for it before, and no test "
            "is left out, loosened or skipped",
            2: f"The commit that adds `{ADOPTED}` also has both gates",
            3: f"Nothing in `{GATES}` is about {repository} any more, and what is there for others still does the same",
        },
    )
    return WriteEpic(
        id=f"adopt-{repository}",
        title=f"Adopt {repository}",
        text=f"The repository {repository} of the project {project} is extended to support the swarm: how it's checked "
        "moves from the settings into the repository. Then its files can be protected too, and its commits say which "
        "ticket they are for. What the product does stays the same.",
        stories=(story,),
        source="adopting a repository",
    )


def adopt(
    core: Core,
    worktrees: Worktrees,
    project: str,
    repository: str | None,
    approval: Literal["none", "owner", "merge_request"],
    wished_in: int | None = None,
) -> int:
    """You want it. The number of its epic, which is the one that is there while that is open. `repository`: None for
    the only one. `wished_in`: the message in which you said so. Raises `Refusal`."""
    names = [name for name in worktrees.each if name != GATES]
    if repository is None and len(names) > 1:
        raise Refusal(f"{project} has several repositories. Say which one: {listed(names)}")
    repository = names[0] if repository is None else repository
    if repository not in names:
        raise Refusal(f"there is no repository {repository} in {project}, only {listed(names)}")
    if repository in adopted_now(core, worktrees):
        raise Refusal(f"{repository} is adopted already")
    epic = replace(adopting_epic(project, repository), approval=approval, wished_in=wished_in)
    for number in count(1):
        ticket = core.ready_at_once(replace(epic, id=f"{epic.id}-{number}"), holds_up=False)
        there = core.place(ticket)
        if there is not None and there.state not in (State.DONE, State.CANCELLED):
            return ticket
    raise AssertionError


def adopted_in(worktrees: Worktrees) -> Sequence[str]:
    """Those of its repositories whose main is, as it was fetched last."""
    its = {name: one.central for name, one in worktrees.each.items() if name != GATES}
    return [name for name, central in its.items() if central.is_adopted(central.main)]


def adopted_now(core: Core, worktrees: Worktrees) -> Sequence[str]:
    """The same for main as the swarm knows it. What it has just merged itself is only fetched later."""
    main = core.main()
    if main is None:
        return adopted_in(worktrees)
    parts = worktrees.parts(main)
    its = {name: one.central for name, one in worktrees.each.items() if name != GATES}
    return [name for name, central in its.items() if central.is_adopted(parts[name])]
