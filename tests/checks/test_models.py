"""The models keep every assumption of the ticket workflow, and each assumption can fail."""

import re
from dataclasses import replace
from pathlib import Path

import pytest

from checks import names, shapes, tlc
from checks.broken import BROKEN, Broken, unbroken

WORKFLOW = (shapes.MODELS / "workflow.tla").read_text()
ASSUMPTIONS = names.assumptions(shapes.MODELS / "workflow.tla") | names.assumptions(shapes.MODELS / "epics.tla")


# what a limit can refuse in Release, before and after the first merge
IN_RELEASE = {name for name in names.actions(shapes.MODELS / "workflow.tla") if name.endswith("HalfWay")}
IN_RELEASE |= {"EpicMainMoved", "EpicInterfered", "EpicAsk", "EpicClash", "EpicChangesWanted"}


def assert_holds(result: tlc.TlcResult) -> None:
    assert (result.ok, result.violated, result.deadlock) == (True, None, False), result.output


def test_the_configurations_ask_for_every_assumption():
    asked = [name for path in shapes.MODELS.glob("*.cfg") for name in shapes.checks_of(path.name)]
    assert sorted(asked) == sorted(ASSUMPTIONS)


def test_a_shape_is_written_as_the_model_reads_it():
    text = shapes.module(shapes.TODAY)["Shape.tla"]
    for line in (
        "EXTENDS workflow",
        "ShapeStories == 1..2",
        "ShapeTasks == 1..5",
        "ShapeFollowUps == 4..5",
        "ShapeDeps == {<<2, 1>>}",
        "ShapeRequiresCI == {3}",
        "ShapeOwner0 == <<1, 1, 2, 0, 0>>",
        'ShapeKind == <<"work", "work", "work", "work", "work">>',
    ):
        assert line in text.splitlines()


def test_a_shape_that_cannot_be_planned_is_refused():
    with pytest.raises(ValueError, match="every story"):
        shapes.Shape(2, (shapes.TaskShape(1),), 0, 0)
    with pytest.raises(ValueError, match="comes before"):
        shapes.Shape(1, (shapes.TaskShape(1, (2,)), shapes.TaskShape(1)), 0, 0)


@pytest.mark.tlc
@pytest.mark.parametrize(
    "shape", [shapes.SMALL, shapes.LARGER, shapes.TODAY, shapes.RELEASE], ids=["small", "larger", "today", "release"]
)
def test_the_ticket_workflow_keeps_every_assumption(shape: shapes.Shape):
    assert_holds(shapes.search(shape, bounded=False, checks=shapes.checks_of("workflow.cfg")))


@pytest.mark.tlc
@pytest.mark.finishes
@pytest.mark.parametrize("shape", [replace(shapes.TODAY, max_findings=1), shapes.RELEASE], ids=["today", "release"])
def test_every_epic_finishes(shape: shapes.Shape):
    assert_holds(shapes.search(shape, bounded=True, checks=shapes.checks_of("workflow-finishes.cfg")))


@pytest.mark.tlc
@pytest.mark.finishes
@pytest.mark.parametrize("changes", ["Apart", "Together"])
def test_several_epics_keep_every_assumption(changes: str):
    """When they change different repositories, and when all of them have only the same one."""
    cfg = (shapes.MODELS / "epics.cfg").read_text()
    assert cfg.count("Changes <- Apart") == 1
    assert_holds(tlc.run(shapes.MODELS / "epics.tla", cfg.replace("<- Apart", f"<- {changes}")))


@pytest.mark.tlc
def test_every_action_is_taken_and_has_its_own_name(tmp_path: Path):
    taken = set[str]()
    for name, shape in (("small", shapes.SMALL), ("release", shapes.RELEASE)):
        dump = tmp_path / f"{name}.dot"
        assert_holds(shapes.search(shape, bounded=False, checks=[], dump=dump))
        taken |= set(re.findall(r'^-?\d+ -> -?\d+ \[label="(\w+)"', dump.read_text(), re.M))
    assert taken - {"Next"} == names.actions(shapes.MODELS / "workflow.tla")


