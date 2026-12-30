"""The programs for CQL: what they say about a schema, and what they leave to the rules."""

import re

import pytest

from migrations.cql import programs, stated
from migrations.operations import (
    AddColumn,
    AddTable,
    Constant,
    Loosen,
    Operation,
    Rebuild,
    Refused,
    Rename,
    draft,
    plan,
)
from migrations.schema import tables
from swarm_cafe.store.db import SCHEMA
from tests.migrations.conftest import SMALL

OURS = SCHEMA.read_text(encoding="utf-8")


def of(old: str, new: str, *given: Operation) -> dict[str, str]:
    operations, missing = draft(old, new, list(given))
    assert missing == []
    return programs(plan(old, new, operations), "eprover")


def block(program: str, head: str) -> list[str]:
    """The lines of one part of a program."""
    found = re.search(rf"^{re.escape(head)}[^\n]*\{{\n(.*?)^\}}", program, re.MULTILINE | re.DOTALL)
    assert found
    return [line.strip() for line in found[1].splitlines()]


def swapped(schema: str, table: str) -> str:
    """The schema with the first two columns of this table in the other order."""
    return re.sub(rf"(CREATE TABLE {table} \(\n)([^\n]*\n)([^\n]*,[^\n]*\n)", r"\1\3\2", schema)


def test_a_program_has_only_the_table_and_its_neighbours():
    made = of(OURS, swapped(OURS, "note"))
    assert made.keys() == {"note"}
    assert block(made["note"], "schema Old")[0] == "entities t_event t_ticket t_note"
    assert block(made["note"], "schema New")[0] == "entities t_event t_ticket t_note"
    # of those around it, only what a reference names
    assert [line for line in block(made["note"], "schema Old") if ": t_ticket" in line] == [
        "c_id : t_ticket -> Varchar"
    ]
    assert block(of(OURS, swapped(OURS, "work"))["work"], "schema New")[0].split()[1:] == [
        *("t_event", "t_ticket", "t_commit__fact", "t_protected__change", "t_work", "t_run", "t_step"),
    ]


def test_a_table_that_is_new_or_the_same_has_no_program():
    assert of(SMALL, SMALL + "CREATE TABLE more (id INTEGER PRIMARY KEY) STRICT;") == {}


def test_only_the_three_options_are_used():
    for program in of(OURS, swapped(swapped(OURS, "note"), "ticket")).values():
        head = program[: program.index("typeside")]
        assert re.findall(r"(\w+) =", head) == ["always_reload", "e_path", "timeout"]
        assert "_unsafe" not in program
        assert program.count("options") == 1


def test_a_table_without_a_key_is_told_apart_by_its_rowid():
    program = of(OURS, swapped(OURS, "chat_seen"))["chat_seen"]
    for rules in ("constraints OldC", "constraints NewC"):
        assert "forall a b : t_chat__seen where a.r_number = b.r_number -> where a = b" in block(program, rules)
        assert not re.search(r"forall a b : \w+ (?:where )?-> where a = b", program)
    facts = [line for line in block(program, "constraints PairC") if "exists" in line]
    assert len(facts) == 2
    assert all("y.r_number = x.r_number" in line for line in facts)


def test_a_table_that_loses_its_rowid_is_told_apart_by_its_key():
    old = "CREATE TABLE label (name TEXT NOT NULL PRIMARY KEY, color TEXT) STRICT;"
    program = of(old, old.replace("STRICT", "STRICT, WITHOUT ROWID"))["label"]
    assert "r_number" not in program
    assert "forall a b : t_label where a.c_name = b.c_name -> where a = b" in program


def test_names_of_tables_and_columns_cant_clash_with_cql():
    old = 'CREATE TABLE "entity" ("commit" TEXT, "text" TEXT, "order" TEXT, "a-b" TEXT, a_b TEXT, a_2d_b TEXT) STRICT;'
    program = of(old, old.replace('"commit" TEXT, "text" TEXT', '"text" TEXT, "commit" TEXT'))["entity"]
    names = re.findall(r"(\S+) : t_entity -> Varchar", "\n".join(block(program, "schema Old")))
    assert len(set(names)) == 7
    assert {"c_commit", "c_text", "c_order"} <= set(names)
    assert all(re.fullmatch(r"[cr]_\w+", name) for name in names)


