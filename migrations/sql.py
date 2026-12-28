"""The SQL of a plan. It runs in one transaction with foreign keys switched off, and whoever runs it sees to both."""

import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass

from migrations.operations import Change, Old, Plan, Value
from migrations.schema import Table
from swarm_cafe.store.versions import quoted, shape_of


@dataclass(frozen=True)
class _Part:
    """Something that a schema creates."""

    kind: str
    name: str
    table: str
    sql: str
    shape: str

    @property
    def virtual(self) -> bool:
        return self.sql.startswith("CREATE VIRTUAL")  # a table can also have a column of that name


def script(plan: Plan, old: str, new: str) -> str:
    before, after = _parts(old), _parts(new)
    known = {(part.kind, part.name): part.shape for part in before}
    there = {(part.kind, part.name): part.shape for part in after}
    made = {change.new.name for change in plan.changes}
    gone = {change.old.name for change in plan.changes if change.old}
    texts = {part.name: part.sql for part in after if part.kind == "table"}
    copied = [change for change in plan.changes if change.old]

    lines = [f"DROP {part.kind.upper()} {quoted(part.name)}" for part in before if part.kind in ("trigger", "view")]
    # those of a table that is made anew go with it
    lines += [
        f"DROP INDEX {quoted(part.name)}"
        for part in before
        if part.kind == "index" and part.table not in gone and there.get((part.kind, part.name)) != part.shape
    ]
    for change in copied:
        lines += [_create(texts[change.new.name], _new(change.new)), _copy(change)]
    # only when all are copied, since two tables can swap their names
    lines += [f"DROP TABLE {quoted(change.old.name)}" for change in copied if change.old]
    lines += [f"ALTER TABLE {quoted(_new(change.new))} RENAME TO {quoted(change.new.name)}" for change in copied]
    lines += [texts[change.new.name] for change in plan.changes if change.old is None]
    lines += [
        part.sql
        for part in after
        if part.kind == "index" and (part.table in made or known.get((part.kind, part.name)) != part.shape)
    ]
    for part in after:
        if part.virtual and known.get((part.kind, part.name)) != part.shape:
            if (part.kind, part.name) in known:
                lines.append(f"DROP TABLE {quoted(part.name)}")
            lines.append(part.sql)
    lines += [part.sql for part in after if part.kind == "view"]
    lines += [part.sql for part in after if part.kind == "trigger"]
    return "".join(f"{line};\n" for line in lines)


def _parts(schema: str) -> list[_Part]:
    """In the order of the schema."""
    shapes = shape_of(schema)
    with closing(sqlite3.connect(":memory:")) as con:
        con.executescript(schema)
        rows = con.execute("SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY rowid").fetchall()
    return [
        _Part(kind, name, table, sql, shapes[kind, name]) for kind, name, table, sql in rows if (kind, name) in shapes
    ]


def _new(table: Table) -> str:
    return f"new {table.name}"


def _create(sql: str, name: str) -> str:
    """Creates the table under another name."""
    start = re.match(r'CREATE TABLE\s*("(?:[^"]|"")*"|`(?:[^`]|``)*`|\[[^\]]*\]|[\w$]+)', sql)
    if start is None:
        raise ValueError(f"this doesn't create a table: {sql}")
    return f"CREATE TABLE {quoted(name)}{sql[start.end() :]}"


def _copy(change: Change) -> str:
    assert change.old
    to = [quoted(name) for name in change.columns]
    values = [
        quoted(value.column) if isinstance(value, Old) else _literal(value.value) for value in change.columns.values()
    ]
    old, new = number_of(change.old), number_of(change.new)
    if old and new:  # nothing else says which row is which, or in which order they came
        to.insert(0, new)
        values.insert(0, old)
    return (
        f"INSERT INTO {quoted(_new(change.new))} ({', '.join(to)})\n"
        f"  SELECT {', '.join(values)} FROM {quoted(change.old.name)}"
    )


def number_of(table: Table) -> str | None:
    """What SQLite calls the number of a row, where no column has it."""
    kinds = {column.name: column.type for column in table.columns}
    if table.without_rowid or [kinds[name] for name in table.key] == ["INTEGER"]:
        return None
    taken = {name.lower() for name in kinds}
    return next((name for name in ("rowid", "_rowid_", "oid") if name not in taken), None)


def _literal(value: Value) -> str:
    if value is None:
        return "NULL"
    if not isinstance(value, str):
        return repr(value)
    if value.isprintable():
        return "'{}'".format(value.replace("'", "''"))
    return f"CAST(x'{value.encode().hex()}' AS TEXT)"  # SQL would end at a NUL, and a file changes the ends of lines
