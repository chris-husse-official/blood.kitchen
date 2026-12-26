"""Every way an epic can leave the straight one, each in a script that names how it ends."""

from dataclasses import replace
from pathlib import Path

import pytest

from checks import replay
from swarm_cafe.workflow import MACHINES
from tests.support.played import Plays, run
from tests.support.scripts import DETOURS, MAIN, MAIN_NAME, SEVERAL
from tests.support.team import open_core


@pytest.mark.parametrize("name", DETOURS)
def test_it_ends_as_its_script_says(plays: Plays, name: str):
    plays(name, DETOURS[name])  # which also looks at how it ends, and that it took the steps it's there for


@pytest.mark.parametrize("name", [MAIN_NAME, "the order changes"])
def test_the_same_script_gives_the_same_history(
    plays: Plays, name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(replay, "FOLDER", tmp_path)  # the test that plays it for the replay may run at the same time
    script = SEVERAL.get(name, MAIN)

    def histories() -> dict[str, bytes]:
        plays(name, script)
        return {file.name: file.read_bytes() for file in tmp_path.glob("*.json")}

    before = histories()
    assert len(before) == (1 if name == MAIN_NAME else 4)
    assert histories() == before


def test_every_transition_is_in_a_script():
    shown = {step for script in (MAIN, *DETOURS.values()) for step in script.shows}
    assert shown == {f"{level} {t.name}" for level, machine in MACHINES.items() for t in machine.transitions}


def test_a_step_that_is_taken_too_seldom_fails(tmp_path: Path):
    # without the fix in CI the approval stays, so the owner is only asked once
    script = replace(DETOURS["a fix in CI loses the approval"], turns={})
    with open_core(tmp_path / "swarm.db", script) as core, pytest.raises(AssertionError, match="epic approved"):
        run(core, script)
