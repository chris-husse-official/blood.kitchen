"""Choosing a transition, on small made-up machines."""

from dataclasses import replace

import pytest
from statemachine.exceptions import TransitionNotAllowed

from swarm_cafe.workflow import chart, plugins
from swarm_cafe.workflow.choose import choose
from swarm_cafe.workflow.types import Answer, Facts, Level, Machine, Result, State, Ticket, Transition

A, B = State.BACKLOG, State.READY
TICKET = Ticket(
    id=1,
    level=Level.EPIC,
    parent=None,
    epic=1,
    state=A,
    came_from=None,
    blocked_by=None,
    question=None,
    visit=1,
    step=1,
    entered=1,
    priority=1,
    from_improvement=False,
    approval="none",
    turn=False,
    requires_ci=False,
    version=1,
    agreed=True,
    rules=frozenset(),
    builds_on=frozenset(),
    covers=frozenset(),
    fixes=frozenset(),
)
FACTS = Facts(TICKET, {1: TICKET})
RESULT = Result(2, "commit", 1, "coder", None, "c1", None, None, None, None, None, False)


def says(name: str, answer: bool | None) -> Transition:
    kind = "llm" if answer is None else "code"
    return Transition(name, A, B, kind, lambda _: Answer(answer, f"{name} says {answer}"))


def machine(*transitions: Transition, before: tuple[tuple[str, str], ...] = ()) -> Machine:
    clash = Transition("clash", A, State.BLOCKED, "code", lambda _: Answer(False, "never asked"))
    return Machine(Level.EPIC, (A, B, State.BLOCKED), (*transitions, clash), {A: before})


def test_nothing_applies():
    choice = choose(machine(says("one", False), says("two", False)), FACTS)
    assert choice.taken is None and choice.clash == ()
    assert choice.waits_for == "one says False; two says False"
    assert choice.asked["one"] == Answer(False, "one says False")


def test_priority_decides():
    choice = choose(machine(says("low", True), says("high", True), before=(("high", "low"),)), FACTS)
    assert choice.taken is not None and choice.taken.name == "high"
    assert choice.asked["low"].applies  # and it's saved that this one applied too
    assert choice.waits_for is None


def test_no_priority_is_a_clash_and_names_both():
    choice = choose(machine(says("one", True), says("two", True), says("three", False)), FACTS)
    assert choice.taken is not None and choice.taken.name == "clash"
    assert choice.clash == ("one", "two")
    assert "one and two" in choice.asked["clash"].reason


def test_an_open_question_holds_back_lower_priorities():
    choice = choose(machine(says("low", True), says("asked", None), before=(("asked", "low"),)), FACTS)
    assert choice.taken is None and choice.open == ("asked",)
    assert choice.waits_for == "a model to decide asked"


def test_an_open_question_does_not_hold_back_higher_ones():
    choice = choose(machine(says("high", True), says("asked", None), before=(("high", "asked"),)), FACTS)
    assert choice.taken is not None and choice.taken.name == "high"


def test_an_open_question_without_a_priority_is_answered_first():
    choice = choose(machine(says("one", True), says("asked", None)), FACTS)
    assert choice.taken is None and choice.clash == ()


def test_a_fixed_transition_follows_finished_work():
    m = machine(plugins.fixed("on", A, B))
    assert choose(m, FACTS).taken is None
    assert choose(m, replace(FACTS, results=(replace(RESULT, kind="failure"),))).taken is None
    choice = choose(m, replace(FACTS, results=(RESULT,)))
    assert choice.taken is not None and choice.taken.name == "on"


def test_a_second_way_out_beside_a_fixed_one_is_refused():
    with pytest.raises(ValueError, match="only way out"):
        machine(plugins.fixed("on", A, B), says("other", True))
    machine(plugins.fixed("on", A, B), says("cancel", True))  # the shared ones may be there


def test_an_llm_transition_only_asks_when_its_condition_holds():
    def possible(facts: Facts) -> Answer:
        return Answer(bool(facts.results), "there is a reply")

    m = machine(plugins.llm("asked", A, B, possible))
    assert choose(m, FACTS).open == ()
    there = replace(FACTS, results=(RESULT,))
    assert choose(m, there).open == ("asked",)
    assert choose(m, replace(there, answers={"asked": False})).taken is None
    choice = choose(m, replace(there, answers={"asked": True}))
    assert choice.taken is not None and choice.taken.name == "asked"


def test_a_machine_refuses_what_is_not_possible():
    back = Transition("back", State.BLOCKED, None, "code", lambda _: Answer(True, "yes"))
    m = machine(says("on", True), back, Transition("off", B, A, "code", back.applies))
    assert chart.move(m, A, "on", None) == B
    assert chart.move(m, State.BLOCKED, "back", B) == B
    assert chart.move(m, State.BLOCKED, "back", A) == A
    for state, name in ((B, "on"), (A, "back"), (A, "nonsense")):
        with pytest.raises(TransitionNotAllowed):
            chart.move(m, state, name, A)
