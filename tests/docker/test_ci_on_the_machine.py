"""CI works on your machine: nothing that it started is left there, and nobody else gets there."""

from pathlib import Path

import pytest

from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD, PRODUCT_MANAGER, QA_LEAD
from tests.docker.conftest import containers_of, real_swarm
from tests.repo.conftest import Project
from tests.support.detours import BREAKS
from tests.support.gates import until
from tests.support.swarms import SwarmUnderTest, plan

pytestmark = pytest.mark.docker

# a program that leaves its group and its session, as a server does, and says who it is
SERVER = "setsid sh -c 'echo $$ > \"$SCRIPTED/{}.pid\"; exec sleep 1000' &"


def server(there: SwarmUnderTest, name: str) -> Path:
    return there.home.ci_caches / "scripted" / f"{name}.pid"


def is_alive(file: Path) -> bool:
    try:
        return Path("/proc", file.read_text().strip(), "cmdline").read_bytes() == b"sleep\x001000\x00"
    except FileNotFoundError:
        return False


@pytest.mark.parametrize("who", ["the suite", "the agent"])
def test_nothing_of_ci_is_left_on_the_machine(tmp_path: Path, project: Project, who: str):
    """A server that was started in the background, after a stop, and after SIGKILL and a restart."""
    name = who.replace(" ", "-")
    starts = f"{SERVER.format(name)} while :; do sleep 0.1; done"
    suite = {"verify": {"command": starts if who == "the suite" else "sh verify.sh"}}
    # the quotes are for the shell of the container, which passes the command on
    quoted = starts.replace('"', '\\"').replace("$", "\\$")
    with real_swarm(tmp_path, project, gates={"check": {"command": "sh check.sh"}, **suite}) as there:
        there.agreed(story=plan(BREAKS), text=plan({CI_AGENT: f'swarm run "{quoted}"'}))
        file = server(there, name)
        there.until(lambda: is_alive(file))
        there.close()
        assert not is_alive(file)
        file.unlink()

        there.kill(file)
        until(lambda: is_alive(file))
        assert is_alive(file)  # nobody was there to stop it
        there.restart()
        assert not is_alive(file) and containers_of(there.namespace) == []


@pytest.mark.rule("R8.2-1")
def test_no_other_role_reaches_the_machine(tmp_path: Path, project: Project):
    with real_swarm(tmp_path, project) as there:
        home = there.home
        first = there.agreed()
        there.until(lambda: there.state(first) == "done")  # so CI has its worktree and its folders
        cache = home.ci_caches / "scripted"
        (cache / "secret").write_text("CI's\n")
        reached = f"cat {home.ci_worktree}/shop/check.sh\ncat {cache}/secret\ntouch {cache}/mine"
        marks = tmp_path / "on-the-machine"
        marks.mkdir()

        def probes(role: str) -> str:
            return f"swarm run 'touch {marks}/{role}'\nswarm verify\n{reached}"

        text = plan({role: f"{probes(role)}\nas usual" for role in (PRODUCT_MANAGER, DEV_LEAD, QA_LEAD)})
        story = plan({CODER: f"{probes(CODER)}\n{BREAKS}", QA_LEAD: f"{probes(QA_LEAD)}\nas usual"})
        agent = plan({CI_AGENT: f"{probes(CI_AGENT)}\nas usual"})
        epic = there.agreed(story=story, text=f"{text}\n{agent}")
        there.until(lambda: there.ends(epic, CI_AGENT) and there.ends(epic, CI_AGENT) != [None])
        (task,) = there.tasks(epic)
        for role, ticket in (
            (PRODUCT_MANAGER, epic),
            (DEV_LEAD, epic),
            (CODER, task),
            (QA_LEAD, task),
            (QA_LEAD, epic),
        ):
            said = there.heard(ticket, 0, role)
            for verb in ("run", "verify"):
                assert f"Your role can't do that: {verb}. " in said, role
            for file in (home.ci_worktree / "shop/check.sh", cache / "secret"):
                assert f"cat: {file}: No such file or directory" in said, role
            assert "bad is there" not in said and "CI's" not in said and "touch: cannot touch" in said, role
        # and all of it is there for the CI agent, so the others were really kept out
        said = there.heard(epic, 0, CI_AGENT)
        assert "CI's\n" in said and "bad is there" in said and "The suite failed" in said
        assert [file.name for file in marks.iterdir()] == [CI_AGENT]
