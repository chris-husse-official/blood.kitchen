"""The SQL of a migration, run on real databases."""

import sqlite3

import pytest

from migrations.operations import (
    AddColumn,
    AddTable,
    Constant,
    Loosen,
    Operation,
    Rebuild,
    Rename,
    plan,
)
from migrations.sql import script
from swarm_cafe.store.db import SCHEMA
from swarm_cafe.store.versions import shape, shape_of
from tests.migrations.conftest import SMALL, Rows, migrated

EXTRAS = """
CREATE INDEX note_ticket ON note (ticket);
CREATE UNIQUE INDEX "one-source" ON ticket (source) WHERE source IS NOT NULL;
CREATE VIEW epic AS SELECT * FROM ticket WHERE level = 'epic';
CREATE TRIGGER note_d BEFORE DELETE ON note BEGIN SELECT RAISE (ABORT, 'notes-are-kept'); END;
"""
OLD = SMALL + EXTRAS
ROWS: Rows = {
    "ticket": [
        {"id": 1, "level": "epic", "source": "SHOP-1", "step": 7},
        {"id": 2, "level": "task", "source": None, "step": None},
    ],
    "step": [{"id": 7, "ticket": 1}],
    "note": [{"id": 3, "ticket": 2, "role": "coder", "text": "a; b"}],
}


def changed(schema: str, *changes: tuple[str, str]) -> str:
    for old, new in changes:
        assert old in schema
        schema = schema.replace(old, new)
    return schema


SIZE = ("role TEXT NOT NULL,", "role TEXT NOT NULL,\n  size TEXT NOT NULL CHECK (size <> ''),")
WISH = [("CREATE TABLE ticket", "CREATE TABLE wish"), ("ticket (id)", "wish (id)"), ("FROM ticket", "FROM wish")]
WISHES = [*WISH, ("ON ticket", "ON wish")]
LONGER = ("('epic', 'task')", "('epic', 'task', 'bug')")
ORDER = (
    "id INTEGER PRIMARY KEY, ticket INTEGER NOT NULL REFERENCES ticket (id)",
    "ticket INTEGER NOT NULL REFERENCES ticket (id), id INTEGER PRIMARY KEY",
)
EXAMPLE = "CREATE TABLE example (id INTEGER PRIMARY KEY, note INTEGER REFERENCES note (id)) STRICT;"
EXAMPLE += "CREATE INDEX example_note ON example (note);"

CASES: dict[str, tuple[str, list[Operation]]] = {
    "nothing": (OLD, []),
    "add_table": (OLD + EXAMPLE, [AddTable("example")]),
    "add_column": (changed(OLD, SIZE), [AddColumn("note", "size", Constant("it's"))]),
    "rename a column": (changed(OLD, ("source", "origin")), [Rename("ticket", "source", "origin")]),
    "rename a table": (changed(OLD, *WISHES), [Rename("ticket", None, "wish")]),
    "rebuild": (changed(OLD, ORDER), [Rebuild("step")]),
    "loosen": (changed(OLD, LONGER), [Loosen("ticket", "level")]),
    "all": (
        changed(OLD, ORDER, SIZE, LONGER, ("source", "origin"), *WISHES) + EXAMPLE,
        [
            AddTable("example"),
            AddColumn("note", "size", Constant("it's")),
            Rename("ticket", None, "wish"),
            Rename("wish", "source", "origin"),
            Rebuild("step"),
            Loosen("wish", "level"),
        ],
    ),
}


def everything(con: sqlite3.Connection, table: str, *columns: str) -> list[str]:
    """Every row with the type of each value, as text, since 1 and 1.0 are equal in Python."""
    shown = ", ".join(f"{column}, typeof({column})" for column in columns)
    return sorted(map(repr, map(tuple, con.execute(f"SELECT {shown} FROM {table}"))))


@pytest.mark.parametrize("case", CASES)
def test_every_operation_gives_the_schema_of_a_new_database(case: str):
    new, operations = CASES[case]
    con = migrated(OLD, new, operations, ROWS)
    assert shape(con) == shape_of(new)
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    assert con.execute("PRAGMA integrity_check").fetchall() == [("ok",)]


def test_our_own_schema_is_rebuilt():
    old = SCHEMA.read_text()
    new = changed(old, ("  source TEXT, -- the", "  origin TEXT, -- the"), ("OR source IS NULL", "OR origin IS NULL"))
    con = migrated(old, new, [Rename("ticket", "source", "origin")], {})
    assert shape(con) == shape_of(new)


