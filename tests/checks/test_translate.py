"""The states of the model and the database are translated in both directions, without losing anything."""

from collections.abc import Generator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from checks import names, shapes, translate
from checks.compare import Comparing, Graph, Kept, graph
from checks.shapes import SMALL
from checks.translate import Action, ModelState
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import CheckResult, Commit, MainBroughtIn, Review
from swarm_cafe.store.db import Store
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.types import PRODUCT_MANAGER

LABEL = (
    r"/\\ approved = FALSE\n/\\ byHand = FALSE\n/\\ deps = {<<2, 1>>}\n/\\ manual = \"owner\"\n/\\ e = \"in_progress\""
    r"\n/\\ s = <<\"blocked\">>"
    r"\n/\\ t = <<\"done\", \"ready\", \"none\">>\n/\\ findings = {0}\n/\\ found = 1"
    r"\n/\\ tPassed = <<{\"dev\", \"qa\"}, {}, {}>>"
    r"\n/\\ passed = {}\n/\\ sFrom = <<\"in_progress\">>\n/\\ sVerdict = <<\"\">>\n/\\ eFrom = \"\"\n/\\ setbacks = 0"
    r"\n/\\ tFrom = <<\"\", \"\", \"\">>\n/\\ verdict = \"\"\n/\\ owner = <<1, 1, 0>>"
)
BUILDING = ModelState(
    e="in_progress",
    eFrom="",
    verdict="",
    passed=frozenset(),
    manual="owner",
    byHand=False,
    approved=False,
    s=("blocked",),
    sFrom=("in_progress",),
    sVerdict=("",),
    t=("done", "ready", "none"),
    tFrom=("", "", ""),
    tPassed=(frozenset({"dev", "qa"}), frozenset(), frozenset()),
    owner=(1, 1, 0),
    deps=frozenset({(2, 1)}),
    findings=frozenset({0}),
    found=1,
    setbacks=0,
)


@pytest.fixture(scope="module")
def small() -> Graph:
    return graph(SMALL)


@pytest.fixture
def store(tmp_path: Path) -> Generator[Store]:
    with Store.open(tmp_path / "swarm.db") as store:
        store.allow(move for machine in MACHINES.values() for move in machine.moves())
        yield store


def test_a_label_is_read():
    assert translate.parse(LABEL) == BUILDING
    limited = translate.values(LABEL + r"\n/\\ limited = {<<\"EpicAsk\", <<>>>>, <<\"WorkProductFinds\", <<{0, 1}>>>>}")
    assert limited["limited"] == {("EpicAsk", ()), ("WorkProductFinds", (frozenset({0, 1}),))}
    with pytest.raises(ValueError, match="isn't known"):
        translate.parse(LABEL.replace("found = 1", "found = 1..2"))


# `checks.compare` looks at this for every state it compares, so the fast gate only needs some of them here
@pytest.mark.tlc
@pytest.mark.parametrize("every", [40, pytest.param(1, marks=pytest.mark.slow)])
def test_there_and_back(small: Graph, store: Store, every: int):
    with store.transaction() as con:
        for state in small.states[::every]:
            for case in translate.save(state, SMALL, con):
                assert translate.load(con, SMALL) == state, case.name
                assert con.execute("PRAGMA foreign_key_check").fetchone() is None


def test_a_state_that_differs_in_anything_is_another_one(store: Store):
    others = (
        replace(BUILDING, manual="none"),
        replace(BUILDING, manual="merge_request"),
        replace(BUILDING, findings=frozenset()),
        replace(BUILDING, s=("in_progress",), sFrom=("",)),
        replace(BUILDING, t=("done", "in_progress", "none")),
    )
    with store.transaction() as con:
        for state in (BUILDING, *others):
            for _ in translate.save(state, SMALL, con):
                assert [there for there in (BUILDING, *others) if translate.load(con, SMALL) == there] == [state]


