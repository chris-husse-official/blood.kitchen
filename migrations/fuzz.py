"""Fills a database with made-up rows that satisfy all rules of its schema, for trying out migrations.

It knows only what SQLite and the text of the schema say. The triggers don't see the rows, so there are also histories
that the swarm could never write.
"""

import os
import random
import sqlite3
from collections.abc import Iterable, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from typing import Final

from migrations.schema import Column, Reference, Table, closing_of, tables
from migrations.sql import number_of
from swarm_cafe.store.versions import joined, name_in, quoted, tokens

type Value = str | int | float | bytes | None
type Row = dict[str, Value]

TEXTS = [
    *("", " ", "'", '"', "a'b\"c", "NULL", "ünï—😀", "\n\t\r\n", "%_\\", "x" * 5000, "0", "1e5", "-- ;", "a\0b", "\0"),
    *("\ufeff", "{}", "[]"),
]
NUMBERS = [0, 1, -1, 2, 7, 2**31, 2**53 + 1, 2**63 - 1, -(2**63)]
REALS = [0.0, -0.0, 1.0, 1.5, 0.1, 1e308, -1e-308, float("inf")]
BYTES = [b"", b"\0", b"text", b"\xff\xfe"]
JSONS = ["[]", "{}", '["a"]', '["é\'\\"", "b"]', '{"a": null}', " [ 1 ] ", "null", "1"]

ROUNDS = 20
TRIES = 300  # for one row


class NotReached(Exception):
    """Some of what the rows should show never occurred. `targets` says what."""

    def __init__(self, targets: list[str]):
        super().__init__("\n".join(targets))
        self.targets = targets


class _Something:
    """Any value but NULL."""


SOMETHING: Final = _Something()


@dataclass(frozen=True)
class _Target:
    column: str
    value: Value | _Something


@dataclass
class _Known:
    """What the generator knows about a table."""

    table: Table
    columns: dict[str, Column]  # those that are written
    number: str | None  # what SQLite calls the number of a row, where no column has it
    listed: dict[str, list[Value]] = field(
        default_factory=dict[str, list[Value]]
    )  # the values in the lists of its rules
    named: dict[str, list[Value]] = field(default_factory=dict[str, list[Value]])  # all others that its rules name
    json: set[str] = field(default_factory=set[str])
    refusals: dict[str, list[str]] = field(
        default_factory=dict[str, list[str]]
    )  # what SQLite says -> what to draw again
    targets: list[_Target] = field(default_factory=list[_Target])
    refused: str = ""  # the last reason
    left: dict[str, list[Value]] = field(default_factory=dict[str, list[Value]])  # unusual values, by column and type

    @property
    def key(self) -> list[str]:
        """What tells its rows apart."""
        key = list(self.table.key) or [self.number or ""]
        if not key[0]:
            raise ValueError(f"{self.table.name}: nothing tells its rows apart. Give it a primary key")
        return key


def seeds() -> list[int]:
    """The same ones each time, and two random ones when MIGRATION_SEEDS=new."""
    fixed = [1, 2, 3]
    if os.environ.get("MIGRATION_SEEDS") != "new":
        return fixed
    # the processes of one run of pytest have to find the same tests; without such a run it's None, and so by chance
    chance = random.Random(os.environ.get("PYTEST_XDIST_TESTRUNUID"))
    return fixed + [chance.randrange(1_000, 1_000_000_000) for _ in range(2)]


def fill(con: sqlite3.Connection, schema: str, *, seed: int, rows: int = 60) -> None:
    """Creates the schema in an empty database, with at least about this many rows in each table.

    Raises `NotReached` unless every optional column is NULL and not NULL and every listed value occurs. The database is
    filled even then.
    """
    [had] = con.execute("PRAGMA foreign_keys").fetchone()
    con.executescript(schema)
    con.execute("PRAGMA foreign_keys = OFF")
    triggers = con.execute("SELECT name, sql FROM sqlite_schema WHERE type = 'trigger' ORDER BY rowid").fetchall()
    con.execute("BEGIN")
    for name, _ in triggers:
        con.execute(f"DROP TRIGGER {quoted(name)}")
    missed = _Generator(con, tables(schema), random.Random(seed), rows).fill()
    for _, sql in triggers:
        con.execute(sql)
    con.execute("COMMIT")
    con.execute(f"PRAGMA foreign_keys = {had}")
    if missed:
        raise NotReached(missed)


