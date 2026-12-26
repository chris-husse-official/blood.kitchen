import re
from pathlib import Path

import pytest

from checks import document, names

MODELS = Path(__file__).resolve().parents[2] / "docs/implementation"
WORKFLOW, EPICS = MODELS / "workflow.tla", MODELS / "epics.tla"
DOCUMENT = document.read(MODELS / "workflow.md")


def test_an_action_is_named_after_its_level_and_transition():
    assert names.action("task", "qa-findings-to-lead") == "TaskQaFindingsToLead"
    assert names.action("", "ci-passed") == "CiPassed"


def test_actions_are_the_steps_not_their_parts_or_groups(tmp_path: Path):
    model = tmp_path / "small.tla"
    model.write_text(
        "Go(a) == x = a\nStart == Go(1) /\\ x' = 2   \\* not \\/ Stop\n"
        "Twin == Start\nBoth ==\n  /\\ x = 3\n  /\\ \\/ x' = 4\n     \\/ x' = 5\n"
        "Steps(i) == \\/ Start \\/ Both\nNever == x' = 9\n"
        "Next == (\\E i \\in {1} : Steps(i) \\/ (\\E j \\in {i} : Go(j))) \\/ Twin \\/ (x = 5 /\\ UNCHANGED x)\n"
    )
    assert names.actions(model) == {"Start", "Both", "Go"}


def test_the_ticket_workflow_and_its_models_have_the_same_names():
    assert names.differences(DOCUMENT, WORKFLOW, EPICS) == []
    assert not names.assumptions(WORKFLOW) & names.assumptions(EPICS)


@pytest.mark.parametrize(
    ("model", "old", "new", "where"),
    [
        (WORKFLOW, "TaskMergeFailed", "TaskMergeLost", "workflow.tla"),
        (EPICS, "MainMoved", "MainGone", "epics.tla"),
        (WORKFLOW, "EpicNotStarted", "EpicIsQuiet", "the assumptions of the models"),
        (EPICS, "OneEpicAtATime", "OneEpic", "the assumptions of the models"),
    ],
)
def test_a_name_that_differs_is_found(tmp_path: Path, model: Path, old: str, new: str, where: str):
    changed = tmp_path / model.name
    changed.write_text(re.sub(rf"\b{old}\b", new, model.read_text()))
    there = {WORKFLOW: WORKFLOW, EPICS: EPICS} | {model: changed}
    assert names.differences(DOCUMENT, there[WORKFLOW], there[EPICS]) == [
        f"{old} is in the ticket workflow, but not in {where}",
        f"{new} is in {where}, but not in the ticket workflow",
    ]
