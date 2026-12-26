import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from checks import stamp
from swarm_cafe.runner.docker import Docker
from tests.docker.conftest import containers_of, docker
from tests.support.gates import Suite, taken, until

pytestmark = pytest.mark.docker


def test_a_gate_in_a_container(real: Docker, tmp_path: Path):
    suite = Suite(real, tmp_path, "echo begun; pwd; exit 3")
    result = suite.run("5-1")
    assert (result.ok, result.why) == (False, "")
    assert result.tail[:2] == ("begun", str(suite.checkout.path))
    assert not taken(tmp_path / "slots" / "check" / "1.lock")


def test_a_gate_that_outlives_its_swarm_keeps_its_slot(real: Docker, tmp_path: Path, namespace: str):
    code = f"""
from pathlib import Path
from swarm_cafe.runner.docker import Docker
from tests.docker.conftest import TOOLS, USER
from tests.support.gates import Suite
docker = Docker({namespace!r}, (), USER)
docker.build(TOOLS)
Suite(docker, Path({str(tmp_path)!r}), "touch begun; sleep 300", namespace="killed").run("6-1")
"""
    slots = tmp_path / "slots" / "check"
    with subprocess.Popen([sys.executable, "-c", code], cwd=stamp.ROOT) as swarm:
        try:
            until(
                lambda: (tmp_path / "killed" / "worktrees" / "1" / "begun").exists() and (slots / "1.holder").exists()
            )
        finally:
            os.kill(swarm.pid, signal.SIGKILL)
    gate = f"swarm-cafe-{namespace}-check-6-1"
    assert taken(slots / "1.lock") and gate in containers_of(namespace)
    waiting = Suite(real, tmp_path, "echo begun")
    with waiting.running("7-1") as result:
        until(lambda: waiting.lines)  # it hears who has the slot just after it begins to wait
        assert waiting.lines == ["waiting for a slot of check, held by killed, task 6"]
        docker("rm", "--force", gate, f"{gate}-network")
    assert result[0].ok and result[0].waited > 0
