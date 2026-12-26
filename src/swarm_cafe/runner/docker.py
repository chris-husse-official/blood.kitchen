"""Containers with Docker, through its command-line program.

A job has two containers. The first one owns the network: it sets the firewall and is the only one that could change it.
The second one joins that network when the rules are set, and runs the job without any rights.
"""

import csv
import io
import os
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

from swarm_cafe.runner import image, network
from swarm_cafe.runner.containers import BuildFailed, ContainersFailed, Job, Mount, Process
from swarm_cafe.settings import Tools

LABEL = "cafe.swarm.namespace"
READY = 10.0  # seconds until the firewall has to be set
ANSWER = 60.0  # seconds until Docker has to have done something small
SHOWN = 40  # lines of a failed build

_SAFE = ["--cap-drop=ALL", "--security-opt=no-new-privileges", "--pull=never"]


class Docker:
    def __init__(self, namespace: str, name_servers: tuple[str, ...], user: tuple[int, int]):
        self._namespace = namespace
        self._name_servers = name_servers
        self._user = user
        self._label = f"{LABEL}={namespace}"
        self._image: str | None = None

    def problems(self) -> list[str]:
        try:
            _docker("version", "--format={{.Server.Version}}")
        except ContainersFailed as failed:
            return [f"Docker: {failed}"]
        return []

    def build(self, tools: Tools) -> None:
        name = image.name(self._namespace, tools)
        try:
            there = _docker("image", "ls", "--quiet", name)
        except ContainersFailed as failed:
            raise BuildFailed(str(failed)) from None
        if not there:
            with tempfile.TemporaryDirectory(prefix="swarm-cafe-") as folder:
                image.write(Path(folder), tools)
                command = ["docker", "build", "--progress=plain", f"--tag={name}", f"--label={self._label}", folder]
                done = subprocess.run(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    encoding="utf-8",
                    errors="replace",
                    process_group=0,
                )
            if done.returncode != 0:
                raise BuildFailed("\n".join(done.stdout.splitlines()[-SHOWN:]))
        self._image = name

    def start(self, job: Job, on_line: Callable[[str], None]) -> Process:
        if self._image is None:
            raise ContainersFailed("the image isn't built yet")
        name = f"swarm-cafe-{self._namespace}-{job.name}"
        owner = f"{name}-network"
        removing = threading.Lock()

        def remove() -> None:
            """What Docker can't remove now is removed by `clean` at the next start."""
            with removing:
                for one in (name, owner):
                    try:
                        _docker("rm", "--force", "--volumes", one)
                    except ContainersFailed:
                        pass

        try:
            self._own_network(owner, self._image)
            return Process(
                ["docker", "run", *self._options(name, owner, job), self._image, *job.command],
                on_line,
                remove,
                variables={**os.environ, **job.secrets},
            )
        except BaseException:
            remove()
            raise

    def clean(self) -> list[str]:
        removed: list[str] = []
        for listing, removal in (
            (("ps", "--all", "--format={{.Names}}"), ("rm", "--force", "--volumes")),
            (("network", "ls", "--format={{.Name}}"), ("network", "rm")),
        ):
            names = _docker(*listing, f"--filter=label={self._label}").splitlines()
            if names:
                _docker(*removal, *names)
            removed += names
        return removed

    def remove_images(self) -> list[str]:
        listing = ("image", "ls", "--format={{.Repository}}:{{.Tag}}", f"--filter=label={self._label}")
        names = _docker(*listing).splitlines()
        if names:
            _docker("image", "rm", "--force", *names)
        return names

    def _own_network(self, owner: str, image_name: str) -> None:
        """Returns when its rules are set."""
        rules = network.refused(network.machine_addresses())
        _docker(
            "run",
            "--detach",
            f"--name={owner}",
            f"--label={self._label}",
            *_SAFE,
            "--cap-add=NET_ADMIN",
            "--user=0:0",
            *(f"--dns={server}" for server in self._name_servers),
            "--dns-search=.",
            f"--env=RULES={rules}",
            image_name,
            "sh",
            f"{image.INSIDE}/firewall.sh",
        )
        # The real time and not the clock that's passed in: it's never saved, and no moved clock may end it
        until = time.monotonic() + READY
        while True:
            try:
                _docker("exec", owner, "test", "-f", "/run/ready")
                return
            except ContainersFailed:
                running = _docker("inspect", "--format={{.State.Running}}", owner) == "true"
            if not running or time.monotonic() > until:
                said = _docker("logs", owner, together=True)
                raise ContainersFailed(f"the firewall of a container couldn't be set, so it wasn't started. {said}")
            time.sleep(0.05)

    def _options(self, name: str, owner: str, job: Job) -> list[str]:
        user, group = self._user
        return [
            f"--name={name}",
            f"--label={self._label}",
            *_SAFE,
            f"--network=container:{owner}",
            f"--user={user}:{group}",
            "--init",
            "--sig-proxy=false",  # what happens to this program isn't meant for the container
            "--log-driver=none",  # the swarm keeps the output itself
            f"--workdir={job.folder}",
            f"--env=HOME={image.HOME}",
            *(f"--mount={_mount(mount)}" for mount in job.mounts),
            *(f"--env={variable}={value}" for variable, value in job.variables.items()),
            *(f"--env={variable}" for variable in job.secrets),  # only the name, as everyone can see a command line
        ]


def _mount(mount: Mount) -> str:
    """Docker reads this as a line of CSV, so a path can have a comma in it."""
    parts = ["type=bind", f"source={mount.source}", f"target={mount.target or mount.source}"]
    line = io.StringIO()
    csv.writer(line, lineterminator="").writerow(parts if mount.writable else [*parts, "readonly"])
    return line.getvalue()


def _docker(*arguments: str, together: bool = False) -> str:
    """What it printed. `together`: also its errors."""
    try:
        done = subprocess.run(
            ["docker", *arguments],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if together else subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            timeout=ANSWER,
            process_group=0,
        )
    except FileNotFoundError:
        raise ContainersFailed("the program `docker` isn't there. Install Docker") from None
    except subprocess.TimeoutExpired:
        raise ContainersFailed(f"it didn't answer for {ANSWER:.0f} seconds. Restart Docker") from None
    if done.returncode != 0:
        said = (done.stdout if together else done.stderr).strip()
        if "permission denied" in said and "docker.sock" in said:
            raise ContainersFailed(
                "you aren't allowed to use it. Add your user to the group `docker`, and sign in again"
            )
        if "Cannot connect to the Docker daemon" in said or "failed to connect to the docker API" in said:
            raise ContainersFailed(f"it isn't running. Start Docker. It said: {said}")
        raise ContainersFailed(said or f"`docker {arguments[0]}` ended with exit code {done.returncode}")
    return done.stdout.strip()