def test_a_constant_cant_end_its_text():
    old = "CREATE TABLE label (id INTEGER PRIMARY KEY) STRICT;"
    new = "CREATE TABLE label (id INTEGER PRIMARY KEY, name TEXT NOT NULL) STRICT;"
    texts: set[str] = set()
    for value in ('a"b', "a\\b", "a\nb", "a\0b", "a$22$b", "é"):
        program = of(old, new, AddColumn("label", "name", Constant(value)))["label"]
        found = re.search(r'forall y : t_label -> where y\.c_name = "([^"\\\n]*)"$', program, re.MULTILINE)
        assert found
        texts.add(found[1])
    assert len(texts) == 6


def test_what_cql_cant_state_is_left_to_the_rules():
    ticket, run = tables(OURS)["ticket"], tables(OURS)["run"]
    assert {unique.name: stated(unique, ticket) for unique in ticket.unique} == {
        "OneTaskPerWorktree": False,
        "OneEpicAtATime": True,
    }
    assert all(stated(unique, run) for unique in run.unique)
    program = of(OURS, swapped(OURS, "ticket"))["ticket"]
    assert "in_progress" not in program
    assert 'a.c_turn = b.c_turn a.c_turn = "1" b.c_turn = "1" -> where a = b' in program


@pytest.mark.parametrize("kind", ["REAL", "TEXT COLLATE NOCASE", "ANY", "INTEGER AS (id) VIRTUAL"])
def test_a_unique_index_that_compares_in_its_own_way_is_left_to_the_rules(kind: str):
    table = tables(f"CREATE TABLE a (id INTEGER PRIMARY KEY, b {kind}, c TEXT, UNIQUE (b), UNIQUE (c)) STRICT;")["a"]
    assert [stated(unique, table) for unique in table.unique] == [False, True]


def test_a_condition_of_null_is_the_flag_that_is_off():
    program = of(OURS, swapped(OURS, "work"))["work"]
    assert (
        "forall a b : t_work where a.c_ticket = b.c_ticket a.p_ended = false b.p_ended = false -> where a = b"
        in program
    )


def test_what_no_old_row_has_isnt_stated():
    """CQL calls it a contradiction, and the facts say that the column is NULL."""
    new = SMALL.replace("  role TEXT NOT NULL,", "  role TEXT NOT NULL,\n  about INTEGER UNIQUE REFERENCES note (id),")
    program = of(SMALL, new)["note"]
    assert not [line for line in block(program, "constraints NewC") if "about" in line]
    assert "forall y : t_note -> where y.p_about = false" in block(program, "constraints PairC")


def test_a_renamed_neighbour_keeps_its_values():
    new = SMALL.replace("REFERENCES step (id)", "REFERENCES stage (nr)").replace(
        "CREATE TABLE step (id INTEGER", "CREATE TABLE stage (nr INTEGER"
    )
    made = of(SMALL, new, Rename("step", None, "stage"), Rename("stage", "id", "nr"))
    assert made.keys() == {"ticket", "stage"}
    assert "attributes c_nr -> x.c_id" in made["ticket"]
    assert "entity t_stage -> {from x:t_step" in made["ticket"]


def test_a_required_column_that_becomes_optional_has_a_value():
    program = of(SMALL, SMALL.replace("role TEXT NOT NULL", "role TEXT"), Loosen("note", "role"))["note"]
    assert "p_role -> true" in program
    assert all("y.p_role = true" in line for line in block(program, "constraints PairC"))


@pytest.mark.parametrize(
    ("column", "target"), [("REAL", "REAL"), ("TEXT COLLATE NOCASE", "TEXT COLLATE NOCASE"), ("INTEGER", "TEXT")]
)
def test_a_reference_that_compares_in_its_own_way_is_refused(column: str, target: str):
    """1 and '1', or 'a' and 'A': SQLite finds the row, and CQL would not."""
    old = f"CREATE TABLE a (id {target} NOT NULL PRIMARY KEY) STRICT; CREATE TABLE b (a {column} REFERENCES a (id), c TEXT) STRICT;"  # fmt: skip # noqa: E501
    new = old.replace(f"a {column} REFERENCES a (id), c TEXT", f"c TEXT, a {column} REFERENCES a (id)")
    with pytest.raises(Refused, match="b: its reference from a to a can't be proved"):
        of(old, new, Rebuild("b"))


def test_a_reference_to_a_new_table_needs_null():
    new = SMALL.replace("  role TEXT NOT NULL,", "  role TEXT NOT NULL,\n  label INTEGER REFERENCES label (id),")
    new += "CREATE TABLE label (id INTEGER PRIMARY KEY) STRICT;"
    column = AddColumn("note", "label", Constant(None))
    assert of(SMALL, new, column, AddTable("label")).keys() == {"note"}
    with pytest.raises(Refused, match="Start with null"):
        of(SMALL, new, AddColumn("note", "label", Constant(1)), AddTable("label"))
