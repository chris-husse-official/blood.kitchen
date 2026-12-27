"""What the tests of the migrations share."""

import sqlite3
from collections.abc import Mapping, Sequence

from migrations.check import EXAMPLE
from migrations.operations import Operation, plan
from migrations.sql import script
from swarm_cafe.store.versions import CHAIN

CHAINS = {"ours": CHAIN, "the example": EXAMPLE}

type Rows = Mapping[str, Sequence[Mapping[str, object]]]  # by table

SMALL = """
CREATE TABLE ticket (
  id INTEGER PRIMARY KEY,
  level TEXT NOT NULL CHECK (level IN ('epic', 'task')),
  source TEXT, -- where it comes from
  step INTEGER REFERENCES step (id),
  CHECK (level = 'epic' OR source IS NULL)
) STRICT;
CREATE TABLE step (id INTEGER PRIMARY KEY, ticket INTEGER NOT NULL REFERENCES ticket (id)) STRICT;
CREATE TABLE note (
  id INTEGER PRIMARY KEY,
  ticket INTEGER NOT NULL REFERENCES ticket (id),
  role TEXT NOT NULL,
  text TEXT NOT NULL CONSTRAINT "a-note-says-something" CHECK (text <> '')
) STRICT;
"""


def filled(schema: str, rows: Rows) -> sqlite3.Connection:
    """A database with these rows. Its triggers haven't seen them."""
    con = sqlite3.connect(":memory:", isolation_level=None)
    con.executescript(schema)
    triggers = con.execute("SELECT name, sql FROM sqlite_schema WHERE type = 'trigger'").fetchall()
    for name, _ in triggers:
        con.execute(f'DROP TRIGGER "{name}"')
    for table, some in rows.items():
        for row in some:
            names = ", ".join(f'"{name}"' for name in row)
            con.execute(f'INSERT INTO "{table}" ({names}) VALUES ({", ".join("?" * len(row))})', list(row.values()))
    for _, sql in triggers:
        con.execute(sql)
    return con


def migrated(old: str, new: str, operations: list[Operation], rows: Rows) -> sqlite3.Connection:
    """A database with these rows, after its migration from the old schema to the new one."""
    con = filled(old, rows)
    con.execute("PRAGMA foreign_keys = OFF")
    con.executescript(f"BEGIN IMMEDIATE;\n{script(plan(old, new, operations), old, new)}\nCOMMIT;")
    con.execute("PRAGMA foreign_keys = ON")
    return con
