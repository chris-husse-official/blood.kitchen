"""The comparison agrees with the real core, and finds every kind of mistake in a changed one."""

import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from checks import tlc, translate
from checks.compare import Comparing, Difference, Graph, Machines, graph, run
from checks.shapes import Shape, TaskShape
from checks.tlc import ROOT
from checks.translate import ModelState
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.plugins import no, yes
from swarm_cafe.workflow.types import Answer, Effect, Level, State, Transition
from tests.support.running import without_priority

pytestmark = pytest.mark.tlc  # all of them search the model for its states

PLAIN = Shape(1, (TaskShape(1),), follow_ups=0, max_findings=0)  # one task, and nobody ever finds anything
TINY = Shape(1, (TaskShape(1),), follow_ups=1, max_findings=1)


@pytest.fixture(scope="module")
def tiny() -> Graph:
    return graph(TINY)


def changed(level: Level, name: str, change: Callable[[Transition], Transition | None]) -> Machines:
    """The real machines, with one transition changed or left out."""
    machine = MACHINES[level]
    new = [change(t) if t.name == name else t for t in machine.transitions]
    assert new != list(machine.transitions)
    return {**MACHINES, level: replace(machine, transitions=tuple(t for t in new if t is not None))}


def without(*effects: Effect) -> Callable[[Transition], Transition]:
    return lambda t: replace(t, effects=tuple(effect for effect in t.effects if effect not in effects))


def differences(
    model: Graph, folder: Path, machines: Machines, where: Callable[[ModelState], bool]
) -> list[Difference]:
    """What is found in a few of these states."""
    states = [state for state in model.states if where(state)][:10]
    assert states
    comparing = Comparing(model, TINY, folder, machines)
    found = [difference for state in states for difference in comparing.compare(state).differences]
    assert all(difference.state in states for difference in found)
    return found


def test_the_core_takes_every_step_of_the_model_and_no_other():
    lines: list[str] = []
    model = graph(PLAIN)
    report = run(PLAIN, 1, model=model, on_line=lines.append)
    assert report.differences == []
    # so few, since an epic whose only story was cancelled is cancelled too, and never gets to any state after that
    assert report.states == len(model.states) > 200
    assert report.attempts > report.steps > report.states
    assert lines[-1] == f"{report.states} of {report.states} states, 0 differences"


def test_both_searches_run_at_the_same_time(monkeypatch: pytest.MonkeyPatch):
    both, search = threading.Barrier(2, timeout=60), tlc.run

    def meets(*given: Any, **more: Any) -> tlc.TlcResult:
        both.wait()
        return search(*given, **more)

    monkeypatch.setattr(tlc, "run", meets)
    assert len(graph(PLAIN).states) > 200


@pytest.mark.parametrize("which", ["Limits", "the steps"])
def test_a_search_that_fails_fails_the_comparison(which: str, monkeypatch: pytest.MonkeyPatch):
    search = tlc.run

    def fails(module: Path, *given: Any, **more: Any) -> tlc.TlcResult:
        if (module.stem == "Limits") == (which == "Limits"):
            raise tlc.TlcError(f"{which} can't be searched")
        return search(module, *given, **more)

    monkeypatch.setattr(tlc, "run", fails)
    with pytest.raises(tlc.TlcError, match=f"{which} can't be searched"):
        graph(PLAIN)


def in_two_processes() -> None:
    machines = changed(Level.EPIC, "merged", lambda t: replace(t, applies=lambda _: no("never")))
    report = run(PLAIN, 2, model=graph(PLAIN), machines=machines)
    print(report.states, {difference.action for difference in report.differences})


def test_differences_of_other_processes_are_reported():
    # in a process of its own, since pytest-xdist has threads, and those don't survive a fork
    code = "from tests.checks import test_compare; test_compare.in_two_processes()"
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert done.stdout == f"{len(graph(PLAIN).states)} {{'EpicMerged'}}\n", done.stderr


def test_a_transition_to_the_wrong_state_is_found(tiny: Graph, tmp_path: Path):
    machines = changed(Level.TASK, "merge-failed", lambda t: replace(t, target=State.READY))
    found = differences(tiny, tmp_path, machines, lambda state: state.t[0] == "release")
    wrong = next(difference for difference in found if difference.action == "TaskMergeFailed(1)")
    assert "t becomes (in_progress, " in wrong.expected
    assert "t becomes (ready, " in wrong.actual
    assert "t = (release, " in str(wrong)


