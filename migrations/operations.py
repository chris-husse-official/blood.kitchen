"""The operations of a migration: the file with their list, drafting them, and what they do with each table."""

import math
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import cast

import yaml

from migrations.schema import Column, Definition, Refused, Rule, Table, definitions, tables
from swarm_cafe.store.versions import joined, name_in, quoted, shape_of, tokens

type Value = str | int | float | None


@dataclass(frozen=True)
class Old:
    """The value of this column of the old table."""

    column: str


@dataclass(frozen=True)
class Constant:
    """The same value in all rows."""

    value: Value


@dataclass(frozen=True)
class AddTable:
    table: str


@dataclass(frozen=True)
class AddColumn:
    table: str
    column: str
    start: Constant | None  # what old rows get; None: nobody has said it yet


@dataclass(frozen=True)
class Rename:
    """Of a column, or of the table when there is none. `table` is the new name, when that changes too."""

    table: str
    column: str | None
    to: str


@dataclass(frozen=True)
class Rebuild:
    """The same data in a table that is made anew."""

    table: str


@dataclass(frozen=True)
class Loosen:
    """`rule` is its name, the column it's written in, or the first one it names. A required column is a rule too."""

    table: str
    rule: str


type Operation = AddTable | AddColumn | Rename | Rebuild | Loosen


@dataclass(frozen=True)
class Change:
    """What becomes of one table. Without an old one it's new and empty. Calculated columns aren't in `columns`."""

    new: Table
    old: Table | None
    columns: dict[str, Old | Constant]


@dataclass(frozen=True)
class Plan:
    old: dict[str, Table]
    new: dict[str, Table]
    changes: tuple[Change, ...]


# ---- the file -------------------------------------------------------------------------------------------------------

_WORDS = "add_table, add_column, rename, rebuild, loosen"


def read(text: str) -> tuple[int, list[Operation]]:
    """The version it starts from, and the operations. Raises `Refused`."""
    try:
        found = cast(object, yaml.safe_load(text))
    except (yaml.YAMLError, ValueError) as error:  # the second one for a date that doesn't exist
        raise Refused([f"the list of operations isn't YAML: {error}"]) from None
    top = _mapping(found) or {}
    wrong = [
        f"`{name}` isn't known. There are only `from` and `operations`" for name in top.keys() - {"from", "operations"}
    ]
    before, listed = top.get("from"), top.get("operations")
    if type(before) is not int or before < 1:
        wrong.append("`from` has to be the number of the version it starts from")
        before = 0
    operations: list[Operation] = []
    if isinstance(listed, list):
        for number, one in enumerate(cast(list[object], listed), 1):
            try:
                operations.append(_operation(one))
            except ValueError as error:
                wrong.append(f"operation {number}: {error}")
    else:
        wrong.append("`operations` has to be a list")
    if wrong:
        raise Refused(wrong)
    return before, operations


def write(before: int, operations: list[Operation]) -> str:
    lines = [f"  - {_written(operation)}\n" for operation in operations]
    return f"from: {before}\noperations:{'\n' if lines else ' []\n'}{''.join(lines)}"


def _mapping(found: object) -> dict[str, object] | None:
    if not isinstance(found, dict):
        return None
    return {str(name): value for name, value in cast(dict[object, object], found).items()}


def _operation(found: object) -> Operation:
    one = _mapping(found)
    if one is None or len(one) != 1:
        raise ValueError("it has to be one operation with its fields, such as `rebuild: {table: run}`")
    [(word, given)] = one.items()
    fields = _mapping(given)
    if word not in _WORDS.split(", "):
        raise ValueError(f"there is no `{word}`. The operations are {_WORDS}, and nothing may be removed")
    if fields is None:
        raise ValueError(f"`{word}` needs its fields, such as `{word}: {{table: run}}`")

    def name(field: str) -> str:
        value = fields.pop(field, None)
        if not isinstance(value, str):
            raise ValueError(
                f"`{word}` needs a name as its `{field}`. Put it in quotes if YAML reads it as something else"
            )
        return value

    operation: Operation
    match word:
        case "add_table":
            operation = AddTable(name("table"))
        case "add_column":
            operation = AddColumn(name("table"), name("column"), _start(fields))
        case "rename":
            operation = Rename(name("table"), name("from") if "from" in fields else None, name("to"))
        case "rebuild":
            operation = Rebuild(name("table"))
        case _:
            operation = Loosen(name("table"), name("rule"))
    if fields:
        raise ValueError(f"`{word}` has no {' and no '.join(f'`{field}`' for field in fields)}")
    return operation


