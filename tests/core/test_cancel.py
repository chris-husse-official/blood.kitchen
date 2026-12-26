"""Cancelling: everything below stops at once, after a running merge, and nothing that is needed gets lost."""

import pytest

from swarm_cafe.core.handin import NotAllowed
from swarm_cafe.core.inputs import (
    Cancel,
    Commit,
    MergeResult,
    Plan,
    ReplaceTask,
    TakeWork,
    TaskPlan,
)
from tests.support.running import Running
from tests.support.world import SHA, World, contents


def states(running: Running, *tickets: int) -> list[str]:
    return [running.state(ticket) for ticket in tickets]


@pytest.mark.rule("R4.8-1")
def test_everything_below_stops_in_one_step(running: Running):
    world = World()
    epic = world.epic()
    story, other = world.story(epic), world.story(epic, "blocked", came_from="in_progress")
    done, busy, ready = world.task(story, "done"), world.task(story, "in_progress"), world.task(other)
    running.save(world)
    running.hand(TakeWork, busy, role="coder", employee="Ada")
    running.hand(Cancel, epic)
    (step,) = running.run()
    assert {move.ticket for move in step.moves} == {epic, story, other, busy, ready}
    assert states(running, epic, story, other, busy, ready) == ["cancelled"] * 5
    assert running.state(done) == "done"
    assert running.one("SELECT count(*) FROM work WHERE ended IS NULL") == 0  # and nobody works on it any more
    assert running.core.waiting() == []


@pytest.mark.rule("R4.8-1")
def test_a_running_merge_is_finished_first(running: Running):
    world = World()
    epic = world.epic()
    story, _ = world.story(epic), world.story(epic)
    merging, ready = world.task(story, "release"), world.task(story)
    running.save(world)
    running.hand(Cancel, story)
    assert running.run() == []
    assert states(running, story, merging, ready) == ["in_progress", "release", "ready"]
    with pytest.raises(NotAllowed, match="being cancelled"):
        running.hand(TakeWork, ready, role="coder", employee="Ada")
    running.restart()  # the request is saved
    running.hand(MergeResult, merging, role="swarm", ok=True, sha=SHA, merged="m1")
    assert running.names() == [(merging, "merged"), (story, "cancel")]
    assert states(running, epic, story, merging, ready) == ["in_progress", "cancelled", "done", "cancelled"]


def test_an_epic_in_release_is_merged_or_cancelled_after_it(running: Running):
    world = World()
    merged, blocked = world.epic("release"), world.epic("ci")
    running.save(world)
    running.hand(TakeWork, merged, role="swarm", employee="swarm")
    running.hand(Cancel, merged)
    assert running.run() == []
    running.hand(MergeResult, merged, ok=True, sha=SHA, base="m1")
    assert (merged, "merged") in running.names()
    running.run()
    with pytest.raises(NotAllowed, match="is done"):
        running.hand(Cancel, merged)
    assert running.one("SELECT turn FROM ticket WHERE id = ?", blocked) == 1


def test_an_epic_whose_merge_fails_is_cancelled_then(running: Running):
    world = World()
    epic = world.epic("release")
    running.save(world)
    running.hand(TakeWork, epic, role="swarm", employee="swarm")
    running.hand(Cancel, epic)
    assert running.run() == []
    running.hand(MergeResult, epic, ok=False, text="A required status is missing")
    assert running.names() == [(epic, "main-moved"), (epic, "cancel")]


def an_epic_with_two_stories(running: Running, state: str) -> tuple[int, int, int]:
    world = World()
    epic = world.epic(state)
    first, second = world.story(epic, state), world.story(epic, state)
    running.save(world)
    return epic, first, second


@pytest.mark.rule("R4.8-3")
@pytest.mark.parametrize("state", ["ready", "in_progress"])
def test_an_epic_is_cancelled_with_its_last_story(running: Running, state: str):
    epic, first, second = an_epic_with_two_stories(running, state)
    running.hand(Cancel, first)
    assert running.names()[:1] == [(first, "cancel")]
    assert running.state(epic) == state
    running.hand(Cancel, second)
    assert running.names() == [(second, "cancel"), (epic, "cancel")]
    assert states(running, epic, first, second) == ["cancelled"] * 3


