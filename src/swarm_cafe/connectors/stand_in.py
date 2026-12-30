"""Merge requests without a service: for a project on a remote that has none the swarm knows, and for tests.

It has a small file of its own, and nobody but the swarm uses it. So comments and approvals only come from tests.
"""

import json
import sqlite3
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from swarm_cafe.connectors.file import File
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
  repository TEXT NOT NULL,              -- its name in the project
  epic INTEGER NOT NULL,
  title TEXT NOT NULL,
  text TEXT NOT NULL,
  "commit" TEXT NOT NULL,
  base TEXT NOT NULL,
  merged TEXT,
  UNIQUE (repository, epic)
) STRICT;
CREATE TABLE IF NOT EXISTS news (
  number INTEGER PRIMARY KEY AUTOINCREMENT,
  repository TEXT NOT NULL,
  epic INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('comment', 'approvals', 'merged')),
  what TEXT NOT NULL CHECK (json_valid(what)),
  FOREIGN KEY (repository, epic) REFERENCES request (repository, epic)
) STRICT;
CREATE TABLE IF NOT EXISTS reply (
  repository TEXT NOT NULL,
  id TEXT NOT NULL,
  epic INTEGER NOT NULL,
  news INTEGER NOT NULL REFERENCES news (number),
  text TEXT NOT NULL,
  PRIMARY KEY (repository, id),
  FOREIGN KEY (repository, epic) REFERENCES request (repository, epic)
) STRICT;
CREATE TABLE IF NOT EXISTS merge (
  repository TEXT NOT NULL,
  id TEXT NOT NULL,
  epic INTEGER NOT NULL,
  "commit" TEXT NOT NULL,
  PRIMARY KEY (repository, id),
  FOREIGN KEY (repository, epic) REFERENCES request (repository, epic)
) STRICT;
CREATE TABLE IF NOT EXISTS closed (
  repository TEXT NOT NULL,
  epic INTEGER NOT NULL,
  PRIMARY KEY (repository, epic),
  FOREIGN KEY (repository, epic) REFERENCES request (repository, epic)
) STRICT;
CREATE TABLE IF NOT EXISTS draft (
  number INTEGER PRIMARY KEY,
  repository TEXT NOT NULL,
  task INTEGER NOT NULL,
  title TEXT NOT NULL,
  "commit" TEXT NOT NULL,
  closed INTEGER NOT NULL DEFAULT 0 CHECK (closed IN (0, 1)),
  UNIQUE (repository, task)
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


def requests_in(path: Path | None, first: str) -> File:
    """The file, for the `StandIn` of each repository. None keeps it in memory. `first`: the first repository's name."""
    return File(path, _TABLES, first)


def news_of_all(file: File, after: int) -> list[News]:
    """What came after the news with this number, in all repositories, the oldest first."""
    query = "SELECT number, epic, kind, what, repository FROM news WHERE number > ? ORDER BY number"
    with file.transaction() as con:
        rows = con.execute(query, (after,)).fetchall()
    return [News(number, epic, _KINDS[kind](**json.loads(what)), where) for number, epic, kind, what, where in rows]


class StandIn:
    """For one repository."""

    def __init__(self, file: File, repository: str, land: Callable[[str, str], Blocked | None]):
        """`land` makes the first commit main while that is still the second one, says why it can't, and can be
        repeated."""
        self._file = file
        self._repository = repository
        self._land = land

    def stop(self) -> None:
        """Whoever opened the file closes it."""

    # ---- as every service -------------------------------------------------------------------------------------------

    def open(
        self, id: str, epic: int, title: str, text: str, commit: str, base: str, *, waits_for_approval: bool = False,
        anew: bool = False,
    ) -> str:  # fmt: skip
        """The epic says already which request it is, so the ID isn't needed here. And the settings let no epic wait for
        an approval where nobody can give one."""
        with self._transaction() as con:
            query = """INSERT INTO request (repository, epic, title, text, "commit", base) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (repository, epic) DO UPDATE SET title = excluded.title, text = excluded.text,
                  "commit" = excluded."commit", base = excluded.base,
                  merged = CASE WHEN "commit" = excluded."commit" THEN merged END RETURNING number"""
            ((number,),) = con.execute(query, (self._repository, epic, title, text, commit, base)).fetchall()
            con.execute("DELETE FROM closed WHERE repository = ? AND epic = ?", (self._repository, epic))
        return str(number)

    def listen(self, after: int) -> list[News]:
        return [one for one in news_of_all(self._file, after) if one.repository == self._repository]

    def reply(self, id: str, epic: int, to: int, text: str) -> None:
        with self._transaction() as con:
            query = "INSERT INTO reply VALUES (?, ?, ?, ?, ?) ON CONFLICT (repository, id) DO NOTHING"
            con.execute(query, (self._repository, id, epic, to, text))

    def merge(self, id: str, epic: int, commit: str, base: str) -> MergedAs | Blocked:
        with self._transaction() as con:
            query = 'SELECT "commit" FROM merge WHERE repository = ? AND id = ?'
            done = con.execute(query, (self._repository, id)).fetchone()
            query = "SELECT 1 FROM request WHERE repository = ? AND epic = ?"
            there = con.execute(query, (self._repository, epic)).fetchone()
        if done is not None:
            return MergedAs(done[0])
        if there is None:
            raise LookupError(f"there is no merge request of epic {epic}")
        # after a crash right behind this, `land` finds that it's done
        if (blocked := self._land(commit, base)) is not None:
            return blocked
        self.merged(id, epic, commit)
        return MergedAs(commit)

    def merged(self, id: str, epic: int, commit: str) -> None:
        with self._transaction() as con:
            query = "INSERT INTO merge VALUES (?, ?, ?, ?) ON CONFLICT (repository, id) DO NOTHING"
            if con.execute(query, (self._repository, id, epic, commit)).rowcount == 0:
                return
            query = "UPDATE request SET merged = ? WHERE repository = ? AND epic = ?"
            con.execute(query, (commit, self._repository, epic))
            self._add_news(con, epic, "merged", commit=commit)

    def landed(self, epic: int) -> MergedAs | None:
        with self._transaction() as con:
            query = "SELECT merged FROM request WHERE repository = ? AND epic = ?"
            found = con.execute(query, (self._repository, epic)).fetchone()
        return MergedAs(found[0]) if found and found[0] else None

    def approved(self, epic: int) -> Approvals | None:
        """There is nobody who could approve."""
        return None

    def close(self, epic: int) -> None:
        with self._transaction() as con:
            query = """INSERT INTO closed SELECT repository, epic FROM request
                WHERE repository = ? AND epic = ? AND merged IS NULL ON CONFLICT DO NOTHING"""
            con.execute(query, (self._repository, epic))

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
            query = """INSERT INTO draft (repository, task, title, "commit") VALUES (?, ?, ?, ?)
                ON CONFLICT (repository, task) DO UPDATE
                SET title = excluded.title, "commit" = excluded."commit", closed = 0 RETURNING number"""
            ((number,),) = con.execute(query, (self._repository, task, title, commit)).fetchall()
        return f"draft-{number}"

    def end_draft(self, task: int) -> None:
        with self._transaction() as con:
            con.execute("UPDATE draft SET closed = 1 WHERE repository = ? AND task = ?", (self._repository, task))

    def drafts(self) -> list[int]:
        with self._transaction() as con:
            query = "SELECT task FROM draft WHERE repository = ? AND NOT closed ORDER BY task"
            return [task for (task,) in con.execute(query, (self._repository,))]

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
        query = """SELECT number, epic, title, text, "commit", base, merged,
              epic IN (SELECT epic FROM closed WHERE closed.repository = request.repository)
            FROM request WHERE repository = ? ORDER BY number"""
        with self._transaction() as con:
            return [Request(*row[:-1], closed=bool(row[-1])) for row in con.execute(query, (self._repository,))]

    # ---- its file ---------------------------------------------------------------------------------------------------

    def _add_news(self, con: sqlite3.Connection, epic: int, kind: str, **what: object) -> None:
        query = "INSERT INTO news (repository, epic, kind, what) VALUES (?, ?, ?, ?)"
        con.execute(query, (self._repository, epic, kind, json.dumps(what)))

    def _transaction(self) -> AbstractContextManager[sqlite3.Connection]:
        return self._file.transaction()
