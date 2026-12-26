"""What a job can reach. Each probe first has to get through without the protection: one that can't proves nothing."""

import os
import secrets
import shutil
import subprocess
import sys
import threading
from collections.abc import Generator
from ipaddress import ip_address
from pathlib import Path

import pytest

from swarm_cafe.runner import image as image_text
from swarm_cafe.runner import network
from swarm_cafe.runner.containers import BuildFailed, ContainersFailed, Job
from swarm_cafe.runner.docker import LABEL, Docker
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
    "connect": """
        for one in sys.argv[1:]:
            with attempt(one):
                host, port = one.rsplit(":", 1)
                assert b"the service" in urllib.request.urlopen(f"http://{host}:{port}/", timeout=5).read()
    """,
    "write": """
        for one in sys.argv[1:]:
            with attempt(one):
                open(one, "a").close()
    """,
    "replace": """
        for one in sys.argv[1:]:
            with attempt(one):
                os.rename(one, one + ".old")
                os.rename(one + ".old", one)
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
import contextlib, os, socket, sys, urllib.request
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


@pytest.fixture(scope="module")
def service(image: str) -> Generator[tuple[str, int]]:
    """Two web servers in somebody else's containers: the address of one, and the port of the other on the machine.

    The port belongs to another network, because a machine's own firewall can refuse one from the same network.
    """
    name = f"swarm-cafe-test-{secrets.token_hex(4)}"
    published = f"{name}-published"
    serve = "mkdir /tmp/www && cd /tmp/www && echo the service > index.html && exec python3 -m http.server 8000"
    docker("network", "create", name)
    try:
        docker("run", "--detach", f"--name={name}", image, "sh", "-c", serve)
        elsewhere = [f"--name={published}", f"--network={name}", "--publish=8000"]
        docker("run", "--detach", *elsewhere, image, "sh", "-c", serve)
        port = docker("port", published, "8000/tcp").splitlines()[0].rsplit(":", 1)[1]
        address = docker("inspect", "--format={{.NetworkSettings.Networks.bridge.IPAddress}}", name)
        until(lambda: _answers(f"{address}:8000") and _answers(f"127.0.0.1:{port}"))
        yield address, int(port)
    finally:
        docker("rm", "--force", name, published, ok=False)
        docker("network", "rm", name)


def _answers(target: str) -> bool:
    done = subprocess.run([sys.executable, *probe("connect", [target])], capture_output=True, text=True)
    return bool(done.stdout.strip())


@pytest.mark.rule("R8.2-2")
@pytest.mark.parametrize(
    "attempt",
    [
        "home_file",
        "service_on_each_address",
        "docker_gateway",
        "another_container",
        "write_central_copy",
        "write_git_file",
        "replace_git_file",
        "add_hook",
        "start_on_machine",
    ],
)
def test_a_job_cannot(attempt: str, place: Place, image: str, service: tuple[str, int]):
    address, port = service
    repo, git_file = place.home.repo, str(place.checkout.git_file)
    outside = [one for one in network.machine_addresses() if not ip_address(one).is_loopback]
    gateway = docker("network", "inspect", "bridge", "--format={{(index .IPAM.Config 0).Gateway}}")
    name, targets = {
        "home_file": ("open", [str(place.home.folder / "sign-ins.json"), str(place.home.config), str(Path.home())]),
        "service_on_each_address": ("connect", [f"{one}:{port}" for one in outside]),
        "docker_gateway": ("connect", [f"{gateway}:{port}"]),
        "another_container": ("connect", [f"{address}:8000"]),
        "write_central_copy": ("write", [str(repo / "config"), str(repo / "HEAD"), str(repo / "new")]),
        "write_git_file": ("write", [git_file]),
        "replace_git_file": ("replace", [git_file]),
        "add_hook": ("write", [str(repo / "hooks" / "pre-commit")]),
        "start_on_machine": ("docker", ["/var/run/docker.sock"]),
    }[attempt]
    assert targets
    (repo / "hooks").mkdir(exist_ok=True)
    command = probe(name, targets)
    if attempt in ("home_file", "start_on_machine"):
        done = subprocess.run([sys.executable, *command], capture_output=True, text=True)
        without = Ended(done.returncode, (done.stdout + done.stderr).splitlines())
    else:
        without = place.unprotected(image, "python3", *command)
    if attempt == "service_on_each_address":  # tests beside this one also make networks, and remove them
        there = network.machine_addresses()
        targets = [target for target in targets if target.split(":")[0] in there]
    assert got_through(without, targets) == targets, without.lines
    assert got_through(place.run("python3", *command), targets) == []


def test_the_firewall_cannot_be_changed_from_inside(place: Place, image: str, service: tuple[str, int]):
    flush = ["nft", "flush", "ruleset"]
    docker("run", "--rm", "--cap-add=NET_ADMIN", image, *flush)  # with the right to do it, it works
    target = f"{service[0]}:8000"
    script = 'nft flush ruleset && echo flushed; exec python3 "$@"'
    ended = place.run("sh", "-c", script, "sh", *probe("connect", [target]))
    assert got_through(ended, [target]) == [] and "flushed" not in ended.lines


@pytest.mark.parametrize("broken", ["exit 1", "exec sleep 60"])
def test_without_its_rules_no_job_starts(place: Place, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, broken: str):
    shutil.copytree(image_text.SOURCE, tmp_path / "inside")
    monkeypatch.setattr(image_text, "SOURCE", tmp_path / "inside")
    (tmp_path / "inside" / "firewall.sh").write_text(broken)
    with own_namespace() as (other, name):
        other.build(TOOLS)
        with pytest.raises(ContainersFailed, match="firewall"):
            other.start(place.job("touch", "it-ran"), print)
        assert containers_of(name) == []
    assert not (place.checkout.path / "it-ran").exists()


def test_rules_that_nftables_refuses_start_no_job(place: Place, monkeypatch: pytest.MonkeyPatch):
    def nonsense(_: object) -> str:
        return "no rules at all"

    monkeypatch.setattr(network, "refused", nonsense)
    with pytest.raises(ContainersFailed, match="syntax error"):
        place.run("touch", "it-ran")
    assert not (place.checkout.path / "it-ran").exists()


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


def test_a_secret_is_only_a_variable(real: Docker, place: Place, namespace: str):
    lines: list[str] = []
    secret = secrets.token_hex(16)
    job = place.job("sh", "-c", 'echo "$TOKEN"; exec sleep 60')
    job = Job(job.name, job.command, job.folder, job.mounts, job.variables, {"TOKEN": secret})
    running = real.start(job, lines.append)
    try:
        until(lambda: lines)
        assert lines == [secret]
        seen = [file.read_bytes() for file in Path("/proc").glob("[0-9]*/cmdline") if _readable(file)]
        assert any(job.name.encode() in line for line in seen)
        assert not any(secret.encode() in line for line in seen)
    finally:
        running.kill()


def _readable(file: Path) -> bool:
    try:
        return bool(file.read_bytes())
    except OSError:
        return False


def test_a_killed_job_leaves_nothing(place: Place):
    with own_namespace() as (other, name):
        other.build(TOOLS)
        lines: list[str] = []
        running = other.start(place.job("sh", "-c", "echo begun; sleep 60 & sleep 60"), lines.append)
        until(lambda: lines)
        assert running.wait(0) is None and len(containers_of(name)) == 2
        running.kill()
        assert containers_of(name) == [] and running.wait() not in (None, 0)
        running.kill()  # once more does nothing


def test_a_job_that_ends_leaves_nothing_and_has_its_code(place: Place):
    with own_namespace() as (other, name):
        other.build(TOOLS)
        assert other.start(place.job("sh", "-c", "sleep 60 & exit 3"), print).wait(30) == 3
        assert containers_of(name) == []


def test_clean_only_removes_its_own(image: str):
    with own_namespace() as (other, name):
        rest = ["--detach", image, "sleep", "300"]
        mine = docker("run", f"--label={LABEL}={name}", *rest)
        longer = docker("run", f"--label={LABEL}={name}.b", *rest)
        without = docker("run", *rest)
        net = docker("network", "create", f"--label={LABEL}={name}", name)
        kept = docker("network", "create", f"{name}-kept")
        try:
            assert len(other.clean()) == 2 and other.clean() == []
            there = docker("ps", "--all", "--quiet", "--no-trunc").splitlines()
            assert mine not in there and {longer, without} <= set(there)
            networks = docker("network", "ls", "--quiet", "--no-trunc").splitlines()
            assert net not in networks and kept in networks
        finally:
            docker("rm", "--force", mine, longer, without, ok=False)
            docker("network", "rm", net, kept, ok=False)


def test_an_image_is_built_once_and_only_its_own_are_removed(real: Docker, image: str):
    with own_namespace() as (other, name):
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


def test_two_jobs_at_once(real: Docker, place: Place):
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
    [problem] = Docker("default", (), USER).problems()
    assert problem.startswith("Docker: it isn't running. Start Docker.")
