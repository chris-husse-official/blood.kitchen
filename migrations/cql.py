"""The CQL programs that prove a migration: one for each table that changes and was there before.

A program knows this table, and of the tables around it only the columns that refer to it or that it refers to. CQL has
no NULL, so an optional column gets a flag beside it that says whether it has a value. A value only has to be the same
or another one, so all are texts there. What CQL can't state is left out: a unique index with such a condition is up to
rules.py, and for a reference `programs` refuses the migration.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from migrations.operations import Change, Constant, Old, Plan, Value
from migrations.schema import Column, Reference, Refused, Table, Unique
from migrations.sql import number_of
from swarm_cafe.store.versions import name_in, tokens

TIMEOUT = 3600  # seconds. It's longer than prove.py waits, which can tell running out of time from a wrong migration
NUMBER = "r_number"  # the number that SQLite gives a row, where no column has it


def programs(plan: Plan, e_path: str) -> dict[str, str]:
    """By the new name of the table. Raises `Refused`."""
    wrong = [reason for change in plan.changes if change.old for reason in _unstated(plan, change)]
    if wrong:
        raise Refused(wrong)
    return {change.new.name: _program(plan, change, e_path) for change in plan.changes if change.old}


# ---- what it can state ----------------------------------------------------------------------------------------------


def stated(unique: Unique, table: Table, change: Change | None = None) -> bool:
    """Whether a program has it: with a condition, only one that compares columns with one value each. With a change,
    one that covers no old row is left out too, because CQL calls it a contradiction."""
    condition = _condition(unique.where, table)
    if condition is None:
        return False
    if not all(_plain(column) for column in table.columns if column.name in {*unique.columns, *condition}):
        return False
    return not (change and _never(change, unique.columns)) and _possible(table, condition, change)


def _plain(column: Column) -> bool:
    """Whether two values that SQLite takes for the same are also the same text. 0.0 and -0.0 aren't, and neither are
    'a' and 'A' with a COLLATE."""
    comparable = column.type in ("INTEGER", "INT", "TEXT", "BLOB") and column.collation in (None, "BINARY")
    return comparable and not column.generated


def _condition(where: str | None, table: Table) -> dict[str, Value] | None:
    """The value that each column has to have, None for NULL. None instead of all that when it says something else."""
    found: dict[str, Value] = {}
    if where is None:
        return found
    columns = {column.name.lower(): column for column in table.columns}
    words = tokens(where)
    while words:
        column = columns.get(name_in(words[0]).lower())
        sign = [word.upper() for word in words[1:3]]
        if column is None or column.name in found or not sign:
            return None
        if sign == ["IS", "NULL"]:
            found[column.name] = None
        elif sign[0] in ("=", "==") and words[2:] and words[2][0] == "'" and column.type == "TEXT":
            found[column.name] = words[2][1:-1].replace("''", "'")
        elif sign[0] in ("=", "==") and words[2:] and words[2].isdecimal() and column.type in ("INTEGER", "INT"):
            found[column.name] = int(words[2])
        else:
            return None
        if words[3:] and words[3].upper() != "AND" or len(words) == 4:
            return None
        words = words[4:]
    return found


def _exact(tables: dict[str, Table], table: Table, reference: Reference) -> bool:
    """Whether CQL can state the reference: SQLite would also find the row for a value of another type."""
    here = {column.name: column for column in table.columns}
    there = {column.name: column for column in tables[reference.table].columns}
    pairs = [(here[name], there[to]) for name, to in zip(reference.columns, reference.to, strict=True)]
    return all(
        _plain(one) and _plain(other) and one.type.replace("INTEGER", "INT") == other.type.replace("INTEGER", "INT")
        for one, other in pairs
    )


def _unstated(plan: Plan, change: Change) -> list[str]:
    """Why its references can't be proved."""
    new = {one.new.name for one in plan.changes if one.old is None}
    wrong: list[str] = []
    for table, reference in references(plan.new, change.new.name):
        what = f"{table.name}: its reference from {', '.join(reference.columns)} to {reference.table}"
        if table.name in new:
            continue  # it's empty
        if not _exact(plan.new, table, reference):
            wrong.append(
                f"{what} can't be proved. Its columns have to be of the same type, INTEGER or TEXT, without COLLATE, "
                "and not calculated"
            )
        elif reference.table in new and not _never(change, reference.columns):
            wrong.append(
                f"{what} has nothing to refer to in old rows, since that table is new and empty. Start with null"
            )
    return wrong


