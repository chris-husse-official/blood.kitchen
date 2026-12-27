"""The operations of a migration: drafting them, reading them, and what they have to explain."""

import pytest

from migrations.operations import (
    AddColumn,
    AddTable,
    Constant,
    Loosen,
    Old,
    Operation,
    Rebuild,
    Refused,
    Rename,
    draft,
    plan,
    read,
    write,
)
from swarm_cafe.store.db import SCHEMA
from tests.migrations.conftest import SMALL

VERSION = "CREATE TABLE version (id INTEGER PRIMARY KEY, title TEXT NOT NULL, old TEXT) STRICT;"
SIZED = VERSION.replace("title TEXT NOT NULL,", "title TEXT NOT NULL, size TEXT NOT NULL,")


def changed(schema: str, *changes: tuple[str, str]) -> str:
    for old, new in changes:
        assert old in schema
        schema = schema.replace(old, new)
    return schema


def refused(old: str, new: str, *operations: Operation) -> list[str]:
    with pytest.raises(Refused) as why:
        plan(old, new, list(operations))
    return why.value.reasons


ORIGIN = changed(SMALL, ("source", "origin"))
LONGER = changed(SMALL, ("('epic', 'task')", "('epic', 'task', 'bug')"))
REMARK = changed(SMALL, ("CREATE TABLE note", "CREATE TABLE remark"))


def test_nothing_is_drafted_without_a_change():
    assert draft(SMALL, "-- another comment\n" + SMALL, []) == ([], [])
    assert plan(SMALL, SMALL, []).changes == ()


def test_a_new_column_a_new_table_and_a_longer_list_are_drafted():
    new = changed(LONGER, ("role TEXT NOT NULL,", "role TEXT NOT NULL,\n  mood TEXT,"))
    new += "CREATE TABLE example (id INTEGER PRIMARY KEY) STRICT;"
    drafted, missing = draft(SMALL, new, [])
    assert missing == []
    assert drafted == [Loosen("ticket", "level"), AddColumn("note", "mood", Constant(None)), AddTable("example")]
    changes = {change.new.name: change for change in plan(SMALL, new, drafted).changes}
    assert set(changes) == {"ticket", "note", "example"}
    assert changes["example"].old is None and changes["example"].columns == {}
    assert changes["note"].columns["mood"] == Constant(None) and changes["note"].columns["text"] == Old("text")


def test_our_own_schema_can_be_changed():
    ours = SCHEMA.read_text()
    new = changed(ours, ("'done', 'cancelled')\n      WHEN", "'done', 'cancelled', 'human_review')\n      WHEN"))
    assert draft(ours, new, []) == ([Loosen("ticket", "level")], [])
    [change] = plan(ours, new, [Loosen("ticket", "level")]).changes
    assert "counts_as" not in change.columns  # it's calculated
    assert change.columns["state"] == Old("state")


def test_a_required_new_column_asks_for_its_start():
    drafted, missing = draft(VERSION, SIZED, [])
    assert drafted == [AddColumn("version", "size", None)]
    assert missing == ["version.size: which value do old rows get? Set `start`"]
    assert refused(VERSION, SIZED, *drafted) == missing
    given: list[Operation] = [AddColumn("version", "size", Constant("normal"))]
    assert draft(VERSION, SIZED, given) == (given, [])
    assert plan(VERSION, SIZED, given).changes[0].columns["size"] == Constant("normal")


def test_a_column_that_is_gone_is_refused():
    new = changed(VERSION, (", old TEXT", ""))
    drafted, missing = draft(VERSION, new, [])
    assert drafted == []
    assert missing == refused(VERSION, new)
    [why] = missing
    assert "version.old" in why and "nothing may be removed" in why
    assert "rename: {table: version, from: old, to: " in why


def test_a_table_that_is_gone_is_refused():
    [why] = refused(VERSION + SMALL, SMALL)
    assert "version" in why and "nothing may be removed" in why and "rename: {table: version, to: " in why
    search = "CREATE VIRTUAL TABLE search USING fts5 (text);"
    [why] = refused(SMALL + search, SMALL)
    assert "search" in why and "nothing may be removed" in why


def test_a_rename_is_never_guessed():
    drafted, missing = draft(SMALL, ORIGIN, [])
    assert drafted == [AddColumn("ticket", "origin", Constant(None))]
    assert len(missing) == 1 and "ticket.source" in missing[0]
    assert any("ticket.source" in why for why in refused(SMALL, ORIGIN, *drafted))
    rename = Rename("ticket", "source", "origin")
    assert draft(SMALL, ORIGIN, [*drafted, rename]) == ([rename], [])
    assert plan(SMALL, ORIGIN, [rename]).changes[0].columns["origin"] == Old("source")