def _start(fields: dict[str, object]) -> Constant | None:
    if "start" not in fields:
        return None
    value = fields.pop("start")
    if value is not None and not isinstance(value, str | int | float):
        raise ValueError("`start` has to be a text, a number or null. Put a text in quotes")
    return Constant(value)


def _written(operation: Operation) -> str:
    fields: dict[str, Value]
    match operation:
        case AddTable(table):
            word = "add_table"
            fields = {"table": table}
        case AddColumn(table, column, start):
            word = "add_column"
            fields = {"table": table, "column": column}
            if start is not None:
                fields["start"] = start.value
        case Rename(table, column, to):
            word = "rename"
            fields = {"table": table}
            if column is not None:
                fields["from"] = column
            fields["to"] = to
        case Rebuild(table):
            word = "rebuild"
            fields = {"table": table}
        case Loosen(table, rule):
            word = "loosen"
            fields = {"table": table, "rule": rule}
    text = yaml.safe_dump(fields, default_flow_style=True, sort_keys=False, allow_unicode=True, width=1_000_000)
    return f"{word}: {text.strip()}"


# ---- what the two schemas ask for -----------------------------------------------------------------------------------


def draft(old: str, new: str, given: list[Operation]) -> tuple[list[Operation], list[str]]:
    """The operations that lead to the new schema, and what is still missing, in words. Of the given ones it keeps the
    renames, which it never guesses, and all that still apply."""
    found = _compare(old, new, given)
    needed = {_about(operation): operation for operation in found.needed}
    kept = [one for one in given if isinstance(one, Rename) or _about(one) in needed]
    known = {_about(one) for one in kept}
    operations = kept + [one for about, one in needed.items() if about not in known]
    return operations, found.wrong + _without_start(found, operations)


def plan(old: str, new: str, operations: list[Operation]) -> Plan:
    """What the operations do. Raises `Refused` unless they give exactly the new schema."""
    found = _compare(old, new, operations)
    needed = {_about(operation): operation for operation in found.needed}
    given = Counter(map(_about, operations))
    wrong = list(found.wrong)
    wrong += [f"{_why(one)}. Add `- {_written(one)}`" for about, one in needed.items() if about not in given]
    for one in dict.fromkeys(operations):
        if not isinstance(one, Rename) and _about(one) not in needed and one.table not in found.refused:
            wrong.append(f"`{_written(one)}` changes nothing that is different in the new schema. Remove it")
    wrong += [f"`{_written(one)}` is there twice" for one in _once(operations) if given[_about(one)] > 1]
    wrong += _without_start(found, operations) + _wrong_starts(found, operations)
    if wrong:
        raise Refused(wrong)

    starts = {(one.table, one.column): one.start for one in operations if isinstance(one, AddColumn)}
    changes: list[Change] = []
    for name, table in found.new.items():
        source = found.names.source(name)
        if source is None:
            changes.append(Change(table, None, {}))
        elif name in found.changed:
            columns: dict[str, Old | Constant] = {}
            for column in table.columns:
                if not column.generated:
                    before = found.names.source_of(name, column.name)
                    columns[column.name] = Old(before) if before else starts[name, column.name] or Constant(None)
            changes.append(Change(table, found.old[source], columns))
    return Plan(found.old, found.new, tuple(changes))


