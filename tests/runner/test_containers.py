import os
import threading
import time
from collections.abc import Generator
from pathlib import Path

import pytest

from swarm_cafe.runner import containers
from swarm_cafe.runner.containers import (
    ContainersFailed,
    Job,
    Mount,
    create_own,
    empty_own,
    package_folders,
    read_lines,
)
from swarm_cafe.settings import Tools
from tests.support.containers import Local, Room
from tests.support.gates import until

IMAGE = containers.Image("an image", Tools("debian", (), {}))


def lines(output: bytes) -> list[str]:
    there, back = os.pipe()
    os.write(back, output)
    os.close(back)
    found: list[str] = []
    with os.fdopen(there, "rb", buffering=0) as file:
        read_lines(file, found.append)
    return found


def test_lines_of_every_kind():
    assert lines("ä\r\n10%\r20%\r\n\nend".encode()) == ["ä", "10%", "20%", "", "end"]
    assert lines(b"\xff\n") == ["�"]
    assert lines(b"") == []


def test_a_line_that_isnt_ended_is_passed_on(monkeypatch: pytest.MonkeyPatch):
    """The dots of a test runner are a sign of life."""
    monkeypatch.setattr(containers, "UNENDED", 0.05)
    there, back = os.pipe()
    found: list[str] = []
    with os.fdopen(there, "rb", buffering=0) as file:
        reader = threading.Thread(target=read_lines, args=(file, found.append))
        reader.start()
        os.write(back, b"...")
        until = time.monotonic() + 60
        while not found and time.monotonic() < until:
            time.sleep(0.01)
        os.write(back, b"..\n")
        os.close(back)
        reader.join(60)
    assert found == ["...", ".."]


def test_package_folders_are_at_the_same_path(tmp_path: Path):
    tools = Tools("debian", (), {"CARGO_HOME": "cargo", "OTHER": "cargo"})
    mounts, variables = package_folders(tmp_path / "cache", tools)
    cargo = tmp_path / "cache" / "cargo"
    assert cargo.is_dir() and variables == {"CARGO_HOME": str(cargo), "OTHER": str(cargo)}
    assert mounts == (Mount(cargo, writable=True),)


def test_a_package_folder_can_be_at_a_fixed_path(tmp_path: Path):
    """For a tool that only works there, which needs no variable for it."""
    tools = Tools("debian", (), {"CARGO_HOME": "cargo", "/nix": "nix"})
    mounts, variables = package_folders(tmp_path, tools)
    assert (tmp_path / "nix").is_dir() and variables == {"CARGO_HOME": str(tmp_path / "cargo")}
    assert mounts == (
        Mount(tmp_path / "cargo", writable=True),
        Mount(tmp_path / "nix", writable=True, target=Path("/nix")),
    )


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_job_ends_when_nobody_can_take_its_output(tmp_path: Path):
    """Such as when the disk is full. It would wait for a reader forever."""

    def full(line: str) -> None:
        raise OSError("no space left")

    room = Local().begin("coder-1", tmp_path / "coder-1", (), IMAGE)
    job = Job("one", ("sh", "-c", "echo begun; exec sleep 1000"), tmp_path, {}, {})
    assert room.run(job, full).wait(60) == -9
    room.stop()


def test_secrets_arent_shown(tmp_path: Path):
    assert "hidden" not in repr(Job("one", (), tmp_path, {}, {"TOKEN": "hidden"}))


def test_where_something_is_mounted_stays(tmp_path: Path):
    """In the container the project's files are there. On the machine it's an empty folder."""
    folder, project = tmp_path / "coder-1", tmp_path / "project"
    project.mkdir()
    place = folder / "tmp" / "a" / "project"
    kept = create_own(folder, [Mount(project, target=place)])
    (folder / "tmp" / "a" / "left").touch()
    (folder / "tmp" / "b").mkdir(mode=0o555)
    inode = place.stat().st_ino
    empty_own(folder, kept)
    assert place.stat().st_ino == inode
    assert sorted(path.name for path in (folder / "tmp").rglob("*")) == ["a", "project"]


@pytest.mark.parametrize("replaced", ["a", "a/project"])
def test_a_link_in_place_of_a_mount_leads_nowhere(tmp_path: Path, replaced: str):
    folder, yours = tmp_path / "coder-1", tmp_path / "yours"
    (yours / "project").mkdir(parents=True)
    (yours / "file").touch()
    place = folder / "tmp" / "a" / "project"
    kept = create_own(folder, [Mount(yours, target=place)])
    (folder / "tmp" / replaced).rename(folder / "tmp" / "moved")
    (folder / "tmp" / replaced).symlink_to(yours)
    with pytest.raises(ContainersFailed, match="where something is mounted"):
        empty_own(folder, kept)
    assert sorted(path.name for path in yours.iterdir()) == ["file", "project"]


