"""The versions of the schema, and which one a database has."""

import re
import sqlite3
import zlib
from pathlib import Path

import pytest

from swarm_cafe.store.db import SCHEMA, Store
from swarm_cafe.store.versions import (
    CHAIN,
    STEP_4,
    Chain,
    NewerSchema,
    OtherSchema,
    WithdrawnSchema,
    shape,
    shape_of,
    version_of,
)

SMALL = "CREATE TABLE note (id INTEGER PRIMARY KEY, text TEXT NOT NULL) STRICT;\n"


def a_chain(folder: Path, **before: int) -> Chain:
    """Version 1, and later ones given as `v3=1`: version 3, which starts from 1."""
    (folder / "0001.sql").write_text(SMALL)
    for name, start in before.items():
        number = int(name[1:])
        (folder / f"{number:04}.sql").write_text(SMALL)
        (folder / f"{number:04}.yaml").write_text(f"from: {start}\noperations: []\n")
    return Chain(folder, folder / "0001.sql")


def with_version(number: int, schema: str = SMALL) -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    con.executescript(schema)
    con.execute(f"PRAGMA user_version = {number}")
    return con


def test_a_database_of_step_4_has_version_1():
    assert version_of(with_version(STEP_4)) == 1
    assert version_of(with_version(1)) == 1
    assert version_of(sqlite3.connect(":memory:")) == 0


def test_a_changed_comment_is_no_other_schema():
    plain = """CREATE TABLE note (
          id INTEGER PRIMARY KEY, text TEXT CHECK (text <> '-- no comment' AND text<>'a  b')
        ) STRICT;
        CREATE UNIQUE INDEX "one-text" ON note (text) WHERE id > 1;
        CREATE TRIGGER note_d BEFORE DELETE ON note BEGIN SELECT RAISE (ABORT, 'x'); END;"""
    other = """-- what somebody found out
        CREATE TABLE "note" ( -- it's kept
          id INTEGER PRIMARY KEY, /* its number; */ [text] TEXT CHECK(text<>'-- no comment' AND "text" <> 'a  b')
        )STRICT;
        CREATE UNIQUE INDEX "one-text" ON note(text)
          WHERE id>1;
        CREATE TRIGGER note_d BEFORE DELETE ON note BEGIN
          SELECT RAISE(ABORT, 'x'); -- never
        END;"""
    assert shape_of(plain) == shape_of(other)
    assert set(shape_of(plain)) == {("table", "note"), ("index", "one-text"), ("trigger", "note_d")}
    assert shape_of(plain) != shape_of(plain.replace("a  b", "a b"))
    assert shape_of(plain) != shape_of(plain.replace("'x'", "'y'"))


def test_the_tables_of_the_search_index_are_not_part_of_the_shape():
    names = {name for _, name in shape_of(SCHEMA.read_text())}
    assert "chat_search" in names
    assert not {name for name in names if name.startswith(("chat_search_", "sqlite_"))}


def test_the_way_leaves_out_a_withdrawn_version(tmp_path: Path):
    chain = a_chain(tmp_path, v3=1)
    assert chain.numbers() == [1, 3] and chain.last() == 3 and chain.before(3) == 1
    assert chain.way(1) == [3] and chain.way(3) == []
    with pytest.raises(WithdrawnSchema):
        version_of(with_version(2), chain)


def test_the_way_goes_over_all_versions_in_between(tmp_path: Path):
    chain = a_chain(tmp_path, v2=1, v4=2, v5=4)
    assert chain.way(1) == [2, 4, 5]
    assert chain.way(4) == [5]
    with pytest.raises(ValueError, match="3"):
        chain.way(3)


def test_a_newer_and_an_unknown_version_are_told_apart():
    with pytest.raises(NewerSchema, match="[Uu]pdate"):
        version_of(with_version(7))
    for number in (0, 12345678, 1_000_000, -1):
        with pytest.raises(OtherSchema) as other:
            version_of(with_version(number))
        assert type(other.value) is OtherSchema


def test_a_refused_version_names_the_database(tmp_path: Path):
    path = tmp_path / "swarm.db"
    con = sqlite3.connect(path)
    con.execute("PRAGMA user_version = 7")
    with pytest.raises(NewerSchema, match=re.escape(str(path))):
        version_of(con)
    con.close()


def test_the_statements_of_a_script_are_taken_apart(tmp_path: Path):
    chain = a_chain(tmp_path, v2=1)
    statements = [
        "DROP TABLE note;",
        "-- a comment; with a semicolon\nINSERT INTO a VALUES ('x;y');",
        "CREATE TRIGGER t BEFORE INSERT ON a BEGIN\n  SELECT CASE WHEN 1 THEN 2 END;\n  SELECT 1;\nEND;",
    ]
    (tmp_path / "0002.run.sql").write_text("\n".join(statements) + "\n-- the end; really\n")
    assert chain.script(2) == statements
    (tmp_path / "0002.run.sql").write_text("DROP TABLE note;\nDROP TABLE")
    with pytest.raises(ValueError, match=r"0002\.run\.sql"):
        chain.script(2)


def test_the_first_snapshot_is_the_schema_of_step_4():
    assert zlib.crc32((CHAIN.folder / "0001.sql").read_bytes()) & 0x7FFFFFFF == STEP_4


def test_a_new_database_has_the_shape_of_the_last_snapshot(tmp_path: Path):
    path = tmp_path / "swarm.db"
    Store.open(path).close()
    con = sqlite3.connect(path)
    assert shape(con) == shape_of(CHAIN.snapshot(CHAIN.last()))
    con.close()
