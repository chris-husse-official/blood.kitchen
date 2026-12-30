"""docs/architecture/workflow.md, section 6: what has to be seen while the tests run, at least one test for each line.

The first tests read what all others saw of the machines, so they run after them. The others look for themselves.
"""

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any, get_args

import pytest

from checks import coverage
from checks.coverage import Seen
from swarm_cafe.core import handin
from swarm_cafe.core import inputs as i
from swarm_cafe.core.core import Core
from swarm_cafe.core.handin import NotAllowed
from swarm_cafe.store import facts as stored
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.types import CODER, DEV_LEAD, FINAL, OWNER, PRODUCT_MANAGER, SWARM, Level, State
from tests.support.played import saved
from tests.support.running import Running, without_priority
from tests.support.scripts import DETOURS, MAIN, SEVERAL
from tests.support.team import Script, open_core, play
from tests.support.world import MAIN as MAIN_SHA
from tests.support.world import SHA, World, defined_moves, result

E, B, T = Level.EPIC, Level.STORY, Level.TASK
S = State
OPEN = [(level, state) for level, machine in MACHINES.items() for state in machine.states if state not in FINAL]
WORKING = [place for place in OPEN if place[1] not in (S.BLOCKED, S.RELEASE)]
# where each ticket can be blocked
BLOCKED_IN = sorted((Level(level), State(at)) for level, at, _, to in defined_moves() if to == "blocked" and at != to)


def named(place: object) -> str | None:
    return " ".join(place) if isinstance(place, tuple) else None


# ---- what all tests saw ---------------------------------------------------------------------------------------------


@pytest.mark.gaps
def test_every_transition_was_taken_and_seen_not_to_apply_and_refused_elsewhere(seen: Seen):
    """And no two of them applied at the same time without a priority."""
    assert coverage.missing(seen) == []


def test_what_nobody_saw_is_found():
    everything = Seen()
    for level, machine in MACHINES.items():
        everything.taken |= {(level, t.source, t.name) for t in machine.transitions}
        everything.not_applying |= {(level, t.source, t.name) for t in machine.transitions}
        everything.refused |= {(level, *place) for place in coverage.elsewhere(machine)}
    assert coverage.missing(everything) == []
    everything.taken.remove(("epic", "ci", "mr-findings"))
    everything.not_applying.remove(("task", "release", "merged"))
    everything.refused.remove(("story", "ready", "built"))
    everything.clashes.add(("epic", "ci", "ci-failed", "ci-passed"))
    assert coverage.missing(everything) == [
        "epic ci: `mr-findings` was never taken",
        "story ready: `built` was never refused",
        "task release: `merged` was never seen not to apply",
        "epic ci: ci-failed and ci-passed applied at the same time, and no priority decides",
    ]


