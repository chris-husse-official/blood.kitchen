"""A session that was halted goes on in another real container, through the real ACPX."""

from pathlib import Path

import pytest

from swarm_cafe.runner.halting import PAUSED
from tests.docker.conftest import containers_of, docker, real_swarm
from tests.repo.conftest import Project
from tests.support.swarms import HAND_IN

pytestmark = pytest.mark.docker

USED_UP = 'fail {"code": -32003, "message": "You\'ve hit your session limit"}'


@pytest.mark.rule("R11.2-2")
def test_a_scripted_session_continues_in_another_container(tmp_path: Path, project: Project):
    with real_swarm(tmp_path, project) as there:
        lines = f'echo one >> one\ntouch "$HOME/of-the-first"\n{USED_UP}\nls "$HOME"\necho two >> one\n{HAND_IN}'
        epic = there.epic(lines)
        (task,) = there.tasks(epic)
        there.until(lambda: there.ends(task) == ["interrupted"] and not there.tick())
        (name,) = [one for one in containers_of(there.namespace) if ".coder-" in one]
        first = docker("inspect", "--format={{.Id}}", name)
        (kept,) = there.home.halted.iterdir()
        assert {file.name for file in (kept / "home").iterdir()} == {".acpx", ".claude"}
        there.close()
        assert containers_of(there.namespace) == []
        there.restart()
        there.home.of.save_sign_in("scripted", "of another account")
        there.until_done(task)
        assert there.ends(task) == ["interrupted", "handed_in"] and there.results(task, "failure") == []
        assert docker("inspect", "--format={{.Id}}", name) != first
        assert there.git("show", f"{there.commit_of(task)}:one") == "one\ntwo"
        methods = [line.get("method") for line in there.lines(task)]
        assert "session/load" in methods and "session/new" not in methods  # ACPX doesn't print how it began the first
        assert there.requests(task)[1].startswith(PAUSED)
        assert "of-the-first" not in there.heard(task).partition("$ ls")[2]  # its home was emptied
        assert not list(there.home.halted.iterdir())


def test_a_session_that_the_agent_lost_starts_over(tmp_path: Path, project: Project):
    """ACPX begins a new one by itself then, which knows nothing. So nobody works in that."""
    with real_swarm(tmp_path, project) as there:
        epic = there.epic(f"echo one >> one\n{USED_UP}\nsleep 600\nnext run\necho two >> one\n{HAND_IN}")
        (task,) = there.tasks(epic)
        there.until(lambda: there.ends(task) == ["interrupted"] and not there.tick())
        for file in (there.home.halted).glob("*/home/.claude/projects/*"):
            file.unlink()
        there.home.of.save_sign_in("scripted", "of another account")
        there.until_done(task)
        assert there.ends(task) == ["interrupted", "interrupted", "handed_in"]
        assert there.results(task, "failure") == []
        assert there.git("show", f"{there.commit_of(task)}:one") == "one\ntwo"