@pytest.mark.tlc
@pytest.mark.parametrize(
    ("shape", "bounded", "actions"),
    [
        (shapes.SMALL, False, names.actions(shapes.MODELS / "workflow.tla")),
        (shapes.SMALL, True, names.actions(shapes.MODELS / "workflow.tla")),
        (shapes.LARGER, False, {"StoryCancel", "TaskCancel", "WorkProductFinds"}),  # what other stories can add
        (shapes.RELEASE, False, IN_RELEASE),
        (shapes.RELEASE, True, IN_RELEASE),
    ],
    ids=["small", "small-bounded", "larger", "release", "release-bounded"],
)
def test_limited_is_what_only_a_limit_refuses(tmp_path: Path, shape: shapes.Shape, bounded: bool, actions: set[str]):
    """What only a copy of the model without limits can do has to be in `Limited`, and nothing else."""
    free = WORKFLOW.replace("MODULE workflow", "MODULE unlimited")
    without = {
        "Room(kept, new, used)": "TRUE",
        "MaySetBack": "TRUE",
        "NextFree": r"CHOOSE k \in FollowUps : k \in Free \/ Free = {}",  # there is always one
    }
    for limit, value in without.items():
        free, changed = re.subn(
            rf"^{re.escape(limit)} == .*$", lambda _, line=f"{limit} == {value}": line, free, flags=re.M
        )
        assert changed == 1
    arguments = {
        "": ("<<>>", ""),
        "i": ("<<i>>", r"\A i \in Stories : "),
        "k": ("<<k>>", r"\A k \in Tasks : "),
        "B": ("<<B>>", r"\A B \in SUBSET (Stories \cup {0}) : "),
        "k, r": ("<<k, r>>", r"\A k \in Tasks, r \in FollowUps \cup {0} : "),
    }
    same: list[str] = []
    for action in sorted(actions):
        head = re.search(rf"^{action}(?:\((.*?)\))? ==", WORKFLOW, re.M)
        assert head
        given, each = arguments[head[1] or ""]
        if action == "WorkPlanFollowUp":
            each = r"\A i \in Stories \cup {0} : "
        call = action + (f"({head[1]})" if head[1] else "")
        same.append(
            f'  /\\ {each}(<<"{action}", {given}>> \\in Limited) = (ENABLED Unlimited!{call} /\\ ~ENABLED {call})'
        )
    ((name, wrapper),) = shapes.module(shape).items()
    wrapper = wrapper.replace(
        "====\n", "\n".join(["Unlimited == INSTANCE unlimited", "LimitedIsRight ==", *same, "====", ""])
    )
    path = tmp_path / name
    path.write_text(wrapper)
    cfg = shapes.cfg(shape, bounded=bounded, checks=[]) + "\nINVARIANT LimitedIsRight"
    assert_holds(tlc.run(path, cfg, extra={"workflow.tla": WORKFLOW, "unlimited.tla": free}))


def test_there_is_one_broken_workflow_for_each_assumption():
    assert unbroken(ASSUMPTIONS, BROKEN) == []
    assert len(BROKEN) == len(ASSUMPTIONS)
    for broken in BROKEN:
        for old, _ in broken.changes:
            assert broken.text().count(old) == 1, f"{broken.assumption}: {old}"


def test_an_assumption_that_nothing_breaks_is_found():
    fewer = [broken for broken in BROKEN if broken.assumption != "OneEpicAtATime"]
    assert unbroken(ASSUMPTIONS, fewer) == ["no broken workflow shows that OneEpicAtATime can fail"]
    assert unbroken(ASSUMPTIONS - {"OneEpicAtATime"}, BROKEN) == ["OneEpicAtATime is broken, but it's no assumption"]


@pytest.mark.tlc
@pytest.mark.broken
@pytest.mark.parametrize("broken", BROKEN, ids=lambda broken: broken.assumption)
def test_a_broken_workflow_is_caught(broken: Broken):
    assert broken.search().violated == broken.assumption