def _about(operation: Operation) -> tuple[object, ...]:
    """What it's about. Two operations about the same are one too many."""
    if isinstance(operation, AddColumn):
        return AddColumn, operation.table, operation.column
    return type(operation), operation


def _once(operations: list[Operation]) -> Iterable[Operation]:
    return {_about(one): one for one in operations}.values()


def _why(needed: Operation) -> str:
    match needed:
        case AddTable(table):
            return f"{table}: the table is new"
        case AddColumn(table, column, _):
            return f"{table}.{column}: the column is new"
        case Loosen(table, rule):
            return f"{table}: a rule of {rule} is different"
        case _:
            return f"{needed.table}: its definition is different"


def _without_start(found: _Comparison, operations: list[Operation]) -> list[str]:
    return [
        f"{one.table}.{one.column}: which value do old rows get? Set `start`"
        for one in operations
        if isinstance(one, AddColumn)
        and (one.table, one.column) in found.added
        and found.added[one.table, one.column].required
        and (one.start is None or one.start.value is None)
    ]


def _wrong_starts(found: _Comparison, operations: list[Operation]) -> list[str]:
    fits: dict[str, Callable[[Value], bool]] = {
        "TEXT": lambda value: isinstance(value, str),
        "INTEGER": lambda value: type(value) is int and -(2**63) <= value < 2**63,
        "REAL": lambda value: type(value) in (int, float) and math.isfinite(float(value or 0)),
        "ANY": lambda value: type(value) is not bool,
    }
    fits["INT"] = fits["INTEGER"]
    wrong: list[str] = []
    for one in operations:
        if isinstance(one, AddColumn) and one.start is not None and one.start.value is not None:
            column = found.added.get((one.table, one.column))
            if column and not (column.type in fits and fits[column.type](one.start.value)):
                wrong.append(f"{one.table}.{one.column}: {one.start.value!r} is no {column.type}. Set another `start`")
    return wrong


@dataclass
class _Names:
    """Where the tables and columns of the new schema come from."""

    old: dict[str, Table]
    tables: dict[str, str] = field(default_factory=dict[str, str])  # new -> old, only the renamed ones
    columns: dict[str, dict[str, str]] = field(default_factory=dict[str, dict[str, str]])  # by new table: new -> old

    def source(self, table: str) -> str | None:
        """The old table, or None for a new one."""
        if table in self.tables:
            return self.tables[table]
        return table if table in self.old and table not in self.tables.values() else None

    def source_of(self, table: str, column: str) -> str | None:
        source = self.source(table)
        renamed = self.columns.get(table, {})
        if column in renamed:
            return renamed[column]
        there = source is not None and any(one.name == column for one in self.old[source].columns)
        return column if there and column not in renamed.values() else None

    def now(self, table: str) -> str:
        """The new name of an old table."""
        return next((new for new, old in self.tables.items() if old == table), table)

    def columns_now(self, table: str) -> dict[str, str]:
        """The new names of the renamed columns of an old table."""
        return {old: new for new, old in self.columns.get(self.now(table), {}).items()}


@dataclass
class _Comparison:
    old: dict[str, Table]
    new: dict[str, Table]
    shapes: tuple[dict[tuple[str, str], str], dict[tuple[str, str], str]]
    names: _Names
    added: dict[tuple[str, str], Column] = field(default_factory=dict[tuple[str, str], Column])
    needed: list[Operation] = field(default_factory=list[Operation])
    wrong: list[str] = field(default_factory=list[str])  # what no operation can do
    refused: set[str] = field(default_factory=set[str])  # the tables with something wrong
    changed: set[str] = field(default_factory=set[str])  # those with another text, before the renames or after them


