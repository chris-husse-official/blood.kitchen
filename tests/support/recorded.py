"""Databases that were recorded in the middle of a scripted epic: `python -m tests.support.recorded <folder>`.

There is a folder of them for each version of the schema. `just migration` makes that of a new version, and only the
code of that time can make those of an old one again. The tests migrate them, and then the epic goes on.

There are also two whole namespaces of step 6, from before a swarm could have several projects: one on GitHub and one in
a folder. Its own scripted swarm made them, and nobody can make them again either. Each has a finished epic, and one
with a merged task and another whose coder was interrupted. What was said in `#dev` last hasn't been read yet. All
people in them are invented.
"""

import argparse
import gzip
import shutil
import sqlite3
import tarfile
import tempfile
from contextlib import closing
from pathlib import Path

from checks.stamp import ROOT
from swarm_cafe.store.versions import CHAIN, Chain
from tests.support.played import run
from tests.support.scripts import RECORDED
from tests.support.team import open_core

FOLDER = ROOT / "tests/migrations/recorded"
END = ".db.gz"
OF_STEP_6 = ROOT / "tests/projects/recorded"
LARGEST = 200_000  # bytes of one file

_STATE = "SELECT 1 FROM ticket WHERE level = '{}' AND state = '{}'"
MOMENTS = {  # when each one is recorded: as soon as this finds something
    "question-asked": "SELECT 1 FROM llm_question WHERE id NOT IN (SELECT question FROM llm_answer)",
    "question-answered": "SELECT 1 FROM llm_answer a WHERE NOT EXISTS (SELECT 1 FROM step WHERE id > a.id)",
    "epic-planned": "SELECT 1 FROM ticket WHERE level = 'task' GROUP BY epic HAVING count(DISTINCT parent) = 2",
    "task-built": "SELECT 1 FROM move WHERE name = 'built' AND to_state = 'code_review'",
    "review-findings": "SELECT 1 FROM result WHERE kind = 'review' AND ok = 0",
    "task-blocked": _STATE.format("task", "blocked"),
    "ci-runs": _STATE.format("epic", "ci"),
    "all-done": _STATE.format("epic", "done"),
}


def record(folder: Path, chain: Chain = CHAIN) -> None:
    """Plays the epic once, and replaces the folder when all moments are recorded."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as made:
        path, new = Path(made) / "swarm.db", Path(made) / folder.name
        new.mkdir()
        left = dict(MOMENTS)

        def look() -> None:
            with closing(sqlite3.connect(path)) as con:
                for name in [name for name, query in left.items() if con.execute(query).fetchone()]:
                    del left[name]
                    _save(con, new / f"{name}{END}")

        with open_core(path, RECORDED, on_commit=look, chain=chain) as core:
            run(core, RECORDED)
        if left:
            raise ValueError(f"the recorded epic never came to {', '.join(left)}")
        if folder.exists():
            shutil.rmtree(folder)
        new.rename(folder)


def _save(con: sqlite3.Connection, file: Path) -> None:
    copy = file.with_name("copy.db")
    with closing(sqlite3.connect(copy)) as other:
        con.backup(other)
    file.write_bytes(gzip.compress(copy.read_bytes(), mtime=0))
    copy.unlink()
    if file.stat().st_size >= LARGEST:
        raise ValueError(f"{file.name} has {file.stat().st_size} bytes, and less than {LARGEST} are allowed")


def moments() -> list[str]:
    """The names of the files, each with its version and without .db.gz: `0001/ci-runs`."""
    return sorted(str(path.relative_to(FOLDER)).removesuffix(END) for path in FOLDER.glob(f"*/*{END}"))


def unpack(moment: str, path: Path) -> None:
    path.write_bytes(gzip.decompress((FOLDER / f"{moment}{END}").read_bytes()))


def unpack_namespace(which: str, to: Path) -> None:
    """`folder` or `github`. Then `project` is its project, and `home` the folder of all namespaces."""
    with tarfile.open(OF_STEP_6 / f"{which}.tar.gz") as tar:
        tar.extractall(to, filter="data")
    before, now = (to / "root").read_text(), str(to)
    for file in (path for path in to.rglob("*") if path.is_file() and not path.is_symlink()):
        if file.suffix != ".db" and before.encode() in (there := file.read_bytes()):
            file.write_bytes(there.replace(before.encode(), now.encode()))
    with closing(sqlite3.connect(to / "home/default/swarm.db", isolation_level=None)) as con:
        rules = con.execute("SELECT name, sql FROM sqlite_schema WHERE type = 'trigger'").fetchall()
        for name, _ in rules:  # nothing that is saved may change
            con.execute(f'DROP TRIGGER "{name}"')
        for table in ("run", "gate_run"):
            con.execute(f"UPDATE {table} SET file = replace(file, ?, ?)", (before, now))
        for _, sql in rules:
            con.execute(sql)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m tests.support.recorded")
    parser.add_argument("folder", type=Path)
    record(parser.parse_args().folder)
