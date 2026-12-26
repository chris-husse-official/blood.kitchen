"""What runs on the machine itself ends with its job, whatever it started."""

import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from checks import stamp
from swarm_cafe.runner.containers import ContainersFailed, Job
from swarm_cafe.runner.machine import Machine, environment
from tests.support.gates import until
from tests.support.swarms import Scripted

# A child that left its group and doesn't mind a hang-up, and a child of that one. Their numbers are in files
AWAY = "nohup setsid sh -c 'echo $$ > child; sleep 60 & echo $! > grandchild; wait' > away.log 2>&1 &"
BEGUN = "while [ ! -s grandchild ]; do sleep 0.02; done; echo begun"


def job(folder: Path, command: str, name: str = "verify-1-1") -> Job:
    return Job(name, ("sh", "-c", command), folder, (), {"PLACE": "here"}, {})


def alive(folder: Path) -> list[str]:
    return [name for name in ("child", "grandchild") if Path("/proc", (folder / name).read_text().strip()).exists()]


def begin(machine: Machine, folder: Path, name: str = "verify-1-1"):
    lines: list[str] = []
    running = machine.start(job(folder, f"{AWAY} {BEGUN}; sleep 60", name), lines.append)
    until(lambda: "begun" in lines)
    assert alive(folder) == ["child", "grandchild"]
    return running


@pytest.mark.parametrize("end", ["killed", "by itself"])
def test_everything_ends_with_the_job(tmp_path: Path, end: str):
    machine = Machine(str(tmp_path), os.environ)
    if end == "killed":
        running = begin(machine, tmp_path)
        running.kill()
        assert running.wait(0) == -signal.SIGKILL
    else:
        lines: list[str] = []
        assert machine.start(job(tmp_path, f"{AWAY} {BEGUN}; exit 3"), lines.append).wait(30) == 3
        assert lines == ["begun"]
    assert alive(tmp_path) == []


def test_clean_ends_what_a_killed_swarm_left(tmp_path: Path):
    code = (
        "import os, signal, sys; from pathlib import Path; from swarm_cafe.runner.machine import Machine; "
        "from tests.runner.test_machine import begin; "
        "begin(Machine(sys.argv[1], os.environ), Path(sys.argv[1])); os.kill(os.getpid(), signal.SIGKILL)"
    )
    done = subprocess.run([sys.executable, "-c", code, str(tmp_path)], cwd=stamp.ROOT, timeout=60)
    assert done.returncode == -signal.SIGKILL and alive(tmp_path) == ["child", "grandchild"]
    machine = Machine(str(tmp_path), os.environ)
    assert machine.clean() == ["verify-1-1"]
    assert alive(tmp_path) == [] and machine.clean() == []


def test_another_namespaces_jobs_stay(tmp_path: Path):
    """Also when its name begins the same, and so do other jobs of the same one when only one ends."""
    folders = [tmp_path / name for name in ("a", "b", "c")]
    for folder in folders:
        folder.mkdir()
    one, other = Machine(f"{tmp_path}/one", os.environ), Machine(f"{tmp_path}/one-more", os.environ)
    first, second = begin(one, folders[0], "verify-1-1"), begin(one, folders[1], "verify-1-11")
    third = begin(other, folders[2])
    try:
        first.kill()
        assert [alive(folder) for folder in folders] == [[], ["child", "grandchild"], ["child", "grandchild"]]
        assert one.clean() == ["verify-1-11"]
        assert [alive(folder) for folder in folders] == [[], [], ["child", "grandchild"]]
    finally:
        for running in (first, second, third):
            running.kill()


def test_no_sign_in_is_in_its_environment():
    given = {"PATH": os.environ["PATH"], "SCRIPTED_SIGN_IN": "secret", "VIRTUAL_ENV": "/swarm", "LANG": "C"}
    base = environment(given, {"scripted": Scripted("scripted", Path("/"))})
    lines: list[str] = []
    assert Machine("one", base).start(job(Path("/"), "env"), lines.append).wait(30) == 0
    found = dict(line.split("=", 1) for line in lines)
    assert "SCRIPTED_SIGN_IN" not in found and "VIRTUAL_ENV" not in found and "secret" not in str(lines)
    assert (found["LANG"], found["PLACE"], found["SWARM_CAFE_JOB"]) == ("C", "here", "one/verify-1-1")


def test_a_folder_that_isnt_there(tmp_path: Path):
    with pytest.raises(ContainersFailed, match="nowhere"):
        Machine("one", os.environ).start(job(tmp_path / "nowhere", "true"), print)
