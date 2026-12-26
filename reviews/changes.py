"""Which pictures in web/pictures/ a branch changes, compared with the commit of `main` where it started.

A picture's name here is the SHA-256 of its contents, as in Git LFS. So no picture has to be there to compare.
"""

import hashlib
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

FOLDER = "web/pictures"
MAIN = "origin/main"
POINTER = re.compile(rb"version https://git-lfs\S*\n(?:.*\n)*?oid sha256:([0-9a-f]{64})\n")


class ReviewFailed(Exception):
    pass


@dataclass(frozen=True)
class Pair:
    story: str
    before: str | None  # None: it's new
    after: str | None  # None: it was removed


def changed(root: Path) -> list[Pair]:
    before, after = pictures_of_main(root), pictures_now(root)
    stories = sorted(before.keys() | after.keys())
    pairs = [Pair(story, before.get(story), after.get(story)) for story in stories]
    return [pair for pair in pairs if pair.before != pair.after]


def pictures_of_main(root: Path) -> dict[str, str]:
    """The names of the pictures by story, where the branch left `main`."""
    return {story: name_of(content) for story, content in _committed(root, _base(root)).items()}


def pictures_now(root: Path) -> dict[str, str]:
    """The names of the pictures by story, in the working tree."""
    return {file.stem: name_of(file.read_bytes()) for file in (root / FOLDER).glob("*.png")}


def name_of(content: bytes) -> str:
    """The name of a picture, also when this is only the pointer that Git LFS keeps in its place."""
    pointer = POINTER.match(content)
    return pointer[1].decode() if pointer else hashlib.sha256(content).hexdigest()


def picture(root: Path, name: str) -> bytes:
    """From Git LFS or the working tree. One that is only on the server of Git LFS is fetched."""
    store = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip()) / "lfs/objects"
    stored = store / name[:2] / name[2:4] / name
    if stored.exists():
        return stored.read_bytes()
    for file in (root / FOLDER).glob("*.png"):
        content = file.read_bytes()
        if hashlib.sha256(content).hexdigest() == name:
            return content
    for commit in (_base(root), "HEAD"):
        for content in _committed(root, commit).values():
            if name_of(content) != name:
                continue
            if POINTER.match(content):
                content = git(root, "lfs", "smudge", input=content)
            if hashlib.sha256(content).hexdigest() == name:
                return content
    raise ReviewFailed(f"There is no picture {name} here, and Git LFS has none either")


def git(root: Path, *arguments: str, input: bytes = b"") -> bytes:
    variables = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    done = subprocess.run(["git", *arguments], cwd=root, env=variables, input=input, capture_output=True)
    if done.returncode != 0:
        raise ReviewFailed(f"git {arguments[0]} failed: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def _base(root: Path) -> str:
    return git(root, "merge-base", "HEAD", MAIN).decode().strip()


def _committed(root: Path, commit: str) -> dict[str, bytes]:
    """What Git itself has for each story in this commit, which is a pointer for a picture in Git LFS."""
    listed = git(root, "ls-tree", "-z", commit, "--", f"{FOLDER}/").decode().split("\0")
    objects: dict[str, str] = {}
    for entry in listed:
        about, _, path = entry.partition("\t")
        if path.endswith(".png"):
            objects[Path(path).stem] = about.split()[2]
    if not objects:
        return {}
    answer = git(root, "cat-file", "--batch", input="".join(f"{id}\n" for id in objects.values()).encode())
    contents: dict[str, bytes] = {}
    at = 0
    for story in objects:
        start = answer.index(b"\n", at) + 1
        size = int(answer[at:start].split()[2])
        contents[story] = answer[start : start + size]
        at = start + size + 1
    return contents
