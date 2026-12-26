"""Waits for a slot of a gate and runs the gate in it: gate.py <allowed> <folder> <name> -- <command>…

A slot is a lock on one of the files 1.lock to <allowed>.lock in the folder. It's held until this process ends, which
also ends the container. So it's free exactly when the gate is gone.

While it waits, the swarm can ask it to step back for another one, with the file <name>.back in the folder. Only it
knows whether it has got a slot meanwhile, and then it goes on.
"""

import fcntl
import json
import os
import subprocess
import sys
import time
from typing import IO

FAILED = 10  # the command failed. Any other code but 0 means that the container broke
STEPPED_BACK = 11  # it was asked to, and the command never ran
PAUSE = 1.0  # seconds between two tries


def main(arguments: list[str]) -> int:
    allowed, folder, name, _, *command = arguments
    slot = _take(int(allowed), folder, f"{folder}/{name}.back")
    if slot is None:
        return STEPPED_BACK
    number, _lock = slot  # it stays open until the end. The command doesn't inherit it
    _say({"swarm": "slot", "number": number})
    code = subprocess.call(command)
    if code == 0:
        return 0
    print(f"{command[-1]} ended with exit code {code}", flush=True)
    return FAILED


def _take(allowed: int, folder: str, back: str) -> tuple[int, IO[bytes]] | None:
    while True:
        for number in range(1, allowed + 1):
            lock = open(f"{folder}/{number}.lock", "rb")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return number, lock
            except BlockingIOError:
                lock.close()
        _say({"swarm": "waiting"})
        if os.path.exists(back):
            return None
        time.sleep(PAUSE)


def _say(line: dict[str, object]) -> None:
    print(json.dumps(line), flush=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
