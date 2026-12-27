"""The database: one file, opened by one process, changed only in transactions."""

import fcntl
import re
import sqlite3
import time
import zlib
from collections.abc import Callable, Generator, Iterable
from contextlib import contextmanager
from pathlib import Path
from types import TracebackType
from typing import IO, Self

SCHEMA = Path(__file__).with_name("schema.sql")
# how a ticket comes into being; every other move is a transition of its machine
CREATED = [("epic", "", "created", "backlog"), ("story", "", "created", "backlog"), ("task", "", "created", "ready")]


class StoreInUse(Exception):
    """Another process has opened this database. `holder` is what that one says about itself, or ''."""

    def __init__(self, path: Path, holder: str):
        who = f" ({holder})" if holder else ""
        super().__init__(f"{path} is already open in another process{who}. Only one can use it at a time.")
        self.holder = holder


class OtherSchema(Exception):
    """The database was made by a version of swarm.cafe with other tables."""


class Refused(Exception):
    """A constraint with a name refused a change. `assumption` is that name."""

    def __init__(self, assumption: str):
        super().__init__(assumption)
        self.assumption = assumption


def in_use(path: Path) -> bool:
    """Whether a process has this database open now."""
    try:
        lock = Path(f"{path}.lock").open()
    except FileNotFoundError:
        return False
    with lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def take_lock(path: Path, holder: str) -> IO[str]:
    """Nobody else can open this database until the lock is closed. Raises `StoreInUse`."""
    file = Path(f"{path}.lock")
    lock = file.open("a")
    try:
        _lock(lock)
        lock.truncate(0)
        lock.write(holder)
        lock.flush()
    except BlockingIOError:
        lock.close()
        raise StoreInUse(path, file.read_text()) from None
    except BaseException:
        lock.close()
        raise
    return lock


def _lock(lock: IO[str]) -> None:
    """Tries it for a moment, since `in_use` has it for an instant too."""
    for _ in range(5):
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            time.sleep(0.01)
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)


class Store:
    """An open database. Use `open`, not the constructor."""

    def __init__(self, con: sqlite3.Connection, lock: IO[str], on_commit: Callable[[], None]):
        self._con = con
        self._lock = lock
        self._on_commit = on_commit
        self._names = _names(con)

    @classmethod
    def open(cls, path: Path, *, on_commit: Callable[[], None] = lambda: None, holder: str = "") -> Self:
        """`on_commit` runs after every transaction that was saved. `holder` tells others who has the lock."""
        lock = take_lock(path, holder)
        try:
            con = _connect(path)
            try:
                return cls(con, lock, on_commit)
            except BaseException:
                con.close()
                raise
        except BaseException:
            lock.close()
            raise

    def close(self) -> None:
        self._con.close()
        self._lock.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, kind: type[BaseException] | None, error: BaseException | None, at: TracebackType | None) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection]:
        """Everything inside is saved together, or nothing of it."""
        self._con.execute("BEGIN IMMEDIATE")
        try:
            yield self._con
            self._con.execute("COMMIT")
        except BaseException as error:
            if self._con.in_transaction:  # SQLite may have ended it already, on a full disk for example
                self._con.execute("ROLLBACK")
            name = self._refused_by(error)
            if name is None:
                raise
            raise Refused(name) from error
        self._on_commit()

    def allow(self, moves: Iterable[tuple[str, str, str, str]]) -> None:
        """The moves that exist, each with its level, the state it leaves, its name and the state it leads to."""
        with self.transaction() as con:
            con.execute("DELETE FROM defined_move")
            con.executemany("INSERT INTO defined_move VALUES (?, ?, ?, ?)", [*CREATED, *moves])

    def _refused_by(self, error: BaseException) -> str | None:
        if not isinstance(error, sqlite3.IntegrityError):
            return None
        if error.sqlite_errorname == "SQLITE_CONSTRAINT_TRIGGER":
            return str(error)
        return self._names.get(str(error))


@contextmanager
def reading(path: Path) -> Generator[sqlite3.Connection]:
    """Everything as it is at one moment, also while another process has it open. Nothing can be changed."""
    con = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, isolation_level=None)
    try:
        con.row_factory = sqlite3.Row
        if con.execute("PRAGMA user_version").fetchone()[0] != _version(SCHEMA.read_text()):
            raise OtherSchema(_OTHER.format(path))
        con.execute("BEGIN")
        yield con
    finally:
        con.close()


@contextmanager
def empty() -> Generator[sqlite3.Connection]:
    """What a database has before the first start, in memory."""
    con = sqlite3.connect(":memory:", isolation_level=None)
    try:
        con.row_factory = sqlite3.Row
        con.executescript(SCHEMA.read_text())
        yield con
    finally:
        con.close()


_OTHER = "{} was made with other tables than this version of swarm.cafe has."


def _version(schema: str) -> int:
    """Until there are migrations, any other schema is refused."""
    return zlib.crc32(schema.encode()) & 0x7FFFFFFF


def _connect(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(path, isolation_level=None)
    try:
        con.row_factory = sqlite3.Row
        schema = SCHEMA.read_text()
        version = _version(schema)
        found = con.execute("PRAGMA user_version").fetchone()[0]
        empty = con.execute("SELECT count(*) FROM sqlite_schema").fetchone()[0] == 0
        if found != version and not (empty and found == 0):
            raise OtherSchema(_OTHER.format(path))
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("PRAGMA synchronous = FULL")
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA recursive_triggers = ON")  # so REPLACE can't remove what is kept
        if empty:
            con.executescript(f"BEGIN IMMEDIATE;\n{schema}\nPRAGMA user_version = {version};\nCOMMIT;")
        return con
    except BaseException:
        con.close()
        raise


def _names(con: sqlite3.Connection) -> dict[str, str]:
    """The names of the constraints, by what SQLite says when one refuses something. Of an index it says the columns."""
    names: dict[str, str] = {}
    for kind, name, table, sql in con.execute("SELECT type, name, tbl_name, sql FROM sqlite_schema").fetchall():
        if kind == "table":
            for check in re.findall(r'CONSTRAINT "?([\w-]+)"? CHECK', sql):
                names[f"CHECK constraint failed: {check}"] = check
        elif kind == "index" and sql is not None and sql.startswith("CREATE UNIQUE INDEX"):
            columns = ", ".join(f"{table}.{row['name']}" for row in con.execute(f'PRAGMA index_info("{name}")'))
            names[f"UNIQUE constraint failed: {columns}"] = name
    return names
