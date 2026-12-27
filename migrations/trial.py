"""Tries a migration on a fuzzed database, and compares every value with what its operations say."""

import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import cast

from migrations.fuzz import NotReached, fill
from migrations.operations import Change, Constant, Old, Plan, Value
from migrations.schema import Table
from migrations.sql import number_of
from swarm_cafe.store.versions import quoted, shape, shape_of

type Rows = Counter[tuple[object, ...]]


def expected(con: sqlite3.Connection, plan: Plan) -> dict[str, Rows]:
    """The rows that each table has to have after the migration, from the database before it and the plan alone."""
    changes = {change.new.name: change for change in plan.changes}
    wanted: dict[str, Rows] = {}
    for name, table in plan.new.items():
        change = changes.get(name)
        if change is None:
            wanted[name] = _rows(con, table, _columns(table), numbered=True)
        elif change.old is None:
            wanted[name] = Counter()
        else:
            values = [change.columns[column] for column in _columns(table)]
            kinds = {column.name: column.type for column in table.columns}
            constants = [
                _exact(value.value, kinds[column]) if isinstance(value, Constant) else None
                for column, value in zip(_columns(table), values, strict=True)
            ]
            rows: Rows = Counter()
            taken = [value.column for value in values if isinstance(value, Old)]
            for old, count in _rows(con, change.old, taken, numbered=_numbered(change)).items():
                left = iter(old)
                number = next(left)
                rows[number, *(next(left) if constant is None else constant for constant in constants)] += count
            wanted[name] = rows
    return wanted


def compare(con: sqlite3.Connection, plan: Plan, wanted: dict[str, Rows], new: str) -> list[str]:
    """What is wrong with the database after the migration, compared with the expected rows and the new schema."""
    problems = _differences(con, new)
    changes = {change.new.name: change for change in plan.changes}
    for name, table in plan.new.items():
        try:
            found = _rows(con, table, _columns(table), numbered=_numbered(changes.get(name)))
        except sqlite3.OperationalError as error:
            problems.append(f"{name} can't be read: {error}")
            continue
        gone, extra = wanted[name] - found, found - wanted[name]
        if gone:
            problems.append(
                f"{name}: {gone.total()} rows are gone or changed, such as {_shown(table, next(iter(gone)))}"
            )
        if extra:
            problems.append(
                f"{name}: {extra.total()} rows are new or changed, such as {_shown(table, next(iter(extra)))}"
            )
    lost = Counter((table, to) for table, _, to, _ in con.execute("PRAGMA foreign_key_check").fetchall())
    problems += [f"{table}: {count} rows refer to a row of {to} that is missing" for (table, to), count in lost.items()]
    problems += [f"SQLite finds damage: {text}" for (text,) in con.execute("PRAGMA integrity_check") if text != "ok"]
    return problems


def try_out(old: str, new: str, plan: Plan, script: str, folder: Path, seed: int) -> list[str]:
    """Fills a database in this folder, migrates it and says what is wrong then."""
    path = folder / f"seed-{seed}.db"
    path.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(path, isolation_level=None)) as con:
            con.execute("PRAGMA synchronous = OFF")
            fill(con, old, seed=seed)
            wanted = expected(con, plan)
            con.execute("PRAGMA foreign_keys = OFF")
            con.executescript(f"BEGIN IMMEDIATE;\n{script}\nCOMMIT;")
        with closing(sqlite3.connect(path, isolation_level=None)) as con:  # what is really in the file
            problems = compare(con, plan, wanted, new)
    except NotReached as error:
        problems = error.targets
    except sqlite3.Error as error:
        problems = [f"SQLite refuses the SQL: {error}"]
    return [f"seed {seed}: {problem}" for problem in problems]


def _differences(con: sqlite3.Connection, new: str) -> list[str]:
    have, want = shape(con), shape_of(new)
    problems: list[str] = []
    for kind, name in sorted(have.keys() | want.keys()):
        if (kind, name) not in have:
            problems.append(f"the {kind} {name} is missing: {want[kind, name]}")
        elif (kind, name) not in want:
            problems.append(f"the {kind} {name} isn't in the new schema: {have[kind, name]}")
        elif have[kind, name] != want[kind, name]:
            problems.append(f"the {kind} {name} is {have[kind, name]}, and should be {want[kind, name]}")
    return problems


def _columns(table: Table) -> list[str]:
    """What is calculated follows from the rest, and its formula is compared with the schema."""
    return [column.name for column in table.columns if not column.generated]


def _numbered(change: Change | None) -> bool:
    """Whether the numbers of the rows have to stay. They can't when only the old or only the new table has them."""
    return change is None or change.old is None or bool(number_of(change.old) and number_of(change.new))


def _rows(con: sqlite3.Connection, table: Table, columns: list[str], *, numbered: bool) -> Rows:
    """Each row as its number, where that counts and no column has it, and its values, each with its type."""
    names = [*map(quoted, columns)]
    number = number_of(table) if numbered else None
    values = [number or "NULL", *(part for name in names for part in (f"typeof({name})", name))]
    before = con.text_factory
    con.text_factory = bytes  # a text can have bytes that Python couldn't read
    try:
        found = con.execute(f"SELECT {', '.join(values)} FROM {quoted(table.name)}").fetchall()
    finally:
        con.text_factory = before
    return Counter(
        (row[0], *((kind.decode(), _comparable(value)) for kind, value in zip(row[1::2], row[2::2], strict=True)))
        for row in found
    )


def _exact(value: Value, kind: str) -> tuple[str, object]:
    """A constant as `_rows` gives it, once it's in a column of this type."""
    if value is None:
        return "null", None
    if isinstance(value, str):
        return "text", value.encode()
    if isinstance(value, float) or kind == "REAL":
        return "real", _comparable(float(value))
    return "integer", value


def _comparable(value: object) -> object:
    return value.hex() if isinstance(value, float) else value  # -0.0 equals 0.0


def _shown(table: Table, row: tuple[object, ...]) -> str:
    def short(value: object) -> str:
        if isinstance(value, bytes):
            value = value.decode(errors="replace")
        text = "NULL" if value is None else repr(value)
        return text if len(text) <= 60 else f"{text[:60]}…"

    values = [cast(tuple[str, object], value)[1] for value in row[1:]]
    said = [f"{name}: {short(value)}" for name, value in zip(_columns(table), values, strict=True)]
    return ", ".join(said if row[0] is None else [f"row {row[0]}", *said])