@pytest.mark.parametrize("is_folder", [True, False])
def test_another_place_at_the_path_of_a_mount_is_noticed(tmp_path: Path, is_folder: bool):
    """What a job leaves in it would be there for the next one, and the project wouldn't."""
    folder, yours = tmp_path / "coder-1", tmp_path / "yours"
    yours.mkdir() if is_folder else yours.touch()
    place = folder / "tmp" / "a" / "project"
    kept = create_own(folder, [Mount(yours, target=place)])
    place.parent.rename(folder / "tmp" / "moved")
    place.parent.mkdir()
    place.mkdir() if is_folder else place.touch()
    for _ in range(2):  # it stays unusable
        with pytest.raises(ContainersFailed, match="where something is mounted"):
            empty_own(folder, kept)


def test_a_place_that_was_moved_and_moved_back_is_the_same(tmp_path: Path):
    folder, yours = tmp_path / "coder-1", tmp_path / "yours"
    yours.mkdir()
    place = folder / "tmp" / "a" / "project"
    kept = create_own(folder, [Mount(yours, target=place)])
    place.parent.rename(folder / "tmp" / "moved")
    (folder / "tmp" / "moved").rename(place.parent)
    empty_own(folder, kept)
    assert place.is_dir()


# ---- the stand-in for a container -----------------------------------------------------------------------------------


@pytest.fixture
def room(tmp_path: Path) -> Generator[Room]:
    (tmp_path / "project").mkdir()
    one = Local().begin(
        "coder-1", tmp_path / "agents" / "coder-1", (Mount(tmp_path / "project", writable=True),), IMAGE
    )
    yield one
    one.stop()


def project(room: Room) -> Path:
    return room.mounts[0].source


def said(room: Room, command: str, name: str = "run-1", **secrets: str) -> tuple[int | None, list[str]]:
    found: list[str] = []
    job = Job(name, ("sh", "-c", command), project(room), {}, secrets)
    code = room.run(job, found.append).wait(60)
    return code, found


def test_many_jobs_run_in_one_room(room: Room):
    for number in range(20):
        assert said(room, f"echo {number}; exit 3") == (3, [str(number)])
    assert room.containers.there == {"coder-1": room} and len(room.containers.jobs) == 20


def test_nothing_of_a_job_is_left_in_a_room(room: Room):
    leaves = """
        setsid sleep 1000 > /dev/null 2>&1 &
        echo mine > "$HOME/left"; echo mine > "$TMPDIR/left"; echo mine > /run/swarm/left
        mkdir -p "$HOME/packages/inner" && echo mine > "$HOME/packages/inner/file"
        chmod 555 "$HOME/packages/inner" "$HOME/packages"; echo "$TOKEN"
    """
    assert said(room, leaves, TOKEN="secret") == (0, ["secret"])
    room.clear()
    assert room.containers.left() == []
    assert said(room, 'ls -A "$HOME" "$TMPDIR" /run/swarm | grep -v :; echo "[$TOKEN]"')[1][-1] == "[]"
    assert [path for folder in room.folder.parent.iterdir() for path in folder.iterdir()] == []


def test_a_job_inside_another_ends_only_its_own_in_a_room(room: Room):
    found: list[str] = []
    waits = ("sh", "-c", "sleep 1000 & echo begun; wait")
    first = room.run(Job("run-1", waits, project(room), {}, {}), found.append)
    second = room.run(Job("check-1", waits, project(room), {}, {}), found.append)
    until(lambda: found == ["begun", "begun"])
    second.kill()
    assert second.wait(0) not in (None, 0) and first.wait(0) is None and len(room.containers.left()) == 2
    first.kill()
    assert room.containers.left() == []


def test_a_room_that_dies_ends_its_job(room: Room):
    found: list[str] = []
    running = room.run(Job("run-1", ("sh", "-c", "echo begun; sleep 1000"), project(room), {}, {}), found.append)
    until(lambda: found)
    assert room.is_there()
    room.die()
    assert running.wait(60) not in (None, 0) and not room.is_there()
    assert said(room, "true")[0] not in (None, 0)
    with pytest.raises(ContainersFailed):
        room.clear()


def test_stop_leaves_nothing_of_a_room(room: Room):
    assert said(room, "mkdir -m 0 $HOME/x")[0] == 0
    room.stop()
    assert list(room.folder.parent.parent.iterdir()) == [] and room.containers.there == {}
    room.stop()  # once more does nothing


def test_two_rooms_know_nothing_of_each_other(tmp_path: Path):
    containers = Local()
    one, other = (containers.begin(name, tmp_path / name, (), IMAGE) for name in ("coder-1", "coder-2"))
    found: list[str] = []
    running = other.run(Job("run-1", ("sh", "-c", "echo begun; sleep 1000"), tmp_path, {}, {}), found.append)
    until(lambda: found)
    one.clear()
    one.stop()
    assert running.wait(0) is None and other.is_there()
    assert containers.clean() == ["coder-2"] and containers.left() == [] and not other.is_there()
