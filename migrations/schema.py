"""The tables of a schema: what SQLite says about them, and their rules, which only their text says."""

import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass, field

from swarm_cafe.store.versions import joined, name_in, quoted, tokens


class Refused(Exception):
    """A schema or a migration that can't be used. `reasons` has everything that's wrong with it."""

    def __init__(self, reasons: Sequence[str]):
        super().__init__("\n".join(reasons))
        self.reasons = list(reasons)


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    required: bool
    generated: bool
    formula: str | None = None  # of a generated one
    collation: str | None = None  # how its texts are compared, when it says so


@dataclass(frozen=True)
class Reference:
    columns: tuple[str, ...]
    table: str
    to: tuple[str, ...]


@dataclass(frozen=True)
class Rule:
    """A CHECK."""

    name: str | None
    text: str
    column: str | None = None  # the one it's written in; None: it's one of the whole table


@dataclass(frozen=True)
class Unique:
    name: str
    columns: tuple[str, ...]
    where: str | None


@dataclass(frozen=True)
class Table:
    name: str
    columns: tuple[Column, ...]
    key: tuple[str, ...]
    without_rowid: bool
    references: tuple[Reference, ...]
    rules: tuple[Rule, ...]
    unique: tuple[Unique, ...]


def tables(sql: str) -> dict[str, Table]:
    """In the order of the schema, without virtual tables and what belongs to them. Raises `Refused`."""
    with closing(sqlite3.connect(":memory:")) as con:
        try:
            con.executescript(sql)
        except sqlite3.Error as error:
            raise Refused([f"SQLite can't read the schema: {error}"]) from None
        kinds = {
            name: (kind, bool(rowid), bool(strict))
            for _, name, kind, _, rowid, strict in con.execute("PRAGMA main.table_list").fetchall()
        }
        found: dict[str, Table] = {}
        wrong: list[str] = []
        for name, text in con.execute("SELECT name, sql FROM sqlite_schema WHERE type = 'table'").fetchall():
            kind, without_rowid, strict = kinds[name]
            if kind != "table" or name.startswith("sqlite_"):
                continue
            if not strict:
                wrong.append(f"{name}: a table has to be STRICT, or its values could have any type")
            if "AUTOINCREMENT" in map(str.upper, tokens(text)):
                wrong.append(f"{name}: a migration would lose the counter of AUTOINCREMENT. Leave it out")
            found[name] = _table(con, name, tokens(text), without_rowid, wrong)
    for table in found.values():
        gone = [one.table for one in table.references if one.table not in found]
        wrong += [f"{table.name}: it refers to {other}, and there is no such table" for other in gone]
    if wrong:
        raise Refused(wrong)
    return {
        name: Table(
            name,
            table.columns,
            table.key,
            table.without_rowid,
            tuple(Reference(r.columns, r.table, r.to or found[r.table].key) for r in table.references),
            table.rules,
            table.unique,
        )
        for name, table in found.items()
    }


def _table(con: sqlite3.Connection, name: str, words: list[str], without_rowid: bool, wrong: list[str]) -> Table:
    parts, _ = definitions(words)
    written = {part.column: part for part in parts if part.column is not None}
    columns: list[Column] = []
    key: dict[int, str] = {}
    info = con.execute(f"PRAGMA table_xinfo({quoted(name)})").fetchall()
    alone = sum(1 for *_, place, _ in info if place) == 1
    for _, column, kind, needed, _, place, hidden in info:
        if place:
            key[place] = column
        number = bool(place) and alone and kind == "INTEGER" and not without_rowid  # SQLite counts it by itself
        part = written[column]
        columns.append(Column(column, kind, bool(needed) or number, hidden in (2, 3), part.formula, part.collation))
    ordered = tuple(key[place] for place in sorted(key))
    return Table(
        name,
        tuple(columns),
        ordered,
        without_rowid,
        _references(con, name),
        tuple(rule for part in parts for rule in part.rules),
        _unique(con, name, {column.name: column.collation for column in columns}, ordered, wrong),
    )