def _never(change: Change, columns: Iterable[str]) -> bool:
    """Whether one of these is NULL in all old rows."""
    return any(change.columns.get(column) == Constant(None) for column in columns)


def trivial(plan: Plan, table: Table, reference: Reference) -> str | None:
    """Why no old row can break this reference of the new schema, when that needs no proof. `programs` leaves it out."""
    change = next((one for one in plan.changes if one.new.name == table.name), None)
    if change is None:
        return None
    if change.old is None:
        return "new, empty table"
    return "NULL in all old rows" if _never(change, reference.columns) else None


def references(tables: dict[str, Table], name: str) -> list[tuple[Table, Reference]]:
    """The references from this table and to it, each with the table it's in."""
    return [
        (table, reference)
        for table in tables.values()
        for reference in table.references
        if name in (table.name, reference.table)
    ]


# ---- one program ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Side:
    """The part of the old or the new schema that a program knows."""

    entities: dict[str, list[str]]  # table -> its columns
    flags: set[tuple[str, str]]  # the columns with a flag
    numbered: str | None  # the table whose rows are told apart by their number

    def attributes(self, prefix: str, tables: Iterable[str]) -> list[str]:
        found: list[str] = []
        for table in tables:
            entity = f"{prefix}_{_name(table)}"
            found += [f"{NUMBER} : {entity} -> Varchar"] * (table == self.numbered)
            for column in self.entities[table]:
                found.append(f"{_value(column)} : {entity} -> Varchar")
                found += [f"{_flag(column)} : {entity} -> Boolean"] * ((table, column) in self.flags)
        return found

    def present(self, row: str, table: str, columns: Iterable[str]) -> list[str]:
        return [f"{row}.{_flag(column)} = true" for column in columns if (table, column) in self.flags]


