"""What a job can reach. Each probe first has to get through without the protection: one that can't proves nothing."""

import os
import secrets
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from swarm_cafe.runner import image as image_text
from swarm_cafe.runner.containers import BuildFailed
from swarm_cafe.runner.docker import LABEL, PROJECT, Docker
from swarm_cafe.settings import Tools
from tests.docker.conftest import TOOLS, USER, Ended, Place, containers_of, docker, own_namespace
from tests.support.gates import until

pytestmark = pytest.mark.docker

# Each prints those of its arguments that it got through to
PROBES = {
    "open": """
        for one in sys.argv[1:]:
            with attempt(one):
                os.listdir(one) if os.path.isdir(one) else open(one).read(1)
    """,
    "write": """
        for one in sys.argv[1:]:
            with attempt(one):
                open(one, "a").close()
    """,
    "docker": """
        for one in sys.argv[1:]:
            with attempt(one):
                with socket.socket(socket.AF_UNIX) as there:
                    there.connect(one)
                    there.sendall(b"GET /_ping HTTP/1.0\\r\\n\\r\\n")
                    assert b"200 OK" in there.recv(1000)
    """,
}
START = """
import contextlib, os, socket, sys
@contextlib.contextmanager
def attempt(one):
    try:
        yield
        print(one)
    except Exception as error:
        print(type(error).__name__, error, file=sys.stderr)
if True:
"""


def probe(name: str, targets: list[str]) -> list[str]:
    return ["-c", START + PROBES[name], *targets]


def got_through(ended: Ended, targets: list[str]) -> list[str]:
    assert ended.code == 0, ended.lines
    return [target for target in targets if target in ended.lines]


@pytest.mark.rule("R8.2-2")
@pytest.mark.parametrize("attempt", ["home_file", "write_central_copy", "add_hook", "start_on_machine"])
def test_a_job_cannot(attempt: str, place: Place, image: str):
    home, repo = place.home, place.home.repo
    holder = home.holders / "check" / "1.holder"
    holder.parent.mkdir(parents=True)
    holder.write_text("another swarm, task 1")
    mine = [home.of.folder / "sign-ins.json", home.of.shared, Path.home(), home.agents, holder]
    name, targets = {
        "home_file": ("open", list(map(str, mine))),
        "write_central_copy": ("write", [str(repo / "config"), str(repo / "HEAD"), str(repo / "new")]),
        "add_hook": ("write", [str(repo / "hooks" / "pre-commit")]),
        "start_on_machine": ("docker", ["/var/run/docker.sock"]),
    }[attempt]
    (repo / "hooks").mkdir(exist_ok=True)
    home.agents.mkdir(exist_ok=True)
    command = probe(name, targets)
    if attempt in ("home_file", "start_on_machine"):
        done = subprocess.run([sys.executable, *command], capture_output=True, text=True)
        without = Ended(done.returncode, (done.stdout + done.stderr).splitlines())
    else:
        without = place.unprotected(image, "python3", *command)
    assert got_through(without, targets) == targets, without.lines
    assert got_through(place.run("python3", *command), targets) == []


@pytest.mark.rule("R8.2-3")
def test_a_job_reaches_the_internet(place: Place):
    code = "import urllib.request; print(urllib.request.urlopen('https://registry.npmjs.org/', timeout=20).status)"
    assert place.run("python3", "-c", code).lines == ["200"]


def test_files_belong_to_you_and_the_cache_is_at_the_same_path(place: Place):
    script = 'echo x > made; mkdir "$CARGO_HOME/registry"; echo "$CARGO_HOME"; pwd; echo "$HOME"; touch "$HOME/mine"'
    ended = place.run("sh", "-c", script)
    cargo = place.home.caches / "cargo"
    assert (ended.code, ended.lines) == (0, [str(cargo), str(place.checkout.path), "/home/agent"])
    for made in (place.checkout.path / "made", cargo / "registry"):
        assert (made.stat().st_uid, made.stat().st_gid) == USER
    assert place.run("ls", "-A", "/home/agent").lines == []  # nothing of it is left for the next one


def test_a_job_can_read_the_history(place: Place):
    ended = place.run("git", "log", "--format=%s")
    assert (ended.code, ended.lines) == (0, ["second", "first"])


def test_a_secret_is_only_a_variable(place: Place):
    lines: list[str] = []
    secret = secrets.token_hex(16)
    job = place.job("sh", "-c", 'echo "$TOKEN"; exec sleep 1000', secrets={"TOKEN": secret})
    with place.crew.agent("coder") as container:
        running = container.run(job, lines.append)
        until(lambda: lines)
        assert lines == [secret]
        seen = [file.read_bytes() for file in Path("/proc").glob("[0-9]*/cmdline") if _readable(file)]
        assert any(f"SWARM_JOB={job.name}".encode() in line and b"docker" in line for line in seen)
        assert not any(secret.encode() in line for line in seen)
        running.kill()


