"""Every story has a committed picture that shows exactly what the story shows."""

import hashlib
import json
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from website import npm, pictures
from website.pictures import Result

NONE = Result([], [], [])
# the stories that show the accent colour
ACCENT = {
    "button--main": "its background",
    "button--main-disabled": "its background, at less than half the strength",
    "progress--half-done": "the bar",
    "progress--all-done": "the bar",
    "closed-comments--closed": "the line beside what was done",
    "closed-comments--reopened": "the line beside what was done",
    "screen-list--first-round": "the bar",
    "screen-view--open-group": "Approve",
    "screen-view--since-your-comment": "Approve",
    "review-page--open-round": "Approve, Done and the bar",
    "review-page--unexpected": "Approve, Done and the bar",
    "review-page--new": "Approve, Done and the bar",
    "review-page--removed": "Approve, Done and the bar",
    "review-page--what-differs": "Approve, Done and the bar",
    "review-page--saving-failed": "Comment, Done, the bar and the border of the field",
    "review-page--everything-answered": "Comment, Done and the bar",
    "review-page--second-round": "Approve and Done",
}


@dataclass
class Copy:
    """A copy of web/, whose Storybook is the real one until a source changes."""

    web: Path
    storybook: Path

    @property
    def pictures(self) -> Path:
        return self.web / "pictures"

    def check(self) -> Result:
        return pictures.check(self.storybook, self.pictures, into=self.web.parent / "different", workers=2)

    def update(self) -> Result:
        return pictures.update(self.storybook, self.pictures, workers=2)


@pytest.fixture
def copy(tmp_path: Path) -> Copy:
    storybook = npm.storybook()
    web = tmp_path / "web"
    shutil.copytree(npm.WEB, web, ignore=shutil.ignore_patterns("node_modules"))
    (web / "node_modules").symlink_to(npm.WEB / "node_modules")
    return Copy(web, storybook)


def hashes(folder: Path) -> dict[str, str]:
    return {file.name: hashlib.sha256(file.read_bytes()).hexdigest() for file in folder.iterdir()}


def compress_again(picture: Path) -> None:
    """Writes the same pixels as another file."""
    script = """
        const { PNG } = require('pngjs'), fs = require('fs'), file = process.argv[1]
        fs.writeFileSync(file, PNG.sync.write(PNG.sync.read(fs.readFileSync(file)), { deflateLevel: 1 }))
    """
    subprocess.run(["node", "-e", script, str(picture)], cwd=npm.WEB, check=True)


@pytest.mark.slow
def test_a_colour_changed_by_too_little_to_see_changes_exactly_the_stories_that_use_it(copy: Copy, tmp_path: Path):
    theme = copy.web / "src/theme.css"
    before = theme.read_text()
    assert before.count("--accent: #2d9f6f") == 1
    theme.write_text(before.replace("--accent: #2d9f6f", "--accent: #2d9f70"))
    copy.storybook = npm.storybook(copy.web, tmp_path / "storybook-of-a-copy")
    assert copy.check() == Result(sorted(ACCENT), [], [])
    assert {file.stem for file in (tmp_path / "different").iterdir()} == set(ACCENT)


@pytest.mark.slow
def test_missing_and_left_over_pictures_are_named(copy: Copy):
    (copy.pictures / "button--main.png").unlink()
    shutil.copy(copy.pictures / "button--plain.png", copy.pictures / "gone--story.png")
    wrong = Result([], ["button--main"], ["gone--story"])
    assert copy.check() == wrong
    assert copy.update() == wrong
    assert copy.check() == NONE


@pytest.mark.slow
def test_checking_writes_nothing_into_the_pictures(copy: Copy):
    shutil.copy(copy.pictures / "button--plain.png", copy.pictures / "button--main.png")
    before = hashes(copy.pictures)
    assert copy.check().different == ["button--main"]
    assert hashes(copy.pictures) == before