class _Generator:
    def __init__(self, con: sqlite3.Connection, found: dict[str, Table], chance: random.Random, rows: int):
        self._con = con
        self._chance = chance
        self._rows = rows
        self._known = {name: _known(table) for name, table in found.items()}
        # the values that references can point to, by table and columns
        self._there: dict[tuple[str, tuple[str, ...]], list[tuple[Value, ...]]] = {
            (one.table, one.to): [] for table in found.values() for one in table.references
        }

    def fill(self) -> list[str]:
        """Returns what it never reached."""
        missed: dict[str, list[_Target]] = {name: [] for name in self._known}
        for _ in range(ROUNDS):
            for name, known in self._known.items():
                self._add_rows(known)
                for target in missed[name]:
                    for _ in range(3):
                        self._insert(known, target)
            self._mend()
            missed = {name: self._missed(known) for name, known in self._known.items()}
            if not any(missed.values()) and all(map(self._count, self._known.values())):
                return []
        said: list[str] = []
        for name, known in self._known.items():
            if self._count(known):
                said += [_says(name, target) for target in missed[name]]
            else:
                said.append(f"{name} has no rows. The last one was refused: {known.refused}")
        return said

    def _count(self, known: _Known) -> int:
        return self._con.execute(f"SELECT count(*) FROM {quoted(known.table.name)}").fetchone()[0]

    def _add_rows(self, known: _Known) -> None:
        failed = 0
        for _ in range(self._rows - self._count(known)):
            failed = 0 if self._insert(known) else failed + 1
            if failed == 3:  # the next round tries again, when there is more to point to
                return

    def _missed(self, known: _Known) -> list[_Target]:
        def occurs(target: _Target) -> bool:
            what = "IS NOT NULL" if isinstance(target.value, _Something) else "IS ?"
            return self._con.execute(
                f"SELECT 1 FROM {quoted(known.table.name)} WHERE {quoted(target.column)} {what} LIMIT 1",
                [] if isinstance(target.value, _Something) else [target.value],
            ).fetchone()

        return [target for target in known.targets if not occurs(target)]

    # ---- one row ----------------------------------------------------------------------------------------------------

    def _insert(self, known: _Known, target: _Target | None = None, depth: int = 0) -> bool:
        """Draws a row, and what a refusal names again, until SQLite takes it."""
        row: Row = {}
        names = list(known.columns)
        if known.number:
            names.append(known.number)
        self._draw(known, row, names, target)
        sql = (
            f"INSERT INTO {quoted(known.table.name)} ({', '.join(map(quoted, names))}) "
            f"VALUES ({', '.join('?' * len(names))})"
        )
        fixed = target.column if target and not isinstance(target.value, _Something) else None
        for _ in range(TRIES):
            try:
                self._con.execute(sql, [row[name] for name in names])
            except sqlite3.Error as error:
                if not _is_refusal(error):
                    raise
                known.refused = str(error)
                again = [name for name in _named_by(known, known.refused) if name != fixed]
                if not again:
                    return False
                if "UNIQUE" in known.refused and depth < 2 and self._chance.random() < 0.1:
                    self._add_something_to_point_to(known, again, depth)
                self._draw(
                    known, row, self._chance.sample(again, min(len(again), self._chance.choice([1, 1, 2]))), target
                )
            else:
                for (table, columns), there in self._there.items():
                    if table == known.table.name and all(name in row for name in columns):
                        there.append(tuple(row[name] for name in columns))
                return True
        return False

    def _add_something_to_point_to(self, known: _Known, columns: list[str], depth: int) -> None:
        """When a column has to be unique, all that it could point to may be taken."""
        for one in known.table.references:
            if set(columns) <= set(one.columns) and one.table != known.table.name:
                self._insert(self._known[one.table], depth=depth + 1)

    def _draw(self, known: _Known, row: Row, names: Iterable[str], target: _Target | None) -> None:
        names = list(names)
        fixed: str | None = None
        for name in names:
            aimed = target is not None and name == target.column
            if aimed and target and not isinstance(target.value, _Something):
                row[name] = target.value
                fixed = name
            elif name == known.number:
                row[name] = self._chance.randrange(1, self._rows * 40)
            else:
                row[name] = self._value(known, known.columns[name], row, optional=not aimed)
        for one in known.table.references:  # several columns that together point to one row
            if len(one.columns) == 1 or not set(names) & set(one.columns) or fixed in one.columns:
                continue
            there = self._there[one.table, one.to]
            if there and all(row.get(name) is not None for name in one.columns):
                row.update(zip(one.columns, self._chance.choice(there), strict=True))

    def _value(self, known: _Known, column: Column, row: Row, *, optional: bool) -> Value:
        chance = self._chance
        if optional and not column.required and chance.random() < 0.45:
            return None
        for one in known.table.references:
            if one.columns == (column.name,):
                own = row.get(one.to[0]) if one.table == known.table.name else None
                if own is not None and chance.random() < 0.4:
                    return own  # it points to itself
                there = self._there[one.table, one.to]
                if there:
                    return chance.choice(there)[0]
        listed, named = known.listed.get(column.name), known.named.get(column.name)
        if listed and chance.random() < 0.95:
            return chance.choice(listed)
        if named and chance.random() < 0.3:
            return chance.choice(named)
        if column.name in known.json:
            return chance.choice(JSONS)
        kind = chance.choice(["TEXT", "INTEGER", "REAL", "BLOB"]) if column.type == "ANY" else column.type
        match kind:
            case "INTEGER" | "INT":
                if column.name in known.table.key or _points(known.table, column.name):
                    return chance.randrange(-5, self._rows * 40) if chance.random() < 0.95 else chance.choice(NUMBERS)
                return self._unusual(known, column, NUMBERS)
            case "REAL":
                return self._unusual(known, column, REALS)
            case "BLOB":
                return self._unusual(known, column, BYTES)
            case _:
                if chance.random() < 0.6:
                    return self._unusual(known, column, TEXTS)
                ranges = [(32, 127), (0xA0, 0x2FFF)]
                return "".join(chr(chance.randrange(*chance.choice(ranges))) for _ in range(chance.randrange(1, 12)))

    def _unusual(self, known: _Known, column: Column, values: Sequence[Value]) -> Value:
        """One after the other, so that each column gets all of them."""
        left = known.left.setdefault(f"{column.name} {type(values[0]).__name__}", [])
        if not left:
            left += self._chance.sample(values, len(values))
        return left.pop()

    # ---- references to missing rows ---------------------------------------------------------------------------------

    def _mend(self) -> None:
        """Points every reference to a row that exists. A row goes only when that isn't possible."""
        self._look_again()
        turn = 0
        while self._con.execute("PRAGMA foreign_key_check").fetchone():
            for known in self._known.values():
                for one in known.table.references:
                    self._mend_reference(known, one, point=turn < 10)  # so that it ends even when they go in circles
            turn += 1

    def _mend_reference(self, known: _Known, one: Reference, *, point: bool) -> None:
        table = quoted(known.table.name)
        where = " AND ".join(f"{quoted(name)} = ?" for name in known.key)
        there = self._there[one.table, one.to]
        same = " AND ".join(f"o.{quoted(to)} = t.{quoted(name)}" for name, to in zip(one.columns, one.to, strict=True))
        lost = self._con.execute(
            f"SELECT {', '.join(f't.{quoted(name)}' for name in known.key)} FROM {table} t WHERE "
            + " AND ".join(f"t.{quoted(name)} IS NOT NULL" for name in one.columns)
            + f" AND NOT EXISTS (SELECT 1 FROM {quoted(one.table)} o WHERE {same})"
        ).fetchall()
        change = f"UPDATE {table} SET {', '.join(f'{quoted(name)} = ?' for name in one.columns)} WHERE {where}"
        for key in lost:
            for values in self._chance.sample(there, len(there)) if point else []:
                try:
                    self._con.execute(change, [*values, *key])
                    break
                except sqlite3.Error as error:
                    if not _is_refusal(error):
                        raise
            else:
                self._con.execute(f"DELETE FROM {table} WHERE {where}", key)
        if lost:
            self._look_again(known.table.name)

    def _look_again(self, changed: str | None = None) -> None:
        for table, columns in self._there:
            if changed in (None, table):
                names = ", ".join(map(quoted, columns))
                self._there[table, columns] = self._con.execute(f"SELECT {names} FROM {quoted(table)}").fetchall()


