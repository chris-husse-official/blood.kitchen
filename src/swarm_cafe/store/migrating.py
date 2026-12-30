"""Brings the database of an earlier version of swarm.cafe to the tables of this one, completely or not at all."""

import hashlib
import os
import re
import sqlite3
from collections.abc import Callable, Collection
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from swarm_cafe.store.versions import CHAIN, Chain, shape, shape_of, version_of

_COPY = re.compile(r"(\d{4}-\d{2}-\d{2}-\d{6})-version-(\d+)(?:-(\d+))?\.db")
_UNFINISHED = "unfinished.db"  # there's only one, so the next start clears away what a killed one left


@dataclass(frozen=True)
class Migrated:
    before: int
    after: int
    copy: Path


class NoCopy(Exception):
    """The database couldn't be copied. Nothing has changed."""


class MigrationFailed(Exception):
    """Nothing has changed here either. `copy` is the one from before."""

    def __init__(self, what: str, copy: Path):
        super().__init__(what)
        self.copy = copy


def bring_up_to_date(
    path: Path,
    copies: Path,
    now: datetime,
    *,
    refill: Callable[[sqlite3.Connection], None],
    chain: Chain = CHAIN,
    after_each: Callable[[int], None] = lambda number: None,
) -> Migrated | None:
    """None: there was nothing to do. The caller has the lock.

    `refill` writes the search index anew. `after_each` runs after every statement, with its number.
    Raises `NoCopy`, `MigrationFailed`, and what `version_of` raises.
    """
    if not path.exists():
        return None
    with closing(sqlite3.connect(path, isolation_level=None)) as con:
        before, after = version_of(con, chain), chain.last()
        if before in (0, after):
            return None
        try:
            copy = _copied(con, copies, now, before)
        except (OSError, sqlite3.OperationalError) as error:  # a damaged database is another kind of error
            raise NoCopy(f"{path} couldn't be copied to {copies}: {error}. Nothing in it has changed") from error
        try:
            _migrate(con, chain, before, refill, after_each)
        except Exception as error:
            what = f"{path} couldn't be brought from version {before} to {after}: {error}. Nothing in it has changed"
            raise MigrationFailed(what, copy) from error
    return Migrated(before, after, copy)


def copied(path: Path, copies: Path, now: datetime, chain: Chain = CHAIN) -> Path:
    """The copy of a database before anything is done with it. One that is the same as the latest copy has that.

    Raises `NoCopy`, and what `version_of` raises."""
    with closing(sqlite3.connect(path, isolation_level=None)) as con:
        version = version_of(con, chain)
        try:
            return _copied(con, copies, now, version)
        except (OSError, sqlite3.OperationalError) as error:
            raise NoCopy(f"{path} couldn't be copied to {copies}: {error}. Nothing in it has changed") from error


def latest_copy(copies: Path, versions: Collection[int]) -> Path | None:
    """The one that was made last of a database with one of these versions."""
    there: list[tuple[str, int, Path]] = []
    for path in copies.glob("*.db"):
        if (name := _COPY.fullmatch(path.name)) and int(name[2]) in versions:
            there.append((name[1], int(name[3] or 1), path))
    return max(there)[-1] if there else None


# ---- the copy -------------------------------------------------------------------------------------------------------


def _copied(con: sqlite3.Connection, copies: Path, now: datetime, version: int) -> Path:
    """Everything that is saved, also what SQLite still keeps in its other files. It's only named when it's complete."""
    copies.mkdir(exist_ok=True)
    _to_disk(copies.parent)
    unfinished = copies / _UNFINISHED
    _forget(unfinished)
    try:
        with closing(sqlite3.connect(unfinished, isolation_level=None)) as other:
            other.execute("PRAGMA journal_mode = OFF")  # half a copy is of no use to anybody
            other.execute("PRAGMA synchronous = OFF")
            con.backup(other)
        _to_disk(unfinished)
        latest = latest_copy(copies, [version])
        if latest is not None and _same(latest, unfinished):  # the start before this one failed after its copy
            return latest
        copy = _free(copies, f"{now:%Y-%m-%d-%H%M%S}-version-{version}")
        unfinished.rename(copy)
        _to_disk(copies)
        return copy
    finally:
        _forget(unfinished)


def _forget(unfinished: Path) -> None:
    for end in ("", "-journal", "-wal", "-shm"):
        Path(f"{unfinished}{end}").unlink(missing_ok=True)


def _free(copies: Path, name: str) -> Path:
    """No copy ever takes the place of another."""
    path, number = copies / f"{name}.db", 1
    while path.exists():
        number += 1
        path = copies / f"{name}-{number}.db"
    return path


def _same(one: Path, other: Path) -> bool:
    return one.stat().st_size == other.stat().st_size and _digest(one) == _digest(other)


def _digest(path: Path) -> bytes:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").digest()


def _to_disk(path: Path) -> None:
    """A file, or the names in a folder."""
    handle = os.open(path, os.O_RDONLY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)


# ---- the migration --------------------------------------------------------------------------------------------------


def _migrate(
    con: sqlite3.Connection,
    chain: Chain,
    before: int,
    refill: Callable[[sqlite3.Connection], None],
    after_each: Callable[[int], None],
) -> None:
    """All versions in one transaction."""
    con.execute("PRAGMA synchronous = FULL")
    con.execute("PRAGMA foreign_keys = OFF")  # tables are made anew, and inside a transaction this can't be changed
    con.execute("BEGIN IMMEDIATE")
    try:
        number = 0
        index, emptied = _search_index(con), False
        for version in chain.way(before):
            for statement in chain.script(version):
                con.execute(statement)
                number += 1
                after_each(number)
            # each version is looked at, since a later one can bring the old definition back
            was, index = index, _search_index(con)
            emptied = emptied or index != was
        if emptied:
            refill(con)
        con.execute(f"PRAGMA user_version = {chain.last()}")
        after_each(number + 1)
        if wrong := _wrong(con, chain.snapshot(chain.last())):
            raise ValueError("; ".join(wrong))
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:  # SQLite may have ended it already, on a full disk for example
            con.execute("ROLLBACK")
        raise


def _search_index(con: sqlite3.Connection) -> dict[tuple[str, str], str]:
    return {name: sql for name, sql in shape(con).items() if sql.startswith("CREATE VIRTUAL")}


def _wrong(con: sqlite3.Connection, snapshot: str) -> list[str]:
    have, want = shape(con), shape_of(snapshot)
    different = sorted(name for name in have.keys() | want.keys() if have.get(name) != want.get(name))
    lost = sorted({(table, to) for table, _, to, _ in con.execute("PRAGMA foreign_key_check")})
    return [f"the {kind} {name} isn't as this version has it" for kind, name in different] + [
        f"{table} refers to rows of {to} that are missing" for table, to in lost
    ]