@pytest.mark.rule("R4.8-3")
def test_before_you_agreed_it_stays_in_backlog(running: Running):
    epic, first, second = an_epic_with_two_stories(running, "backlog")
    running.hand(Cancel, first)
    running.hand(Cancel, second)
    assert sorted(running.names()) == [(first, "cancel"), (second, "cancel")]
    assert running.state(epic) == "backlog"


def test_a_built_story_keeps_its_epic(running: Running):
    world = World()
    epic = world.epic()
    built, dropped = world.story(epic, "product_review"), world.story(epic)
    world.task(built, "done")
    running.save(world)
    running.hand(Cancel, dropped)
    assert running.names() == [(dropped, "cancel")]


def test_an_epic_whose_last_story_waits_for_a_merge_waits_too(running: Running):
    world = World()
    epic = world.epic()
    story = world.story(epic)
    merging = world.task(epic, "release")
    running.save(world)
    running.hand(Cancel, story)
    assert running.names() == [(story, "cancel")]
    assert "is finished first" in running.choice(epic).asked["cancel"].reason
    running.hand(MergeResult, merging, role="swarm", ok=True, sha=SHA, merged="m1")
    assert running.names() == [(merging, "merged"), (epic, "cancel")]


def test_an_epic_that_waits_in_release_is_cancelled_through_ci(running: Running):
    world = World()
    epic = world.epic("release")
    running.save(world)
    running.hand(Cancel, epic)
    assert running.names() == [(epic, "main-moved"), (epic, "cancel")]
    cancelled = running.one("SELECT id FROM result WHERE kind = 'cancel'")
    assert running.all("SELECT id FROM result WHERE kind = 'ci' AND id > ?", cancelled) == []  # nothing ran


def test_a_merge_that_has_begun_is_finished_first(running: Running):
    world = World()
    epic = world.epic("release")
    running.save(world)
    running.hand(TakeWork, epic, role="swarm", employee="swarm")
    running.hand(Cancel, epic)
    assert running.run() == []
    running.hand(MergeResult, epic, role="swarm", ok=True, sha=SHA, base="m1")
    assert running.names() == [(epic, "merged")]
    assert running.state(epic) == "done"


def test_no_merge_begins_once_the_epic_is_being_cancelled(running: Running):
    world = World()
    epic = world.epic("release")
    running.save(world)
    running.hand(Cancel, epic)
    with pytest.raises(NotAllowed, match="being cancelled"):
        running.hand(TakeWork, epic, role="swarm", employee="swarm")


@pytest.mark.rule("R4.8-2")
def test_dependants_in_other_stories_go_along(running: Running):
    world = World()
    epic = world.epic()
    first, second = world.story(epic), world.story(epic)
    base = world.task(first)
    world.task(second, "done")
    middle = world.task(second, builds_on=[base])
    last = world.task(epic, builds_on=[middle])  # all the way
    running.save(world)
    running.hand(Cancel, first)
    (step,) = running.run()
    assert {move.ticket for move in step.moves} == {first, base, middle, last}
    # the other story stays In Progress until what is missing is planned again, though a finished task covers its rule
    assert running.state(second) == "in_progress"
    facts = running.facts(second)
    assert [(finding.ticket, finding.lost) for finding in facts.findings] == [(second, True), (epic, True)]
    running.hand(Plan, second, tasks=(TaskPlan("Again", "", (1,), fixes=(facts.findings[0].id,)),))
    running.hand(Plan, epic, tasks=(TaskPlan("Again", "", fixes=(facts.findings[1].id,)),))
    assert running.facts(second).findings == ()


def test_a_cancelled_story_no_longer_counts(running: Running):
    world = World()
    epic = world.epic()
    built, dropped = world.story(epic, "product_review"), world.story(epic)
    world.task(built, "done")
    world.finding(dropped)
    running.save(world)
    running.hand(Cancel, dropped)
    running.run()
    assert running.facts(epic).findings == ()
    assert "main hasn't been brought in" in running.choice(epic).asked["built"].reason


def replace_refused(running: Running, reason: str, task: int, **values: object) -> None:
    before = contents(running.store)
    with pytest.raises(NotAllowed, match=reason):
        running.hand(ReplaceTask, task, text="Planned wrongly", **values)
    assert contents(running.store) == before