def test_a_renamed_table_takes_its_references_along():
    new = changed(SMALL, ("CREATE TABLE ticket", "CREATE TABLE wish"), ("REFERENCES ticket", "REFERENCES wish"))
    rename = Rename("ticket", None, "wish")
    assert draft(SMALL, new, [rename]) == ([rename], [])
    changes = {change.new.name: change.old and change.old.name for change in plan(SMALL, new, [rename]).changes}
    assert changes == {"wish": "ticket", "step": "step", "note": "note"}
    both = changed(new, ("source", "origin"))
    given: list[Operation] = [rename, Rename("wish", "source", "origin")]
    assert draft(SMALL, both, given) == (given, [])


def test_a_renamed_column_takes_its_references_along():
    new = changed(SMALL, ("REFERENCES ticket (id)", "REFERENCES ticket (number)"))
    new = changed(new, ("ticket (\n  id INTEGER", "ticket (\n  number INTEGER"))
    rename = Rename("ticket", "id", "number")
    assert draft(SMALL, new, [rename]) == ([rename], [])
    assert {change.new.name for change in plan(SMALL, new, [rename]).changes} == {"ticket", "step", "note"}


def test_two_columns_can_swap_their_names():
    old = "CREATE TABLE a (id INTEGER PRIMARY KEY, one TEXT, two TEXT CHECK (two <> '')) STRICT;"
    new = "CREATE TABLE a (id INTEGER PRIMARY KEY, two TEXT, one TEXT CHECK (one <> '')) STRICT;"
    given: list[Operation] = [Rename("a", "one", "two"), Rename("a", "two", "one")]
    assert draft(old, new, given) == (given, [])
    assert plan(old, new, given).changes[0].columns == {"id": Old("id"), "two": Old("one"), "one": Old("two")}


def test_two_columns_can_swap_their_names_under_the_same_text():
    old = "CREATE TABLE a (id INTEGER PRIMARY KEY, one TEXT, two TEXT) STRICT;"
    given: list[Operation] = [Rename("a", "one", "two"), Rename("a", "two", "one"), Rebuild("a")]
    assert draft(old, old, given) == (given, [])
    [change] = plan(old, old, given).changes
    assert change.columns == {"id": Old("id"), "one": Old("two"), "two": Old("one")}


def test_a_table_that_refers_to_a_reused_name_is_changed():
    old = "CREATE TABLE a (id INTEGER PRIMARY KEY) STRICT;"
    old += "CREATE TABLE c (id INTEGER PRIMARY KEY, a INTEGER REFERENCES a (id)) STRICT;"
    new = old + "CREATE TABLE b (id INTEGER PRIMARY KEY) STRICT;"  # the old a is b now, and c refers to a new a
    given: list[Operation] = [Rename("a", None, "b"), AddTable("a"), Rebuild("c")]
    assert draft(old, new, given) == (given, [])
    changes = {change.new.name: change for change in plan(old, new, given).changes}
    assert {name: change.old and change.old.name for name, change in changes.items()} == {"a": None, "b": "a", "c": "c"}
    assert changes["c"].columns == {"id": Old("id"), "a": Old("a")}


def test_a_rename_of_what_isnt_there_is_refused():
    [no_table, no_column] = refused(SMALL, SMALL, Rename("ticket", "origin", "source"), Rename("remark", None, "note"))
    assert "ticket.origin" in no_column and "remark" in no_table
    assert any("ticket.orgin" in why for why in refused(SMALL, ORIGIN, Rename("ticket", "source", "orgin")))
    twice = refused(SMALL, ORIGIN, Rename("ticket", "source", "origin"), Rename("ticket", "level", "origin"))
    assert any("ticket.origin" in why and "two" in why for why in twice)


def test_given_operations_are_kept_when_the_schema_changes_again():
    given: list[Operation] = [AddColumn("version", "size", Constant("normal"))]
    again = changed(SIZED, ("old TEXT", "old TEXT, mood TEXT"))
    assert draft(VERSION, again, given) == ([*given, AddColumn("version", "mood", Constant(None))], [])
    assert draft(VERSION, VERSION, given) == ([], [])  # and what no longer applies goes


