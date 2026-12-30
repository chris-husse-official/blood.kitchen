"""Epics that don't go straight to main, from your wish to the end (tests/support/detours.py)."""

import uuid
from dataclasses import replace
from itertools import pairwise
from pathlib import Path

import pytest

from tests.docker.conftest import containers_of, real_swarm
from tests.repo.conftest import Project
from tests.support.containers import Local
from tests.support.detours import (
    AS_USUAL,
    BREAKS,
    CANCELLED,
    DETOURS,
    DONE,
    FAILS,
    FIXED,
    PAGE,
    PROBLEMS,
    WRONG,
    Changes,
    Detour,
    commit_once,
    epics,
    is_as_it_should_be,
    killed_everywhere,
    play,
    tell_once,
    wish,
    without_ids,
)
from tests.support.running import Running
from tests.support.swarms import HAND_IN, SwarmUnderTest, says, swarm
from tests.support.world import World


def _in_three_epics(there: SwarmUnderTest) -> None:
    """Main moves, you cancel the last one as soon as somebody works on it, and approve all others."""
    known, states = epics(there), there.states()
    if len(known) == 4 and states[known[1]] == "in_progress":
        commit_once(there, {"one": "main's\n"}, "On main")
    for epic in known:
        if states[epic] == "blocked":
            again = there.moves(epic).count("needs-approval")
            tell_once(there, f"Yes, merge it ({again})\n\n{says({'changes-wanted': False})}", epic)
    if len(known) == 4 and "in_progress" in [states[task] for task in there.tasks(known[3])]:
        tell_once(there, wish("Forget it", product_manager=f"swarm cancel {known[3]} 'Nobody needs it'"))


THREE = Detour(
    (
        wish(  # findings in every review, a task whose CI fails, and a minor fix in the epic's
            "A cart",
            story_coder=f"{BREAKS} --require-ci\nnext run\necho fine > fine\n{HAND_IN}\nnext run\nrm broken\n{HAND_IN}",
            story_qa_lead=WRONG + AS_USUAL,
            epic_product_manager=f"as usual\nnext run\n{WRONG}{AS_USUAL}",
            epic_dev_lead=f"as usual\nnext run\n{WRONG}{AS_USUAL}",
            epic_qa_lead=WRONG + AS_USUAL,
            epic_coder=f"echo no > broken; date +%N > again\n{FIXED}",
        ),
        wish(  # a question that is passed on, a stuck task, a conflict with main, and a real problem in CI
            "A shop",
            story_coder="\nnext run\n".join(
                ["swarm ask qa_lead 'How is it tested?'", FAILS, FAILS, FAILS, f"echo mine > one; {BREAKS}"]
            ),
            story_qa_lead=f"swarm pass dev_lead 'It is about the code'{AS_USUAL}",
            epic_coder=f"if grep '<<<<' one; then echo both > one; else rm broken; fi\n{FIXED}",
            epic_ci_agent=PROBLEMS + AS_USUAL,
        ),
        wish("A price list", epic_product_manager=f"echo new > {PAGE}\nswarm protect --message New\nas usual"),
        wish("A newsletter", story_coder="sleep 1000"),
    ),
    _in_three_epics,
    {1: DONE, 2: DONE, 3: DONE, 4: CANCELLED},
    (
        *("code-findings", "qa-findings", "product-findings", "qa-approved-to-ci", "ask", "answered", "ci-failed"),
        *("needs-approval", "approved", "cancel"),
    ),
    failures=3,
    files={"one": "both\n", PAGE: "new\n"},
)


