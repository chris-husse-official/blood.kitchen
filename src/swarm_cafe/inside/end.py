"""Ends processes in a container that stays: end.py [<job>]

With a job, it ends everything that this job started. Without one, it ends everything but the container's first process,
and removes what is only in memory: files, and the shared memory, semaphores and message queues of System V. It returns
when nothing of it is left. What is mounted stays.
"""

import ctypes
import os
import re
import shutil
import signal
import sys
import time
from collections.abc import Callable, Iterable

MARK = "SWARM_JOB"  # the variable that all processes of a job have
FIRST = "live.py"
IN_MEMORY = ("/dev/shm", "/dev/mqueue")  # Docker lets everyone write there, also when the system is read-only
SHARED = ("shm", "sem", "msg")  # what System V has, as /proc/sysvipc names it
IPC_RMID = 0  # removes one of them
_ESCAPED = re.compile(r"\\([0-7]{3})")  # a space, a tab, a line break or a backslash in the path of a mount
PAUSE = 0.01  # seconds until what was killed is looked for again


def main(arguments: list[str]) -> int:
    if arguments:
        mark = os.fsencode(f"{MARK}={arguments[0]}")
        _end(lambda process: mark in _read(process, "environ"))
        return 0
    if not any(os.path.basename(word) == FIRST.encode() for word in _read(1, "cmdline")):
        sys.exit("All processes are ended only in a container")  # on a machine, these would be all of its user
    spared = _with_ancestors(os.getpid()) | {1}
    _end(lambda process: process not in spared)
    mounted = _mounted()
    for folder in IN_MEMORY:
        _empty(folder, mounted)
    _remove_shared()
    if left := [f"{kind} {number}" for kind in SHARED for number in _shared(kind)]:
        sys.exit(f"These couldn't be removed: {', '.join(left)}")
    return 0


def _end(which: Callable[[int], bool]) -> None:
    """Until none is left, since one that is just being started is only found the next time."""
    while there := [int(name) for name in os.listdir("/proc") if name.isdigit() and which(int(name))]:
        kill(there)
        time.sleep(PAUSE)


def kill(processes: Iterable[int]) -> None:
    """All are halted first. Else one could still see that another is gone, and report that as its result."""
    processes = list(processes)
    for sent in (signal.SIGSTOP, signal.SIGKILL):
        for process in processes:
            try:
                os.kill(process, sent)
            except ProcessLookupError:
                pass


def _with_ancestors(process: int) -> set[int]:
    """One that Docker started has the parent 0, which isn't in the container."""
    found: set[int] = set()
    while process:
        found.add(process)
        with open(f"/proc/{process}/stat", "rb") as file:
            process = int(file.read().rpartition(b")")[2].split()[1])  # a name can have any character in it
    return found


def _read(process: int, name: str) -> list[bytes]:
    try:
        with open(f"/proc/{process}/{name}", "rb") as file:
            return file.read().split(b"\0")
    except OSError:
        return []  # it has ended


def _empty(folder: str, mounted: list[str]) -> None:
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if path in mounted:
            continue  # these are files of the project
        if any(one.startswith(f"{path}/") for one in mounted):
            _empty(path, mounted)
        elif os.path.isdir(path) and not os.path.islink(path):
            _remove(path)
        else:
            os.unlink(path)


def _remove(folder: str) -> None:
    os.chmod(folder, 0o700)  # else nothing in it can be removed
    for path, folders, _ in os.walk(folder):
        for name in folders:
            inner = os.path.join(path, name)
            if not os.path.islink(inner):
                os.chmod(inner, 0o700)
    shutil.rmtree(folder)


def _remove_shared() -> None:
    """Without processes nobody uses them any more, but they would stay as long as the container."""
    library = ctypes.CDLL(None)
    for number in _shared("shm"):
        library.shmctl(number, IPC_RMID, None)
    for number in _shared("sem"):
        library.semctl(number, 0, IPC_RMID)
    for number in _shared("msg"):
        library.msgctl(number, IPC_RMID, None)


def _shared(kind: str) -> list[int]:
    """The numbers of all that are there."""
    try:
        with open(f"/proc/sysvipc/{kind}", encoding="ascii") as file:
            return [int(line.split()[1]) for line in list(file)[1:]]  # the first line has the names of the columns
    except FileNotFoundError:
        return []  # this system has none of them


def _mounted() -> list[str]:
    with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as file:
        return [_ESCAPED.sub(lambda found: chr(int(found[1], 8)), line.split(" ")[4]) for line in file]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
