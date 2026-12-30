"""A swarm is killed while its containers go on without it."""

from pathlib import Path

import pytest

from swarm_cafe.home import ProjectHome
from tests.docker.conftest import containers_of, real_swarm
from tests.repo.conftest import Project
from tests.support.gates import taken
from tests.support.swarms import HAND_IN

pytestmark = pytest.mark.docker


@pytest.mark.parametrize("point", ["agent works", "gate runs", "committed", "branch moved"])
def test_killed_at(tmp_path: Path, project: Project, point: str):
    with real_swarm(tmp_path, project) as there:
        epic = there.epic(f"echo half >> half\n{HAND_IN}")
        (task,) = there.tasks(epic)
        there.kill(point)
        # of the coder, and of two reviewers once the branch has moved
        expected = {"agent works": 1, "gate runs": 1, "committed": 1, "branch moved": 3}[point]
        assert len(containers_of(there.namespace)) == expected
        there.restart()
        assert containers_of(there.namespace) == []
        there.until_done(task)
        [commit] = there.built(epic)
        assert there.one("SELECT merged FROM result WHERE ticket = ? AND kind = 'merge'", task) == commit
        assert "half" in there.files(commit)
        assert there.all("SELECT id FROM result WHERE kind = 'failure'") == []
        finished = point in ("committed", "branch moved")
        assert there.ends(task) == (["handed_in"] if finished else ["interrupted", "handed_in"])


def test_two_swarms_never_exceed_the_slots(tmp_path: Path, project: Project):
    """The gate of the killed one goes on without it, and keeps its slot until it's over."""
    times = """\
echo running
echo "start $(date +%s%N)" >> "$TIMES/log"
while [ ! -e "$TIMES/go" ]; do sleep 0.1; done
sleep 1
echo "end $(date +%s%N)" >> "$TIMES/log"
"""
    settings = {
        "gates": {"check": {"command": times, "slots": 1}},
        "tools": {"caches": {"SCRIPTED": "scripted", "TIMES": "times"}},
    }

    def said(home: ProjectHome) -> list[tuple[int, str]]:
        lines = [line.split() for line in (home.caches / "times" / "log").read_text().splitlines()]
        return [(int(at), what) for what, at in lines]

    def scripts(count: int) -> list[str]:
        return [f"echo {n} > file-{n}\n{HAND_IN}" for n in range(count)]

    theirs = Project(tmp_path / "theirs")
    with real_swarm(tmp_path, project, **settings) as killed, real_swarm(tmp_path, theirs, **settings) as other:
        mine, others = killed.tasks(killed.epic(*scripts(2))), other.tasks(other.epic(*scripts(3)))
        (other.home.caches / "times").mkdir()
        (other.home.caches / "times" / "go").touch()
        killed.kill("gate runs")
        assert taken(killed.home.slots / "check" / "1.lock")
        waiting = f"waiting for a slot of check, held by {killed.namespace}, shop, task {mine[0]}"
        other.until(lambda: other.ends(others[0]) and waiting in [line.get("text") for line in other.lines(others[0])])
        assert [what for _, what in said(killed.home)] == ["start"]
        (killed.home.caches / "times" / "go").touch()
        other.until(lambda: len(said(killed.home)) == 2)
        killed.restart()

        def all_done() -> bool:
            other.tick()  # both go on at once
            return {killed.state(task) for task in mine} | {other.state(task) for task in others} == {"done"}

        killed.until(all_done)
        all_of_them = sorted(said(killed.home) + said(other.home))
        assert [what for _, what in all_of_them] == ["start", "end"] * 6
