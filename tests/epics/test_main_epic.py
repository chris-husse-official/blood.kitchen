"""The main epic: two stories, three planned tasks, and a follow-up from each of two reviews."""

from dataclasses import replace
from pathlib import Path

import pytest

from swarm_cafe.workflow.types import State
from tests.support import scripts
from tests.support.played import Plays
from tests.support.team import Moment, NeverUsed, open_core, play


@pytest.mark.rule("R4.1-1", "R4.1-2", "R4.4-1", "R4.4-3", "R7.2-1", "R7.4-1")
def test_it_reaches_done(plays: Plays):
    epic = plays(scripts.MAIN_NAME, scripts.MAIN)
    assert epic.all("SELECT level, state, count(*) FROM ticket GROUP BY level, state ORDER BY level") == [
        ("epic", "done", 1),
        ("story", "done", 2),
        ("task", "done", 5),
    ]
    # which states each of them went through, in the order they came into them first
    kinds = dict(epic.all("SELECT id, iif(requires_ci, 'task with CI', level) FROM ticket"))
    ways = {ticket: list[str]() for ticket in kinds}
    for ticket, to in epic.all("SELECT ticket, to_state FROM move ORDER BY step"):
        ways[ticket] += [to] if to not in ways[ticket] else []
    assert {(kinds[ticket], " ".join(way)) for ticket, way in ways.items()} == {
        ("epic", "backlog ready in_progress product_review code_review qa_review ci release done"),
        ("story", "backlog ready in_progress product_review done"),
        ("task", "ready in_progress code_review qa_review release done"),
        ("task with CI", "ready in_progress code_review qa_review ci release done"),
    }
    assert epic.all("SELECT * FROM refusal") == []
    # nobody was asked anything, so nothing is left open
    assert epic.all("SELECT * FROM result WHERE kind = 'question'") == []
    assert epic.core.waiting() == []
    # every move is told once, and nothing else is
    sent = epic.all("SELECT id, kind FROM outbox ORDER BY id")
    moves = epic.all("SELECT 'moved-' || step || '-' || ticket FROM move ORDER BY 1")
    assert sent == [(key, "moved") for (key,) in moves]


def test_a_line_that_is_never_used_fails(tmp_path: Path):
    never = Moment("task 1", State.CI)  # it doesn't require CI
    script = replace(scripts.MAIN, turns={**scripts.MAIN.turns, never: (scripts.usual(),)})
    with open_core(tmp_path / "swarm.db", script) as core, pytest.raises(NeverUsed, match="task 1 in ci"):
        play(core, script)
