"""One container for many jobs, in which nothing of a job is left for the next one."""

import json
import os
import tempfile
import threading
from collections.abc import Generator
from pathlib import Path

import pytest

from swarm_cafe.runner import image as image_text
from swarm_cafe.runner.containers import Container, ContainersFailed, Image, Job, Mount, package_folders
from swarm_cafe.runner.docker import LABEL, PROJECT, Docker
from swarm_cafe.settings import Tools
from tests.docker.conftest import TOOLS, USER, Ended, containers_of, docker, own_namespace
from tests.docker.image import shared
from tests.support.gates import until

pytestmark = pytest.mark.docker

# The numbers and the command lines of all processes in the container, but not of the one that looks
LOOK = """
import os
for one in sorted(filter(str.isdigit, os.listdir("/proc")), key=int):
    if int(one) != os.getpid():
        print(one, open(f"/proc/{one}/cmdline").read().replace(chr(0), " ").strip())
"""
WRITABLE = ("/home/agent", "/tmp", "/var/tmp", "/dev/shm", "/dev/mqueue")


@pytest.fixture(scope="module")
def own() -> Generator[tuple[Docker, str]]:
    with own_namespace() as (containers, name):
        containers.build(TOOLS)
        yield containers, name


class There:
    """A container with a project's folder, and jobs in it."""

    def __init__(self, containers: Docker, namespace: str, folder: Path, image: Image | None = None):
        self.project = folder / "project"
        self.project.mkdir()
        self.agents = folder / "agents"
        mounts = (Mount(self.project, writable=True),)
        self.container: Container = containers.begin(
            "coder-1", self.agents / "coder-1", mounts, image or containers.build(TOOLS)
        )
        self.name = f"swarm-cafe-{namespace}.shop.coder-1"
        self._number = 0

    def job(self, *command: str, **secrets: str) -> Job:
        self._number += 1
        return Job(f"run-{self._number}", command, self.project, {"PLACE": "here"}, secrets)

    def run(self, *command: str, **secrets: str) -> Ended:
        ended = Ended(None)
        ended.code = self.container.run(self.job(*command, **secrets), ended.lines.append).wait(60)
        return ended

    def processes(self) -> list[str]:
        ended = self.run("python3", "-c", LOOK)
        assert ended.code == 0, ended.lines
        return ended.lines


@pytest.fixture
def there(own: tuple[Docker, str], tmp_path: Path) -> Generator[There]:
    one = There(*own, tmp_path)
    yield one
    one.container.stop()


@pytest.fixture
def alone(there: There) -> list[str]:
    """What is there when nothing else is."""
    return [f"1 {image_text.PYTHON} -I {image_text.INSIDE}/live.py"]


def test_many_jobs_run_in_one_container(there: There, own: tuple[Docker, str]):
    for number in range(20):
        ended = there.run("sh", "-c", f'echo {number} "$PLACE"; pwd')
        assert (ended.code, ended.lines) == (0, [f"{number} here", str(there.project)])
        assert containers_of(own[1]) == [there.name]


def test_nothing_of_a_job_is_left_for_the_next_one(there: There, alone: list[str]):
    leaves = """
        setsid sleep 1000 > /dev/null 2>&1 &
        env -i sleep 1000 > /dev/null 2>&1 &
        nohup sh -c 'sleep 1000 & wait' > /dev/null 2>&1 &
        for one in "$@"; do touch "$one/left"; mkdir "$one/.hidden" 2> /dev/null; done
        mkdir -p "$HOME/packages/inner" && echo mine > "$HOME/packages/inner/file"
        mkdir /dev/shm/packages && echo mine > /dev/shm/packages/file
        ln -s "$PWD" "$HOME/link"
        chmod 555 "$HOME/packages/inner" "$HOME/packages" /dev/shm/packages && chmod 0 "$HOME"
        echo "$TOKEN" && echo kept > kept
    """
    ended = there.run("sh", "-c", leaves, "sh", *WRITABLE, TOKEN="secret")
    assert (ended.code, ended.lines) == (0, ["secret"])
    assert [line.split(" ", 1)[1] for line in there.processes()[1:]] == ["sleep 1000"]  # the one without variables
    (there.container.folder / "socket").touch()
    there.container.clear()
    assert there.processes() == alone
    for path in (*WRITABLE, image_text.LIVES):  # but for the way to the project, which these tests have in one of them
        left = there.run("ls", "-A", path).lines
        assert left == ([there.project.relative_to(path).parts[0]] if there.project.is_relative_to(path) else [])
    assert there.run("sh", "-c", 'echo "[$TOKEN]"; echo mine > "$HOME/again"').lines == ["[]"]
    assert (there.project / "kept").read_text() == "kept\n"  # also behind the link


