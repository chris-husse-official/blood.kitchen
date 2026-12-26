"""Letters to the product manager: files that a command leaves in a folder, and the swarm takes in when it runs."""

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Letter:
    id: str
    ticket: int | None
    text: str
    file: Path


def put(folder: Path, ticket: int | None, text: str, id: str) -> None:
    """All of it or nothing. It comes after every letter that is still there."""
    folder.mkdir(parents=True, exist_ok=True)
    handle, half = tempfile.mkstemp(dir=folder, prefix=".half-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump({"id": id, "ticket": ticket, "text": text}, file, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        # the file system knows when it was written. Two letters of one moment or a clock put back don't matter
        last = max((int(there.name.partition("-")[0]) for there in _files(folder)), default=0)
        time = max(os.stat(half).st_mtime_ns, last + 1)
        os.replace(half, folder / f"{time:020}-{id}.json")
    except BaseException:
        os.unlink(half)
        raise
    there = os.open(folder, os.O_DIRECTORY)
    try:
        os.fsync(there)  # else its name can be lost with the machine's power
    finally:
        os.close(there)


def read(folder: Path) -> list[Letter]:
    """In the order they were written. Whoever has saved one removes its file."""
    found: list[Letter] = []
    for file in _files(folder):
        there = json.loads(file.read_text(encoding="utf-8"))
        found.append(Letter(there["id"], there["ticket"], there["text"], file))
    return found


def _files(folder: Path) -> list[Path]:
    """Without those that are only half written."""
    return sorted(folder.glob("[0-9]*-*.json"))