def _program(plan: Plan, change: Change, e_path: str) -> str:
    assert change.old
    before, after = change.old.name, change.new.name
    # what each new table comes from
    changes = {one.new.name: one for one in plan.changes}
    old_around = [(table, one) for table, one in references(plan.old, before) if _exact(plan.old, table, one)]
    new_around = [(table, one) for table, one in references(plan.new, after) if not trivial(plan, table, one)]

    def source(table: str, column: str) -> Old | Constant:
        return changes[table].columns[column] if table in changes else Old(column)

    def origin(table: str) -> str:
        old = changes[table].old if table in changes else None
        return old.name if old else table

    # the columns of the tables around it that a reference names
    named: set[tuple[str, str]] = set()
    named_before: set[tuple[str, str]] = set()
    for found, around in ((named, new_around), (named_before, old_around)):
        for table, one in around:
            found |= {(table.name, column) for column in one.columns} | {(one.table, column) for column in one.to}
    for table, column in named:
        value = source(table, column)
        if isinstance(value, Old):
            named_before.add((origin(table), value.column))
    named_before |= {(origin(table), "") for table, _ in named}  # it has to be there, even without a column

    def side(tables: dict[str, Table], focus: str, wanted: set[tuple[str, str]]) -> dict[str, list[str]]:
        inside = {table for table, _ in wanted} | {focus}
        return {
            name: [
                column.name
                for column in table.columns
                if not column.generated and (name == focus or (name, column.name) in wanted)
            ]
            for name, table in tables.items()
            if name in inside
        }

    numbered = number_of(change.old) and number_of(change.new)
    olds, news = side(plan.old, before, named_before), side(plan.new, after, named)
    optional = {(name, c.name) for name, table in plan.old.items() for c in table.columns if not c.required}
    old = _Side(olds, optional, before if numbered else None)

    def flagged(table: str, column: str) -> bool:
        value = source(table, column)
        required = next(one.required for one in plan.new[table].columns if one.name == column)
        return (
            not required
            or value == Constant(None)
            or isinstance(value, Old)
            and (origin(table), value.column) in optional
        )

    new = _Side(
        news,
        {(table, column) for table, columns in news.items() for column in columns if flagged(table, column)},
        after if numbered else None,
    )

    def body(table: str) -> str:
        """How the query makes a row of the new table from the row x of the old one."""
        attributes = [f"{NUMBER} -> x.{NUMBER}"] * (table == new.numbered)
        for column in news[table]:
            value = source(table, column)
            constant = isinstance(value, Constant)
            attributes.append(
                f"{_value(column)} -> {_literal(value.value) if constant else f'x.{_value(value.column)}'}"
            )
            if (table, column) in new.flags:
                if constant:
                    flag = "false" if value.value is None else "true"
                else:
                    flag = f"x.{_flag(value.column)}" if (origin(table), value.column) in optional else "true"
                attributes.append(f"{_flag(column)} -> {flag}")
        return _entity(f"t_{_name(table)}", origin(table), attributes)

    copied = [f"{NUMBER} -> x.{NUMBER}"] * (before == old.numbered)
    for column in olds[before]:
        copied.append(f"{_value(column)} -> x.{_value(column)}")
        copied += [f"{_flag(column)} -> x.{_flag(column)}"] * ((before, column) in optional)

    new_rules = _rules(change.new, new, new_around, change)
    new_rules += [
        f"forall x : t_{_name(after)} -> where x.{_flag(column.name)} = true"
        for column in change.new.columns
        if column.required and (after, column.name) in new.flags
    ]
    return "\n".join(
        [
            "options",
            "\talways_reload = true",
            f'\te_path = "{e_path}"',
            f"\ttimeout = {TIMEOUT}",
            "",
            "typeside Ty = literal {",
            "\timports sql",
            "}",
            *_schema("Old", [f"t_{_name(table)}" for table in olds], old.attributes("t", olds)),
            *_block("constraints OldC = literal : Old", _rules(change.old, old, old_around, None)),
            *_schema("New", [f"t_{_name(table)}" for table in news], new.attributes("t", news)),
            *_block("constraints NewC = literal : New", new_rules),
            *_schema(
                "Pair",
                [f"o_{_name(before)}", f"t_{_name(after)}"],
                old.attributes("o", [before]) + new.attributes("t", [after]),
            ),
            *_block("constraints PairC = literal : Pair", _facts(change, old, new)),
            *_block("query Migrate = literal : Old -> New", [body(table) for table in news]),
            *_block(
                "query Proof = literal : Old -> Pair", [_entity(f"o_{_name(before)}", before, copied), body(after)]
            ),
            "command proveNewRules = check_query Migrate OldC NewC",
            "command proveFacts = check_query Proof OldC PairC",
            "query Zend = identity Old",
            "",
        ]
    )


def _rules(table: Table, side: _Side, around: Sequence[tuple[Table, Reference]], change: Change | None) -> list[str]:
    """What the schema says about the table and about the references around it. With a change, what can't happen in any
    old row is left out, because CQL calls it a contradiction. That the constants are what they are is a fact."""
    entity = f"t_{_name(table.name)}"
    found: list[str] = []
    if table.key:
        found.append(_one_row(entity, side, table.name, table.key, []))
    if side.numbered:
        found.append(f"forall a b : {entity} where a.{NUMBER} = b.{NUMBER} -> where a = b")
    for unique in table.unique:
        condition = _condition(unique.where, table) if stated(unique, table, change) else None
        if condition is None:
            continue
        guards: list[str] = []
        for column, value in condition.items():
            for row in "ab":
                if value is None:
                    guards.append(f"{row}.{_flag(column)} = false")
                else:
                    guards += [*side.present(row, table.name, [column]), f"{row}.{_value(column)} = {_literal(value)}"]
        found.append(_one_row(entity, side, table.name, unique.columns, guards))
    for other, one in around:
        guards = side.present("x", other.name, one.columns)
        to = [f"y.{_value(b)} = x.{_value(a)}" for a, b in zip(one.columns, one.to, strict=True)]
        to += side.present("y", one.table, one.to)
        found.append(
            f"forall x : t_{_name(other.name)} {f'where {" ".join(guards)} ' if guards else ''}"
            f"-> exists y : t_{_name(one.table)} where {' '.join(to)}"
        )
    return found