@pytest.mark.parametrize("parent", ["/dev/shm", "/tmp"])
def test_a_project_in_a_folder_that_is_emptied_stays(own: tuple[Docker, str], parent: str):
    """The folder of the swarm can be in /tmp of the machine, and is at the same path in the container."""
    with tempfile.TemporaryDirectory(dir=parent, prefix="a b-") as folder:
        there = There(*own, Path(folder))
        try:
            script = 'mkdir -m 555 inner; touch file; mkdir -m 555 "$1/left"; touch "$1/left-too"'
            assert there.run("sh", "-c", script, "sh", parent).code == 0
            there.container.clear()
            left = there.run("ls", "-A", parent).lines
            assert left == [Path(folder).name]
            assert there.run("ls").lines == ["file", "inner"]
            assert (there.project / "inner").stat().st_mode & 0o777 == 0o555
        finally:
            there.container.stop()
        assert list(there.agents.iterdir()) == []


HIDE = 'mv "$1" "$1-moved" && mkdir -p "$2" && touch "$2/left"'


def test_a_project_that_a_job_hides_is_noticed(own: tuple[Docker, str]):
    """By moving the folder it's mounted in, and putting another one with files in its place."""
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        there = There(*own, Path(folder))
        try:
            assert there.run("sh", "-c", HIDE, "sh", folder, str(there.project)).code == 0
            with pytest.raises(ContainersFailed, match="where something is mounted"):
                there.container.clear()
        finally:
            there.container.stop()
        assert list(there.project.iterdir()) == []


def test_a_project_in_memory_cannot_be_hidden(own: tuple[Docker, str]):
    """Docker makes the folders above it there as root, so `end.py` doesn't need to look for another one."""
    with tempfile.TemporaryDirectory(dir="/dev/shm") as folder:
        there = There(*own, Path(folder))
        try:
            ended = there.run("sh", "-c", HIDE, "sh", folder, str(there.project))
            assert ended.code == 1 and "Operation not permitted" in ended.lines[0]
            there.container.clear()
            assert there.run("touch", "still-here").code == 0
        finally:
            there.container.stop()
        assert [path.name for path in there.project.iterdir()] == ["still-here"]


def test_the_system_cannot_be_changed(there: There):
    for path in ("/usr/bin/mine", "/opt/swarm/mine", "/etc/mine", "/mine", "/run/mine"):
        ended = there.run("touch", path)
        assert ended.code == 1 and "Read-only file system" in ended.lines[0]
    for path in (*WRITABLE, image_text.LIVES):
        assert there.run("touch", f"{path}/mine").code == 0


def test_a_package_folder_at_a_fixed_path_is_kept(own: tuple[Docker, str], tmp_path: Path):
    """Also when the image doesn't have that folder. Another container finds the same in it."""
    mounts, _ = package_folders(tmp_path / "cache", Tools("debian", (), {"/nix": "nix"}))
    boxes = [
        own[0].begin(name, tmp_path / "agents" / name, mounts, own[0].build(TOOLS)) for name in ("coder-1", "coder-2")
    ]
    try:
        said: list[str] = []
        write = Job("one", ("sh", "-c", "mkdir -p /nix/store && echo kept > /nix/store/file"), Path("/"), {}, {})
        assert boxes[0].run(write, said.append).wait(60) == 0, said
        boxes[0].clear()
        for box in boxes:
            assert box.run(Job("two", ("cat", "/nix/store/file"), Path("/"), {}, {}), said.append).wait(60) == 0, said
        assert said == ["kept", "kept"]
    finally:
        for box in boxes:
            box.stop()
    made = tmp_path / "cache" / "nix" / "store" / "file"
    assert (made.stat().st_uid, made.stat().st_gid) == USER


