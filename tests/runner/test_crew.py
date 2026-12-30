"""The containers of the agents: which one is taken, what is mounted in it, and when a new one starts."""

import threading
from collections.abc import Generator
from pathlib import Path

import pytest

from swarm_cafe.home import Home, ProjectHome
from swarm_cafe.runner.containers import Container, ContainersFailed, Image, Job, Mount
from swarm_cafe.runner.crew import Crew, Thinker
from swarm_cafe.settings import Tools
from tests.support.containers import Local, Room
from tests.support.gates import until
from tests.support.settings import made

PEOPLE = {"Ada": "coder", "Bob": "coder", "Dev": "dev_lead", "Cy": "ci_agent"}


@pytest.fixture
def containers() -> Generator[Local]:
    there = Local()
    yield there
    there.clean()


@pytest.fixture
def home(tmp_path: Path) -> ProjectHome:
    """With what the worktree manager makes before anybody works."""
    there = Home(tmp_path / "home", "default").project("shop")
    for folder in (there.worktrees, there.ci_worktree, there.repo):
        folder.mkdir(parents=True)
    return there


@pytest.fixture
def crew(containers: Local, home: ProjectHome) -> Generator[Crew]:
    people = [{"name": name, "role": role, "difficulty": "low"} for name, role in PEOPLE.items()]
    settings = made(employees=people, gates={"tools": {"caches": {"CARGO_HOME": "cargo"}}})
    there = Crew(containers, home, settings)
    yield there
    there.stop()


@pytest.fixture
def thinker(containers: Local, home: ProjectHome) -> Generator[Thinker]:
    there = Thinker(containers, home.of.thinker, home.of.trials, Tools("debian", (), {"CARGO_HOME": "cargo"}))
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


def test_an_agent_has_the_image_that_is_asked_for(crew: Crew, containers: Local):
    """An idle one with it, or a new one. What the image is called doesn't matter."""
    usual, other = (crew.image(Tools("debian", setup, {})) for setup in ((), ("install jq",)))
    with crew.agent("Ada", usual) as one, crew.agent("Ada", other) as two:
        assert (one.image, two.image) == (usual, other)
    with crew.agent("Ada", other) as again, crew.for_check(usual) as check:
        assert again is two and check is one
    assert containers.begun == ["coder-1", "coder-2"]


def test_those_whose_image_nobody_needs_end(crew: Crew, containers: Local):
    """Unless they are at work. One of those ends the next time."""
    kept, over = Tools("debian", (), {}), Tools("debian", ("install jq",), {})
    with crew.agent("Ada", crew.image(over)) as busy:
        with crew.agent("Bob", crew.image(over)), crew.agent("Dev", crew.image(kept)):
            pass
        assert crew.idle_tools() == [kept, over]  # not that of the busy one
        crew.keep_only([kept])
        until(lambda: set(containers.there) == {"coder-1", "dev_lead-1"})
        assert busy.is_there()
    crew.keep_only([kept])
    until(lambda: set(containers.there) == {"dev_lead-1"})


def test_an_end_holds_nobody_up(crew: Crew, containers: Local, monkeypatch: pytest.MonkeyPatch):
    """The loop says which agents nobody needs, and what they've written can be many files. A stop waits for it."""
    goes_on, stop = threading.Event(), Room.stop
    monkeypatch.setattr(Room, "stop", lambda room: goes_on.wait(60) and stop(room))
    with crew.agent("Ada"):
        pass
    crew.keep_only([])
    assert set(containers.there) == {"coder-1"}
    stops = threading.Thread(target=crew.stop)
    stops.start()
    stops.join(0.1)
    assert stops.is_alive()
    goes_on.set()
    stops.join(60)
    assert containers.there == {}


def test_a_start_holds_nobody_else_up(crew: Crew, containers: Local, monkeypatch: pytest.MonkeyPatch):
    with crew.agent("Dev"):
        pass
    begin, starts, goes_on = containers.begin, threading.Event(), threading.Event()

    def slow(name: str, folder: Path, mounts: tuple[Mount, ...], image: Image) -> Room:
        starts.set()
        assert goes_on.wait(60)
        return begin(name, folder, mounts, image)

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


def test_one_that_died_while_idle_is_replaced(crew: Crew, containers: Local, home: ProjectHome):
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


def test_one_whose_folder_was_made_again_is_replaced(crew: Crew, home: ProjectHome):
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


def test_stop_ends_all_of_them(crew: Crew, containers: Local, home: ProjectHome):
    with crew.agent("Ada"), crew.agent("Ada"), crew.agent("Cy", ci=True):
        pass
    assert len(containers.there) == 3
    crew.stop()
    assert containers.there == {} and list(home.agents.iterdir()) == []
    crew.stop()  # once more does nothing