def test_replacing_a_task_without_a_covering_plan_is_refused(running: Running):
    world = World()
    story = world.story(world.epic(), rules=2)
    task, other = world.task(story, "in_progress", covers=[1]), world.task(story, covers=[2])
    along = world.task(story, covers=[], builds_on=[task])
    running.save(world)
    replace_refused(running, "another task has to take over", task)
    replace_refused(running, "no other task covers rule 1", task, tasks=(TaskPlan("Better", "", (2,)),))
    replace_refused(running, f"builds on {along}", task, tasks=(TaskPlan("Better", "", (1,), builds_on=(along,)),))
    event = running.hand(ReplaceTask, task, text="Planned wrongly", tasks=(TaskPlan("Better", "", (1,)),))
    (new,) = running.core.created(event)
    assert states(running, task, along, other, new) == ["cancelled", "cancelled", "ready", "ready"]
    # both are one step
    assert running.all("SELECT name FROM move WHERE step = ? ORDER BY ticket", event) == [
        ("cancel",),
        ("cancel",),
        ("created",),
    ]
    assert running.facts(new).findings == ()  # its own story has the new plan already


def test_everything_that_a_replacement_misses_is_named_at_once(running: Running):
    world = World()
    story = world.story(world.epic(), rules=3)
    task = world.task(story, "in_progress", covers=[1, 2, 3])
    world.finding(story, [task])
    running.save(world)
    (finding,) = running.facts(task).ticket.fixes
    new = (TaskPlan("Better", "", (3, 4)),)
    with pytest.raises(NotAllowed) as refusal:
        running.hand(ReplaceTask, task, text="Planned wrongly", tasks=new, settled={99: task, 98: story})
    for said in (
        "has no rule 4",
        "no other task covers rules 1, 2",
        "finding 98 isn't one that",
        "finding 99 isn't one that",
        f"ticket {task} is no finished task",
        f"ticket {story} is no finished task",
        f"no other task fixes finding {finding}",
    ):
        assert said in str(refusal.value)


def test_a_finished_task_can_cover_what_a_cancelled_one_did(running: Running):
    world = World()
    story = world.story(world.epic())
    done = world.task(story, "done")
    task = world.task(story)
    world.finding(story, [task])
    running.save(world)
    (finding,) = running.facts(task).ticket.fixes
    replace_refused(running, f"fixes finding {finding}", task)
    replace_refused(running, "no finished task", task, settled={finding: task})
    running.hand(ReplaceTask, task, text="It's fixed already", settled={finding: done})
    assert running.facts(story).findings == ()
    assert running.all("SELECT settled, covered_by FROM finding") == [("covered", done)]
    assert running.names() == [(story, "built")]


def test_replacing_a_task_only_settles_what_it_was_for(running: Running):
    world = World()
    story = world.story(world.epic())
    done, task = world.task(story, "done"), world.task(story)
    world.finding(story)
    running.save(world)
    (other,) = running.facts(story).findings
    replace_refused(running, f"finding {other.id} isn't one that", task, settled={other.id: done})


def test_a_task_in_release_or_done_is_not_replaced(running: Running):
    world = World()
    story = world.story(world.epic())
    merging, done = world.task(story, "release"), world.task(story, "done")
    running.save(world)
    again = (TaskPlan("Again", "", (1,)),)
    replace_refused(running, "merge of ticket", merging, tasks=again)
    replace_refused(running, "is done", done, tasks=again)


def test_replacing_a_task_of_one_story_leaves_a_finding_on_the_other(running: Running):
    world = World()
    epic = world.epic()
    first, second = world.story(epic), world.story(epic)
    task = world.task(first)
    along = world.task(second, "blocked", came_from="ready", builds_on=[task])
    running.save(world)
    running.hand(ReplaceTask, task, text="Planned wrongly", tasks=(TaskPlan("Better", "", (1,)),))
    assert running.state(along) == "cancelled"
    assert [finding.ticket for finding in running.facts(first).findings] == [second]


def test_a_cancelled_epic_gives_up_its_turn(running: Running):
    world = World()
    epic, waiting = world.epic("ci", turn=True), world.epic("ci")
    running.save(world)
    running.hand(Cancel, epic)
    assert running.names() == [(epic, "cancel")]
    assert running.all("SELECT id FROM ticket WHERE turn = 1") == [(waiting,)]


def test_work_of_a_cancelled_task_moves_nothing(running: Running):
    world = World()
    story = world.story(world.epic())
    task = world.task(story, "in_progress")
    running.save(world)
    visit = running.facts(task).ticket.visit
    running.hand(Cancel, story)
    running.run()
    running.hand(Commit, task, sha=SHA, branch="b", visit=visit)
    assert running.run() == []
