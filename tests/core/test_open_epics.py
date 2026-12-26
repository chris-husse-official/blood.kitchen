"""What the scheduler has to know about the epics."""

from swarm_cafe.core.inputs import Ask, Cancel, CheckedAgainstMain, Plan, Reorder, Reply, RoomForEpic, TaskPlan
from tests.support.running import Running
from tests.support.world import World


def needs_room(running: Running) -> list[int]:
    return [epic.id for epic in running.core.open_epics() if epic.needs_room]


def starting(running: Running) -> list[int]:
    return [epic.id for epic in running.core.open_epics() if epic.starting]


def test_epics_need_room_in_their_order(running: Running):
    world = World()
    first, building, blocked, last = (
        world.epic("ready"),
        world.epic(),
        world.epic("blocked", came_from="ready"),
        world.epic("ready"),
    )
    world.epic("backlog", agreed=False)
    world.epic("done")
    running.save(world)
    assert needs_room(running) == [first, last]
    running.hand(Reorder, epics=(last, building, first))
    assert needs_room(running) == [last, first]
    places = {epic.id: epic.place for epic in running.core.open_epics()}
    assert places[last] < places[building] < places[blocked] and places[building] < places[first]


def test_an_epic_is_starting_until_all_its_stories_have_a_plan(running: Running):
    world = World()
    epic = world.epic("ready")
    stories = [world.story(epic, "ready"), world.story(epic, "ready")]
    running.save(world)
    assert (needs_room(running), starting(running)) == ([epic], [])
    running.hand(RoomForEpic, epic)
    assert (needs_room(running), starting(running)) == ([], [epic])
    running.hand(CheckedAgainstMain, epic)
    running.run()
    for story in stories:
        assert running.state(story) == "in_progress" and starting(running) == [epic]
        running.hand(Plan, story, tasks=(TaskPlan("A task", "What to build", (1,)),))
        running.run()
    assert (needs_room(running), starting(running)) == ([], [])


def test_a_blocked_epic_or_story_isnt_starting(running: Running):
    """It can take days until you answer, and the next epic goes on meanwhile."""
    world = World()
    epic = world.epic("ready")
    story = world.story(epic, "ready")
    running.save(world)
    running.hand(RoomForEpic, epic)
    running.hand(Ask, epic, role="product_manager", asked="owner", text="Still?")
    running.run()
    assert running.state(epic) == "blocked" and (needs_room(running), starting(running)) == ([], [])
    running.hand(Reply, epic, role="owner", text="Yes")
    running.run()
    assert running.state(epic) == "ready" and (needs_room(running), starting(running)) == ([], [epic])
    running.hand(CheckedAgainstMain, epic)
    running.run()
    running.hand(Ask, story, role="dev_lead", asked="product_manager", text="Which one?")
    running.run()
    assert running.state(story) == "blocked" and starting(running) == []


def test_a_story_without_tasks_that_is_cancelled_isnt_starting(running: Running):
    world = World()
    epic = world.epic()
    planned, story = world.story(epic), world.story(epic)
    world.task(planned)
    running.save(world)
    assert starting(running) == [epic]
    running.hand(Cancel, story)
    running.run()
    assert running.state(story) == "cancelled" and starting(running) == []
