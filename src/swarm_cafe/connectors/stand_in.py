"""Merge requests without a service: for a project that is only a folder on this machine, and for tests.

It has a small file of its own, and nobody but the swarm uses it. So comments and approvals only come from tests.
"""

import json
import sqlite3
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from swarm_cafe.connectors.merge_requests import (
    Approvals,
    Blocked,
    Checks,
    Comment,
    Merged,
    MergedAs,
    Needs,
    News,
    Refused,
)

_TABLES = """
CREATE TABLE IF NOT EXISTS request (
  number INTEGER PRIMARY KEY,
  epic INTEGER NOT NULL UNIQUE,
  title TEXT NOT NULL,
  text TEXT NOT NULL,
  "commit" TEXT NOT NULL,
  base TEXT NOT NULL,
  merged TEXT
) STRICT;
CREATE TABLE IF NOT EXISTS news (
  number INTEGER PRIMARY KEY AUTOINCREMENT,
  epic INTEGER NOT NULL REFERENCES request (epic),
  kind TEXT NOT NULL CHECK (kind IN ('comment', 'approvals', 'merged')),
  what TEXT NOT NULL CHECK (json_valid(what))
) STRICT;
CREATE TABLE IF NOT EXISTS reply (
  id TEXT PRIMARY KEY,
  epic INTEGER NOT NULL REFERENCES request (epic),
  news INTEGER NOT NULL REFERENCES news (number),
  text TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS merge (
  id TEXT PRIMARY KEY,
  epic INTEGER NOT NULL REFERENCES request (epic),
  "commit" TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS closed (
  epic INTEGER PRIMARY KEY REFERENCES request (epic)
) STRICT;
CREATE TABLE IF NOT EXISTS draft (
  number INTEGER PRIMARY KEY,
  task INTEGER NOT NULL UNIQUE,
  title TEXT NOT NULL,
  "commit" TEXT NOT NULL,
  closed INTEGER NOT NULL DEFAULT 0 CHECK (closed IN (0, 1))
) STRICT;
"""
_KINDS = {"comment": Comment, "approvals": Approvals, "merged": Merged}


@dataclass(frozen=True)
class Request:
    number: int
    epic: int
    title: str
    text: str
    commit: str
    base: str
    merged: str | None
    closed: bool  # without a merge


