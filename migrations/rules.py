"""Whether the old rules guarantee a new one, for what CQL can't state.

SQLite tries every combination of the values that matter: those that the rules name, NULL, and one that no rule names.
That's a proof only while a rule compares columns with fixed values, because then all other values are alike. A rule
that does anything else has to be the same as before.
"""

import math
import sqlite3
from collections.abc import Mapping, Sequence
from contextlib import closing, suppress
from dataclasses import dataclass, field
from itertools import count
from typing import cast

from migrations.operations import Change, Constant, Old
from migrations.schema import Column, Table, Unique
from swarm_cafe.store.versions import joined, name_in, tokens

MOST = 1_000_000  # combinations


@dataclass(frozen=True)
class Holds:
    combinations: int  # 0: an old rule already says it


@dataclass(frozen=True)
class Broken:
    example: dict[str, object]  # part of a row that could be there, with the new names


@dataclass(frozen=True)
class Unknown:
    why: str


def guaranteed(rule: str, change: Change) -> Holds | Broken | Unknown:
    """Whether every old row meets this rule of the new table, by the old rules and the constants."""
    names = _Names(change)
    if names.same(rule, names.new) in [names.same(old.text, names.old) for old in names.table.rules]:
        return Holds(0)
    try:
        wanted = _read(rule, names.new)
    except _Other as other:
        return Unknown(str(other))
    return _search(names, [wanted], f"({wanted.sql}) IS FALSE")  # NULL counts as met, as in a CHECK


def still_unique(unique: Unique, change: Change) -> Holds | Broken | Unknown:
    """Whether two old rows can never have the same values in this index of the new table: an old index over some of its
    columns covers all rows that it covers. A primary key counts as an index."""
    names = _Names(change)
    if any(change.columns.get(column) == Constant(None) for column in unique.columns):
        return Holds(1)  # NULL is never the same as NULL
    over = {names.new[column.lower()] for column in unique.columns}
    olds = [(one.columns, one.where) for one in names.table.unique] + [(names.table.key, None)]
    conditions = [where for columns, where in olds if columns and {names.old[c.lower()] for c in columns} <= over]
    if None in conditions:
        return Holds(0)
    # without an old index, no row may be covered
    known = [where for where in conditions if where is not None]
    if unique.where is None:
        wanted = _Tried("TRUE", {})
    else:
        if names.same(unique.where, names.new) in [names.same(where, names.old) for where in known]:
            return Holds(0)
        try:
            wanted = _read(unique.where, names.new)
        except _Other as other:
            return Unknown(str(other))
    found: Holds | Broken | Unknown = _search(names, [wanted], f"({wanted.sql}) IS TRUE")
    for where in known:
        if isinstance(found, Holds):
            break
        try:
            old = _read(where, names.old)
        except _Other as other:
            found = Unknown(f"the old index can't be compared: {other}")
        else:
            found = _search(names, [wanted, old], f"({wanted.sql}) IS TRUE AND ({old.sql}) IS NOT TRUE")
    return found


# ---- names ----------------------------------------------------------------------------------------------------------


class _Names:
    """What the columns are called in a search: the same for an old column and the new one that has its values."""

    def __init__(self, change: Change):
        assert change.old
        self.table: Table = change.old
        self.columns: dict[str, Column | Constant] = {}  # those that a search can set
        self.types: dict[str, Column] = {}
        self.old: dict[str, str] = {}
        self.new: dict[str, str] = {}
        self.said: dict[str, str] = {}  # the new names
        for number, column in enumerate(self.table.columns):
            name = f"{'calculated' if column.generated else 'old'}{number}"
            self.old[column.name.lower()] = name
            if not column.generated:
                self.columns[name] = self.types[name] = column
        for number, column in enumerate(change.new.columns):
            value = change.columns.get(column.name)
            if isinstance(value, Old):
                name = self.old[value.column.lower()]
            else:
                name = f"new{number}"
                if value is not None:
                    self.columns[name], self.types[name] = value, column
            self.new[column.name.lower()] = name
            self.said[name] = column.name
        for column in change.new.columns:  # one with the same formula has the same values
            for before in self.table.columns:
                if column.formula is None or before.formula is None or column.type != before.type:
                    continue
                if self.same(column.formula, self.new) == self.same(before.formula, self.old):
                    self.new[column.name.lower()] = self.old[before.name.lower()]

    def same(self, sql: str, names: Mapping[str, str]) -> str:
        """The text of a rule in these names, so that two that mean the same columns are equal."""

        def word(token: str) -> str:
            if token[0] == "'":
                return token
            name = names.get(name_in(token).lower())
            return f"<{name}>" if name else token if token[0] in '"`[' else token.upper()

        return joined(map(word, tokens(sql)))


