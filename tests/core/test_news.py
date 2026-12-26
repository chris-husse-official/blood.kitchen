"""What a connector reports is taken once, and how far it was read is saved with it."""

import pytest

from swarm_cafe.core.inputs import MrApprovals, MrComment, NotAllowed
from tests.support.running import Running
from tests.support.world import SHA, World

SERVICE = "merge_requests"


def test_it_goes_on_behind_what_was_taken(running: Running):
    world = World()
    epic = world.epic("ci", turn=True)
    running.save(world)
    assert running.core.read_until(SERVICE) == 0
    running.core.take_news(SERVICE, 4, MrComment(id="news-4", ticket=epic, author="bob", text="Why?"))
    running.restart()
    assert running.core.read_until(SERVICE) == 4 and running.core.read_until("another") == 0
    running.core.take_news(SERVICE, 5, None)  # it leads to nothing
    assert running.core.read_until(SERVICE) == 5
    assert running.all("SELECT text FROM change_request") == [("Why?",)]


def test_what_is_refused_is_read_too(running: Running):
    """And nothing else of it is saved."""
    world = World()
    epic = world.epic(approval="merge_request")
    running.save(world)
    before = running.core.last_event()
    with pytest.raises(NotAllowed, match="no merge request"):
        running.core.take_news(SERVICE, 1, MrApprovals(id="news-1", ticket=epic, sha=SHA))
    assert running.core.read_until(SERVICE) == 1 and running.core.last_event() == before