class StandIn:
    def __init__(self, path: Path | None, land: Callable[[str, str], bool]):
        """`path`: None keeps it in memory. `land` moves main from the second commit to the first, unless it isn't there
        any more, and can be repeated."""
        self._land = land
        self._lock = threading.Lock()  # the loop listens while an epic's thread opens or merges
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(path or ":memory:", isolation_level=None, check_same_thread=False)
        self._con.execute("PRAGMA foreign_keys = ON")
        self._con.executescript(_TABLES)

    def stop(self) -> None:
        self._con.close()

    # ---- as every service -------------------------------------------------------------------------------------------

    def open(
        self, id: str, epic: int, title: str, text: str, commit: str, base: str, *, waits_for_approval: bool = False
    ) -> str:
        """The epic says already which request it is, so the ID isn't needed here. And the settings let no epic wait for
        an approval where nobody can give one."""
        with self._transaction() as con:
            query = """INSERT INTO request (epic, title, text, "commit", base) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (epic) DO UPDATE SET title = excluded.title, text = excluded.text,
                  "commit" = excluded."commit", base = excluded.base RETURNING number"""
            ((number,),) = con.execute(query, (epic, title, text, commit, base)).fetchall()
            con.execute("DELETE FROM closed WHERE epic = ?", (epic,))
        return str(number)

    def listen(self, after: int) -> list[News]:
        with self._transaction() as con:
            rows = con.execute("SELECT number, epic, kind, what FROM news WHERE number > ? ORDER BY number", (after,))
            return [News(number, epic, _KINDS[kind](**json.loads(what))) for number, epic, kind, what in rows]

    def reply(self, id: str, epic: int, to: int, text: str) -> None:
        with self._transaction() as con:
            con.execute("INSERT INTO reply VALUES (?, ?, ?, ?) ON CONFLICT (id) DO NOTHING", (id, epic, to, text))

    def merge(self, id: str, epic: int, commit: str, base: str) -> MergedAs | Blocked:
        with self._transaction() as con:
            done = con.execute('SELECT "commit" FROM merge WHERE id = ?', (id,)).fetchone()
            there = con.execute("SELECT 1 FROM request WHERE epic = ?", (epic,)).fetchone()
        if done is not None:
            return MergedAs(done[0])
        if there is None:
            raise LookupError(f"there is no merge request of epic {epic}")
        # after a crash right behind this, `land` finds that it's done
        if not self._land(commit, base):
            return Blocked(f"main isn't at {base} any more")
        self.merged(id, epic, commit)
        return MergedAs(commit)

    def merged(self, id: str, epic: int, commit: str) -> None:
        with self._transaction() as con:
            query = "INSERT INTO merge VALUES (?, ?, ?) ON CONFLICT (id) DO NOTHING"
            if con.execute(query, (id, epic, commit)).rowcount == 0:
                return
            con.execute("UPDATE request SET merged = ? WHERE epic = ?", (commit, epic))
            self._add_news(con, epic, "merged", commit=commit)

    def landed(self, epic: int) -> MergedAs | None:
        with self._transaction() as con:
            found = con.execute("SELECT merged FROM request WHERE epic = ?", (epic,)).fetchone()
        return MergedAs(found[0]) if found and found[0] else None

    def close(self, epic: int) -> None:
        with self._transaction() as con:
            query = (
                "INSERT INTO closed SELECT epic FROM request WHERE epic = ? AND merged IS NULL ON CONFLICT DO NOTHING"
            )
            con.execute(query, (epic,))

    def renew_approvals(self, epic: int, why: str) -> None:
        """There is nobody who could have approved."""

    def checks(self, commit: str) -> Checks:
        """There is no CI, and there never was."""
        return Checks(commit, "none", (), datetime.min.replace(tzinfo=UTC))

    def log(self, commit: str) -> str:
        return ""

    def run_again(self, commit: str) -> None:
        raise Refused("there is no CI that could run anything again")

    def draft(self, id: str, task: int, title: str, commit: str) -> str:
        with self._transaction() as con:
            query = """INSERT INTO draft (task, title, "commit") VALUES (?, ?, ?) ON CONFLICT (task) DO UPDATE
                SET title = excluded.title, "commit" = excluded."commit", closed = 0 RETURNING number"""
            ((number,),) = con.execute(query, (task, title, commit)).fetchall()
        return f"draft-{number}"

    def end_draft(self, task: int) -> None:
        with self._transaction() as con:
            con.execute("UPDATE draft SET closed = 1 WHERE task = ?", (task,))

    def drafts(self) -> list[int]:
        with self._transaction() as con:
            return [task for (task,) in con.execute("SELECT task FROM draft WHERE NOT closed ORDER BY task")]

    def pushed(self, ticket: int) -> str | None:
        """Nobody else can change a branch here, so nobody asks."""
        return None

    def accept(self, ticket: int, theirs: str) -> None:
        pass

    def put_back(self, ticket: int, theirs: str, ours: str | None) -> bool:
        return True

    def needs(self) -> Needs:
        methods = frozenset[Literal["merge", "rebase", "squash"]]({"merge", "rebase", "squash"})
        return Needs(approvals=0, checks=(), up_to_date=False, stale_dismissed=False, methods=methods, known=True)

    # ---- for tests only ---------------------------------------------------------------------------------------------

    def comment(self, epic: int, author: str, text: str) -> None:
        with self._transaction() as con:
            self._add_news(con, epic, "comment", author=author, text=text)

    def approve(self, epic: int, commit: str) -> None:
        with self._transaction() as con:
            self._add_news(con, epic, "approvals", commit=commit, ok=True, needed=False)

    def opened(self) -> list[Request]:
        """All of them, also what is merged or closed."""
        query = """SELECT number, epic, title, text, "commit", base, merged, epic IN (SELECT epic FROM closed)
            FROM request ORDER BY number"""
        with self._transaction() as con:
            return [Request(*row[:-1], closed=bool(row[-1])) for row in con.execute(query)]

    # ---- its file ---------------------------------------------------------------------------------------------------

    def _add_news(self, con: sqlite3.Connection, epic: int, kind: str, **what: object) -> None:
        con.execute("INSERT INTO news (epic, kind, what) VALUES (?, ?, ?)", (epic, kind, json.dumps(what)))

    @contextmanager
    def _transaction(self) -> Generator[sqlite3.Connection]:
        with self._lock:
            self._con.execute("BEGIN IMMEDIATE")
            try:
                yield self._con
            except BaseException:
                self._con.execute("ROLLBACK")
                raise
            self._con.execute("COMMIT")
