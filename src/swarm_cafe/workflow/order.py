"""Which repositories of a project need which others, and the order of their merges that follows from it."""

from collections.abc import Collection, Iterable, Mapping, Sequence

from swarm_cafe.workflow.types import GATES


class Repositories(tuple[str, ...]):
    """The names of a project's repositories, as they were given. A task that names none works in the first one."""

    needs: Mapping[str, Collection[str]]  # what each needs of the others. One that isn't there: nobody has said it

    def __new__(cls, names: Iterable[str] = (), needs: Mapping[str, Collection[str]] | None = None) -> Repositories:
        there = super().__new__(cls, names)
        there.needs = needs or {}
        return there

    def in_order(self) -> list[str]:
        """Each after all that it needs, and otherwise as they were given."""
        found, left = list[str](), list(self)
        while left:
            free = (name for name in left if not all_needed(self.needs, name) & set(left) - {name})
            found.append(next(free, left[0]))  # the settings have no circle
            left.remove(found[-1])
        return found


def all_needed(needs: Mapping[str, Collection[str]], name: str) -> set[str]:
    """All the way. It's in there itself when it's in a circle."""
    found, following = set[str](), set(needs.get(name, ()))
    while following:
        found |= following
        following = {on for other in following for on in needs.get(other, ())} - found
    return found


def added_merges(
    order: Sequence[str],
    planned: Mapping[str, Collection[str]],
    needs: Mapping[str, Collection[str]],
    *,
    half_way: bool,
) -> dict[str, set[str]]:
    """The merges that a plan lacks, each with those that it comes after. None is given before one that it names.

    `order`: what isn't merged yet, as it would be merged without a plan. `planned`: the merges of the plan, each with
    all that come before it there. They stay as they are, and each waits for every added one that doesn't come after it.
    `half_way`: the first repository is merged, so `gates` have to be next.
    """
    before = {name: set(others) for name, others in planned.items()}
    found: dict[str, set[str]] = {}

    def needed_by(name: str, other: str) -> bool:
        """Whether the other one can only come later, since it needs this one, or comes after something that does."""
        its = {other} | before[other]
        return other not in all_needed(needs, name) and any(name in all_needed(needs, one) for one in its)

    rest = [name for name in order if name != GATES]
    for at, name in enumerate(rest):
        if name in planned:
            continue
        found[name], before[name] = set(), set()
        for other in [*reversed(rest[:at]), *(name for name in planned if name == GATES)]:
            if other not in before[name] and not needed_by(name, other):
                found[name].add(other)
                before[name] |= {other} | before[other]
    if GATES not in order or GATES in planned:
        return found
    # nothing comes before the first one: a planned one is only that when all added ones come after it
    starts = [n for n in rest if not before[n] and (n in found or all(n in before[one] for one in found))]
    first = set[str]() if half_way else set(starts[:1])
    later = {name: others | {GATES} for name, others in found.items() if name not in first}
    return {name: set[str]() for name in first if name in found} | {GATES: first} | later


def wrong_needs(names: Collection[str], needs: Mapping[str, Collection[str]]) -> list[tuple[str, str]]:
    """The repositories whose needs can't be right, each with why."""
    wrong: list[tuple[str, str]] = []
    for name, others in needs.items():
        known = [other for other in names if other != name]
        there = f"only {', '.join(known)}" if known else "it's the only one"
        wrong += [(name, f"there is no other repository {one!r}, {there}") for one in others if one not in known]
    if not wrong and (circle := _circle(needs)):
        steps = ", ".join(f"{one} needs {other}" for one, other in zip(circle, [*circle[1:], circle[0]], strict=True))
        wrong.append((circle[0], f"{steps}. That is a circle, so none of them could be merged first"))
    return wrong


def _circle(needs: Mapping[str, Collection[str]]) -> list[str]:
    """One of them: each needs the next one, and the last one the first. Empty: there is none."""
    first = next((name for name in needs if name in all_needed(needs, name)), None)
    if first is None:
        return []
    way = [first]
    while first not in needs[way[-1]]:
        way.append(next(n for n in needs[way[-1]] if n not in way and first in all_needed(needs, n)))
    return way


def in_words(needs: Mapping[str, Collection[str]], names: Iterable[str]) -> str:
    """A line for each of them, for people and for agents."""

    def said(name: str) -> str:
        if name not in needs:
            return "nobody has said yet what it needs"
        return f"needs {', '.join(f'`{one}`' for one in needs[name])}" if needs[name] else "needs no other one"

    return "\n".join(f"- `{name}`: {said(name)}" for name in names)
