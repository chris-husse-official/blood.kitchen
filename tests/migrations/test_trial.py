"""Trying out a migration: wrong SQL behind a right list of operations is found by the fuzzed data."""

import re
from pathlib import Path

import pytest

from migrations.fuzz import seeds
from migrations.operations import AddColumn, AddTable, Constant, Operation, Rebuild, Rename, plan
from migrations.sql import script
from migrations.trial import try_out

TRIGGER = "CREATE TRIGGER note_d BEFORE DELETE ON note BEGIN SELECT RAISE (ABORT, 'notes-are-kept'); END"
OLD = f"""
CREATE TABLE ticket (id INTEGER PRIMARY KEY, title TEXT NOT NULL) STRICT;
CREATE TABLE note (
  ticket INTEGER REFERENCES ticket (id),
  author TEXT,
  text TEXT,
  seconds REAL,
  anything ANY
) STRICT;
CREATE INDEX note_ticket ON note (ticket);
{TRIGGER};
"""
NEW = (
    OLD.replace("  author TEXT,", "  writer TEXT,\n  size TEXT NOT NULL,\n  weight REAL NOT NULL,")
    + "CREATE TABLE example (id INTEGER PRIMARY KEY) STRICT;"
)
OPERATIONS: list[Operation] = [
    Rename("note", "author", "writer"),
    AddColumn("note", "size", Constant("normal")),
    AddColumn("note", "weight", Constant(1)),
    AddTable("example"),
]
AT_NUL = """iif(instr("text", char(0)), substr("text", 1, instr("text", char(0)) - 1), "text")"""

WRONG: dict[str, tuple[str, str]] = {
    "a row less": ('FROM "note"', 'FROM "note" LIMIT (SELECT count(*) - 1 FROM "note")'),
    "a row twice": ('FROM "note"', 'FROM "note" UNION ALL SELECT rowid + 10000, "ticket", "author", \'normal\', 1, '
                    '"text", "seconds", "anything" FROM "note" WHERE rowid = (SELECT min(rowid) FROM "note")'),
    "two columns swapped": ('"author", \'normal\', 1, "text"', '"text", \'normal\', 1, "author"'),
    "NULL becomes ''": ('"author", \'normal\'', "coalesce(\"author\", ''), 'normal'"),
    "a number becomes a text": ('"anything" FROM', 'CAST("anything" AS TEXT) FROM'),
    "text cut at the NUL character": ('1, "text"', f"1, {AT_NUL}"),
    "another start value": ("'normal'", "'small'"),
    "an index missing": ("CREATE INDEX note_ticket ON note (ticket);", ""),
    "a trigger missing": (f"{TRIGGER};", ""),
    "-0.0 becomes 0.0": ('"anything" FROM', 'iif(typeof("anything") = \'real\', "anything" + 0.0, "anything") FROM'),
    "another number of the row": ("SELECT rowid", "SELECT rowid + 1"),
    "SQL that SQLite refuses": ("'normal'", "NULL"),
}  # fmt: skip


def right() -> str:
    return script(plan(OLD, NEW, OPERATIONS), OLD, NEW)


@pytest.mark.parametrize("wrong", WRONG)
def test_wrong_sql_behind_a_right_list_is_found(wrong: str, tmp_path: Path):
    before, after = WRONG[wrong]
    assert right().count(before) == 1
    script = right().replace(before, after)
    found = [
        problem for seed in seeds() for problem in try_out(OLD, NEW, plan(OLD, NEW, OPERATIONS), script, tmp_path, seed)
    ]
    assert found
    for problem in found:
        assert re.match(r"seed \d+: ", problem)
        assert re.search(r"\bnote\b", problem)


def test_the_right_sql_has_no_problem(tmp_path: Path):
    for seed in seeds():
        assert try_out(OLD, NEW, plan(OLD, NEW, OPERATIONS), right(), tmp_path, seed) == []


NUMBERED = "CREATE TABLE label (name TEXT NOT NULL PRIMARY KEY, color TEXT) STRICT;"
UNNUMBERED = NUMBERED.replace("STRICT", "STRICT, WITHOUT ROWID")


@pytest.mark.parametrize(("old", "new"), [(NUMBERED, UNNUMBERED), (UNNUMBERED, NUMBERED)])
def test_rows_that_get_or_lose_their_number_are_the_same(old: str, new: str, tmp_path: Path):
    rebuild = plan(old, new, [Rebuild("label")])
    right = script(rebuild, old, new)
    wrong = right.replace('FROM "label"', 'FROM "label" LIMIT (SELECT count(*) - 1 FROM "label")')
    assert wrong != right
    for seed in seeds():
        assert try_out(old, new, rebuild, right, tmp_path, seed) == []
        [problem] = try_out(old, new, rebuild, wrong, tmp_path, seed)
        assert problem.startswith(f"seed {seed}: label: 1 rows are gone")


def test_a_database_that_cant_be_filled_is_a_problem(tmp_path: Path):
    old = "CREATE TABLE wish (id INTEGER PRIMARY KEY, size TEXT CHECK (size IS NULL)) STRICT;"
    assert try_out(old, old, plan(old, old, []), "", tmp_path, 4) == ["seed 4: wish.size is always NULL"]
