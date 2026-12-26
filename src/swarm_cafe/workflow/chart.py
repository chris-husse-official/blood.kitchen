"""Machines as python-statemachine runs them. It refuses every event that isn't possible in a state."""

from collections.abc import Callable
from functools import lru_cache
from typing import Any

import statemachine
from statemachine import StateChart

from swarm_cafe.workflow.types import FINAL, Machine, State


def machine(m: Machine, state: State) -> StateChart[Any]:
    """A new one, in the state that is saved. It's thrown away after the step."""
    return _chart(_Key(m))(start_value=state.value)


def move(m: Machine, state: State, name: str, came_from: State | None) -> State:
    """Where this transition leads. `TransitionNotAllowed` if it doesn't leave this state."""
    chart = machine(m, state)
    chart.send(name, came_from=came_from)  # pyright: ignore[reportUnknownMemberType] (its *args and **kwargs have no types)
    (reached,) = chart.configuration_values
    return State(reached)


class _Key:
    """Keeps a machine beside its id, since it can't be hashed."""

    def __init__(self, m: Machine):
        self.machine = m

    def __hash__(self) -> int:
        return id(self.machine)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Key) and other.machine is self.machine


@lru_cache(maxsize=64)
def _chart(key: _Key) -> type[StateChart[Any]]:
    m = key.machine
    states = {s: statemachine.State(s, value=s.value, initial=s == m.states[0], final=s in FINAL) for s in m.states}
    events: dict[str, Any] = {}
    for t in m.transitions:
        if t.target is None:
            targets = [s for s in m.states if s not in FINAL | {State.BLOCKED}]
            paths = [states[t.source].to(states[s], cond=_came_from(s)) for s in targets]
        else:
            paths = [states[t.source].to(states[t.target])]
        for path in paths:
            events[t.name] = events[t.name] | path if t.name in events else path
    settings = {"allow_event_without_transition": False, "catch_errors_as_events": False}
    return type(
        f"{m.level.capitalize()}Chart", (StateChart,), {s.value: states[s] for s in m.states} | events | settings
    )


def _came_from(state: State) -> Callable[..., bool]:
    def condition(came_from: State | None = None) -> bool:
        return came_from == state

    return condition