def _compare(old: str, new: str, operations: list[Operation]) -> _Comparison:
    before, after = tables(old), tables(new)
    found = _Comparison(before, after, (shape_of(old), shape_of(new)), _Names(before))
    _take_renames(found, operations)
    used = {found.names.source(name) for name in after}
    for name in before:
        if name not in used:
            found.wrong.append(
                f"{name}: the table is gone, and nothing may be removed. Put it back. If it only has another name now, "
                f"add `- rename: {{table: {name}, to: <its new name>}}`"
            )
    for (kind, name), text in found.shapes[0].items():
        if kind == "table" and name not in before and ("table", name) not in found.shapes[1]:
            found.wrong.append(f"{name}: the table is gone, and nothing may be removed. Put back {text}")
    for name, table in after.items():
        source = found.names.source(name)
        if source is None:
            found.needed.append(AddTable(name))
        else:
            _compare_table(found, before[source], table)
    return found


def _take_renames(found: _Comparison, operations: list[Operation]) -> None:
    renames = [one for one in operations if isinstance(one, Rename)]
    for one in sorted(renames, key=lambda one: one.column is not None):  # tables first, since columns are found by them
        if one.column is None:
            what, to, there = one.table, one.to, one.table in found.old
            fits, taken = one.to in found.new, found.names.tables
        else:
            source = found.names.source(one.table)
            what, to = f"{one.table}.{one.column}", f"{one.table}.{one.to}"
            there = source is not None and any(column.name == one.column for column in found.old[source].columns)
            fits = one.table in found.new and any(column.name == one.to for column in found.new[one.table].columns)
            taken = found.names.columns.setdefault(one.table, {})
        name = one.table if one.column is None else one.column
        if not there:
            found.wrong.append(f"`{_written(one)}`: there is no {what} in the old schema")
        elif not fits:
            found.wrong.append(f"`{_written(one)}`: there is no {to} in the new schema")
        elif name == one.to:
            found.wrong.append(f"`{_written(one)}`: that is the same name")
        elif one.to in taken or name in taken.values():
            found.wrong.append(f"`{_written(one)}`: {what} or {to} is already in another rename, and two can't be one")
        else:
            taken[one.to] = name


def _compare_table(found: _Comparison, old: Table, new: Table) -> None:
    """Adds what this table needs, or what is wrong with it."""
    name, names = new.name, found.names
    before = {column.name: column for column in old.columns}
    needed: list[Operation] = []
    wrong: list[str] = []
    old_words = _renamed(tokens(found.shapes[0]["table", old.name]), old.name, names)
    # both texts count: with names that are used again, the same text can mean another column or table
    if {found.shapes[0]["table", old.name], joined(old_words)} != {found.shapes[1]["table", name]}:
        found.changed.add(name)
    renamed_parts, old_tail = definitions(old_words)
    new_parts, new_tail = definitions(tokens(found.shapes[1]["table", name]))
    formulas = {part.column: part.formula for part in renamed_parts}

    added: set[str] = set()
    for column in new.columns:
        what = f"{name}.{column.name}"
        source = names.source_of(name, column.name)
        if source is None:
            added.add(column.name)
            if column.generated:
                wrong.append(f"{what}: a calculated column can't be added. Use a view")
            else:
                found.added[name, column.name] = column
                needed.append(AddColumn(name, column.name, None if column.required else Constant(None)))
            continue
        was = before[source]
        if was.type != column.type:
            wrong.append(f"{what}: its type was {was.type} and is {column.type} now. A type has to stay as it is")
        if was.generated != column.generated or formulas[column.name] != _formula(new_parts, column.name):
            wrong.append(f"{what}: it's calculated in another way now. That has to stay as it is")
        if was.collation != column.collation:
            wrong.append(f"{what}: its COLLATE is different. That has to stay as it is")
        if column.required and not was.required:
            wrong.append(
                f"{what}: it's required now and wasn't before, so old rows may have no value. Leave it optional"
            )
        if was.required and not column.required:
            needed.append(Loosen(name, column.name))
    kept = {names.source_of(name, column.name) for column in new.columns}
    gone = {column.name for column in old.columns} - kept
    for column in old.columns:
        if column.name in gone:
            wrong.append(
                f"{name}.{column.name}: the column is {'calculated and ' if column.generated else ''}gone, and nothing "
                f"may be removed. Put it back. If it only has another name now, add "
                f"`- rename: {{table: {name}, from: {column.name}, to: <its new name>}}`"
            )
    now = names.columns_now(old.name)
    if tuple(now.get(column, column) for column in old.key) != new.key:
        wrong.append(f"{name}: its primary key is different. The key has to stay as it is")

    rules = _changed_rules(renamed_parts, new_parts, [column.name for column in new.columns], added)
    needed += [Loosen(name, rule) for rule in rules]
    if _others(renamed_parts, gone) != _others(new_parts, added) or old_tail != new_tail:
        needed.append(Rebuild(name))
    elif not needed and not wrong and joined(old_words) != found.shapes[1]["table", name]:
        needed.append(Rebuild(name))  # something small, such as the name of a rule
    found.needed += dict.fromkeys(needed)
    found.wrong += wrong
    if wrong:
        found.refused.add(name)