def test_a_job_inside_another_ends_only_its_own(there: There, alone: list[str]):
    lines: list[str] = []
    waits = "sleep 1001 & echo begun; wait"
    first = there.container.run(there.job("sh", "-c", waits), lines.append)
    until(lambda: lines == ["begun"])
    second = there.container.run(there.job("sh", "-c", waits.replace("1001", "1002")), lines.append)
    until(lambda: lines == ["begun", "begun"])
    second.kill()
    second.kill()  # once more does nothing
    assert second.wait(0) not in (None, 0) and first.wait(0) is None
    commands = [line.split(" ", 1)[1] for line in there.processes()]
    assert "sleep 1001" in commands and "sleep 1002" not in commands and len(commands) == 3
    first.kill()
    assert there.processes() == alone


def test_a_job_that_is_ended_at_once_is_gone(there: There, alone: list[str]):
    """Docker may not have started it yet when it's looked for."""
    for _ in range(5):
        running = there.container.run(there.job("sleep", "1000"), print)
        running.kill()
        assert running.wait(0) not in (None, 0)
    assert there.processes() == alone


def test_a_job_has_its_exit_code(there: There, alone: list[str]):
    assert there.run("sh", "-c", "sleep 1000 & exit 3").code == 3
    assert there.processes() == alone


def test_a_container_that_dies_ends_its_job(there: There):
    lines: list[str] = []
    running = there.container.run(there.job("sh", "-c", "echo begun; sleep 1000"), lines.append)
    until(lambda: lines)
    assert there.container.is_there()
    docker("rm", "--force", there.name)
    assert running.wait(30) not in (None, 0)
    assert not there.container.is_there()
    assert there.run("true").code != 0
    with pytest.raises(ContainersFailed):
        there.container.clear()


def test_stop_leaves_nothing(there: There, own: tuple[Docker, str]):
    lines: list[str] = []
    running = there.container.run(there.job("sh", "-c", "mkdir -m 0 ~/x; echo begun; sleep 1000"), lines.append)
    until(lambda: lines)
    there.container.stop()
    assert containers_of(own[1]) == [] and list(there.agents.iterdir()) == []
    assert running.wait(30) not in (None, 0)
    there.container.stop()  # once more does nothing


def test_a_container_that_cannot_begin_leaves_nothing(own: tuple[Docker, str], tmp_path: Path):
    containers, name = own
    with pytest.raises(ContainersFailed):
        containers.begin(
            "coder-1", tmp_path / "agents" / "coder-1", (Mount(tmp_path / "missing"),), containers.build(TOOLS)
        )
    assert containers_of(name) == [] and list((tmp_path / "agents").iterdir()) == []


def test_a_container_begins_without_what_is_there(own: tuple[Docker, str], tmp_path: Path):
    """Such as what a killed swarm left."""
    folder = tmp_path / "coder-1"
    (folder / "home" / "old").mkdir(parents=True)
    container = own[0].begin("coder-1", folder, (), own[0].build(TOOLS))
    try:
        assert sorted(path.name for path in folder.iterdir()) == ["home", "swarm", "tmp", "var-tmp"]
        assert container.folder == folder / "swarm" and list((folder / "home").iterdir()) == []
    finally:
        container.stop()


def test_a_secret_of_a_job_is_only_a_variable(there: There):
    lines: list[str] = []
    job = there.job("sh", "-c", 'echo "$TOKEN"; exec sleep 1000', TOKEN="hidden-one")
    running = there.container.run(job, lines.append)
    try:
        until(lambda: lines)
        assert lines == ["hidden-one"]
        seen = [line for file in Path("/proc").glob("[0-9]*/cmdline") for line in _read(file)]
        assert there.name.encode() in seen and not any(b"hidden-one" in line for line in seen)
    finally:
        running.kill()


