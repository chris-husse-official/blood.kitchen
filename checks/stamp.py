"""The contents of files as one hash, so that a change while a part runs is noticed."""

import glob
import hashlib
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def files(patterns: Iterable[str], root: Path = ROOT) -> list[str]:
    """The files that these globs name now, from the root of the repository."""
    found = {name for pattern in patterns for name in glob.glob(pattern, root_dir=root, recursive=True)}
    return sorted(name for name in found if (root / name).is_file())


def digest(patterns: Iterable[str], root: Path = ROOT) -> str:
    """A hash of the names and contents of all files."""
    whole = hashlib.sha256()
    for name in files(patterns, root):
        whole.update(f"{name}\0{hashlib.sha256((root / name).read_bytes()).hexdigest()}\n".encode())
    return whole.hexdigest()
