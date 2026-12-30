"""Scripted coders in real containers, from the first line of a task to its merge."""

import subprocess
import sys
from pathlib import Path

import pytest

from swarm_cafe.runner import image
from tests.docker.conftest import containers_of, real_swarm
from tests.repo.conftest import Project
from tests.support import rust
from tests.support.swarms import HAND_IN, SwarmUnderTest

pytestmark = pytest.mark.docker


def test_two_tasks_in_one_worktree_without_building_everything_again(tmp_path: Path, project: Project):
    project.save(rust.files(), "a cart")

    def adds(name: str) -> str:
        return f"pwd\nprintf '\\npub fn {name}() -> u32 {{\\n    1\\n}}\\n' >> src/lib.rs\n{HAND_IN}"

    tools = rust.TOOLS | {"caches": {**rust.TOOLS["caches"], "SCRIPTED": "scripted"}}
    with real_swarm(tmp_path, project, tools=tools, gates={"check": {"command": "just check"}}) as there:
        there.patience = 300  # the packages come from the internet
        epic = there.epic(adds("one"), adds("two"))
        first, second = there.tasks(epic)
        there.until_done(first, second)
        assert there.gates(first) == there.gates(second) == [1]
        built = [rust.compiled(there.home.gates / f"{task}-1.log") for task in (first, second)]
        assert len(built[0]) > 5 and built[1] == ["cart"]
        [worktree] = there.home.worktrees.glob("[0-9]/*")
        assert all(f"$ pwd\n{worktree}\n" in there.heard(task) for task in (first, second))
        code = there.git("show", f"{there.built(epic)[-1]}:src/lib.rs")
        assert "fn one" in code and "fn two" in code
        assert there.ends(first) == there.ends(second) == ["handed_in"]
        coders = [name for name in containers_of(there.namespace) if ".coder-" in name]
        assert coders == [f"swarm-cafe-{there.namespace}.shop.coder-1"]
        there.swarm.stop()
        assert containers_of(there.namespace) == []


def answers(there: SwarmUnderTest, *command: str) -> tuple[int, str]:
    """What a command says while the swarm goes on."""
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as process:
        there.until(lambda: process.poll() is not None)
        assert process.stdout is not None
        return process.returncode, process.stdout.read()


def test_another_runs_socket_and_another_roles_command(tmp_path: Path, project: Project):
    waits = "touch begun; while [ ! -e go ]; do sleep 0.1; done; rm begun go"
    with real_swarm(tmp_path, project) as there:
        (mine,), (other,) = (there.tasks(there.epic(f"{waits}\nswarm ask owner Well")) for _ in range(2))
        there.until(lambda: len(list(there.home.worktrees.glob("*/*/begun"))) == 2)
        sockets = {
            number: there.home.agents / f"coder-{number}" / "swarm" / Path(image.SOCKET).name for number in (1, 2)
        }
        containers = {number: f"swarm-cafe-{there.namespace}.shop.coder-{number}" for number in (1, 2)}
        given = f"SWARM_SOCKET={image.SOCKET}"
        first, _ = (
            number
            for task in (mine, other)
            for number in (1, 2)
            if f"# Task {task}:"
            in answers(there, "docker", "exec", f"--env={given}", containers[number], "swarm", "ticket")[1]
        )
        socket = sockets[3 - first]
        inside = ["docker", "exec", f"--env={given}", containers[first]]

        def answered(*command: str) -> tuple[int, str]:
            return answers(there, *command)

        # Who reaches a socket is taken for its agent, so from the machine this works. The path itself can be too long
        reach = f"cd '{socket.parent}' && SWARM_SOCKET={socket.name}"
        code, said = answered("sh", "-c", f"{reach} {sys.executable} {image.SOURCE / 'swarm.py'} ticket")
        assert code == 0 and f"# Task {other}:" in said
        code, said = answered(*inside, "swarm", "ticket")
        assert code == 0 and f"# Task {mine}:" in said
        code, said = answered(*inside, "sh", "-c", f"{reach} swarm ticket")
        assert code != 0 and "can't cd" in said and "# Task" not in said

        for command in ("review", "merge", "plan", "approve"):
            code, said = answered(*inside, "swarm", command, str(mine))
            assert code == 1 and f"Your role can't do that: {command}" in said
        assert there.states()[mine] == there.states()[other] == "in_progress"
        for worktree in there.home.worktrees.glob("[0-9]/*"):
            (worktree / "go").touch()
        there.until(lambda: there.ends(mine) == there.ends(other) == ["asked"])
