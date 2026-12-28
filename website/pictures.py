"""Draws every story and compares it with its committed picture, web/pictures/<story id>.png."""

import hashlib
import json
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from website import browser, npm

PICTURES = npm.WEB / "pictures"
DIFFERENT = npm.CACHE / "different"  # what the stories look like now whose picture is different or missing
POINTER = b"version https://git-lfs"  # what a picture starts with that Git LFS hasn't fetched


class PicturesFailed(Exception):
    pass


@dataclass(frozen=True)
class Result:
    different: list[str]
    missing: list[str]
    left_over: list[str]  # pictures without a story


def check(storybook: Path, pictures: Path, *, into: Path = DIFFERENT, workers: int = 4, times: int = 1) -> Result:
    """Compares, and leaves the pictures as they are. The new look of what is different is in `into` afterwards.

    Each story is drawn this many times, and is different when any of its drawings is.
    """
    folder = hashlib.sha256(str(into.absolute()).encode()).hexdigest()[:16]
    with npm.locked(f"draw-{folder}"):
        shutil.rmtree(into, ignore_errors=True)
        into.mkdir(parents=True)
        return _compare(storybook, pictures, into, workers, times)


def update(storybook: Path, pictures: Path, *, workers: int = 4) -> Result:
    """Brings the pictures up to date. A file whose pixels are still right stays as it is."""
    pictures.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        result = _compare(storybook, pictures, Path(folder), workers)
        for story in result.different + result.missing:
            shutil.copyfile(Path(folder) / f"{story}.png", pictures / f"{story}.png")
    for story in result.left_over:
        (pictures / f"{story}.png").unlink()
    return result


def message(result: Result) -> str:
    kinds = {
        "These stories look different from their picture": result.different,
        "These stories have no picture": result.missing,
        "These pictures have no story": result.left_over,
    }
    lines = [line for title, ids in kinds.items() if ids for line in (f"{title}:", *(f"  {story}" for story in ids))]
    return "\n".join([*lines, "If that's intended, run: just pictures"])


def _compare(storybook: Path, pictures: Path, into: Path, workers: int, times: int = 1) -> Result:
    committed = {file.stem: file for file in pictures.glob("*.png")}
    for file in committed.values():
        with file.open("rb") as content:
            if content.read(len(POINTER)) == POINTER:
                raise PicturesFailed("Git LFS hasn't fetched the pictures. Run: git lfs pull")
    entries = json.loads((storybook / "index.json").read_text())["entries"].values()
    stories = {entry["id"] for entry in entries if entry["type"] == "story"}
    draw(storybook, pictures, into, workers, times)
    changed = {file.stem for file in into.glob("*.png")}
    return Result(
        sorted(changed & committed.keys()), sorted(changed - committed.keys()), sorted(committed.keys() - stories)
    )


def draw(storybook: Path, pictures: Path, into: Path, workers: int, times: int = 1) -> None:
    """Puts a new picture into `into` for every story whose picture is missing or has other pixels in any drawing."""
    pinned = browser.ready()
    settings = {
        "STORYBOOK": str(storybook),
        "PICTURES": str(pictures),
        "DRAWN": str(into),
        "CHROMIUM": str(pinned.chromium),
        "FONTCONFIG_FILE": str(pinned.fonts),
    }
    with tempfile.TemporaryDirectory() as output:  # Playwright empties this folder first, so each run has its own
        options = ["--workers", str(workers), "--repeat-each", str(times), "--output", output]
        if npm.run("draw", *options, settings=settings) != 0:
            raise PicturesFailed("Some stories couldn't be drawn, see above")
