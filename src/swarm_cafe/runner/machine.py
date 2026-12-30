"""Runs a job on the machine itself, as your user: the whole suite, and what the CI agent wants to try.

All that a job starts has its mark, also what leaves its process group. So it can all be ended, by the next start too.
"""

import os
import signal
import time
from collections.abc import Callable, Mapping
from pathlib import Path

from swarm_cafe.home import Home, ProjectHome
from swarm_cafe.inside.end import kill
from swarm_cafe.providers import Provider
from swarm_cafe.runner.containers import ContainersFailed, Job, Process, Running

_MARK = "SWARM_CAFE_JOB"
_PAUSE = 0.01  # seconds until what was killed is looked for again


def environment(given: Mapping[str, str], providers: Mapping[str, Provider]) -> dict[str, str]:
    """What a project's commands get of the swarm's own environment: no sign-in, and not its Python environment."""
    without = {"VIRTUAL_ENV", *(provider.secret_variable for provider in providers.values())}
    return {name: value for name, value in given.items() if name not in without}


class Machine:
    def __init__(self, folder: str, base: Mapping[str, str]):
        """`folder`: whose jobs these are. `base`: the environment of every job, see `environment`."""
        self._folder = folder
        self._base = base

    def start(self, job: Job, on_line: Callable[[str], None]) -> Running:
        """Like `Container.run`, but it sees the whole machine."""
        assert not job.secrets, "a sign-in is never in the environment of a command on the machine"
        mark = f"{self._folder}/{job.name}"
        started: list[Process] = []

        def end() -> None:
            if started:  # else it ended before this was told about it, and has no other group
                _kill_group(started[0].pid)
            self._end(lambda one: one == mark)

        try:
            variables = {**self._base, **job.variables, _MARK: mark}
            process = Process(list(job.command), on_line, end, variables=variables, folder=job.folder)
        except OSError as error:
            raise ContainersFailed(f"{job.name} can't be started on this machine: {error}") from None
        started.append(process)
        return process

    def clean(self) -> list[str]:
        """Ends every job of this folder and of those in it, and says which there were."""
        mine = f"{self._folder}/"
        return sorted(name.removeprefix(mine) for name in self._end(lambda one: one.startswith(mine)))

    def _end(self, which: Callable[[str], bool]) -> set[str]:
        """Until none is left, since one that is just being started is only found the next time."""
        ended: set[str] = set()
        while there := {process: mark for process, mark in _marked().items() if which(mark)}:
            ended.update(there.values())
            kill(there)
            time.sleep(_PAUSE)
        return ended


def machine_of(home: Home | ProjectHome, base: Mapping[str, str]) -> Machine:
    """Its folder is what tells it from one with the same name somewhere else, such as in a test. What a namespace
    cleans is that of all its projects, since their folders are in its own."""
    return Machine(str(home.folder.absolute()), base)


def _marked() -> dict[int, str]:
    """The marks of all processes of this user that have one, by their numbers."""
    found: dict[int, str] = {}
    begins = f"{_MARK}=".encode()
    for folder in Path("/proc").glob("[0-9]*"):
        try:
            variables = (folder / "environ").read_bytes().split(b"\0")
        except OSError:
            continue  # it has ended, or it's somebody else's
        mark = next((one for one in variables if one.startswith(begins)), None)
        if mark is not None:
            found[int(folder.name)] = os.fsdecode(mark.removeprefix(begins))
    return found


def _kill_group(group: int) -> None:
    for sent in (signal.SIGSTOP, signal.SIGKILL):  # as `kill` does it
        try:
            os.killpg(group, sent)
        except ProcessLookupError:
            pass