def test_what_each_process_saw_is_joined(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(coverage, "FOLDER", tmp_path)
    one, other = Seen(taken={("epic", "ci", "ci-passed")}), Seen(clashes={("task", "ci", "ask", "ci-passed")})
    coverage.save(one, "some", "gw0")
    coverage.save(other, "some", "gw1")
    coverage.save(Seen(asked={("task", "ci", "ask")}), "others", "gw0")
    assert coverage.joined("some") == Seen(taken=one.taken, clashes=other.clashes)
    coverage.forget("some")
    assert coverage.joined("some") == Seen()


# ---- what isn't possible in a state ---------------------------------------------------------------------------------


@pytest.mark.parametrize("level", Level)
def test_every_impossible_transition_is_refused(level: Level):
    assert coverage.not_refused(MACHINES[level]) == []


def test_an_impossible_transition_that_is_taken_is_found():
    machine = MACHINES[T]
    (merged,) = [t for t in machine.transitions if t.name == "merged"]
    early = replace(machine, transitions=(*machine.transitions, replace(merged, source=S.CI)))
    # what isn't possible is what the real machine says, and the other one is asked
    assert coverage.not_refused(early, coverage.elsewhere(machine)) == [
        "task ci: `merged` isn't possible there, but leads to done"
    ]


# ---- cancelling, a second visit, and a restart, in every state -------------------------------------------------------


def a_ticket(level: Level, state: State, came_from: State | None = None, *, agreed: bool = True) -> tuple[World, int]:
    """A ticket in this state, with those it belongs to and what is finished below it."""
    world = World()
    at = came_from or state
    if level == E:
        epic = world.epic(state, came_from=came_from, turn=at == S.RELEASE and not came_from or state == S.CI)
        if at in (S.BACKLOG, S.READY):
            world.story(epic, at, agreed=agreed)
        else:
            story = world.story(epic, "product_review" if at == S.IN_PROGRESS else "done")
            world.task(story, "done")
        return world, epic
    if level == B:
        # its epic is where the story can go on
        epic = world.epic({S.BACKLOG: "ready", S.PRODUCT_REVIEW: "product_review"}.get(at, "in_progress"))
        story = world.story(epic, state, came_from=came_from)
        if at in (S.IN_PROGRESS, S.PRODUCT_REVIEW, S.DONE):
            world.task(story, "done")
        return world, story
    story = world.story(world.epic())
    return world, world.task(story, state, came_from=came_from)


@pytest.mark.parametrize("place", OPEN, ids=named)
def test_a_ticket_is_cancelled_in_every_state_but_release(running: Running, place: tuple[Level, State]):
    level, state = place
    world, ticket = a_ticket(level, state, S.IN_PROGRESS if state == S.BLOCKED else None)
    running.save(world)
    if level == T:
        plan = (i.TaskPlan("Instead", "What to build", (1,)),)
        if state == S.RELEASE:
            with pytest.raises(NotAllowed, match="the merge of ticket 3 is finished first"):
                running.hand(i.ReplaceTask, ticket, text="Planned wrongly", tasks=plan)
        else:
            running.hand(i.ReplaceTask, ticket, text="Planned wrongly", tasks=plan)
    else:
        if state == S.RELEASE:  # its merge has begun
            running.hand(i.TakeWork, ticket, role=SWARM, employee="swarm")
        running.hand(i.Cancel, ticket)
        running.run()
    assert running.state(ticket) == ("release" if state == S.RELEASE else "cancelled")


# What work leaves behind in each state, so that a transition of the state itself applies
WORK: dict[tuple[Level, State], Callable[[Running, int], object]] = {
    (E, S.BACKLOG): lambda r, t: r.hand(i.Agree, t, text="Yes"),
    (E, S.READY): lambda r, t: (r.hand(i.RoomForEpic, t), r.hand(i.CheckedAgainstMain, t)),
    (E, S.IN_PROGRESS): lambda r, t: r.hand(i.MainBroughtIn, t, ok=True, base=MAIN_SHA, sha=SHA),
    (E, S.PRODUCT_REVIEW): lambda r, t: r.hand(i.Review, t, role="product_manager", sha=SHA),
    (E, S.CI): lambda r, t: r.hand(i.CiResult, t, ok=True, sha=SHA, base=MAIN_SHA),
    (T, S.READY): lambda r, t: r.hand(i.TakeWork, t, role=CODER, employee="Ada"),
    (T, S.IN_PROGRESS): lambda r, t: (
        r.hand(i.Commit, t, sha=SHA, branch="b", tests={1: ("test_1",)}),
        r.hand(i.CheckResult, t, sha=SHA, ok=True),
    ),
    (T, S.CI): lambda r, t: r.hand(i.CiResult, t, ok=True, sha=SHA),
    **{(level, S.CODE_REVIEW): lambda r, t: r.hand(i.Review, t, role=DEV_LEAD, sha=SHA) for level in (E, T)},
    **{(level, S.QA_REVIEW): lambda r, t: r.hand(i.Review, t, role="qa_lead", sha=SHA) for level in (E, T)},
}
# the transition that applies then. A story does no work itself: its transitions follow what the others did
OWN = {
    (E, S.BACKLOG): "agreed",
    (E, S.READY): "started",
    (E, S.IN_PROGRESS): "built",
    (E, S.PRODUCT_REVIEW): "product-approved",
    (E, S.CODE_REVIEW): "code-approved",
    (E, S.QA_REVIEW): "qa-approved",
    (E, S.CI): "ci-passed",
    (B, S.BACKLOG): "agreed",
    (B, S.READY): "started",
    (B, S.IN_PROGRESS): "built",
    (B, S.PRODUCT_REVIEW): "product-approved",
    (T, S.READY): "take",
    (T, S.IN_PROGRESS): "built",
    (T, S.CODE_REVIEW): "code-approved",
    (T, S.QA_REVIEW): "qa-approved",
    (T, S.CI): "ci-passed",
}


def after_a_clash(path: Path, level: Level, state: State) -> list[str]:
    """What the ticket does by itself in its second visit, when its whole work was done in the first one.

    The work and a question of it come together, and a machine without that priority has a clash. The answer then starts
    the state again.
    """
    running = Running(path, machines=without_priority(level, "ask", OWN[level, state]))
    world, ticket = a_ticket(level, state, agreed=state != S.BACKLOG)
    running.save(world)
    if level == B and state == S.PRODUCT_REVIEW:
        running.hand(i.Review, running.facts(ticket).epic.id, role="product_manager", sha=SHA)
    if (level, state) in WORK:
        WORK[level, state](running, ticket)
    with running.store.transaction() as con:  # nobody can hand in both
        result(con, ticket, "question", role=CODER, asked=DEV_LEAD, text="Which one?")
    first = running.facts(ticket).ticket.visit
    clash = running.step(ticket)
    assert clash is not None and clash.name == "clash"
    running.hand(i.Reply, ticket, role=DEV_LEAD, text="This one")
    back = running.step(ticket)
    assert back is not None and back.name == "answered"
    again = running.facts(ticket).ticket
    assert (again.state, again.visit) == (state, back.id) and again.visit > first
    names = [name for moved, name in running.names() if moved == ticket]
    running.store.close()
    return names


@pytest.mark.parametrize("place", WORKING, ids=named)
def test_nothing_from_the_first_visit_moves_a_ticket_in_its_second(tmp_path: Path, place: tuple[Level, State]):
    level, state = place
    # a story goes on, since what its epic and its tasks did still counts. Its question doesn't
    then = [OWN[place]] if level == B else []
    assert after_a_clash(tmp_path / "swarm.db", level, state)[:1] == then


def test_a_second_visit_of_an_epic_in_release(running: Running):
    world, epic = a_ticket(E, S.RELEASE)
    running.save(world)
    running.hand(i.MergeResult, epic, ok=False, text="A required status is missing")
    assert running.names() == [(epic, "main-moved")]
    running.hand(i.CiResult, epic, ok=True, sha=SHA, base=MAIN_SHA)
    assert running.names() == [(epic, "ci-passed")]  # and the old failure doesn't bring it back again


def test_a_second_visit_of_a_task_in_release(running: Running):
    world, task = a_ticket(T, S.RELEASE)
    running.save(world)
    running.hand(i.MergeResult, task, role="swarm", ok=False, text="A conflict")
    assert running.names() == [(task, "merge-failed")]
    for state in (S.IN_PROGRESS, S.CODE_REVIEW, S.QA_REVIEW):
        assert running.state(task) == state
        WORK[T, state](running, task)
        assert running.names() == [(task, OWN[T, state])]
    assert running.state(task) == "release"


@pytest.mark.parametrize("level", Level)
def test_a_second_visit_of_blocked(running: Running, level: Level):
    world, ticket = a_ticket(level, S.IN_PROGRESS)
    running.save(world)
    for _ in range(2):  # the second question isn't settled by the reply to the first one
        with running.store.transaction() as con:
            result(con, ticket, "question", role=DEV_LEAD, asked=OWNER, text="Which one?")
        assert running.core.step_once(ticket) and running.state(ticket) == "blocked"
        assert running.core.step_once(ticket) is None
        running.hand(i.Reply, ticket, role=OWNER, text="This one")
        assert running.step(ticket) and running.state(ticket) == "in_progress"


def test_work_of_the_first_visit_that_counts_again_is_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    load = stored.load

    def all_visits(con: Any, ticket: int, *more: Any) -> Any:
        facts = load(con, ticket, *more)
        every = stored._results(con, "WHERE r.ticket = ? AND r.visit > ? ORDER BY r.id", (ticket, 0))
        return replace(facts, results=every)

    monkeypatch.setattr(stored, "load", all_visits)
    assert after_a_clash(tmp_path / "swarm.db", T, S.CODE_REVIEW)[:1] == ["code-approved"]


# ---- saved and restored ---------------------------------------------------------------------------------------------


def places() -> Iterator[tuple[Level, State, State | None]]:
    for level, machine in MACHINES.items():
        yield from ((level, state, None) for state in machine.states if state != S.BLOCKED)
    yield from ((level, S.BLOCKED, at) for level, at in BLOCKED_IN)


def restores(running: Running, path: Path, ticket: int) -> None:
    """Opens the same database again: the ticket is where it was, and a blocked one finds its way back."""
    before = running.facts(ticket)
    running.store.close()
    again = Running(path)
    try:
        assert again.facts(ticket) == before, f"{before.ticket.level} {before.ticket.state} isn't as it was"
        came_from = before.ticket.came_from
        if came_from is None or came_from == S.RELEASE:  # which waits for an approval, and that leads on to CI
            return
        again.hand(i.Reply, ticket, role=OWNER, text="This one")
        step = again.step(ticket)
        assert step is not None and step.name == "answered"
        assert again.state(ticket) == came_from
    finally:
        again.store.close()


@pytest.mark.parametrize("place", [*places()], ids=lambda place: " ".join(str(one) for one in place if one))
def test_every_state_is_restored_and_a_blocked_ticket_finds_its_way_back(
    tmp_path: Path, place: tuple[Level, State, State | None]
):
    running = Running(tmp_path / "swarm.db")
    world, ticket = a_ticket(*place)
    running.save(world)
    restores(running, tmp_path / "swarm.db", ticket)


def test_a_state_that_is_lost_is_found(tmp_path: Path):
    running = Running(tmp_path / "swarm.db")
    world, ticket = a_ticket(T, S.CODE_REVIEW)
    running.save(world)
    other = Running(tmp_path / "other.db")
    world, _ = a_ticket(T, S.QA_REVIEW)
    other.save(world)
    other.store.close()
    with pytest.raises(AssertionError, match="task code_review isn't as it was"):
        restores(running, tmp_path / "other.db", ticket)


# ---- interrupted and repeated ---------------------------------------------------------------------------------------


class Interrupted(Exception):
    pass


class Repeating(Core):
    """Everything that is handed in is interrupted just before it's saved, then comes again, and then once more."""

    kinds: set[type]

    def hand_in(self, given: i.Input) -> int:
        save = handin.save

        def interrupted(*all_: Any) -> None:
            save(*all_)
            raise Interrupted

        with pytest.MonkeyPatch.context() as patch, pytest.raises(Interrupted):
            patch.setattr(handin, "save", interrupted)
            super().hand_in(given)
        number = super().hand_in(given)
        assert self.once_more(given) == number, f"{type(given).__name__} was saved twice"
        self.kinds.add(type(given))
        return number

    def once_more(self, given: i.Input) -> int:
        return super().hand_in(given)


def repeated(folder: Path, script: Script, core: type[Repeating] = Repeating) -> set[type]:
    """Plays a script like that. It has to end as if nothing had happened. Gives back what was handed in."""
    folder.mkdir()
    with open_core(folder / "expected.db", script) as plain:
        play(plain, script)
        expected = saved(plain._store)
    with open_core(folder / "swarm.db", script) as plain:
        repeating = core(plain._store, plain._clock, plain._machines, script.team, script.repositories)
        repeating.kinds = set()
        play(repeating, script)
        assert saved(plain._store) == expected
    return repeating.kinds


def runs(running: Running) -> None:
    """What only comes in when real agents and gates run: one that is stopped, one that is halted by a limit
    and given up, and one that checks.

    And what moves nothing: a note, what was seen in the project's folder, a change of
    protected files, what doesn't fit of what somebody pushed, how much a comment asks to change, and your no to that.
    """
    world, task = a_ticket(T, S.IN_PROGRESS)
    epic = world.epic("ready")
    world.story(epic, "ready")
    running.save(world)
    model: dict[str, Any] = {"provider": "claude", "model": "opus", "effort": None}
    for number, reason in enumerate(("stopped", "halted", None)):
        work = running.hand(i.TakeWork, task, role=CODER, employee="Ada")
        run = running.hand(i.RunStarted, task, work=work, file=f"{number}.ndjson", **model)
        if reason is None:
            ran: dict[str, Any] = {"waited": 0.0, "seconds": 1.0, "file": "g.log"}
            running.hand(i.GateEnded, task, run=run, gate="check", command="just check", tree="t1", ok=True, **ran)
            running.hand(i.Interrupted, task, role=CODER, work=work, reason="stopped")
            running.hand(i.RunEnded, task, run=run, how="interrupted")
        elif reason == "halted":
            running.hand(i.RunEnded, task, run=run, how="interrupted", halted="halted/1")
            running.hand(i.GivenUp, run=run)
            running.hand(i.Interrupted, task, role=CODER, work=work, reason="crashed")
        else:
            then = i.Interrupted(id="", ticket=task, role=CODER, reason=reason)
            running.hand(i.RunEnded, task, run=run, how="interrupted", then=then)
    running.hand(i.Note, task, role=CODER, employee="Ada", text="The table has no index")
    work = running.hand(i.TakeWork, epic, role=PRODUCT_MANAGER, employee="Pia")
    running.hand(i.ProtectedChanged, epic, work=work, sha="e1", files=("docs/design/cart.md",))
    problem = i.Problem("Ben's change to cart.py doesn't fit", "cart.py", "Build it in")
    building = running.facts(task).epic.id
    running.hand(i.DoesNotFit, building, problem=problem)
    comment = running.hand(i.MrComment, building, author="Eve", text="Use another database")
    running.hand(i.Sorted, building, comment=comment, size="large")
    running.change("UPDATE change_request SET answered = id")  # you've agreed to it
    running.hand(i.Ask, building, role=PRODUCT_MANAGER, asked=OWNER, text="It would have another database")
    running.run()
    running.hand(i.Reply, building, role=OWNER, text="No")
    running.run()
    running.hand(i.TurnDown, building, change=comment, text="No")


def repeated_runs(folder: Path) -> set[type]:
    folder.mkdir()
    plain, again = Running(folder / "expected.db"), Running(folder / "swarm.db")
    repeating = Repeating(again.store, again._clock, again.machines)
    repeating.kinds = set()
    again.core = repeating
    try:
        for running in (plain, again):
            runs(running)
        assert saved(again.store) == saved(plain.store)
    finally:
        plain.store.close()
        again.store.close()
    return repeating.kinds


def test_every_kind_of_work_is_interrupted_and_repeated(in_memory: Path):
    names = [
        "a task isn't needed any more",
        "a story is cancelled",
        "a question from every state of a task",
        "three tries of a task fail",
        "approved in the chat",
        "changes wanted on the merge request",
        "a question is passed on",
        "a conflict in protected files only",
        "a review requests changes in CI",
        "a review that doesn't say what should change is withdrawn",
        "commits of somebody else become part of the epic",
        "somebody else merges the epic",
        "something has to happen between two merges",
        "an epic from an import",
    ]
    scripts = [
        MAIN,
        *(DETOURS[name] for name in names),
        SEVERAL["the order changes"],
        SEVERAL["somebody else moves main"],
    ]
    kinds = [kind for n, script in enumerate(scripts) for kind in repeated(in_memory / str(n), script)]
    kinds += repeated_runs(in_memory / "runs")
    assert set(kinds) == set(get_args(i.Input.__value__))


def test_work_that_is_saved_twice_is_found(in_memory: Path):
    class Forgets(Repeating):
        def once_more(self, given: i.Input) -> int:
            return super().once_more(replace(given, id=f"{given.id} again"))

    with pytest.raises(AssertionError, match="WriteEpic was saved twice"):
        repeated(in_memory / "twice", MAIN, Forgets)