# ---- reading a rule -------------------------------------------------------------------------------------------------


class _Other(Exception):
    """The rule does something else than comparing columns with fixed values."""


@dataclass(frozen=True)
class _Tried:
    """A rule that can be tried: its SQL in the names of the search, and what each column is compared with."""

    sql: str
    values: dict[str, set[str]]


_EQUAL = ("=", "==", "<>", "!=", "IS")
_KEYWORDS = {"AND", "OR", "NOT", "CASE", "WHEN", "THEN", "ELSE", "END", "IS", "IN", "NULL"}


def _read(sql: str, names: Mapping[str, str]) -> _Tried:
    reader = _Reader(sql, names)
    reader.either()
    if reader.at < len(reader.words):
        reader.other()
    return _Tried(" ".join(reader.words), reader.values)


@dataclass
class _Reader:
    """Goes through a rule once. Each method takes what it's named after, with the precedence that SQLite gives it, and
    raises `_Other` for everything that isn't a comparison with a fixed value, or something between such comparisons."""

    sql: str
    names: Mapping[str, str]
    at: int = 0
    values: dict[str, set[str]] = field(default_factory=dict[str, set[str]])

    def __post_init__(self) -> None:
        self.words = tokens(self.sql)
        self.written = list(self.words)

    def other(self) -> None:
        near = joined(self.written[max(self.at - 3, 0) : self.at + 3])
        raise _Other(f"`{joined(self.written)}` does more than compare columns with fixed values, near `{near}`")

    def next(self) -> str:
        return self.words[self.at].upper() if self.at < len(self.words) else ""

    def take(self, *words: str) -> bool:
        if self.next() not in words:
            return False
        self.at += 1
        return True

    def need(self, *words: str) -> None:
        if not self.take(*words):
            self.other()

    def either(self) -> None:
        self.all()
        while self.take("OR"):
            self.all()

    def all(self) -> None:
        self.negated()
        while self.take("AND"):
            self.negated()

    def negated(self) -> None:
        while self.take("NOT"):
            pass
        column = self.column()
        if column is not None:
            self.compared(column)
            return
        self.sum()
        while self.next() in _EQUAL:
            if self.take("IS"):
                self.take("NOT")
            else:
                self.at += 1
            self.sum()

    def compared(self, column: str) -> None:
        """What comes after a column. Whatever stands behind the fixed value is up to the caller, who refuses all that
        would bind to it."""
        if self.take("IS"):
            self.take("NOT")
            self.fixed(column)
        elif self.take(*_EQUAL):
            self.fixed(column)
        else:
            self.take("NOT")
            self.need("IN")
            self.need("(")
            self.fixed(column)
            while self.take(","):
                self.fixed(column)
            self.need(")")

    def sum(self) -> None:
        self.part()
        while self.take("+"):
            self.part()

    def part(self) -> None:
        if self.take("("):
            self.either()
            self.need(")")
        elif self.take("CASE"):
            column = self.column()
            self.need("WHEN")
            self.at -= 1
            while self.take("WHEN"):
                if column is None:
                    self.either()
                else:
                    self.fixed(column)
                self.need("THEN")
                self.either()
            if self.take("ELSE"):
                self.either()
            self.need("END")
        else:
            self.fixed(None)

    def column(self) -> str | None:
        """Takes a column when there is one, and puts its name in the search there."""
        if self.at == len(self.words) or self.next() in _KEYWORDS or self.next()[0] == "'":
            return None
        name = self.names.get(name_in(self.words[self.at]).lower())
        if name is None:
            return None
        self.words[self.at] = f"{name}.value"
        self.at += 1
        self.values.setdefault(name, set())
        return name

    def fixed(self, column: str | None) -> None:
        start = self.at
        self.take("-", "+")
        word = self.next()
        if not (
            word and (word[0].isdigit() or start == self.at and (word[0] == "'" or word[:2] == "X'" or word == "NULL"))
        ):
            self.other()
        self.at += 1
        if column is not None:
            self.values[column].add("".join(self.words[start : self.at]))