def test_the_script_leaves_the_transaction_to_its_caller():
    new, operations = CASES["all"]
    words = script(plan(OLD, new, operations), OLD, new).upper().split()
    assert not {"BEGIN;", "COMMIT;", "PRAGMA"} & set(words)
    assert script(plan(OLD, OLD, []), OLD, OLD).count("CREATE") == 2  # the view and the trigger


def test_all_values_stay():
    old = """CREATE TABLE thing (
        id INTEGER PRIMARY KEY, t TEXT, i INTEGER, r REAL, b BLOB, a ANY, self INTEGER REFERENCES thing (id)
    ) STRICT;"""
    new = changed(old, ("t TEXT, i INTEGER", "i INTEGER, added TEXT, t TEXT"))
    texts = [None, "", "\0", "a\0b", "'", '"', "a\r\nb", "😀", "\ufeff", "1e5", "x" * 5000]
    numbers = [None, 0, -1, 2**63 - 1, -(2**63), 2**53 + 1]
    reals = [None, -0.0, 0.1, 1e308, 5e-324, float("inf"), float("-inf")]
    rows: list[dict[str, object]] = [
        {"id": 1, "t": None, "self": 1},
        {"id": -(2**63), "self": 2**63 - 1},
        {"id": 2**63 - 1, "self": 1},
    ]
    rows += [{"id": 10 + at, "t": text, "a": text} for at, text in enumerate(texts)]
    rows += [{"id": 30 + at, "i": number, "a": number} for at, number in enumerate(numbers)]
    rows += [{"id": 50 + at, "r": real, "a": real} for at, real in enumerate(reals)]
    rows += [{"id": 70, "b": b""}, {"id": 71, "b": b"\0\xff", "a": b"1"}]
    columns = ("id", "t", "i", "r", "b", "a", "self", "hex(t)")
    before = everything(migrated(old, old, [], {"thing": rows}), "thing", *columns)
    con = migrated(old, new, [AddColumn("thing", "added", Constant(None)), Rebuild("thing")], {"thing": rows})
    assert len(before) == len(rows)
    assert everything(con, "thing", *columns) == before
    assert con.execute("SELECT count(*) FROM thing WHERE added IS NOT NULL").fetchone() == (0,)


@pytest.mark.parametrize(
    ("kind", "start"),
    [
        ("TEXT", "it's; -- no comment"),
        ("TEXT", ""),
        ("TEXT", "a\0b\r\n"),
        ("TEXT", "1"),
        ("INTEGER", -(2**63)),
        ("REAL", 1),
        ("REAL", 1e308),
        ("REAL", 0.1),
        ("TEXT", None),
    ],
)
def test_a_new_column_has_its_start_in_every_row(kind: str, start: str | int | float | None):
    new = changed(OLD, ("role TEXT NOT NULL,", f"role TEXT NOT NULL,\n  size {kind},"))
    con = migrated(OLD, new, [AddColumn("note", "size", Constant(start))], ROWS)
    [(found,)] = con.execute("SELECT size FROM note").fetchall()
    assert found == start
    assert kind != "REAL" or type(found) is float


def test_circular_references_survive_a_rebuild():
    new = changed(OLD, LONGER, ORDER)
    con = migrated(OLD, new, [Loosen("ticket", "level"), Rebuild("step")], ROWS)
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    assert con.execute("SELECT t.step, s.ticket FROM ticket t JOIN step s ON s.id = t.step").fetchall() == [(7, 1)]
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        con.execute("DELETE FROM step")


def test_a_table_that_refers_to_a_renamed_one_follows():
    con = migrated(OLD, changed(OLD, *WISHES), [Rename("ticket", None, "wish")], ROWS)
    assert {row[2] for row in con.execute("PRAGMA foreign_key_list(note)")} == {"wish"}
    assert con.execute("SELECT w.level FROM note n JOIN wish w ON w.id = n.ticket").fetchall() == [("task",)]


def test_tables_can_swap_their_names():
    old = "CREATE TABLE a (id INTEGER PRIMARY KEY, x TEXT) STRICT;"
    old += "CREATE TABLE b (id INTEGER PRIMARY KEY, y TEXT) STRICT;"
    new = old.replace("TABLE a", "TABLE c").replace("TABLE b", "TABLE a").replace("TABLE c", "TABLE b")
    con = migrated(
        old, new, [Rename("a", None, "b"), Rename("b", None, "a")], {"a": [{"x": "one"}], "b": [{"y": "two"}]}
    )
    assert con.execute("SELECT b.x, a.y FROM a, b").fetchall() == [("one", "two")]
    assert shape(con) == shape_of(new)