# ---- those that no agent needs --------------------------------------------------------------------------------------


def test_a_check_without_an_agent_gets_an_idle_coder(crew: Crew, containers: Local):
    with crew.agent("Bob") as bob, crew.agent("Dev"):
        with crew.for_check() as new:
            assert new is not bob and containers.begun[-1] == new.name == "coder-2"
        with crew.agent("Ada") as ada:
            assert ada is new  # a new one is the first coder's in the settings
        with crew.agent("Ada"), crew.for_check() as third:
            assert third.name == "coder-3"
    with crew.agent("Ada"), crew.agent("Ada"), crew.for_check() as idle:
        assert idle is bob


def test_the_thinker_is_there_once(thinker: Thinker, containers: Local, monkeypatch: pytest.MonkeyPatch):
    begin, waiting = containers.begin, threading.Barrier(2)
    found: list[Container] = []

    def slow(name: str, folder: Path, mounts: tuple[Mount, ...], image: Image) -> Room:
        until(lambda: all(thread.is_alive() for thread in threads))
        return begin(name, folder, mounts, image)

    def think() -> None:
        waiting.wait(60)
        with thinker.lent() as there:
            found.append(there)

    monkeypatch.setattr(containers, "begin", slow)
    threads = [threading.Thread(target=think) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert found[0] is found[1] and containers.begun == ["thinker"]


def test_a_thinker_that_is_gone_is_replaced(thinker: Thinker, containers: Local, home: ProjectHome):
    with thinker.lent() as one:
        containers.there["thinker"].die()
    with thinker.lent() as other:
        assert other is not one and other.is_there()
    with thinker.lent() as again:
        assert again is other
    thinker.stop()
    assert containers.there == {} and not home.of.thinker.exists()
    thinker.stop()  # once more does nothing


def test_nothing_of_a_question_is_left_for_the_next_one(thinker: Thinker, containers: Local):
    """That one can be about another project. Only what is asked at the same time still has its files."""
    with thinker.lent() as one:
        folders = [one.folder, *(one.folder.parent / name for name in ("home", "tmp", "var-tmp"))]
        with thinker.lent():
            for folder in folders:
                (folder / "left").write_text("a secret of the shop")
        assert all((folder / "left").exists() for folder in folders)
    with thinker.lent() as next_one:
        assert next_one is one and not any(list(folder.iterdir()) for folder in folders)
    assert containers.begun == ["thinker"]


# ---- what they see --------------------------------------------------------------------------------------------------


def test_nobody_gets_the_socket_or_the_folder_of_another_one(crew: Crew, thinker: Thinker, home: ProjectHome):
    with crew.agent("Ada") as one, crew.agent("Ada") as other, crew.agent("Cy", ci=True) as ci, thinker.lent() as asked:
        everybody = [one, other, ci, asked]
        assert len({container.folder for container in everybody}) == 4
        for container in everybody:
            for source in mounts(container):
                assert not home.agents.is_relative_to(source) and not source.is_relative_to(home.agents)
                assert source not in (home.of.root, home.of.folder, home.folder)
        assert mounts(one) == {
            home.worktrees: True,
            home.repo: False,
            home.caches / "cargo": True,
            home.slots: False,
        }
        assert mounts(everybody[-1]) == {home.of.trials / "cargo": True}


def test_agents_see_the_copy_of_each_repository_but_not_the_settings(containers: Local, home: ProjectHome):
    """In the settings are the gates of every other project too."""
    for folder in (home.repository("web"), home.gates_copy):
        folder.mkdir(parents=True)
    people = [{"name": "Ada", "role": "coder", "difficulty": "low"}]
    there = [{"name": name, "address": f"git@example.com:{name}.git"} for name in ("api", "web")]
    crew = Crew(containers, home, made(employees=people, repositories=there))
    for ci in (False, True):
        with crew.for_check(ci=ci) if not ci else crew.agent("Ada", ci=True) as one:
            seen = mounts(one)
            assert seen[home.repo] is False and seen[home.repository("web")] is False
            assert not any(home.gates_copy.is_relative_to(source) for source in seen)
    crew.stop()


def test_only_ci_gets_its_worktree_and_its_package_folders(crew: Crew, home: ProjectHome):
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


def test_no_container_sees_who_holds_a_slot(crew: Crew, home: ProjectHome):
    """Versions before kept that beside the slots."""
    slots = home.slots / "check"
    slots.mkdir(parents=True)
    for name in ("1.lock", "1.holder", ".1.new", "default-3-1.back"):
        (slots / name).touch()
    with crew.agent("Ada") as one:
        assert [file.name for file in slots.iterdir()] == ["1.lock"]
        assert home.holders == home.of.root / ".holders"
        assert not any(home.holders.is_relative_to(source) for source in mounts(one))
