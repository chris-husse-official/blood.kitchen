"""The containers of the agents: which one is taken, what is mounted in it, and when a new one starts."""

import json
import threading
from collections.abc import Generator
from pathlib import Path

import pytest

from swarm_cafe.home import Home
from swarm_cafe.providers import REAL
from swarm_cafe.runner.containers import Container, ContainersFailed, Job, Mount
from swarm_cafe.runner.crew import Crew
from swarm_cafe.settings import read
from tests.support.containers import Local, Room
from tests.support.gates import until

PEOPLE = {"Ada": "coder", "Bob": "coder", "Dev": "dev_lead", "Cy": "ci_agent"}


@pytest.fixture
def containers() -> Generator[Local]:
    there = Local()
    yield there
    there.clean()


@pytest.fixture
def home(tmp_path: Path) -> Home:
    """With what the worktree manager makes before anybody works."""
    there = Home(tmp_path / "home", "default")
    for folder in (there.worktrees, there.ci_worktree, there.repo):
        folder.mkdir(parents=True)
    return there


@pytest.fixture
def crew(containers: Local, home: Home) -> Generator[Crew]:
    people = [{"name": name, "role": role, "difficulty": "low"} for name, role in PEOPLE.items()]
    settings = read(json.dumps({"employees": people, "tools": {"caches": {"CARGO_HOME": "cargo"}}}), REAL)
    there = Crew(containers, home, settings)
    yield there
    there.stop()


def ran(container: Container, command: str) -> list[str]:
    lines: list[str] = []
    job = Job("run-1", ("sh", "-c", command), container.folder, {}, {})
    assert container.run(job, lines.append).wait(60) == 0, lines
    return lines


def mounts(container: Container) -> dict[Path, bool]:
    """What is mounted in it, and whether it can be written."""
    assert isinstance(container, Room)
    return {mount.source: mount.writable for mount in container.mounts}


# ---- which one is taken ---------------------------------------------------------------------------------------------


def test_an_idle_instance_is_taken_again(crew: Crew, containers: Local):
    names: list[str] = []
    for _ in range(3):
        with crew.agent("Ada") as one:
            names.append(one.name)
    with crew.agent("Bob") as other, crew.agent("Dev") as lead:
        names += [other.name, lead.name]
    assert names == ["coder-1", "coder-1", "coder-1", "coder-2", "dev_lead-1"]
    assert containers.begun == ["coder-1", "coder-2", "dev_lead-1"]


def test_a_busy_employee_gets_another_instance(crew: Crew, containers: Local):
    with crew.agent("Ada") as first, crew.agent("Ada") as second:
        assert first is not second
    with crew.agent("Ada") as third:
        assert third in (first, second)
    assert containers.begun == ["coder-1", "coder-2"]


def test_a_start_holds_nobody_else_up(crew: Crew, containers: Local, monkeypatch: pytest.MonkeyPatch):
    with crew.agent("Dev"):
        pass
    begin, starts, goes_on = containers.begin, threading.Event(), threading.Event()

    def slow(name: str, folder: Path, mounts: tuple[Mount, ...]) -> Room:
        starts.set()
        assert goes_on.wait(60)
        return begin(name, folder, mounts)

    def work() -> None:
        with crew.agent("Ada"):
            pass

    monkeypatch.setattr(containers, "begin", slow)
    thread = threading.Thread(target=work)
    thread.start()
    try:
        assert starts.wait(60)
        with crew.agent("Dev") as lead:
            assert lead.name == "dev_lead-1" and thread.is_alive()
    finally:
        goes_on.set()
        thread.join()


def test_an_instance_is_cleared_before_it_is_taken_again(crew: Crew, containers: Local):
    with crew.agent("Ada") as one:
        ran(one, 'echo mine > "$HOME/left"; echo mine > "$TMPDIR/left"; setsid sleep 1000 > /dev/null 2>&1 &')
        (one.folder / "left").touch()
    assert containers.left() == []  # as soon as it's given back, since its worktree is put in order then
    with crew.agent("Ada") as again:
        assert again is one and ran(again, 'ls -A "$HOME" "$TMPDIR" | grep -v : | grep . || true') == []
        assert list(again.folder.iterdir()) == []


def test_it_is_given_back_after_an_error_too(crew: Crew, containers: Local):
    with pytest.raises(ValueError), crew.agent("Ada"):
        raise ValueError
    with crew.agent("Ada"):
        assert containers.begun == ["coder-1"]


# ---- when one can't be used any more --------------------------------------------------------------------------------


def test_one_that_died_while_idle_is_replaced(crew: Crew, containers: Local, home: Home):
    with crew.agent("Ada") as one:
        pass
    containers.there[one.name].die()
    with crew.agent("Ada") as other:
        assert other.name == "coder-2" and ran(other, "echo works") == ["works"]
        assert [folder.name for folder in home.agents.iterdir()] == ["coder-2"]


