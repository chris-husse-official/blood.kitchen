"""What the swarm knows about the commits that it made, in the database of the project.

Epics commit in threads of their own while the loop has its transaction, so this has a connection of its own.
"""

import sqlite3
import threading
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from swarm_cafe.repo.central import Made

_PATIENCE = 60.0  # seconds that it waits for the loop's transactions, which are short
_AT_ONCE = 500  # so many commits are asked for in one query


class CommitFacts:
    def __init__(self, database: Path, on_commit: Callable[[], None] = lambda: None):
        """`database`: one that is open already, so it has its tables. `on_commit`: as for `Store.open`."""
        self._on_commit = on_commit
        self._lock = threading.Lock()
        self._con = sqlite3.connect(database, timeout=_PATIENCE, isolation_level=None, check_same_thread=False)
        self._con.execute("PRAGMA synchronous = FULL")
        self._con.execute("PRAGMA foreign_keys = ON")

    def close(self) -> None:
        with self._lock:
            self._con.close()

    def add(self, repository: str, commit: str, made: Made) -> bool:
        """Again, it changes nothing. False: something else is known about this commit already."""
        query = """INSERT INTO commit_fact (repository, sha, ticket, work, employee, unfinished, fix)
            VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (repository, sha) DO NOTHING"""
        fix = "\n".join(made.fixes) or None
        with self._lock:
            given = (repository, commit, made.ticket, made.work, made.employee, made.unfinished, fix)
            new = self._con.execute(query, given).rowcount == 1
        if new:
            self._on_commit()
        return new or self.of(repository, [commit]).get(commit) == made

    def of(self, repository: str, commits: Sequence[str]) -> Mapping[str, Made]:
        found: dict[str, Made] = {}
        for start in range(0, len(commits), _AT_ONCE):
            some = commits[start : start + _AT_ONCE]
            query = f"""SELECT sha, ticket, work, employee, unfinished, fix FROM commit_fact
                WHERE repository = ? AND sha IN ({", ".join("?" * len(some))})"""
            with self._lock:
                rows = self._con.execute(query, (repository, *some)).fetchall()
            for sha, ticket, work, employee, unfinished, fix in rows:
                found[sha] = Made(ticket, work, employee, bool(unfinished), tuple(fix.split("\n")) if fix else ())
        return found