def _possible(table: Table, condition: dict[str, Value], change: Change | None) -> bool:
    """Whether a row can meet the condition of an index."""
    for column, wanted in condition.items():
        if wanted is None and next(one.required for one in table.columns if one.name == column):
            return False
        value = change.columns[column] if change else None
        if isinstance(value, Constant) and value.value != wanted:
            return False
        if wanted is None and change and change.old and isinstance(value, Old):
            if next(one.required for one in change.old.columns if one.name == value.column):
                return False
    return True


def _one_row(entity: str, side: _Side, table: str, columns: Sequence[str], guards: list[str]) -> str:
    """Two rows with the same values in these columns are one. Those with NULL there are never the same."""
    same = [f"a.{_value(column)} = b.{_value(column)}" for column in columns]
    same += [flag for row in "ab" for flag in side.present(row, table, columns)]
    return f"forall a b : {entity} where {' '.join(dict.fromkeys(same + guards))} -> where a = b"


def _facts(change: Change, old: _Side, new: _Side) -> list[str]:
    """What the operations promise: each old row is there with all its values, no other one is, and each new column has
    its constant."""
    assert change.old
    before, after = change.old.name, change.new.name
    same = [f"y.{NUMBER} = x.{NUMBER}"] * bool(new.numbered)
    constants: list[str] = []
    for column, value in change.columns.items():
        flag = f"y.{_flag(column)}" if (after, column) in new.flags else None
        if isinstance(value, Constant):
            if value.value is not None:
                constants.append(f"y.{_value(column)} = {_literal(value.value)}")
            if flag:
                constants.append(f"{flag} = {'false' if value.value is None else 'true'}")
            continue
        same.append(f"y.{_value(column)} = x.{_value(value.column)}")
        if flag:
            same.append(f"{flag} = {f'x.{_flag(value.column)}' if (before, value.column) in old.flags else 'true'}")
    x, y = f"x : o_{_name(before)}", f"y : t_{_name(after)}"
    facts = [f"forall {x} -> exists {y} where {' '.join(same)}", f"forall {y} -> exists {x} where {' '.join(same)}"]
    return facts + [f"forall {y} -> where {constant}" for constant in constants]


# ---- its text -------------------------------------------------------------------------------------------------------


def _schema(name: str, entities: list[str], attributes: list[str]) -> list[str]:
    lines = [f"\tentities {' '.join(entities)}", "\tattributes", *(f"\t\t{one}" for one in attributes)]
    return [f"schema {name} = literal : Ty {{", *lines, "}"]


def _block(head: str, lines: list[str]) -> list[str]:
    return [f"{head} {{", *(f"\t{line}" for line in lines), "}"]


def _entity(name: str, source: str, attributes: list[str]) -> str:
    return f"entity {name} -> {{from x:t_{_name(source)}\n\t\tattributes {' '.join(attributes)} }}"


def _value(column: str) -> str:
    return f"c_{_name(column)}"


def _flag(column: str) -> str:
    return f"p_{_name(column)}"


def _name(name: str) -> str:
    """In letters, digits and underscores, which is all that CQL allows. Two names never become the same, and with what
    is put in front, none is a word of CQL."""
    return re.sub(r"[^A-Za-z0-9]", lambda found: "__" if found[0] == "_" else f"_{ord(found[0]):x}_", name)


def _literal(value: Value) -> str:
    """Every value has its own text. NULL gets one too, which its flag makes meaningless."""
    text = "" if value is None else value if isinstance(value, str) else repr(value)
    return '"{}"'.format(re.sub(r"[^A-Za-z0-9_ .+-]", lambda found: f"${ord(found[0]):x}$", text))
