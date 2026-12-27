"""The generator of fuzzed databases: what it reaches, and that it says so when it doesn't."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from migrations import fuzz
from migrations.fuzz import NotReached, fill, seeds
from migrations.schema import tables
from swarm_cafe.store.db import SCHEMA as FILE
from swarm_cafe.store.versions import quoted, shape, shape_of
from tests.migrations.conftest import SMALL

SCHEMA = FILE.read_text(encoding="utf-8")


def filled(schema: str, seed: int, rows: int = 60) -> sqlite3.Connection:
    con = sqlite3.connect(":memory:", isolation_level=None)
    fill(con, schema, seed=seed, rows=rows)
    return con


def values(con: sqlite3.Connection) -> list[object]:
    """Every value of every table."""
    return [
        value
        for name in tables(SCHEMA)
        for row in con.execute(f"SELECT * FROM {quoted(name)}").fetchall()
        for value in row
    ]


@pytest.mark.slow
@pytest.mark.migrations
@pytest.mark.parametrize("seed", range(1, 9))
def test_our_schema_is_filled_completely(seed: int):
    with closing(filled(SCHEMA, seed)) as con:
        empty = [name for name in tables(SCHEMA) if not con.execute(f"SELECT 1 FROM {quoted(name)} LIMIT 1").fetchone()]
        assert empty == []
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert shape(con) == shape_of(SCHEMA)  # the triggers are back


def test_every_target_is_named_when_it_isnt_reached():
    never = """
    CREATE TABLE wish (id INTEGER PRIMARY KEY, size INTEGER NOT NULL CHECK (size > 5 AND size < 5)) STRICT;
    CREATE TABLE plan (
      id INTEGER PRIMARY KEY,
      kind TEXT NOT NULL CHECK (kind IN ('a', 'b') AND kind <> 'b'),
      color TEXT NOT NULL CHECK (color NOT IN ('red')),
      gone TEXT CHECK (gone IS NULL),
      there TEXT CHECK (there IS NOT NULL)
    ) STRICT;
    """
    with pytest.raises(NotReached) as caught:
        filled(never, 1, rows=5)
    assert caught.value.targets == [
        "wish has no rows. The last one was refused: CHECK constraint failed: size > 5 AND size < 5",
        "plan.kind is never 'b'",
        "plan.gone is always NULL",
        "plan.there is never NULL",
    ]


def test_the_same_seed_gives_the_same_database():
    dumps: list[list[str]] = []
    for seed in (1, 1, 2):
        with closing(filled(SMALL, seed)) as con:
            dumps.append(list(con.iterdump()))
    assert dumps[0] == dumps[1] != dumps[2]


def test_the_generator_knows_no_table_of_ours():
    source = Path(fuzz.__file__).read_text(encoding="utf-8")
    assert [name for name in tables(SCHEMA) if "_" in name and name in source] == []


def test_unusual_values_occur():
    with closing(filled(SCHEMA, 1)) as con:
        found = values(con)
    texts = [value for value in found if isinstance(value, str)]
    assert "" in texts
    assert any("\0" in text for text in texts)
    assert any("😀" in text for text in texts)
    assert any(len(text) > 4000 for text in texts)
    assert {2**63 - 1, -(2**63)} <= {value for value in found if type(value) is int}
    with closing(filled("CREATE TABLE fact (id INTEGER PRIMARY KEY, value ANY) STRICT;", 1)) as con:
        # a REAL column has none: SQLite saves it as 0 there
        assert "-0.0" in {repr(value) for (value,) in con.execute("SELECT value FROM fact")}


def test_new_seeds_are_only_used_when_asked_for(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("MIGRATION_SEEDS", raising=False)
    assert seeds() == [1, 2, 3]
    monkeypatch.setenv("MIGRATION_SEEDS", "new")
    monkeypatch.delenv("PYTEST_XDIST_TESTRUNUID", raising=False)
    assert seeds()[:3] == [1, 2, 3] and len(seeds()) == 5
    assert seeds() != seeds()
    monkeypatch.setenv("PYTEST_XDIST_TESTRUNUID", "one run")  # its processes have to find the same tests
    assert seeds() == seeds()
