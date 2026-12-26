"""The machines in the code are the ones in docs/implementation/workflow.md, in both directions, and have no gaps."""

from dataclasses import replace
from pathlib import Path

import pytest

from checks import coverage, document
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.types import Level, Machine, State, Transition
from tests.support.combinations import combinations
from tests.support.running import without_priority
from tests.support.world import WORKFLOW

DOCUMENT = document.read(WORKFLOW)
LEVELS = [pytest.param(level, id=level.value) for level in Level]


def changed(level: Level, *left_out: str, more: tuple[Transition, ...] = ()) -> Machine:
    """The real machine with other transitions."""
    machine = MACHINES[level]
    kept = tuple(t for t in machine.transitions if t.name not in left_out)
    assert len(kept) < len(machine.transitions) or more
    return replace(machine, transitions=(*kept, *more))


def one(level: Level, name: str) -> Transition:
    return next(t for t in MACHINES[level].transitions if t.name == name)


def test_the_ticket_workflow_and_the_machines_are_the_same():
    assert coverage.undocumented(DOCUMENT) == []


def test_what_only_one_of_the_two_has_is_found(tmp_path: Path):
    more = changed(Level.TASK, more=(replace(one(Level.TASK, "take"), name="grab"),))
    assert coverage.undocumented(DOCUMENT, {**MACHINES, Level.TASK: more}) == [
        "task: the transition ready `grab` to in_progress, code is only in the code"
    ]
    fewer = changed(Level.EPIC, "merged")
    assert coverage.undocumented(DOCUMENT, {**MACHINES, Level.EPIC: fewer}) == [
        "epic: the transition release `merged` to done, code is only in the ticket workflow"
    ]
    other = without_priority(Level.TASK, "merged", "merge-failed")
    assert coverage.undocumented(DOCUMENT, other) == [
        "task: the priority release `merged` before `merge-failed` is only in the ticket workflow"
    ]
    text = WORKFLOW.read_text().replace("Priority: `merged` before `merge-failed`.", "")
    (tmp_path / "workflow.md").write_text(text)
    assert coverage.undocumented(document.read(tmp_path / "workflow.md")) == [
        "task: the priority release `merged` before `merge-failed` is only in the code"
    ]


@pytest.mark.parametrize("level", LEVELS)
def test_every_state_is_reachable_and_reaches_the_end(level: Level):
    assert coverage.unreachable(MACHINES[level]) == []


def test_a_state_without_a_way_in_or_out_is_found():
    assert coverage.unreachable(changed(Level.TASK, "qa-approved-to-ci")) == ["task ci can't be reached"]
    stands = coverage.unreachable(changed(Level.STORY, "built"))
    assert {"story product_review can't be reached", "story in_progress never leads to done"} <= set(stands)
    assert coverage.unreachable(changed(Level.STORY, "answered")) == ["story blocked has no way back"]
    again = replace(one(Level.TASK, "take"), name="again", source=State.DONE)
    assert coverage.unreachable(changed(Level.TASK, more=(again,))) == ["task done is the end, but `again` leaves it"]


@pytest.mark.parametrize("level", LEVELS)
def test_no_two_transitions_apply_together_without_a_priority(level: Level):
    """Whether a model decides them or code. Each of them did apply in one of the combinations."""
    machine = MACHINES[level]
    applied: set[tuple[State, str]] = set()
    for state in machine.states:
        every = list(combinations(level, state))
        assert coverage.undecided(machine, every) == []
        applied |= {(state, t.name) for t in machine.leaving(state) if any(t.applies(there).applies for there in every)}
    never = {(t.source, t.name) for t in machine.transitions} - applied
    # `choose` finds a clash, and a merge that is running is finished before anything is cancelled
    assert {name for _, name in never} <= {"clash", "cancel"}
    assert {state for state, name in never if name == "cancel"} <= {State.RELEASE}


@pytest.mark.parametrize(
    ("level", "state", "pair"),
    [
        (Level.EPIC, State.CI, ("mr-findings", "ci-passed")),  # one that a model decides
        (Level.EPIC, State.BLOCKED, ("answered", "findings-accepted")),
        (Level.EPIC, State.RELEASE, ("main-moved", "needs-approval")),
        (Level.STORY, State.IN_PROGRESS, ("ask", "built")),
        (Level.TASK, State.RELEASE, ("merged", "merge-failed")),
    ],
)
def test_a_missing_priority_is_found(level: Level, state: State, pair: tuple[str, str]):
    machine = without_priority(level, *pair)[level]
    found = coverage.undecided(machine, combinations(level, state))
    assert len(found) == 1
    assert found[0].startswith(f"{level} {state}: ") and all(name in found[0] for name in pair)
