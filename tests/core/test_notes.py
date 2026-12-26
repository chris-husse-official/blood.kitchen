"""What somebody found out is attached to a ticket, and moves nothing."""

import pytest

from swarm_cafe.core.handin import NotAllowed
from swarm_cafe.core.inputs import FailedTry, Note
from tests.support.running import Running
from tests.support.world import DEV, World


@pytest.mark.rule("R4.2-5")
@pytest.mark.parametrize("role", ["product_manager", DEV, "coder", "qa_lead", "ci_agent", "engineering_manager"])
def test_everybody_can_attach_what_it_found_out(running: Running, role: str):
    world = World()
    task = world.task(world.story(world.epic()), "in_progress")
    running.save(world)
    running.hand(FailedTry, task, role="coder", text="No connection")
    running.hand(Note, task, role=role, employee="Ada", text="The table has no index")
    assert running.run() == []
    shown = running.core.shown(task)
    assert shown is not None and shown.notes == ((role, "The table has no index"),)
    assert running.one("SELECT count(*) FROM pause") == 1  # the next try waits as before


def test_a_note_says_something_and_comes_from_somebody(running: Running):
    world = World()
    epic = world.epic()
    running.save(world)
    with pytest.raises(NotAllowed, match="needs a text"):
        running.hand(Note, epic, role=DEV, employee=None, text=" ")
    with pytest.raises(NotAllowed, match="for the stranger"):
        running.hand(Note, epic, role="stranger", employee=None, text="Hello")