@pytest.mark.parametrize("word", ["drop", "move", "split", "merge", "sql", "cql", "convert"])
def test_unknown_operations_are_refused(word: str):
    with pytest.raises(Refused, match=f"`{word}`.*add_table, add_column, rename, rebuild, loosen"):
        read(f"from: 1\noperations:\n  - {word}: {{table: version}}\n")


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("from: [", "YAML"),
        ("from: 2026-02-31", "YAML"),
        ("[]", "`from`"),
        ("from: x\noperations: []", "`from`"),
        ("from: 1", "`operations`"),
        ("from: 1\noperations: [rebuild]", "operation 1"),
        ("from: 1\noperations: [{rebuild: {table: a}, loosen: {table: a, rule: b}}]", "operation 1"),
        ("from: 1\noperations: [{rebuild: {}}]", "operation 1.*`table`"),
        ("from: 1\noperations: [{rebuild: {table: a, why: b}}]", "operation 1.*`why`"),
        ("from: 1\noperations: [{rebuild: {table: yes}}]", "operation 1.*`table`.*quotes"),
        ("from: 1\noperations: [{add_column: {table: a, column: b, start: 2026-12-27}}]", "operation 1.*`start`"),
        ("from: 1\nto: 2\noperations: []", "`to`"),
    ],
)
def test_a_list_in_another_form_is_refused(text: str, why: str):
    with pytest.raises(Refused, match=why):
        read(text)


def test_another_type_is_refused():
    new = changed(VERSION, ("old TEXT", "old INTEGER"))
    [why] = refused(VERSION, new, Rebuild("version"))
    assert "version.old" in why and "TEXT" in why and "INTEGER" in why


@pytest.mark.parametrize(
    ("kind", "start"),
    [
        ("TEXT NOT NULL", None),
        ("TEXT NOT NULL", 1),
        ("TEXT", 1.5),
        ("INTEGER", "1"),
        ("INTEGER", 1.0),
        ("INTEGER", True),
        ("INTEGER", 2**63),
        ("REAL", "x"),
        ("REAL", float("nan")),
        ("BLOB", "x"),
    ],
)
def test_a_start_of_the_wrong_type_or_null_in_a_required_column_is_refused(kind: str, start: str | int | float | None):
    new = changed(VERSION, ("old TEXT", f"old TEXT, size {kind}"))
    [why] = refused(VERSION, new, AddColumn("version", "size", Constant(start)))
    assert "version.size" in why


@pytest.mark.parametrize(("kind", "start"), [("TEXT", "x"), ("INTEGER", -(2**63)), ("REAL", 1), ("REAL", 0.5)])
def test_a_start_of_the_right_type_is_taken(kind: str, start: str | int | float):
    new = changed(VERSION, ("old TEXT", f"old TEXT, size {kind} NOT NULL"))
    assert plan(VERSION, new, [AddColumn("version", "size", Constant(start))]).changes[0].columns["size"] == Constant(
        start
    )


def test_a_changed_rule_needs_loosen_unless_it_names_a_new_column():
    [why] = refused(SMALL, LONGER)
    assert "ticket" in why and "loosen: {table: ticket, rule: level}" in why
    named = changed(SMALL, ("CHECK (text <> '')", "CHECK (text <> '' OR role = 'x')"))
    assert draft(SMALL, named, []) == ([Loosen("note", "a-note-says-something")], [])
    gone = changed(SMALL, (",\n  CHECK (level = 'epic' OR source IS NULL)", ""))
    assert draft(SMALL, gone, []) == ([Loosen("ticket", "level")], [])
    optional = changed(SMALL, ("role TEXT NOT NULL", "role TEXT"))
    assert draft(SMALL, optional, []) == ([Loosen("note", "role")], [])

    sized = changed(SMALL, ("source TEXT,", "source TEXT, size TEXT CHECK (size <> ''),"))
    sized = changed(sized, ("OR source IS NULL", "OR source IS NULL AND size IS NULL"))
    size = AddColumn("ticket", "size", Constant(None))
    assert draft(SMALL, sized, []) == ([size], [])
    both = changed(sized, ("('epic', 'task')", "('epic', 'task', 'bug')"))
    assert draft(SMALL, both, []) == ([size, Loosen("ticket", "level")], [])


def test_stricter_columns_and_other_keys_are_refused():
    [required] = refused(VERSION, changed(VERSION, ("old TEXT", "old TEXT NOT NULL")), Rebuild("version"))
    assert "version.old" in required and "required" in required
    [key] = refused(VERSION, changed(VERSION, ("id INTEGER PRIMARY KEY", "id INTEGER NOT NULL")), Rebuild("version"))
    assert "version" in key and "key" in key


