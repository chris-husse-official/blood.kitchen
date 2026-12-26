"""Remembers the contents a check last passed with, so it's skipped while nothing it reads has changed."""

import glob
import hashlib
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / ".cache/checks/stamps"


def fresh(name: str, inputs: Iterable[Path | str]) -> bool:
    """Whether `name` passed with exactly these contents. A string is a glob, from the root of the repository."""
    stamp = FOLDER / name
    return stamp.exists() and stamp.read_text() == digest(inputs)


def passed(name: str, inputs: Iterable[Path | str]) -> None:
    save(name, digest(inputs))


def save(name: str, contents: str) -> None:
    """Saves a digest that was taken before the check ran."""
    FOLDER.mkdir(parents=True, exist_ok=True)
    (FOLDER / name).write_text(contents)


def digest(inputs: Iterable[Path | str]) -> str:
    """A hash of the names and contents of all files. A file that is named but missing counts as such."""
    files: set[Path] = set()
    for item in inputs:
        if isinstance(item, Path):
            files.add(ROOT / item)
        else:
            files.update(ROOT / found for found in glob.glob(item, root_dir=ROOT, recursive=True))
    whole = hashlib.sha256()
    for file in sorted(files):
        if file.is_dir():
            continue
        contents = hashlib.sha256(file.read_bytes()).hexdigest() if file.exists() else "missing"
        whole.update(f"{file}\0{contents}\n".encode())
    return whole.hexdigest()
