"""Asks every transition that leaves a ticket's state, and picks the one that is taken."""

from dataclasses import dataclass

from swarm_cafe.workflow.types import FROM_OUTSIDE, SHARED, Answer, Facts, Machine, Transition


@dataclass(frozen=True)
class Choice:
    taken: Transition | None  # after a clash: the transition `clash`, if this state has one
    asked: dict[str, Answer]
    clash: tuple[str, ...]  # what applies without a priority between them
    waits_for: str | None  # None when something is taken

    @property
    def open(self) -> tuple[str, ...]:
        """What a model has to decide."""
        return tuple(name for name, answer in self.asked.items() if answer.applies is None)


def choose(machine: Machine, facts: Facts) -> Choice:
    leaving = {t.name: t for t in machine.leaving(facts.ticket.state)}
    asked = {name: t.applies(facts) for name, t in leaving.items() if name != "clash"}
    higher = set(machine.priorities.get(facts.ticket.state, ()))
    possible = [name for name, answer in asked.items() if answer.applies is not False]
    # What a model hasn't decided yet holds back everything it might come before or clash with
    first = [name for name in possible if not any((other, name) in higher for other in possible)]
    applying = tuple(name for name in first if asked[name].applies)
    if len(applying) > 1 or possible and not first:  # without a first one, the priorities go in a circle
        applying = applying or tuple(possible)
        asked["clash"] = Answer(True, f"no priority decides between {' and '.join(applying)}")
        return Choice(leaving.get("clash"), asked, applying, None)
    if "clash" in leaving:
        asked["clash"] = Answer(False, "at most one transition applies")
    if len(first) == 1 and applying:
        return Choice(leaving[applying[0]], asked, (), None)
    if first:
        waiting = [name for name in possible if asked[name].applies is None]
        return Choice(None, asked, (), f"a model to decide {' and '.join(waiting)}")
    own = [answer.reason for name, answer in asked.items() if name not in (*SHARED, *FROM_OUTSIDE)]
    return Choice(None, asked, (), "; ".join(dict.fromkeys(own)) or "nothing")