def _references(con: sqlite3.Connection, table: str) -> tuple[Reference, ...]:
    """Without `to` where the text leaves it out."""
    found: dict[int, tuple[str, list[str], list[str]]] = {}
    for number, _, target, column, to, *_ in con.execute(f"PRAGMA foreign_key_list({quoted(table)})").fetchall():
        _, columns, others = found.setdefault(number, (target, [], []))
        columns.append(column)
        if to is not None:
            others.append(to)
    # SQLite says the last one first
    return tuple(
        Reference(tuple(columns), target, tuple(to)) for _, (target, columns, to) in sorted(found.items())[::-1]
    )


def _unique(
    con: sqlite3.Connection, table: str, collations: dict[str, str | None], key: tuple[str, ...], wrong: list[str]
) -> tuple[Unique, ...]:
    found: list[Unique] = []
    for _, name, unique, origin, partial in con.execute(f"PRAGMA index_list({quoted(table)})").fetchall()[::-1]:
        if not unique or origin == "pk":
            continue
        columns: list[str] = []
        for _, place, column, _, collation, is_key in con.execute(f"PRAGMA index_xinfo({quoted(name)})").fetchall():
            if not is_key:
                continue
            if place == -2:
                wrong.append(f"{name}: a unique index can only be over columns, not over something calculated")
                continue
            column = key[0] if place == -1 else column
            if collation.upper() != (collations[column] or "BINARY"):
                wrong.append(f"{name}: a unique index can't have a COLLATE of its own")
            columns.append(column)
        where = None
        if partial:
            words = tokens(con.execute("SELECT sql FROM sqlite_schema WHERE name = ?", (name,)).fetchone()[0])
            where = joined(words[[word.upper() for word in words].index("WHERE") + 1 :])
        found.append(Unique(name, tuple(columns), where))
    return tuple(found)


# ---- the text of a table --------------------------------------------------------------------------------------------


@dataclass
class Definition:
    """One line of a CREATE TABLE: a column, or something about the whole table."""

    column: str | None
    rest: list[str] = field(default_factory=list[str])  # its tokens without its rules and its NOT NULL
    rules: list[Rule] = field(default_factory=list[Rule])
    formula: str | None = None
    collation: str | None = None


def definitions(words: list[str]) -> tuple[list[Definition], list[str]]:
    """All of a CREATE TABLE, and the tokens that come after them."""
    start = words.index("(")
    end = closing_of(words, start)
    found: list[Definition] = []
    at = first = start + 1
    while at <= end:
        if words[at] == "(":
            at = closing_of(words, at)
        elif words[at] == "," or at == end:
            found.append(_definition(words[first:at]))
            first = at + 1
        at += 1
    return found, words[end + 1 :]


def closing_of(words: Sequence[str], start: int) -> int:
    """Where the parenthesis at `start` ends."""
    depth = 0
    for at in range(start, len(words)):
        depth += (words[at] == "(") - (words[at] == ")")
        if depth == 0:
            return at
    raise ValueError(f"a parenthesis isn't closed: {joined(words[start:])}")


def _definition(words: list[str]) -> Definition:
    whole = words[0].upper() in ("CONSTRAINT", "PRIMARY", "UNIQUE", "CHECK", "FOREIGN")
    found = Definition(None if whole else name_in(words[0]))
    name: str | None = None
    at = 0 if whole else 1
    if not whole:
        found.rest.append(words[0])
    while at < len(words):
        word = words[at].upper()
        end = closing_of(words, at + 1) if words[at + 1 : at + 2] == ["("] else at
        inside = joined(words[at + 2 : end])
        if word == "CONSTRAINT":
            name = name_in(words[at + 1])
            at += 2
            continue
        if word == "CHECK":
            found.rules.append(Rule(name, inside, found.column))
        elif word == "NOT" and words[at + 1].upper() == "NULL":
            end = at + 1
        else:
            if word == "AS" and not whole:
                found.formula = inside
            elif word == "COLLATE":
                found.collation = name_in(words[at + 1]).upper()
            found.rest += words[at : end + 1]
        name = None
        at = end + 1
    return found
