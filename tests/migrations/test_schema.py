"""Reading the tables of a schema."""

import pytest

from migrations.schema import Column, Reference, Refused, Rule, Table, Unique, tables
from swarm_cafe.store.db import SCHEMA
from swarm_cafe.store.versions import tokens


def test_our_schema_is_read_completely():
    schema = SCHEMA.read_text()
    ours = tables(schema)
    assert len(ours) == 52
    assert "chat_search" not in ours and "ticket" in ours
    assert [column.name for column in ours["ticket"].columns if column.generated] == ["counts_as"]
    assert ours["chat_seen"].key == ours["chat_holds"].key == ()
    assert ours["version"].key == ("ticket", "number")
    assert Reference(("story", "version"), "version", ("ticket", "number")) in ours["rule"].references
    assert sum(len(table.rules) for table in ours.values()) == tokens(schema).count("CHECK")
    names = {rule.name for table in ours.values() for rule in table.rules}
    assert {
        "BlockedKnowsTheWayBack",
        "OneEpicAtATime",
        "TaskWorksInOneRepository",
        "a-message-has-one-place",
        None,
    } == names
    assert Rule(None, "level IN ('epic', 'story', 'task')", "level") in ours["ticket"].rules
    only = {unique.name: unique for table in ours.values() for unique in table.unique}
    assert only["one-session-in-a-thread"] == Unique("one-session-in-a-thread", ("employee", "place"), None)
    assert only["OneAgentAtATime"] == Unique("OneAgentAtATime", ("ticket",), "ended IS NULL")


def test_a_table_is_read_with_all_its_parts():
    schema = """
    CREATE TABLE "one thing" (
      id INTEGER PRIMARY KEY, -- CHECK (nothing)
      name TEXT NOT NULL UNIQUE DEFAULT 'a, b' CHECK (name NOT IN (')', '(', 'CHECK')),
      size REAL CONSTRAINT "has-a-size" CHECK (size > 0) CHECK (size < (2 + 3) * 4),
      twice REAL GENERATED ALWAYS AS (size * 2) STORED,
      CHECK (name <> '' OR size IS NULL)
    ) STRICT;
    CREATE TABLE part (
      thing INTEGER REFERENCES "one thing", place TEXT, PRIMARY KEY (place, thing)
    ) STRICT, WITHOUT ROWID;
    """
    both = tables(schema)
    thing = both["one thing"]
    assert thing.columns[0] == Column("id", "INTEGER", required=True, generated=False)
    assert [(column.name, column.required, column.generated) for column in thing.columns[1:]] == [
        ("name", True, False),
        ("size", False, False),
        ("twice", False, True),
    ]
    assert thing.key == ("id",) and not thing.without_rowid
    assert [(rule.name, rule.column, rule.text) for rule in thing.rules] == [
        (None, "name", "name NOT IN (')', '(', 'CHECK')"),
        ("has-a-size", "size", "size > 0"),
        (None, "size", "size < (2 + 3) * 4"),
        (None, None, "name <> '' OR size IS NULL"),
    ]
    assert [unique.columns for unique in thing.unique] == [("name",)]
    assert both["part"] == Table(
        name="part",
        columns=(Column("thing", "INTEGER", True, False), Column("place", "TEXT", True, False)),
        key=("place", "thing"),
        without_rowid=True,
        references=(Reference(("thing",), "one thing", ("id",)),),
        rules=(),
        unique=(),
    )


@pytest.mark.parametrize(
    ("schema", "why"),
    [
        ("CREATE TABLE a (", "incomplete"),
        ("CREATE TABLE a (b TEXT) STRICT; CREATE UNIQUE INDEX i ON a (lower(b));", "i: .*columns"),
        ("CREATE TABLE a (b TEXT) STRICT; CREATE UNIQUE INDEX i ON a (b COLLATE NOCASE);", "i: .*COLLATE"),
        ("CREATE TABLE a (b INTEGER PRIMARY KEY AUTOINCREMENT) STRICT;", "a: .*AUTOINCREMENT"),
        ("CREATE TABLE a (b TEXT);", "a: .*STRICT"),
        ("CREATE TABLE a (b TEXT REFERENCES c) STRICT;", "a: .*refers to c"),
    ],
)
def test_what_nobody_could_prove_is_refused(schema: str, why: str):
    with pytest.raises(Refused, match=why):
        tables(schema)