# ---- trying ---------------------------------------------------------------------------------------------------------


def _search(names: _Names, wanted: Sequence[_Tried], broken: str) -> Holds | Broken | Unknown:
    """Looks for a row that meets the old rules and this condition. It begins with the columns of the wanted rules, and
    takes in more only while it finds one, since most rules have nothing to do with it."""
    assumed: list[_Tried] = []
    for rule in names.table.rules:
        with suppress(_Other):  # one assumption less, which only makes this stricter
            read = _read(rule.text, names.old)
            if read.values.keys() <= names.columns.keys():
                assumed.append(read)
    chosen = {name for one in wanted for name in one.values}
    for name in chosen - names.columns.keys():
        return Unknown(f"{names.said.get(name, name)} is calculated, and only the columns behind it can be tried")
    while True:
        inside = [one for one in assumed if one.values.keys() <= chosen]
        found = _try(names, chosen, [*wanted, *inside], [f"({one.sql}) IS NOT FALSE" for one in inside] + [broken])
        if not isinstance(found, Broken):
            return found
        more = {name for one in assumed if one.values.keys() & chosen for name in one.values}
        if more <= chosen:
            return found
        chosen |= more


def _try(names: _Names, chosen: set[str], rules: Sequence[_Tried], conditions: list[str]) -> Holds | Broken | Unknown:
    order = sorted(chosen)
    with closing(sqlite3.connect(":memory:")) as con:
        try:
            sizes = [
                _fill(con, name, names, set[str]().union(*(r.values.get(name, ()) for r in rules))) for name in order
            ]
            combinations = math.prod(sizes)
            if combinations > MOST:
                return Unknown(f"there are {combinations} combinations of values, and more than {MOST} aren't tried")
            columns = ", ".join(f"{name}.value" for name in order) or "1"
            tables = f" FROM {', '.join(order)}" if order else ""
            row = cast(
                tuple[object, ...] | None,
                con.execute(f"SELECT {columns}{tables} WHERE {' AND '.join(conditions)} LIMIT 1").fetchone(),
            )
        except sqlite3.Error as error:
            return Unknown(f"SQLite can't try it: {error}")
    if row is None:
        return Holds(combinations)
    return Broken({names.said.get(name, name): value for name, value in zip(order, row, strict=False)})


def _fill(con: sqlite3.Connection, name: str, names: _Names, values: set[str]) -> int:
    """A table with the values that this column can have. It has the column's type, so that SQLite compares as it does
    there."""
    column, given = names.types[name], names.columns[name]
    con.execute(f"CREATE TABLE {name} (value {column.type} UNIQUE COLLATE {column.collation or 'BINARY'}) STRICT")
    if isinstance(given, Constant):
        con.execute(f"INSERT INTO {name} VALUES (?)", (given.value,))
        return 1
    for value in sorted(one for one in values if one.upper() != "NULL"):
        with suppress(sqlite3.IntegrityError):  # not of its type, so the column is never equal to it
            con.execute(f"INSERT OR IGNORE INTO {name} VALUES ({value})")
    for number in count(2):  # one that no rule names
        other: object = number
        if column.type in ("TEXT", "ANY"):
            other = f"other{number}"
        elif column.type == "BLOB":
            other = f"other{number}".encode()
        if con.execute(f"INSERT OR IGNORE INTO {name} VALUES (?)", (other,)).rowcount:
            break
    if not column.required:
        con.execute(f"INSERT INTO {name} VALUES (NULL)")
    return con.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
