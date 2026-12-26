"""One epic from what you said to `main`, and the swarm is killed after everything that it saves."""

import pytest

from swarm_cafe.workflow.types import OWNER, PRODUCT_MANAGER
from tests.repo.conftest import Project
from tests.runner.conftest import each_kill
from tests.support.containers import Local
from tests.support.swarms import HAND_IN, HOLD, SwarmUnderTest

WISH, YES = "I'd like a cart\n\nIt can be empty.", "Yes, like that"
# all that it reaches until it has written the epic, and from your yes on. Some are reached for both messages
WRITTEN = ["letter saved", "messages taken", "container started", "agent works", "epic written", "said"]
BUILT = [
    "letter saved",
    "messages taken",
    "decision taken",
    "decision saved",
    "epic work taken",
    "epic begun",
    "taken",
    "reviewed",
    "gate runs",
    "tree checked",
    "committed",
    "merge computed",
    "merge checked",
    "branch moved",
    "result handed in",
    "main computed",
    "main checked",
    "main is in",
    "epic is open",
    "suite passed",
    "merge begins",
    "main has it",
    "merge handed in",
    "news saved",
]


def until_quiet(there: SwarmUnderTest) -> None:
    there.until(lambda: not there.tick())


def until_merged(there: SwarmUnderTest, epic: int) -> None:
    there.until(lambda: not there.tick() and there.state(epic) == "done")


def is_the_same_as_ever(there: SwarmUnderTest, project: Project, before: str) -> None:
    """However often it was killed on its way."""
    (epic,) = [row[0] for row in there.all("SELECT id FROM ticket WHERE level = 'epic'")]
    assert set(there.states().values()) == {"done"} and len(there.tasks(epic)) == 1
    assert project.git("log", "-1", "--format=%P", "main").split()[0] == before
    assert len(project.git("rev-list", "--merges", "main").split()) == 1
    assert len(there.service.opened()) == 1
    query = "SELECT m.sender, m.text, r.how FROM message m JOIN run r ON r.id = m.handled_by ORDER BY m.id"
    said = there.all("SELECT sender, text FROM message ORDER BY id")
    assert said == [(OWNER, WISH), (PRODUCT_MANAGER, said[1][1]), (OWNER, YES)] and "It's epic" in said[1][1]
    assert [row[:2] for row in there.all(query)] == said
    assert [how for sender, _, how in there.all(query) if sender == OWNER] == ["handed_in"] * 2
    assert there.one("SELECT count(*) FROM llm_answer") == 1
    assert there.all("SELECT id FROM result WHERE kind = 'failure'") == [] and there.core.open_runs() == []
    assert list(there.home.inbox.iterdir()) == []


@pytest.mark.parametrize(
    ("stage", "point"),
    each_kill(
        [*(("written", point) for point in WRITTEN), *(("built", point) for point in BUILT)],
        ("written", "epic written"),
        ("built", "main has it"),
    ),
)
@pytest.mark.rule("R11.1-3")
def test_killed_at(running_swarm: SwarmUnderTest, containers: Local, project: Project, stage: str, point: str):
    there, before = running_swarm, project.git("rev-parse", "main")
    there.tell(WISH)
    if stage == "written":
        there.kill(point)
        there.restart()
        assert containers.left() == []
    until_quiet(there)
    (epic,) = there.states().keys() - {2}
    there.tell(YES, epic)
    if stage == "built":
        there.kill(point)
        there.restart()
        assert containers.left() == []
    until_merged(there, epic)
    is_the_same_as_ever(there, project, before)


def test_it_is_killed_at_every_point(running_swarm: SwarmUnderTest, project: Project):
    """The lists above have all of them."""
    there, before = running_swarm, project.git("rev-parse", "main")
    reached: list[str] = []
    there.at = reached.append
    there.tell(WISH)
    until_quiet(there)
    assert set(reached) == set(WRITTEN)
    reached.clear()
    there.tell(YES, 1)
    until_merged(there, 1)
    assert set(reached) - {"container started", "agent works"} == set(BUILT)
    is_the_same_as_ever(there, project, before)


def test_a_merge_right_before_a_kill_is_still_said_once(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.epic(f"echo one > one\n{HAND_IN}")
    there.kill("main has it")
    there.restart()
    assert there.state(epic) == "done"
    there.close()  # before its first turn, which would have said it
    for _ in range(3):
        there.restart()
        until_quiet(there)
        assert len([line for line in there.says if line.startswith(f"for you: epic {epic}, ")]) == 1
        there.close()
    there.restart()


@pytest.mark.rule("R11.1-3")
def test_what_you_say_while_the_product_manager_is_busy_comes_next(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.tell(f"First\n\n```script product_manager\n{HOLD}\nswarm say One\n```")
    there.until_held()
    there.tell("Second\n\n```script product_manager\nswarm say Two\n```")
    there.tell("Third\n\n```script product_manager\nswarm say Three\n```")
    there.until(lambda: len(there.core.new_messages()) == 3)
    there.let_go()
    until_quiet(there)
    query = "SELECT text FROM message WHERE sender = 'product_manager' ORDER BY id"
    assert [row[0] for row in there.all(query)] == ["One", "Two", "Three"]
    assert [row[0] for row in there.all("SELECT how FROM run ORDER BY id")] == ["handed_in"] * 2
    assert there.core.new_messages() == []