def _formula(parts: list[Definition], column: str) -> str | None:
    return next(part.formula for part in parts if part.column == column)


def _changed_rules(old: list[Definition], new: list[Definition], columns: list[str], added: set[str]) -> list[str]:
    """The rules that are different, by what `loosen` calls them. A rule about a new column is part of adding that."""

    def called(rule: Rule) -> str:
        first = next((word for word in map(name_in, tokens(rule.text)) if word in columns), rule.text)
        return rule.name or rule.column or first

    before = [rule for part in old for rule in part.rules]
    after = [rule for part in new for rule in part.rules]
    gone = _without(before, after)
    come = _without(after, before)
    about_new = [rule for rule in come if rule.column in added or added & set(map(name_in, tokens(rule.text)))]
    different = [called(rule) for rule in come if rule not in about_new]
    # one that only got a new column added is gone too, and has come back under the same name
    different += (Counter(map(called, gone)) - Counter(map(called, come))).keys()
    order = [called(rule) for rule in after + before]
    return sorted(set(different), key=order.index)


def _without(rules: list[Rule], others: list[Rule]) -> list[Rule]:
    left = Counter(rule.text for rule in others)
    found: list[Rule] = []
    for rule in rules:
        if left[rule.text]:
            left[rule.text] -= 1
        else:
            found.append(rule)
    return found


def _others(parts: list[Definition], without: set[str]) -> tuple[list[str], list[str]]:
    """Everything but the rules, and but what names one of these columns: the columns in their order, and the rest."""
    columns = [joined(part.rest) for part in parts if part.column is not None and part.column not in without]
    whole = [part.rest for part in parts if part.column is None and part.rest]
    return columns, sorted(joined(rest) for rest in whole if not without & set(map(name_in, rest)))


def _renamed(words: list[str], table: str, names: _Names) -> list[str]:
    """The text of an old table with the new names in it, also those of the tables and columns it refers to."""
    own = names.columns_now(table)
    found: list[str] = []
    there: Mapping[str, str] | None = None  # the names within `REFERENCES other (…)`
    for at, word in enumerate(words):
        last = words[at - 1].upper() if at else ""
        name = name_in(word) if word[0] != "'" else None
        if name is None:
            pass
        elif last == "REFERENCES" or at == 2:  # `CREATE TABLE name`
            if last == "REFERENCES" and words[at + 1 : at + 2] == ["("]:
                there = names.columns_now(name)
            word = _plain_or_quoted(names.now(name), word, name)
        elif last in ("CONSTRAINT", "COLLATE"):
            pass
        elif there is not None:
            word = _plain_or_quoted(there.get(name, name), word, name)
            if word == ")":
                there = None
        else:
            word = _plain_or_quoted(own.get(name, name), word, name)
        found.append(word)
    return found


def _plain_or_quoted(now: str, word: str, before: str) -> str:
    if now == before:
        return word
    return now if now.replace("_", "a").isalnum() and not now[0].isdigit() else quoted(now)
