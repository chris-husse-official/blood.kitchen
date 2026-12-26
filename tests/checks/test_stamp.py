from pathlib import Path

import pytest

from checks import stamp

ALL = ["in/*.txt"]


@pytest.fixture(autouse=True)
def root(tmp_path: Path) -> Path:
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.txt").write_text("a")
    (tmp_path / "in" / "b.txt").write_text("b")
    return tmp_path


def test_the_files_are_named_from_the_root_once_and_without_folders(root: Path):
    (root / "in" / "folder.txt").mkdir()
    assert stamp.files(["in/*", "in/a.txt"], root) == ["in/a.txt", "in/b.txt"]


def test_the_same_files_elsewhere_have_the_same_hash(root: Path):
    before = stamp.digest(ALL, root)
    assert stamp.digest(ALL, root.rename(root.with_name("elsewhere"))) == before


def test_a_changed_removed_new_or_renamed_file_is_another_hash(root: Path):
    seen = {stamp.digest(ALL, root)}
    (root / "in" / "b.txt").write_text("B")
    seen.add(stamp.digest(ALL, root))
    (root / "in" / "b.txt").rename(root / "in" / "c.txt")
    seen.add(stamp.digest(ALL, root))
    (root / "in" / "d.txt").write_text("")
    seen.add(stamp.digest(ALL, root))
    (root / "in" / "c.txt").unlink()
    seen.add(stamp.digest(ALL, root))
    assert len(seen) == 5