def _readable(file: Path) -> bool:
    try:
        return bool(file.read_bytes())
    except OSError:
        return False


def test_a_killed_job_leaves_nothing(place: Place, namespace: str):
    """Its container stays, for the next one."""
    lines: list[str] = []
    with place.crew.agent("coder") as container:
        running = container.run(place.job("sh", "-c", "echo begun; sleep 1000 & sleep 1000"), lines.append)
        until(lambda: lines)
        assert running.wait(0) is None and containers_of(namespace) == [container_of(place)]
        running.kill()
        assert running.wait() not in (None, 0)
        running.kill()  # once more does nothing
    assert _commands(place) == [] and containers_of(namespace) == [container_of(place)]
    place.crew.stop()
    assert containers_of(namespace) == []


def test_a_job_that_ends_leaves_nothing_and_has_its_code(place: Place, namespace: str):
    assert place.run("sh", "-c", "sleep 1000 & exit 3").code == 3
    assert _commands(place) == [] and containers_of(namespace) == [container_of(place)]


def container_of(place: Place) -> str:
    return f"swarm-cafe-{place.home.namespace}.shop.coder-1"


def _commands(place: Place) -> list[str]:
    """Of all processes called `sleep` in the container."""
    look = """import glob
for one in glob.glob("/proc/[0-9]*/comm"):
    if "sleep" in open(one).read():
        print(one)"""
    ended = place.run("python3", "-c", look)
    assert ended.code == 0
    return ended.lines


def test_clean_only_removes_its_own(image: str):
    with own_namespace() as (other, name):
        rest, its = ["--detach", image, "sleep", "300"], f"--label={PROJECT}=shop"
        mine = docker("run", f"--label={LABEL}={name}", its, *rest)
        second = docker("run", f"--label={LABEL}={name}", f"--label={PROJECT}=web", *rest)
        longer = docker("run", f"--label={LABEL}={name}.b", *rest)
        without = docker("run", *rest)
        net = docker("network", "create", f"--label={LABEL}={name}", its, name)
        kept = docker("network", "create", f"{name}-kept")
        try:
            assert len(other.clean()) == 2 and other.clean() == []
            there = docker("ps", "--all", "--quiet", "--no-trunc").splitlines()
            assert mine not in there and {second, longer, without} <= set(there)
            networks = docker("network", "ls", "--quiet", "--no-trunc").splitlines()
            assert net not in networks and kept in networks
            assert len(Docker(name, None, USER).clean()) == 1  # that of the other project
        finally:
            docker("rm", "--force", mine, second, longer, without, ok=False)
            docker("network", "rm", net, kept, ok=False)


def test_an_image_is_built_once_and_only_its_own_are_removed(image: str):
    with own_namespace() as (_, name):
        other = Docker(name, "shop", USER)  # which shares none
        other.build(TOOLS)
        built = docker("image", "ls", "--quiet", f"--filter=label={LABEL}={name}")
        other.build(TOOLS)
        assert docker("image", "ls", "--quiet", f"--filter=label={LABEL}={name}") == built != ""
        assert len(other.remove_images()) == 1 and other.remove_images() == []
    assert docker("image", "ls", "--quiet", image)


def test_an_image_that_cannot_be_built_says_why():
    with own_namespace() as (other, _), pytest.raises(BuildFailed, match="no-such-tool"):
        other.build(Tools(TOOLS.base, ("no-such-tool --install",), {}))


def test_the_tools_of_the_swarm_are_there(place: Place):
    versions = "acpx --version; claude --version; git --version > /dev/null; ! command -v node"
    ended = place.run("sh", "-ec", versions)
    assert ended.code == 0 and ended.lines[0] == image_text.ACPX and ended.lines[1].startswith(image_text.CLAUDE)


def test_two_agents_at_once(place: Place):
    """Each has its own network."""
    results: list[Ended] = []
    script = "python3 -m http.server 8000 & sleep 1; echo done"
    threads = [threading.Thread(target=lambda: results.append(place.run("sh", "-c", script))) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert [one.code for one in results] == [0, 0]
    assert not [line for one in results for line in one.lines if "in use" in line]


def test_docker_that_isnt_running_is_a_problem(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setitem(os.environ, "DOCKER_HOST", f"unix://{tmp_path}/no.sock")
    [problem] = Docker("default", None, USER).problems()
    assert problem.startswith("Docker: it isn't running. Start Docker.")