@pytest.mark.docker
@pytest.mark.long
def test_three_epics_at_once(tmp_path: Path, project: Project):
    most = {"coders": 0, "in progress": 0, "in release": 0}

    def during(there: SwarmUnderTest) -> None:
        THREE.during(there)
        states = [there.state(epic) for epic in epics(there)]
        coders = there.one("SELECT count(*) FROM run WHERE role = 'coder' AND ended IS NULL")
        now = {"coders": coders, "in progress": states.count("in_progress"), "in release": states.count("release")}
        most.update({name: max(most[name], number) for name, number in now.items()})

    with real_swarm(tmp_path, project, approval="owner", limits={"coders": 2}) as there:
        there.patience = 900
        play(there, replace(THREE, during=during))
        is_as_it_should_be(there, THREE)
        coders = [name for name in containers_of(there.namespace) if "-coder-" in name]
        assert len(coders) <= 3  # those that build, and one for a check or an answer meanwhile
        there.close()  # with what answers questions to a model, which belongs to no project
        assert containers_of(there.namespace) == []
        there.open()
        assert most["coders"] == 2 and most["in progress"] >= 2 and most["in release"] == 1
        # each was merged into what the one before it had made of main, or your commit
        line = project.git("log", "--first-parent", "--reverse", "--format=%H", "main").split()
        merges = there.all("SELECT r.base, m.sha FROM result r JOIN main_version m USING (id) ORDER BY id")
        assert len(merges) == 3 and all(line.index(new) == line.index(old) + 1 for old, new in merges)
        cart, shop, *_ = epics(there)
        fixes = there.all("SELECT small_fixes FROM result WHERE ticket = ? AND kind = 'ci' AND ok", cart)
        assert ('["Removed what was broken"]',) in fixes
        assert "ci-failed" in there.moves(shop)


def test_each_commit_has_a_name_of_its_own(running: Running):
    world = World()
    epic = world.epic("release")
    running.save(world)
    changes = Changes(running.store._con)  # pyright: ignore[reportPrivateUsage]

    def name() -> str:
        (one,) = changes.names()
        return one.removeprefix("saved ").removesuffix(f" | {epic}:release")

    for _ in range(2):  # the same with other IDs has the same name
        id = f"open-{uuid.uuid4()}"
        running.core.send(id, "open", epic, commit="a")
        assert name() == f"insert event ; insert outbox kind=open ticket={epic}"
        running.core.sent(id)
        assert name() == f"update outbox sent_at kind=open ticket={epic}"
        running.core.send(id, "open", epic, again=True, commit="b")
        assert name() == f"update outbox payload sent_at gone kind=open ticket={epic}"
    running.core.saved("open")
    assert changes.names() == []


@pytest.mark.parametrize(
    ("id", "name"),
    [
        (f"take-{uuid.UUID(int=0xFACE << 100)}", "take-#"),
        ("session-deadbeef-started", "session-#-started"),
        ("work-12-protect-" + "ab12" * 10, "work-#-protect-#"),
        ("a-bad-face-1-added", "a-bad-face-#-added"),
    ],
)
def test_only_whole_ids_are_left_out_of_a_name(id: str, name: str):
    assert without_ids(id) == name


# those that save the most, and so are killed the most often
LONG = {
    "three rounds of follow-ups that you accept",
    "findings in every review",
    "a story changes in the review",
    "changes wanted instead of an approval",
    "a real problem in CI",
    "a release with a step in between",
    "a release that waits for you while main moves",
}
assert DETOURS.keys() >= LONG


@pytest.mark.slow
@pytest.mark.detours
@pytest.mark.parametrize("detour", DETOURS)
def test_a_detour_ends_as_it_should(tmp_path: Path, project: Project, detour: str):
    containers = Local()
    try:
        with swarm(tmp_path, project, containers=containers, says=[], **DETOURS[detour].settings) as there:
            names: list[str] = []
            changes = Changes(there.store._con)  # pyright: ignore[reportPrivateUsage]
            there.on_commit = lambda: names.extend(changes.names())
            play(there, DETOURS[detour])
            is_as_it_should_be(there, DETOURS[detour])
            assert containers.left() == []
            # else the second one would never be killed at
            assert [one for one, after in pairwise(names) if one == after] == []
            assert len(names) > 30
    finally:
        containers.clean()


@pytest.mark.slow
@pytest.mark.detours
@pytest.mark.parametrize(
    "detour", [pytest.param(name, marks=pytest.mark.long if name in LONG else ()) for name in DETOURS]
)
def test_a_detour_survives_every_kill(tmp_path: Path, project: Project, detour: str):
    containers = Local()
    try:
        with swarm(tmp_path, project, containers=containers, says=[], **DETOURS[detour].settings) as there:
            kills = killed_everywhere(there, detour)
            print(f"{detour}: killed {kills} times")
            assert kills > 50
            there.restart()
            assert containers.left() == []
            is_as_it_should_be(there, DETOURS[detour])
    finally:
        containers.clean()