def test_columns_can_swap_their_names_under_the_same_text():
    old = "CREATE TABLE a (id INTEGER PRIMARY KEY, one TEXT, two TEXT) STRICT;"
    swap: list[Operation] = [Rename("a", "one", "two"), Rename("a", "two", "one"), Rebuild("a")]
    con = migrated(old, old, swap, {"a": [{"one": "first", "two": "second"}]})
    assert con.execute("SELECT one, two FROM a").fetchall() == [("second", "first")]
    assert shape(con) == shape_of(old)


def test_a_table_that_refers_to_a_reused_name_is_made_anew():
    old = "CREATE TABLE a (id INTEGER PRIMARY KEY) STRICT;"
    old += "CREATE TABLE c (id INTEGER PRIMARY KEY, a INTEGER REFERENCES a (id)) STRICT;"
    new = old + "CREATE TABLE b (id INTEGER PRIMARY KEY) STRICT;"
    given: list[Operation] = [Rename("a", None, "b"), AddTable("a"), Rebuild("c")]
    assert 'INSERT INTO "new c"' in script(plan(old, new, given), old, new)
    con = migrated(old, new, given, {"a": [{"id": 1}], "c": [{"id": 2, "a": None}]})
    assert con.execute("SELECT b.id, c.id, c.a FROM b, c").fetchall() == [(1, 2, None)]
    assert shape(con) == shape_of(new)


def test_tables_without_a_key_keep_their_rowid():
    old = """CREATE TABLE seen (rowid TEXT, until INTEGER) STRICT;
        CREATE TABLE named (name TEXT PRIMARY KEY, until INTEGER) STRICT;"""
    new = old.replace("until INTEGER", "until INTEGER, more TEXT")
    rows: Rows = {
        "seen": [{"_rowid_": 5, "rowid": "x", "until": 1}, {"_rowid_": 2, "rowid": "y", "until": 1}],
        "named": [{"rowid": 9, "name": "a"}, {"rowid": 4, "name": "b"}],
    }
    con = migrated(old, new, [AddColumn(table, "more", Constant(None)) for table in ("seen", "named")], rows)
    assert con.execute("SELECT _rowid_, rowid FROM seen ORDER BY _rowid_").fetchall() == [(2, "y"), (5, "x")]
    assert con.execute("SELECT rowid, name FROM named ORDER BY rowid").fetchall() == [(4, "b"), (9, "a")]


def test_triggers_dont_see_the_migration():
    never = "".join(
        f"CREATE TRIGGER {table}_{what} BEFORE {what} ON {table} BEGIN SELECT RAISE (ABORT, 'never'); END;"
        for table in ("ticket", "note", "step")
        for what in ("INSERT", "DELETE", "UPDATE")
    )
    con = migrated(OLD + never, changed(OLD, LONGER) + never, [Loosen("ticket", "level")], ROWS)
    assert con.execute("SELECT count(*) FROM ticket").fetchone() == (2,)
    with pytest.raises(sqlite3.IntegrityError, match="never"):
        con.execute("DELETE FROM ticket")


def test_indexes_follow_the_new_schema():
    new = changed(OLD, ("note_ticket ON note (ticket)", "note_ticket ON note (ticket, role)"))
    new = changed(new, ('CREATE UNIQUE INDEX "one-source" ON ticket (source) WHERE source IS NOT NULL;', ""))
    new += "CREATE INDEX step_ticket ON step (ticket);"
    con = migrated(OLD, new, [], ROWS)
    assert shape(con) == shape_of(new)
    moved = changed(OLD, ("note_ticket ON note (ticket)", "note_ticket ON step (ticket)"), LONGER)
    assert shape(migrated(OLD, moved, [Loosen("ticket", "level")], ROWS)) == shape_of(moved)


def test_the_search_index_stays_unless_its_definition_changes():
    search = "CREATE VIRTUAL TABLE search USING fts5 (text);"
    rows: Rows = {**ROWS, "search": [{"rowid": 3, "text": "a word"}]}
    found = "SELECT rowid FROM search WHERE search MATCH 'word'"
    loosen: list[Operation] = [Loosen("ticket", "level")]
    con = migrated(OLD + search, changed(OLD, LONGER) + search, loosen, rows)
    assert con.execute(found).fetchall() == [(3,)]
    other = "CREATE VIRTUAL TABLE search USING fts5 (title, text);"
    con = migrated(OLD + search, changed(OLD, LONGER) + other, loosen, rows)
    assert con.execute(found).fetchall() == []
    assert shape(con) == shape_of(changed(OLD, LONGER) + other)