def _points(table: Table, column: str) -> bool:
    return any(column in one.columns for one in table.references)


def _is_refusal(error: sqlite3.Error) -> bool:
    """Whether it's about the values. A function in a rule can also fail on them, which is no IntegrityError."""
    return isinstance(error, sqlite3.IntegrityError) or error.sqlite_errorcode == sqlite3.SQLITE_ERROR


def _says(table: str, target: _Target) -> str:
    match target.value:
        case _Something():
            return f"{table}.{target.column} is always NULL"
        case None:
            return f"{table}.{target.column} is never NULL"
        case value:
            return f"{table}.{target.column} is never {value!r}"


# ---- what a schema says about its values ----------------------------------------------------------------------------


def _named_by(known: _Known, message: str) -> list[str]:
    """The columns that a refusal is about, or all when it doesn't say."""
    what = message.partition("constraint failed: ")[2]
    found = known.refusals.get(what) or known.refusals.get(joined(tokens(what)))
    return found or list(known.columns)


def _known(table: Table) -> _Known:
    written = {column.name: column for column in table.columns if not column.generated}
    known = _Known(table, written, number_of(table))
    names = {column.name.lower(): column.name for column in table.columns}
    formulas = {column.name: tokens(column.formula) for column in table.columns if column.formula}

    def columns_in(words: Iterable[str]) -> list[str]:
        """Those that are written. A calculated one stands for what it's calculated from."""
        found: list[str] = []
        for word in words:
            name = names.get(name_in(word).lower()) if word[0] != "'" else None
            if name in formulas:
                found += columns_in(formulas[name])
            elif name:
                found.append(name)
        return list(dict.fromkeys(found))

    def refused(message: str, columns: list[str]) -> None:
        known.refusals[message] = list(dict.fromkeys([*known.refusals.get(message, []), *columns]))

    def together(columns: Iterable[str]) -> str:
        return ", ".join(f"{table.name}.{column}" for column in columns)

    refused(together(table.key), list(table.key))
    if known.number:
        refused(f"{table.name}.rowid", [known.number])
    for name, words in formulas.items():
        refused(together([name]), columns_in(words))
    for one in table.unique:
        where = tokens(one.where) if one.where else []
        refused(together(one.columns), columns_in([*map(quoted, one.columns), *where]))

    with closing(sqlite3.connect(":memory:")) as con:
        for rule in table.rules:
            words = tokens(rule.text)
            about = columns_in(words)
            refused(rule.name or rule.text, about)
            values = [value for word in words if word[0] in "'0123456789" for value in _constant(con, word)]
            for name in about:
                known.named.setdefault(name, []).extend(v for v in values if _fits(v, written[name]))
            for at, word in enumerate(words[:-1]):
                name = names.get(name_in(words[at - 1]).lower()) if at else None
                if word.upper() == "IN" and words[at + 1] == "(" and name in written:
                    inside = words[at + 2 : closing_of(words, at + 1)]
                    known.listed.setdefault(name, []).extend(_list(con, inside))
                if word.lower().startswith("json") and words[at + 1] == "(":
                    known.json.update(columns_in(words[at + 2 : closing_of(words, at + 1)]))
    for name, column in written.items():
        if name in known.listed:
            known.listed[name] = list(dict.fromkeys(known.listed[name]))
            known.targets += [_Target(name, value) for value in known.listed[name] if value is not None]
        if not column.required and name not in table.key:
            known.targets += [_Target(name, SOMETHING), _Target(name, None)]
    return known


def _fits(value: Value, column: Column) -> bool:
    kinds = {"TEXT": str, "INTEGER": int, "INT": int, "REAL": float, "BLOB": bytes}
    return column.type == "ANY" or isinstance(value, kinds[column.type])


def _list(con: sqlite3.Connection, words: list[str]) -> list[Value]:
    """The fixed values of a list. What is calculated from columns isn't one."""
    found: list[Value] = []
    first = depth = 0
    for at, word in enumerate([*words, ","]):
        depth += (word == "(") - (word == ")")
        if word == "," and depth == 0:
            found += _constant(con, joined(words[first:at]))
            first = at + 1
    return found


def _constant(con: sqlite3.Connection, sql: str) -> list[Value]:
    try:
        return list(con.execute(f"SELECT {sql}").fetchone())
    except sqlite3.Error:
        return []
