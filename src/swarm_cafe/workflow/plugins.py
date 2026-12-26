"""The types of transitions. Each answers one question: does this transition apply?"""

from collections.abc import Callable
from dataclasses import dataclass

from swarm_cafe.workflow.types import Answer, Effect, Facts, State, Transition

type Condition = Callable[[Facts], Answer]


def yes(reason: str) -> Answer:
    return Answer(True, reason)


def no(reason: str) -> Answer:
    return Answer(False, reason)


@dataclass(frozen=True)
class _Fixed:
    """Applies as soon as the state's work is finished."""

    def __call__(self, facts: Facts) -> Answer:
        return yes("the work is finished") if facts.finished else no("the work isn't finished")


@dataclass(frozen=True)
class _Llm:
    """Applies when a model says so, which is only asked when `possible` holds. A yes waits until `free` holds too."""

    name: str
    possible: Condition
    free: Condition

    def __call__(self, facts: Facts) -> Answer:
        possible = self.possible(facts)
        if not possible.applies:
            return possible
        said = facts.answers.get(self.name)
        if said is None:
            return Answer(None, f"a model has to decide: {possible.reason}")
        if not said:
            return no(f"a model said no: {possible.reason}")
        free = self.free(facts)
        return yes(f"a model said yes: {possible.reason}") if free.applies else free


def fixed(name: str, source: State, target: State, *effects: Effect) -> Transition:
    return Transition(name, source, target, "fixed", _Fixed(), effects=effects)


def code(
    name: str, source: State, target: State, applies: Condition, *effects: Effect, new_visit: bool = True
) -> Transition:
    return Transition(name, source, target, "code", applies, new_visit, effects)


def llm(
    name: str,
    source: State,
    target: State | None,
    possible: Condition,
    *effects: Effect,
    free: Condition = lambda _: yes("nothing is in the way"),
    new_visit: bool = True,
) -> Transition:
    return Transition(name, source, target, "llm", _Llm(name, possible, free), new_visit, effects)