def test_every_action_has_a_cause(store: Store):
    actions = names.actions(shapes.MODELS / "workflow.tla")
    clashes = {action for action in actions if action.endswith("Clash")}
    assert clashes == {"EpicClash", "StoryClash", "TaskClash"}
    with store.transaction() as con:
        for case in translate.save(BUILDING, SMALL, con):
            for action in sorted(actions):
                arguments = {"TaskCancel": (2, 0), "WorkProductFinds": (frozenset({0}),)}.get(action)
                if arguments is None:
                    alone = (
                        "WorkMainConflict",
                        "WorkConflictSolved",
                        "WorkProductOk",
                        "WorkApprovalsNeeded",
                        "WorkMainMovesHalfWay",
                        "WorkPlanRelease",
                    )
                    arguments = () if action.startswith("Epic") or action in alone else (1,)
                if action in clashes:
                    with pytest.raises(LookupError, match=action):
                        translate.causes(case, (action, arguments), con)
                else:
                    assert translate.causes(case, (action, arguments), con)


def test_what_the_model_does_not_tell_apart_is_a_database_each():
    first = replace(BUILDING, e="backlog", s=("backlog",), sFrom=("",), t=("none",) * 3, findings=frozenset(), found=0)
    assert [case.from_improvement for case in translate.cases(first, SMALL)] == [False, True]
    waiting = replace(BUILDING, e="blocked", eFrom="release", s=("done",), sFrom=("",), t=("done", "done", "none"))
    assert [case.blocked[1] for case in translate.cases(waiting, SMALL)] == ["needs-approval"]
    starting = replace(first, e="blocked", eFrom="ready", s=("ready",))
    assert [case.blocked[1] for case in translate.cases(starting, SMALL)] == ["ask", "clash", "stuck"]
    in_ci = replace(waiting, eFrom="ci")
    blocked_by = [case.blocked[1] for case in translate.cases(in_ci, SMALL)]
    assert blocked_by == ["ask", "clash", "needs-explanation", "interfered", "closed"]
    asked = replace(BUILDING, t=("done", "blocked", "none"), tFrom=("", "in_progress", ""))
    assert [case.blocked[4] for case in translate.cases(asked, SMALL)] == ["ask", "clash", "qa-findings-to-lead"]


@pytest.mark.tlc
def test_saved_events_are_actions(small: Graph, tmp_path: Path):
    """A commit isn't one, a plan is, and a task that is replaced names the one that comes instead."""
    comparing = Comparing(small, SMALL, tmp_path)
    working = replace(BUILDING, s=("in_progress",), sFrom=("",), t=("done", "in_progress", "none"))
    wanted: list[Action] = [("TaskBuilt", (2,)), ("TaskCancel", (2, 3)), ("WorkPlanFollowUp", (0,))]
    with comparing.store.nothing_stays() as con:
        for case in translate.save(working, SMALL, con):
            for action in wanted:
                if case.conflict and action[0] == "WorkPlanFollowUp":
                    continue  # the product manager comes first
                (given,) = translate.causes(case, action, con)
                assert comparing.attempt(con, case, action, given).actions == (action,)
            ((commit, check),) = translate.causes(case, wanted[0], con)
            assert isinstance(commit, Commit) and isinstance(check, CheckResult)
            number = comparing.core.hand_in(commit)
            assert translate.event(con, translate.tickets(con, SMALL), number) is None


def test_what_came_too_late_is_no_action(tmp_path: Path):
    with Kept.open(tmp_path / "swarm.db") as store:
        core = Core(store, lambda: datetime(2026, 1, 1, tzinfo=UTC))
        with store.nothing_stays() as con:
            for case in translate.save(BUILDING, SMALL, con):
                where = translate.tickets(con, SMALL)
                (first,) = con.execute("SELECT min(step) FROM move WHERE ticket = ?", (where.epic,)).fetchone()
                review = Review(id="review", ticket=where.epic, visit=first, role=PRODUCT_MANAGER, sha="c1")
                main = MainBroughtIn(id="main", ticket=where.epic, visit=first, ok=False, base="m1", text="a conflict")
                for given in (review, main):
                    number = core.hand_in(given)
                    assert con.execute("SELECT late FROM result WHERE id = ?", (number,)).fetchone()[0] == 1
                    assert translate.event(con, where, number) is None, case.name