def test_one_that_cannot_be_cleared_is_stopped(crew: Crew, containers: Local, monkeypatch: pytest.MonkeyPatch):
    def fails() -> None:
        raise ContainersFailed("something is left")

    with crew.agent("Ada") as one:
        monkeypatch.setattr(one, "clear", fails)
    assert containers.there == {}
    with crew.agent("Ada") as other:
        assert other.name == "coder-2"


def test_one_whose_folder_was_made_again_is_replaced(crew: Crew, home: Home):
    """It would still have the old one, which nobody else sees."""
    with crew.agent("Cy", ci=True) as one:
        pass
    home.ci_worktree.rename(home.folder / "old")
    home.ci_worktree.mkdir()
    with crew.agent("Cy", ci=True) as other:
        assert other is not one and not one.is_there()


def test_one_that_cannot_start_leaves_the_crew_as_it_was(crew: Crew, containers: Local):
    containers.broken = True
    with pytest.raises(ContainersFailed, match="Start Docker"), crew.agent("Ada"):
        pass
    containers.broken = False
    with crew.agent("Ada") as one:
        assert ran(one, "echo works") == ["works"]


def test_stop_ends_all_of_them(crew: Crew, containers: Local, home: Home):
    with crew.agent("Ada"), crew.agent("Ada"), crew.agent("Cy", ci=True):
        crew.thinker()
    assert len(containers.there) == 4
    crew.stop()
    assert containers.there == {} and list(home.agents.iterdir()) == []
    crew.stop()  # once more does nothing


# ---- those that no agent needs --------------------------------------------------------------------------------------


def test_a_check_without_an_agent_gets_an_idle_coder(crew: Crew, containers: Local):
    with crew.agent("Bob") as bob, crew.agent("Dev"):
        with crew.coder() as new:
            assert new is not bob and containers.begun[-1] == new.name == "coder-2"
        with crew.agent("Ada") as ada:
            assert ada is new  # a new one is the first coder's in the settings
        with crew.agent("Ada"), crew.coder() as third:
            assert third.name == "coder-3"
    with crew.agent("Ada"), crew.agent("Ada"), crew.coder() as idle:
        assert idle is bob


def test_the_thinker_is_there_once(crew: Crew, containers: Local, monkeypatch: pytest.MonkeyPatch):
    begin, waiting = containers.begin, threading.Barrier(2)
    found: list[Container] = []

    def slow(name: str, folder: Path, mounts: tuple[Mount, ...]) -> Room:
        until(lambda: all(thread.is_alive() for thread in threads))
        return begin(name, folder, mounts)

    def think() -> None:
        waiting.wait(60)
        found.append(crew.thinker())

    monkeypatch.setattr(containers, "begin", slow)
    threads = [threading.Thread(target=think) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert found[0] is found[1] and containers.begun == ["thinker"]


def test_a_thinker_that_is_gone_is_replaced(crew: Crew, containers: Local):
    one = crew.thinker()
    containers.there["thinker"].die()
    other = crew.thinker()
    assert other is not one and other.is_there() and crew.thinker() is other


# ---- what they see --------------------------------------------------------------------------------------------------


def test_nobody_gets_the_socket_or_the_folder_of_another_one(crew: Crew, home: Home):
    with crew.agent("Ada") as one, crew.agent("Ada") as other, crew.agent("Cy", ci=True) as ci:
        everybody = [one, other, ci, crew.thinker()]
        assert len({container.folder for container in everybody}) == 4
        for container in everybody:
            for source in mounts(container):
                assert not home.agents.is_relative_to(source) and not source.is_relative_to(home.agents)
                assert source not in (home.root, home.folder)
        assert mounts(one) == {
            home.worktrees: True,
            home.repo: False,
            home.caches / "cargo": True,
            home.slots: False,
        }
        assert mounts(everybody[-1]) == {home.caches / "cargo": True}


def test_only_ci_gets_its_worktree_and_its_package_folders(crew: Crew, home: Home):
    with crew.agent("Cy", ci=True) as ci, crew.agent("Cy") as talks:
        assert mounts(ci) == {
            home.ci_worktree: True,
            home.repo: False,
            home.ci_caches / "cargo": True,
            home.slots: False,
        }
        assert not {home.ci_worktree, home.ci_caches / "cargo"} & mounts(talks).keys()
    with crew.agent("Cy") as again:
        assert again is talks  # in the chat it never gets the one of CI


def test_no_container_sees_who_holds_a_slot(crew: Crew, home: Home):
    """Versions before kept that beside the slots."""
    slots = home.slots / "check"
    slots.mkdir(parents=True)
    for name in ("1.lock", "1.holder", ".1.new", "default-3-1.back"):
        (slots / name).touch()
    with crew.agent("Ada") as one:
        assert [file.name for file in slots.iterdir()] == ["1.lock"]
        assert home.holders == home.root / ".holders"
        assert not any(home.holders.is_relative_to(source) for source in mounts(one))
