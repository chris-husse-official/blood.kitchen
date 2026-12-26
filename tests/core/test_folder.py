"""Uncommitted changes in the project's folder hold up what would touch it, and say so."""

import pytest

from swarm_cafe.core.handin import NotAllowed
from swarm_cafe.core.inputs import FolderSeen, RoomForEpic
from tests.support.running import Running
from tests.support.world import World


def test_no_room_while_something_is_in_the_way(running: Running):
    world = World()
    epic = world.epic("ready")
    world.story(epic, "ready")
    running.save(world)
    assert not running.core.in_the_way()
    running.hand(FolderSeen, files=("notes.txt", "src/cart.py"))
    assert running.core.in_the_way().files == ("notes.txt", "src/cart.py")
    with pytest.raises(NotAllowed, match="notes.txt, src/cart.py"):
        running.hand(RoomForEpic, epic)
    running.hand(FolderSeen, files=())
    assert not running.core.in_the_way()
    running.hand(RoomForEpic, epic)


def test_the_same_files_are_saved_once(running: Running):
    for files in ((), ("a",), ("a",), (), ()):
        running.hand(FolderSeen, files=files)
    assert running.all("SELECT files FROM project_folder ORDER BY id") == [('["a"]',), ("[]",)]


def test_an_epic_in_release_says_what_is_in_the_way(running: Running):
    world = World()
    epic, behind = world.epic("release"), world.epic("ci")
    running.save(world)
    running.hand(FolderSeen, files=("notes.txt",))
    assert running.run() == []
    reasons = {there.ticket: there.reason for there in running.core.waiting()}
    assert reasons[epic] == "uncommitted changes in the project's folder: notes.txt"
    assert "uncommitted" not in reasons[behind]
    running.hand(FolderSeen, files=())
    assert "uncommitted" not in {there.ticket: there.reason for there in running.core.waiting()}[epic]


def test_an_error_of_git_isnt_called_uncommitted_changes(running: Running):
    world = World()
    waits, wants = world.epic("release"), world.epic("ready")
    world.story(wants, "ready")
    running.save(world)
    running.hand(FolderSeen, files=(), error="the folder isn't there")
    assert running.core.in_the_way().error == "the folder isn't there"
    said = {there.ticket: there.reason for there in running.core.waiting()}[waits]
    with pytest.raises(NotAllowed) as refused:
        running.hand(RoomForEpic, wants)
    for text in (said, str(refused.value)):
        assert "in the project's folder: the folder isn't there" in text and "uncommitted" not in text
    running.hand(FolderSeen, files=("a",), error="a merge isn't finished")
    said = {there.ticket: there.reason for there in running.core.waiting()}[waits]
    assert "uncommitted changes in the project's folder: a" in said and "a merge isn't finished" in said
    running.hand(FolderSeen, files=())
    assert not running.core.in_the_way()