def _read(file: Path) -> list[bytes]:
    try:
        return file.read_bytes().split(b"\0")
    except OSError:
        return []  # it has ended


def test_what_ended_is_collected(there: There, alone: list[str]):
    """A child whose parent is gone belongs to the first process then, also once it has ended."""
    assert there.run("sh", "-c", "(sleep 0.2 &) ; (sleep 0.3 &) ; sleep 1").code == 0
    assert there.processes() == alone


def test_files_of_its_jobs_belong_to_you(there: There):
    assert there.run("sh", "-c", 'touch made "$HOME/made"').code == 0
    for made in (there.project / "made", there.agents / "coder-1" / "home" / "made"):
        assert (made.stat().st_uid, made.stat().st_gid) == USER == (os.getuid(), os.getgid())


def test_jobs_at_once_in_one_container(there: There):
    codes: list[int | None] = []
    jobs = [there.job("sh", "-c", f"sleep 0.5; exit {number}") for number in range(1, 6)]

    def run(job: Job) -> None:
        codes.append(there.container.run(job, print).wait(60))

    threads = [threading.Thread(target=run, args=(job,)) for job in jobs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(code or 0 for code in codes) == [1, 2, 3, 4, 5]


SHARED = """
import ctypes, sys
library = ctypes.CDLL(None)
print(library.shmget(0, 4096, 0o1600), library.semget(0, 1, 0o1600), library.msgget(0, 0o1600))
"""


def test_what_jobs_share_in_memory_is_gone(there: There):
    """Of System V, which no folder shows."""

    def left() -> int:
        """Lines, without the one with the names of the columns."""
        ended = there.run("sh", "-c", "cat /proc/sysvipc/shm /proc/sysvipc/sem /proc/sysvipc/msg")
        return len(ended.lines) - 3

    ended = there.run("python3", "-c", SHARED)
    assert ended.code == 0 and "-1" not in ended.lines[0] and left() == 3
    there.container.clear()
    assert left() == 0


def test_a_container_of_nobody_has_the_image_of_a_project(own: tuple[Docker, str], tmp_path: Path):
    """As the check of an import. So it stays when the project's containers are removed."""
    containers, name = own
    there = Docker(name, None, USER).begin("check", tmp_path / "check", (), containers.build(TOOLS))
    try:
        assert containers.clean() == [] and there.is_there()
    finally:
        there.stop()


VOLUMES = ("/data", "/srv/a b", "/home")  # the last one is around a folder that is emptied anyway


def test_the_volumes_of_an_image_are_emptied_too(own: tuple[Docker, str], tmp_path: Path):
    """An image for a database has some, for example."""
    containers, name = own
    tools = Tools("one-with-volumes", (), {})
    (tmp_path / "Dockerfile").write_text(f"FROM {shared()}\nVOLUME {json.dumps(VOLUMES)}\n")
    labels = f"--label={LABEL}={name}", f"--label={PROJECT}=shop"
    docker("build", f"--tag={image_text.name(name, 'shop', tools)}", *labels, str(tmp_path))
    image = containers.build(tools)  # it's there already
    folder = tmp_path / "there"
    folder.mkdir()
    there = There(containers, name, folder, image)
    try:
        for place in (*VOLUMES, "/home/agent"):
            assert there.run("sh", "-c", 'echo mine > "$1/left"; mkdir -m 555 "$1/more"', "sh", place).code == 0
        there.container.clear()
        for place in (*VOLUMES, "/home/agent"):
            assert there.run("ls", "-A", place).lines == (["agent"] if place == "/home" else [])
        volumes = docker(
            "inspect", '--format={{range .Mounts}}{{if eq .Type "volume"}}{{.Destination}} {{end}}{{end}}', there.name
        )
        assert volumes == ""  # else Docker would keep them until the container is gone
    finally:
        there.container.stop()
