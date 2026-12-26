from pathlib import Path

import pytest

from checks import stamp


@pytest.fixture(autouse=True)
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(stamp, "FOLDER", tmp_path / "stamps")
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.txt").write_text("a")
    (tmp_path / "in" / "b.txt").write_text("b")
    return tmp_path / "in"


def test_nothing_is_fresh_before_it_passed(folder: Path):
    assert not stamp.fresh("part", [folder / "a.txt"])


def test_unchanged_inputs_are_fresh(folder: Path):
    stamp.passed("part", [str(folder / "*.txt")])
    assert stamp.fresh("part", [str(folder / "*.txt")])
    assert not stamp.fresh("another", [str(folder / "*.txt")])


def test_a_changed_byte_is_not_fresh(folder: Path):
    stamp.passed("part", [folder / "a.txt", folder / "b.txt"])
    (folder / "b.txt").write_text("B")
    assert not stamp.fresh("part", [folder / "a.txt", folder / "b.txt"])


@pytest.mark.parametrize("glob", [True, False])
def test_a_removed_file_is_not_fresh(folder: Path, glob: bool):
    inputs = [str(folder / "*.txt")] if glob else [folder / "a.txt", folder / "b.txt"]
    stamp.passed("part", inputs)
    (folder / "b.txt").unlink()
    assert not stamp.fresh("part", inputs)


def test_a_new_file_is_not_fresh(folder: Path):
    stamp.passed("part", [str(folder / "*.txt")])
    (folder / "c.txt").write_text("")
    assert not stamp.fresh("part", [str(folder / "*.txt")])


def test_a_renamed_file_is_not_fresh(folder: Path):
    stamp.passed("part", [str(folder / "*.txt")])
    (folder / "b.txt").rename(folder / "c.txt")
    assert not stamp.fresh("part", [str(folder / "*.txt")])