@pytest.mark.slow
def test_updating_leaves_pictures_with_the_same_pixels_alone(copy: Copy):
    original = hashes(copy.pictures)
    compress_again(copy.pictures / "button--main.png")
    shutil.copy(copy.pictures / "button--main.png", copy.pictures / "button--plain.png")
    before = hashes(copy.pictures)
    assert before["button--main.png"] != original["button--main.png"]
    assert copy.update() == Result(["button--plain"], [], [])
    assert hashes(copy.pictures) == before | {"button--plain.png": original["button--plain.png"]}


@pytest.mark.slow
def test_drawing_ten_times_gives_the_same_pictures(copy: Copy):
    for _ in range(10):
        assert copy.check() == NONE


BROKEN = """
import { Button } from './Button'
export default { title: 'Button', component: Button }
export const Throws = { render: () => { throw new Error('it throws') } }
export const PlayFails = { args: { children: 'Done' }, play: async () => { throw new Error('its play fails') } }
"""


@pytest.mark.slow
def test_a_broken_story_is_never_taken_for_a_picture(copy: Copy, tmp_path: Path, capfd: pytest.CaptureFixture[str]):
    (copy.web / "src/parts/Button.stories.tsx").write_text(BROKEN)
    copy.storybook = npm.storybook(copy.web, tmp_path / "storybook-of-a-copy")
    before = hashes(copy.pictures)
    with pytest.raises(pictures.PicturesFailed, match="couldn't be drawn"):
        copy.update()
    assert hashes(copy.pictures) == before
    shown = capfd.readouterr().out
    assert "button--throws can't be shown: it throws" in shown
    assert "button--play-fails can't be shown: its play fails" in shown


@pytest.fixture
def drawn(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[[dict[str, bytes]], tuple[Path, Path]]:
    """A Storybook with two stories, and a stand-in for the browser that draws what it's told."""
    storybook, committed = tmp_path / "storybook", tmp_path / "pictures"
    storybook.mkdir()
    committed.mkdir()
    stories = {name: {"id": name, "type": "story"} for name in ("a--one", "a--two")}
    entries = stories | {"a--docs": {"id": "a--docs", "type": "docs"}}
    (storybook / "index.json").write_text(json.dumps({"entries": entries}))

    def draws(changed: dict[str, bytes]) -> tuple[Path, Path]:
        def draw(storybook: Path, committed: Path, into: Path, workers: int) -> None:
            for story, content in changed.items():
                (into / f"{story}.png").write_bytes(content)

        monkeypatch.setattr(pictures, "draw", draw)
        return storybook, committed

    return draws


def test_what_was_drawn_is_sorted_into_different_missing_and_left_over(
    drawn: Callable[[dict[str, bytes]], tuple[Path, Path]], tmp_path: Path
):
    storybook, committed = drawn({"a--one": b"new", "a--two": b"new"})
    (committed / "a--one.png").write_bytes(b"old")
    (committed / "gone--story.png").write_bytes(b"old")
    wrong = Result(["a--one"], ["a--two"], ["gone--story"])
    into = tmp_path / "different"
    into.mkdir()
    (into / "from-an-earlier-run.png").touch()
    assert pictures.check(storybook, committed, into=into) == wrong
    assert {file.name for file in into.iterdir()} == {"a--one.png", "a--two.png"}
    assert (committed / "a--one.png").read_bytes() == b"old"
    assert pictures.update(storybook, committed) == wrong
    assert {file.name: file.read_bytes() for file in committed.iterdir()} == {
        "a--one.png": b"new",
        "a--two.png": b"new",
    }


def test_pictures_that_git_lfs_has_not_fetched_are_no_different_pictures(
    drawn: Callable[[dict[str, bytes]], tuple[Path, Path]], tmp_path: Path
):
    storybook, committed = drawn({})
    (committed / "a--one.png").write_bytes(b"version https://git-lfs.github.com/spec/v1\noid sha256:00\nsize 1\n")
    with pytest.raises(pictures.PicturesFailed, match="git lfs pull"):
        pictures.check(storybook, committed, into=tmp_path / "different")


def test_the_message_names_the_stories_and_what_to_run():
    text = pictures.message(Result(["a--one"], ["a--two"], ["gone--story"]))
    for story in ("a--one", "a--two", "gone--story"):
        assert story in text
    assert text.endswith("If that's intended, run: just pictures")
