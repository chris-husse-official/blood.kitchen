"""The small file in which a connector keeps what it knows, for all repositories of a project."""

import re
import sqlite3
import threading
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

_BEFORE = "before_"  # how a table is called until what is in it is in the new one


class File:
    """Any thread can use it."""

    def __init__(self, path: Path | None, tables: str, first: str):
        """None keeps it in memory. `tables`: what creates them, each STRICT and with a column `repository`.

        `first`: the name of the project's first repository. A file from before that column is only about this one."""
        self._lock = threading.RLock()
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(path or ":memory:", isolation_level=None, check_same_thread=False)
        self._create(tables, first)
        self._con.execute("PRAGMA foreign_keys = ON")

    def close(self) -> None:
        with self._lock:
            self._con.close()

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection]:
        with self._lock:
            self._con.execute("BEGIN IMMEDIATE")
            try:
                yield self._con
            except BaseException:
                self._con.execute("ROLLBACK")
                raise
            self._con.execute("COMMIT")

    def _create(self, tables: str, first: str) -> None:
        """All of it or nothing. Whatever an older file has is in the new tables afterwards."""
        with self.transaction() as con:
            query = "SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid"
            older = [name for (name,) in con.execute(query) if "repository" not in _columns(con, name)]
            for name in older:
                con.execute(f'ALTER TABLE "{name}" RENAME TO "{_BEFORE}{name}"')
            for create in re.split(r"(?<=\) STRICT);", tables):
                con.execute(create)
            for name in older:
                columns = ", ".join(f'"{column}"' for column in _columns(con, f"{_BEFORE}{name}"))
                query = f'INSERT INTO "{name}" (repository, {columns}) SELECT ?, {columns} FROM "{_BEFORE}{name}"'
                con.execute(query, (first,))
            for name in reversed(older):
                con.execute(f'DROP TABLE "{_BEFORE}{name}"')


def _columns(con: sqlite3.Connection, table: str) -> list[str]:
    return [name for (name,) in con.execute("SELECT name FROM pragma_table_info(?) ORDER BY cid", (table,))]
