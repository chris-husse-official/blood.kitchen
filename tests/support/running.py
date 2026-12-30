"""A core that runs on a database of a test, and answers that a script gives."""

import itertools
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from swarm_cafe.core.core import Core, LlmQuestion
from swarm_cafe.core.inputs import Input, LlmAnswer, MrChangesRequested
from swarm_cafe.core.steps import Step
from swarm_cafe.store import facts
from swarm_cafe.store.db import Store
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.choose import Choice, choose
from swarm_cafe.workflow.types import Facts, Level, Machine
from tests.support.world import World


class Script:
    """The model that is asked. It says yes to everything, unless `says` has another answer."""

    def __init__(self, **says: bool):
        self.says = {name.replace("_", "-"): answer for name, answer in says.items()}
        self.asked: list[LlmQuestion] = []

    def answer(self, question: LlmQuestion) -> dict[str, bool]:
        self.asked.append(question)
        return {name: self.says.get(name, True) for name in question.transitions}


class Running:
    def __init__(
        self,
        path: Path,
        *,
        machines: Mapping[Level, Machine] = MACHINES,
        repositories: Sequence[str] = (),
        needs: Mapping[str, Sequence[str]] | None = None,
    ):
        self.store = Store.open(path)
        self.script = Script()
        self.machines = machines
        self.repositories = repositories
        self.needs = needs
        self._ids = itertools.count(1)
        self._now = datetime(2026, 1, 1, tzinfo=UTC)
        self.restart()

    def restart(self) -> None:
        """A new core on the same database, as after a crash."""
        self.core = Core(self.store, self._clock, self.machines, repositories=self.repositories, needs=self.needs)

    def _clock(self) -> datetime:
        self._now += timedelta(seconds=1)
        return self._now

    def save(self, world: World) -> None:
        world.save(self.store)

    def hand(self, kind: Callable[..., Input], ticket: int | None = None, **values: Any) -> int:
        """Hands something in, with an id of its own. What somebody wants on the merge request is small, unless said."""
        there: dict[str, Any] = {} if ticket is None else {"ticket": ticket}
        if kind is MrChangesRequested:
            there["size"] = "small"
        return self.core.hand_in(kind(**{"id": f"input-{next(self._ids)}"} | there | values))

    def facts(self, ticket: int) -> Facts:
        with self.store.transaction() as con:
            return facts.load(con, ticket)

    def choice(self, ticket: int) -> Choice:
        """What its transitions say now. Nothing moves."""
        there = self.facts(ticket)
        return choose(self.machines[there.ticket.level], there)

    def applies(self, ticket: int, name: str) -> bool | None:
        return self.choice(ticket).asked[name].applies

    def answer(self, question: LlmQuestion) -> int:
        """Hands in what the script says to a question."""
        return self.hand(LlmAnswer, question.ticket, question=question.id, answers=self.script.answer(question))

    def step(self, ticket: int) -> Step | None:
        """One step with this ticket. What a model has to decide for it is answered first."""
        step = self.core.step_once(ticket)
        asked = [question for question in self.core.questions() if question.ticket == ticket]
        if step is not None or not asked:
            return step
        self.answer(asked[0])
        return self.core.step_once(ticket)

    def run(self) -> list[Step]:
        """All steps until it's quiet and no model has anything left to answer."""
        steps = self.core.run_until_quiet()
        while questions := self.core.questions():
            self.answer(questions[0])
            steps += self.core.run_until_quiet()
        return steps

    def names(self) -> list[tuple[int, str]]:
        """What moves until it's quiet: the ticket and the transition of each step."""
        return [(step.ticket, step.name) for step in self.run()]

    def all(self, query: str, *values: Any) -> list[tuple[Any, ...]]:
        with self.store.transaction() as con:
            return [tuple(row) for row in con.execute(query, values)]

    def one(self, query: str, *values: Any) -> Any:
        return self.all(query, *values)[0][0]

    def change(self, query: str, *values: Any) -> None:
        with self.store.transaction() as con:
            con.execute(query, values)

    def state(self, ticket: int) -> str:
        return self.one("SELECT state FROM ticket WHERE id = ?", ticket)


@contextmanager
def opened(
    path: Path,
    *,
    refusals: bool = False,
    repositories: Sequence[str] = (),
    needs: Mapping[str, Sequence[str]] | None = None,
) -> Generator[Running]:
    """Without `refusals`, it's an error at the end when the database refused anything."""
    running = Running(path, repositories=repositories, needs=needs)
    try:
        yield running
        if not refusals:
            there = running.all("SELECT ticket, transition, assumption FROM refusal")
            assert there == [], f"the database refused something: {there}"
    finally:
        running.store.close()


def without_priority(level: Level, *pair: str) -> dict[Level, Machine]:
    """The real machines, with the priority between two transitions taken out."""
    machine = MACHINES[level]
    left = {state: tuple(p for p in pairs if p != pair) for state, pairs in machine.priorities.items()}
    assert left != machine.priorities
    return {**MACHINES, level: replace(machine, priorities=left)}
