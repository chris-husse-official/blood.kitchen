"""`serve`: how it starts, stops and goes on."""

import os
import platform
import signal
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import pytest

from checks import stamp
from tests.repo.conftest import Project
from tests.support.commands import Commands, Machine, ctrl_c, read_until
from tests.support.swarms import HAND_IN, SwarmUnderTest, swarm

WORKS = "echo half > half\ntouch begun; sleep 60\nnext run\nrm begun\ncat half\n" + HAND_IN


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project(tmp_path / "project")


@contextmanager
def opened(tmp_path: Path, project: Project) -> Generator[tuple[SwarmUnderTest, Commands]]:
    """Its tickets are written by the first one while it's open, and the second one serves it while it's closed."""
    machine = Machine()
    try:
        with swarm(tmp_path, project, containers=machine, says=[]) as there:
            yield there, Commands(there.root, machine)
        assert machine.left() == []
    finally:
        machine.clean()


def wait_for(there: SwarmUnderTest, name: str) -> None:
    end = time.monotonic() + 30
    while not list(there.home.worktrees.glob(f"*/{name}")):
        assert time.monotonic() < end, f"no coder has made {name}"
        time.sleep(0.02)


@pytest.mark.rule("R1.1-4", "R1.2-1")
def test_serve_reports_everything_before_any_work(tmp_path: Path, project: Project):
    with opened(tmp_path, project) as (there, swarmcafe):
        (task,) = there.tasks(there.epic(HAND_IN))
        there.close()
        config = there.home.config.read_text()
        swarmcafe.configure(None)
        (there.home.folder / "sign-ins.json").rename(tmp_path / "sign-ins.json")
        said = swarmcafe("serve")
        assert said.code == 1
        assert "project: there is none" in said.err and "sign-in for scripted: there is none" in said.err
        assert swarmcafe.machine().jobs == []

        there.home.config.write_text(config)
        (tmp_path / "sign-ins.json").rename(there.home.folder / "sign-ins.json")
        said = swarmcafe("serve", when={f"task {task}: Ada starts": ctrl_c})
        assert said.code == 0 and f"task {task}: Ada starts" in said.out
        there.restart()


@pytest.mark.rule("R1.2-3")
def test_a_failed_start_leaves_nothing(tmp_path: Path, project: Project):
    """Also nothing of a swarm that was killed before."""
    with opened(tmp_path, project) as (there, swarmcafe):
        there.epic(WORKS)
        there.kill("agent works")
        machine = swarmcafe.machine()
        assert machine.left() != []
        machine.unbuildable = "no such package: jsut"
        said = swarmcafe("serve")
        assert said.code == 1 and "no such package: jsut" in said.err and "`tools`" in said.err
        assert machine.left() == [] and machine.jobs == []
        there.restart()  # the lock is free


@pytest.mark.rule("R1.2-4")
def test_a_second_serve_says_where_the_first_is(tmp_path: Path, project: Project):
    with opened(tmp_path, project) as (there, swarmcafe):
        there.close()
        with swarmcafe.serving() as first:
            read_until(first, "is running")
            for command in ("serve", "remove"):
                said = swarmcafe(command)
                assert said.code == 1
                for part in (str(first.pid), platform.node(), str(stamp.ROOT), "Ctrl-C"):
                    assert part in said.err
            assert there.home.config.exists() and swarmcafe.machine().images != []
            assert swarmcafe("check").code == 0  # that's possible meanwhile
            first.send_signal(signal.SIGINT)
            assert first.wait(10) == 0
        there.restart()


@pytest.mark.rule("R1.2-5")
def test_settings_apply_from_the_next_start(tmp_path: Path, project: Project):
    with opened(tmp_path, project) as (there, swarmcafe):
        one, two = there.tasks(there.epic("swarm ask dev_lead Well", "swarm ask dev_lead Well"))
        there.close()
        config = there.home.config

        def rename() -> None:
            config.write_text(config.read_text().replace("Ada", "Bea"))

        said = swarmcafe("serve", when={f"task {one}: Ada starts": rename, f"task {two}: Ada starts": ctrl_c})
        assert said.code == 0 and "Bea" not in said.out
        said = swarmcafe("serve", when={f"task {two}: Bea starts": ctrl_c})
        assert said.code == 0 and "Ada" not in said.out
        there.restart()


@pytest.mark.rule("R1.3-1")
def test_ctrl_c_once_and_twice(tmp_path: Path, project: Project):
    with opened(tmp_path, project) as (there, swarmcafe):
        (task,) = there.tasks(there.epic(WORKS.replace("next run\nrm begun", "next run\ntouch again; sleep 60")))
        there.close()
        machine = swarmcafe.machine()
        with swarmcafe.serving() as once:
            wait_for(there, "begun")
            once.send_signal(signal.SIGINT)
            assert once.wait(20) == 0
        assert machine.left() == []
        assert "half" in there.git("ls-tree", "--name-only", f"swarm/task-{task}").split()

        machine.stuck = True
        with swarmcafe.serving() as twice:
            wait_for(there, "again")
            twice.send_signal(signal.SIGINT)
            read_until(twice, "Stopping")
            asked = time.monotonic()
            twice.send_signal(signal.SIGINT)
            assert twice.wait(20) == 130
            assert time.monotonic() - asked < 2
        machine.stuck = False
        assert machine.left() != []
        there.restart()  # which cleans up
        assert machine.left() == [] and there.ends(task) == ["interrupted", "interrupted"]


def test_ctrl_c_during_the_start(tmp_path: Path, project: Project, monkeypatch: pytest.MonkeyPatch):
    with opened(tmp_path, project) as (there, swarmcafe):
        there.close()

        def build(tools: object) -> None:
            os.kill(os.getpid(), signal.SIGINT)
            time.sleep(10)

        with monkeypatch.context() as patched:
            patched.setattr(swarmcafe.machine(), "build", build)
            assert swarmcafe("serve").code == 0
        there.restart()


@pytest.mark.rule("R1.3-2")
def test_after_a_stop_the_work_goes_on(tmp_path: Path, project: Project):
    with opened(tmp_path, project) as (there, swarmcafe):
        epic = there.epic(WORKS)
        (task,) = there.tasks(epic)
        there.close()
        with swarmcafe.serving() as first:
            wait_for(there, "begun")
            first.send_signal(signal.SIGINT)
            assert first.wait(20) == 0
        said = swarmcafe("serve", when={f"task {task}: handed in": ctrl_c})
        assert said.code == 0
        there.restart()
        assert there.ends(task) == ["interrupted", "handed_in"]
        assert there.results(task, "failure") == []
        assert "half" in there.files(there.commit_of(task))
        there.until_done(task)
        assert "half" in there.files(there.built(epic)[0])


def test_it_says_one_line_for_each_thing(tmp_path: Path, project: Project):
    """Also when an agent asks something in several lines."""
    with opened(tmp_path, project) as (there, swarmcafe):
        (task,) = there.tasks(there.epic(f"echo one > one\n{HAND_IN}"))
        there.approves = False
        there.until(lambda: there.ends(task) == ["handed_in"])
        there.approves = True
        while there.play():  # both reviews, but the merge isn't started
            pass
        assert there.state(task) == "release"
        (waiting,) = there.tasks(there.epic("swarm ask dev_lead \"$(printf 'What\\nnow?')\""))
        there.close()
        said = swarmcafe("serve", when={"it asked the": ctrl_c})
        lines = said.out.splitlines()
        assert f"task {task}: merged" in lines
        assert len([line for line in lines if line.startswith(f"task {waiting}: ")]) == 2
        there.restart()