def test_a_missing_transition_is_found(tiny: Graph, tmp_path: Path):
    machines = changed(Level.EPIC, "code-approved", lambda _: None)
    found = differences(tiny, tmp_path, machines, lambda state: state.e == "code_review")
    assert {difference.action for difference in found} == {"EpicCodeApproved"}
    assert found[0].expected == "e becomes qa_review, passed becomes {dev, pm}"
    assert found[0].actual == "the core never does it, whatever is handed in"


def test_a_transition_that_applies_too_early_is_found(tiny: Graph, tmp_path: Path):
    machines = changed(Level.STORY, "agreed", lambda t: replace(t, applies=lambda _: yes("always")))
    found = differences(tiny, tmp_path, machines, lambda state: state.e == "backlog" and state.s[0] == "backlog")
    assert {difference.action for difference in found} == {"StoryAgreed(1)"}
    assert found[0].expected == "it isn't possible"
    assert found[0].actual == "StoryAgreed(1): s becomes (ready)"


def test_an_approval_that_survives_in_progress_is_found(tiny: Graph, tmp_path: Path):
    machines = changed(Level.EPIC, "code-findings", without(Effect.LOSE_APPROVALS))
    found = differences(tiny, tmp_path, machines, lambda state: state.e == "code_review" and not state.found)
    wrong = next(difference for difference in found if difference.action == "EpicCodeFindings")
    assert "e becomes in_progress, passed becomes {}" in wrong.expected
    assert wrong.actual == "refused: code-findings would break OldApprovalsAreGone"


def test_a_wrong_effect_that_the_database_lets_through_is_found(tiny: Graph, tmp_path: Path):
    machines = changed(Level.EPIC, "ci-passed", without(Effect.LOSE_APPROVAL_IF_FIXED))
    found = differences(tiny, tmp_path, machines, lambda state: state.e == "ci" and state.approved)
    assert {(difference.action, difference.actual) for difference in found} == {
        ("EpicCiPassed", "the core never does it, whatever is handed in")
    }
    assert "approved becomes False" in found[0].expected


def test_an_error_in_the_core_is_a_difference(tiny: Graph, tmp_path: Path):
    def fails(_: object) -> Answer:
        raise LookupError("nothing there")

    machines = changed(Level.TASK, "merge-failed", lambda t: replace(t, applies=fails))
    found = differences(tiny, tmp_path, machines, lambda state: state.t[0] == "release")
    wrong = next(difference for difference in found if difference.action == "TaskMergeFailed(1)")
    assert wrong.actual == "LookupError: nothing there"
    assert "t becomes (in_progress, " in wrong.expected
    assert "t = (release, " in str(wrong)


def test_a_database_that_is_no_state_of_the_model_is_a_difference(
    tiny: Graph, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def fails(*_: object) -> None:
        raise LookupError("the shape has no place for task 7")

    monkeypatch.setattr(translate, "event", fails)
    found = differences(tiny, tmp_path, MACHINES, lambda state: state.t[0] == "release")
    wrong = next(difference for difference in found if difference.action == "TaskMergeFailed(1)")
    assert wrong.actual == "LookupError: the shape has no place for task 7"
    assert "t = (release, " in str(wrong)


def test_a_transition_from_another_state_is_found(tiny: Graph, tmp_path: Path):
    machine = MACHINES[Level.TASK]
    (merged,) = [t for t in machine.transitions if t.name == "merged"]
    early = replace(merged, source=State.CODE_REVIEW)
    machines = {**MACHINES, Level.TASK: replace(machine, transitions=(*machine.transitions, early))}
    found = differences(tiny, tmp_path, machines, lambda state: state.t[0] == "code_review")
    assert ("TaskMerged", "a task in code_review can't do it", "it goes to done") in {
        (difference.action, difference.expected, difference.actual) for difference in found
    }


def test_two_transitions_without_a_priority_are_found(tiny: Graph, tmp_path: Path):
    """So the states of the comparison also show that no combination of facts makes two of them apply."""
    machines = without_priority(Level.EPIC, "main-moved", "needs-approval")
    found = differences(tiny, tmp_path, machines, lambda state: state.e == "release")
    assert ("EpicMainMoved", "refused: clash would break a-clash-has-a-way-out") in {
        (difference.action, difference.actual) for difference in found
    }
