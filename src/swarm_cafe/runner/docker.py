"""Containers with Docker, through its command-line program.

An agent has one container for its whole life, see `Docker.begin`. Its jobs are started in it with `docker exec`.
"""

import csv
import io
import json
import os
import posixpath
import subprocess
import tempfile
import threading
from collections.abc import Callable, Mapping
from pathlib import Path

from swarm_cafe.home import remove_folder
from swarm_cafe.inside.end import MARK
from swarm_cafe.runner import image
from swarm_cafe.runner.containers import (
    OWN,
    BuildFailed,
    ContainersFailed,
    Identity,
    Job,
    Mount,
    Process,
    create_own,
    empty_own,
)
from swarm_cafe.settings import Tools

LABEL = "cafe.swarm.namespace"
ANSWER = 60.0  # seconds until Docker has to have done something small
SHOWN = 40  # lines of a failed build

_TARGETS = (image.LIVES, image.HOME, "/tmp", "/var/tmp")  # of the folders `OWN`, in their order
_SAFE = ["--cap-drop=ALL", "--security-opt=no-new-privileges", "--pull=never"]


class Docker:
    def __init__(self, namespace: str, user: tuple[int, int]):
        self._namespace = namespace
        self._user = user
        self._label = f"{LABEL}={namespace}"
        self._image: str | None = None
        self._volumes: list[Path] = []  # where the image wants a volume, which can be written too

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
        try:
            self._volumes = _volumes(name)
        except ContainersFailed as failed:
            raise BuildFailed(str(failed)) from None
        self._image = name

    def begin(self, name: str, folder: Path, mounts: tuple[Mount, ...]) -> DockerContainer:
        if self._image is None:
            raise ContainersFailed("the image isn't built yet")
        user, group = self._user
        taken = {*map(Path, _TARGETS), *(mount.target or mount.source for mount in mounts)}
        volumes = {f"volume-{number}": place for number, place in enumerate(self._volumes) if place not in taken}
        targets = {**dict(zip(OWN, map(Path, _TARGETS), strict=True)), **volumes}
        own = [Mount(folder / name, writable=True, target=target) for name, target in targets.items()]
        inner = _inside_of(own, mounts)
        there = DockerContainer(f"swarm-cafe-{self._namespace}-{name}", folder)
        try:
            there.kept = create_own(folder, inner, list(targets))
            _docker(
                "run",
                "--detach",
                f"--name={there.name}",
                f"--label={self._label}",
                *_SAFE,
                "--read-only",
                "--log-driver=none",
                f"--user={user}:{group}",
                f"--env=HOME={image.HOME}",
                *(f"--mount={_mount(mount)}" for mount in (*own, *mounts)),
                self._image,
                *_program("live.py"),
            )
        except OSError as error:
            there.stop()
            raise ContainersFailed(f"the folders of a container couldn't be made: {error}") from None
        except BaseException:
            there.stop()
            raise
        return there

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


def _volumes(image_name: str) -> list[Path]:
    """Such as those of an image for a database. Docker would keep what is written there."""
    found: dict[str, object] | None = json.loads(
        _docker("image", "inspect", "--format={{json .Config.Volumes}}", image_name)
    )
    return sorted({Path(posixpath.normpath(place)) for place in found or {}})


def _inside_of(own: list[Mount], mounts: tuple[Mount, ...]) -> list[Mount]:
    """Those that are inside one of its own folders, with their places on the machine.

    Such as the worktrees of a swarm whose folder is somewhere in /tmp.
    """
    found: list[Mount] = []
    for mount in (*own, *mounts):
        target = mount.target or mount.source
        around = [
            (one.target, one.source)
            for one in own
            if one.target is not None and target != one.target and target.is_relative_to(one.target)
        ]
        if around:
            place, source = max(around, key=lambda one: len(one[0].parts))  # the others are hidden there
            found.append(Mount(mount.source, mount.writable, source / target.relative_to(place)))
    return found


class DockerContainer:
    def __init__(self, name: str, folder: Path):
        self.name = name
        self.folder = folder / OWN[0]
        self._all = folder
        self.kept: Mapping[Path, Identity] = {}  # where something is mounted inside of its own folders
        self._clearing = threading.Lock()  # else one would end the program that clears for the other

    def run(self, job: Job, on_line: Callable[[str], None]) -> Process:
        def end() -> None:
            try:
                _docker("exec", self.name, *_program("end.py"), job.name)
            except ContainersFailed:
                pass  # the container is gone, and the job with it. Whatever else it was, `clear` finds it

        return Process(
            [
                "docker",
                "exec",
                f"--workdir={job.folder}",
                *(f"--env={variable}={value}" for variable, value in job.variables.items()),
                *(f"--env={variable}" for variable in job.secrets),  # only the name, as everyone can see a command line
                f"--env={MARK}={job.name}",
                self.name,
                *job.command,
            ],
            on_line,
            end,
            variables={**os.environ, **job.secrets},
        )

    def clear(self) -> None:
        with self._clearing:
            _docker("exec", self.name, *_program("end.py"))
            empty_own(self._all, self.kept)

    def is_there(self) -> bool:
        try:
            return _docker("container", "inspect", "--format={{.State.Running}}", self.name) == "true"
        except ContainersFailed:
            return False

    def stop(self) -> None:
        """What can't be removed now is removed at the next start."""
        try:
            _docker("rm", "--force", "--volumes", self.name)
        except ContainersFailed:
            pass
        try:
            remove_folder(self._all)
        except OSError:
            pass


def _program(name: str) -> tuple[str, ...]:
    """One of the swarm's own. With `-I`, nothing that a job left in its home is loaded into it."""
    return (image.PYTHON, "-I", f"{image.INSIDE}/{name}")


def _mount(mount: Mount) -> str:
    """Docker reads this as a line of CSV, so a path can have a comma in it."""
    parts = ["type=bind", f"source={mount.source}", f"target={mount.target or mount.source}"]
    line = io.StringIO()
    csv.writer(line, lineterminator="").writerow(parts if mount.writable else [*parts, "readonly"])
    return line.getvalue()


def _docker(*arguments: str) -> str:
    """What it printed."""
    try:
        done = subprocess.run(
            ["docker", *arguments],
            stdin=subprocess.DEVNULL,
            capture_output=True,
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
        said = done.stderr.strip()
        if "permission denied" in said and "docker.sock" in said:
            raise ContainersFailed(
                "you aren't allowed to use it. Add your user to the group `docker`, and sign in again"
            )
        if "Cannot connect to the Docker daemon" in said or "failed to connect to the docker API" in said:
            raise ContainersFailed(f"it isn't running. Start Docker. It said: {said}")
        raise ContainersFailed(said or f"`docker {arguments[0]}` ended with exit code {done.returncode}")
    return done.stdout.strip()
