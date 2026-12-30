import fcntl
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from checks import stamp
from swarm_cafe.runner.docker import Docker
from swarm_cafe.scheduler.plan import Group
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
from tests.docker.image import TOOLS, USER, Sharing
from tests.support.gates import Suite
docker = Sharing({namespace!r}, "shop", USER)
docker.build(TOOLS)
Suite(docker, Path({str(tmp_path)!r}), "touch begun; sleep 300", namespace="killed").run("6-1")
"""
    begun = tmp_path / "killed" / "projects" / "shop" / "worktrees" / "1/shop" / "begun"
    slots, holder = tmp_path / "slots" / "check", tmp_path / ".holders" / "check" / "1.holder"
    with subprocess.Popen([sys.executable, "-c", code], cwd=stamp.ROOT) as swarm:
        try:
            until(lambda: begun.exists() and holder.exists())
        finally:
            os.kill(swarm.pid, signal.SIGKILL)
    gate = f"swarm-cafe-{namespace}.shop.check-6-1"
    assert taken(slots / "1.lock") and gate in containers_of(namespace)
    waiting = Suite(real, tmp_path, "echo begun")
    with waiting.running("7-1") as result:
        until(lambda: waiting.lines)  # it hears who has the slot just after it begins to wait
        assert waiting.lines == ["waiting for a slot of check, held by killed, shop, task 6"]
        docker("rm", "--force", gate)
    assert result[0].ok and result[0].waited > 0


def test_a_run_steps_back_and_starts_again(real: Docker, tmp_path: Path, namespace: str):
    later = Suite(real, tmp_path, "echo begun")
    earlier = Suite(real, tmp_path, "echo begun", beside=later)
    slots = tmp_path / "slots" / "check"
    slots.mkdir(parents=True)

    def waits(number: str) -> bool:
        return "gate.py" in docker("top", f"swarm-cafe-{namespace}.shop.check-{number}", "-eo", "pid,args")

    with (slots / "1.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with later.running("8-1") as second:
            until(lambda: later.waits)
            assert waits("8-1")
            with earlier.running("9-1", Group.CI) as first:
                until(lambda: not waits("8-1"))
                until(lambda: earlier.waits)
                fcntl.flock(lock, fcntl.LOCK_UN)
    assert first[0].ok and second[0].ok and second[0].waited > first[0].waited
    assert [file.name for file in slots.iterdir()] == ["1.lock"]
