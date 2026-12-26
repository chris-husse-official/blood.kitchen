"""What dvc.lock remembers, with the real DVC."""

import shutil
from pathlib import Path

import pytest

from checks import records, stamp

INPUTS = {"one": ["in/*.txt"], "other": ["in/a.txt"]}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path / "here"
    (root / ".dvc").mkdir(parents=True)
    shutil.copy(stamp.ROOT / ".dvc" / "config", root / ".dvc")
    (root / "in").mkdir()
    for name in "abc":
        (root / "in" / f"{name}.txt").write_text(name)
    return root


def test_only_what_passed_is_current_and_also_in_another_checkout(root: Path):
    nothing = "it has no record yet"
    assert records.outdated(INPUTS, root) == {"one": nothing, "other": nothing}
    records.save(["one"], INPUTS, root)
    assert records.outdated(INPUTS, root) == {"other": nothing}
    records.save(["other"], INPUTS, root)
    there = root.with_name("there")
    shutil.copytree(root, there, ignore=shutil.ignore_patterns("tmp", "cache", "dvc.yaml"))  # what Git has
    assert records.outdated(INPUTS, there) == {}


def test_a_changed_new_or_removed_file_makes_a_part_outdated(root: Path):
    records.save(["one", "other"], INPUTS, root)
    (root / "in" / "b.txt").write_text("B")
    assert records.outdated(INPUTS, root) == {"one": "in/b.txt changed"}
    (root / "in" / "b.txt").write_text("b")
    (root / "in" / "d.txt").write_text("d")
    assert records.outdated(INPUTS, root) == {"one": "in/d.txt changed"}
    (root / "in" / "d.txt").unlink()
    assert records.outdated(INPUTS, root) == {}
    (root / "in" / "c.txt").unlink()
    assert records.outdated(INPUTS, root) == {"one": "files were removed"}


def test_a_lock_with_a_conflict_says_what_to_do(root: Path):
    (root / records.LOCK).write_text("<<<<<<< HEAD\nschema: '2.0'\n=======\n>>>>>>> other\n")
    with pytest.raises(records.RecordsFailed, match="take either side"):
        records.outdated(INPUTS, root)