def test_a_calculated_column_stays_as_it_is():
    old = "CREATE TABLE a (id INTEGER PRIMARY KEY, b TEXT, c TEXT AS (coalesce(b, 'x'))) STRICT;"
    for new in (
        changed(old, ("'x'", "'y'")),
        changed(old, (" AS (coalesce(b, 'x'))", "")),
        changed(old, ("c TEXT AS", "d TEXT AS (b), c TEXT AS")),
    ):
        [why] = refused(old, new, Rebuild("a"))
        assert "a." in why and "calculated" in why
    renamed = changed(old, ("b TEXT", "e TEXT"), ("(b,", "(e,"))
    assert plan(old, renamed, [Rename("a", "b", "e")]).changes[0].columns == {"id": Old("id"), "e": Old("b")}


def test_another_way_to_compare_texts_is_refused():
    [why] = refused(VERSION, changed(VERSION, ("old TEXT", "old TEXT COLLATE NOCASE")), Rebuild("version"))
    assert "version.old" in why and "COLLATE" in why


@pytest.mark.parametrize(
    "change",
    [
        ("title TEXT NOT NULL, old TEXT", "old TEXT, title TEXT NOT NULL"),
        ("title TEXT NOT NULL", "title TEXT NOT NULL DEFAULT 'x'"),
        ("STRICT", "STRICT, WITHOUT ROWID"),
        ("old TEXT", "old TEXT UNIQUE"),
        ("old TEXT", "old TEXT REFERENCES version (id)"),
    ],
)
def test_anything_else_needs_a_rebuild(change: tuple[str, str]):
    new = changed(VERSION, change)
    assert draft(VERSION, new, []) == ([Rebuild("version")], [])
    more = changed(new, ("title TEXT NOT NULL", "size TEXT, title TEXT NOT NULL"))
    drafted, _ = draft(VERSION, more, [])
    assert drafted == [AddColumn("version", "size", Constant(None)), Rebuild("version")]


def test_a_new_column_brings_its_own_references_and_defaults():
    more = (
        "size TEXT NOT NULL DEFAULT 'x' UNIQUE REFERENCES version (id), old TEXT, FOREIGN KEY (size) REFERENCES version"
    )
    drafted, _ = draft(VERSION, changed(VERSION, ("old TEXT", more)), [])
    assert drafted == [AddColumn("version", "size", None)]


def test_views_triggers_and_indexes_need_no_operation():
    more = """CREATE VIEW v AS SELECT id FROM version; CREATE INDEX i ON version (title);
        CREATE TRIGGER t BEFORE DELETE ON version BEGIN SELECT RAISE (ABORT, 'x'); END;"""
    assert draft(VERSION, VERSION + more, []) == ([], [])
    assert plan(VERSION, VERSION + more, []).changes == ()


def test_operations_that_dont_give_the_new_schema_are_refused():
    new = changed(LONGER, ("role TEXT NOT NULL,", "role TEXT NOT NULL,\n  mood TEXT,"))
    new += "CREATE TABLE example (id INTEGER PRIMARY KEY) STRICT;"
    given = [Rebuild("step"), AddColumn("note", "size", Constant(None)), AddTable("note"), AddTable("example")]
    reasons = refused(SMALL, new, *given, AddTable("example"))
    for expected in ("ticket", "note.mood", "rebuild: {table: step}", "note, column: size", "add_table: {table: note}"):
        assert any(expected in why for why in reasons), expected
    assert any("example" in why and "twice" in why for why in reasons)
    assert len(reasons) == 6


def test_what_is_written_is_read_again():
    operations: list[Operation] = [
        AddTable("example"),
        AddColumn("version", "size", Constant("normal")),
        AddColumn("version", "a", Constant(None)),
        AddColumn("version", "b", None),
        AddColumn("version", "c", Constant("no")),
        AddColumn("version", "d", Constant("a\nb\0 'ü' " + "x" * 200)),
        AddColumn("version", "e", Constant(1)),
        AddColumn("version", "f", Constant(1.0)),
        Rename("ticket", "source", "origin"),
        Rename("note", None, "remark"),
        Rebuild("run"),
        Loosen("ticket", "approval"),
    ]
    text = write(3, operations)
    assert read(text) == (3, operations)
    assert text.startswith("from: 3\noperations:\n  - add_table: {table: example}\n")
    assert "  - rename: {table: ticket, from: source, to: origin}\n" in text
    assert "  - add_column: {table: version, column: b}\n" in text
    whole = read(text)[1][7]
    assert isinstance(whole, AddColumn) and whole.start is not None and type(whole.start.value) is float
    assert read(write(1, [])) == (1, [])
