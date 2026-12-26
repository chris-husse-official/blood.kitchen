"""TLC replays recorded histories, and names the history and the step that isn't possible."""

from dataclasses import replace
from pathlib import Path

import pytest

from checks import replay
from checks.replay import History, Impossible
from checks.shapes import Shape, TaskShape
from swarm_cafe.workflow.types import State
from tests.support.scripts import SEVERAL, at, finds
from tests.support.team import EpicScript, Script, open_core, play

pytestmark = pytest.mark.tlc  # nearly all of them start TLC

TINY = Shape(1, (TaskShape(1),), follow_ups=1, max_findings=1)
ROUND = Script((EpicScript(TINY),), at("epic", State.PRODUCT_REVIEW, finds("story 1")))


@pytest.fixture(scope="module")
def good(tmp_path_factory: pytest.TempPathFactory) -> History:
    with open_core(tmp_path_factory.mktemp("one") / "swarm.db", ROUND) as core:
        play(core, ROUND)
        return replay.record(core._store, "a round", TINY)


@pytest.fixture(scope="module")
def several(tmp_path_factory: pytest.TempPathFactory) -> History:
    path = tmp_path_factory.mktemp("several") / "swarm.db"
    script = SEVERAL["somebody else moves main"]
    with open_core(path, script) as core:
        play(core, script)
        return replay.record_several(core._store, "several")


def place(history: History, action: str) -> int:
    return next(place for place, step in enumerate(history.steps) if step[0] == action)


def without(history: History, number: int) -> History:
    return replace(history, steps=history.steps[:number] + history.steps[number + 1 :])


def test_good_histories_pass(good: History, several: History):
    assert [name for name, _, _ in good.steps][:4] == ["Init", "EpicAgreed", "StoryAgreed", "EpicStarted"]
    assert {"WorkPlan", "WorkProductFinds", "WorkPlanFollowUp"} <= {name for name, _, _ in good.steps}
    assert {"WorkTakeTurn", "WorkMainMoves", "MainMoved"} <= {name for name, _, _ in several.steps}
    assert replay.check([good, several, replace(good, name="again")]) == []


def test_a_history_with_a_missing_step_is_named(good: History, several: History):
    planned = place(good, "WorkPlan")
    turn = place(several, "WorkTakeTurn")
    bad = replace(without(good, planned), name="without a plan")
    worse = replace(without(several, turn), name="without a turn")
    after, (epic,), _ = several.steps[turn + 1]
    assert replay.check([good, bad, several, worse]) == [
        Impossible("without a plan", planned, "TaskTake(1)"),
        Impossible("without a turn", turn, f"{after}({epic})"),
    ]


def test_a_wrong_state_is_named(good: History, several: History):
    number = place(good, "TaskCodeApproved")
    action, arguments, seen = good.steps[number]
    steps = [*good.steps]
    steps[number] = (action, arguments, {**seen, "t": ("ci", "none")})
    turn = place(several, "WorkTakeTurn")
    others = [*several.steps]
    others[turn] = (*others[turn][:2], {**others[turn][2], "turn": 2})
    assert replay.check([replace(good, steps=steps), replace(several, steps=others)]) == [
        Impossible("a round", number, "TaskCodeApproved(1)"),
        Impossible("several", turn, "WorkTakeTurn(1)"),
    ]


def test_a_wrong_start_and_an_unknown_step_are_named(good: History):
    _, _, seen = good.steps[0]
    early = replace(good, name="early", steps=[("Init", (), {**seen, "e": "ready"}), *good.steps[1:]])
    unknown = replace(good, name="unknown", steps=[good.steps[0], ("EpicSkipped", (), seen)])
    assert replay.check([early, unknown]) == [Impossible("early", 0, "Init"), Impossible("unknown", 1, "EpicSkipped")]


def test_a_history_is_kept_in_a_file_and_a_missing_one_fails(
    good: History, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setattr(replay, "FOLDER", tmp_path)
    monkeypatch.setattr(replay, "expected", lambda: ["a round", "another"])
    assert replay.main() == 1
    assert "a round has no history" in capsys.readouterr().out
    replay.save(good)
    before = replay.file("a round").read_bytes()
    assert replay.load("a round") == good
    replay.save(good)
    assert replay.file("a round").read_bytes() == before
    assert replay.main() == 1
    assert "another has no history" in capsys.readouterr().out
    replay.save(replace(good, name="another"))
    assert replay.main() == 0
    assert capsys.readouterr().out.splitlines()[-1].startswith("0 impossible")
