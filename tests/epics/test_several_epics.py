"""Three epics at once: only one at a time goes through CI and Release, in their order, and none holds up the others."""

import pytest

from tests.support.played import Plays
from tests.support.scripts import SEVERAL

MERGED = {
    "three epics, one at a time": ["A epic", "B epic", "C epic"],
    "the order changes": ["A epic", "C epic", "B epic"],
    "one waits for its approval": ["B epic", "C epic", "A epic"],
    "one waits for what a review wants changed": ["B epic", "C epic", "A epic"],
    "somebody else moves main": ["A epic", "B epic", "C epic"],
    "the epic whose turn it is gets cancelled": ["B epic", "C epic"],
    "one waits in the middle of its release": ["C epic", "A epic", "B epic"],
}


@pytest.mark.parametrize("name", SEVERAL)
@pytest.mark.rule("R4.3-1", "R4.3-2", "R7.4-6")
def test_they_are_merged_one_at_a_time_in_their_order(plays: Plays, name: str):
    epics = plays(name, SEVERAL[name])
    merged = epics.all(
        """SELECT v.title FROM step s JOIN version v ON v.ticket = s.ticket AND v.number = 1
          WHERE s.name = 'merged' AND s.ticket = s.epic ORDER BY s.id"""
    )
    assert [title for (title,) in merged] == MERGED[name]
    assert epics.all("SELECT id FROM ticket WHERE turn = 1") == []
