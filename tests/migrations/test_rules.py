"""Whether old rows can break a new rule: every combination of the values that matter is tried."""

import pytest

from migrations.operations import Change, Constant, Old, Value
from migrations.rules import Broken, Holds, Unknown, guaranteed, still_unique
from migrations.schema import Table, Unique, tables

STATES = "'backlog', 'ready', 'in_progress', 'product_review', 'code_review', 'qa_review', 'ci', 'release', 'blocked'"
OF_A_TASK = "'ready', 'in_progress', 'code_review', 'qa_review', 'ci', 'release', 'blocked', 'done', 'cancelled'"
LEVEL = "level IN ('epic', 'story', 'task')"
SETTLED = "settled IN ('accepted', 'dropped', 'covered')"
SOLVED = "settled IS NOT 'solved' OR solution IS NOT NULL"
ONLY_EPICS = "level = 'epic' OR source IS NULL AND from_improvement = 0 AND approval = 'none' AND turn = 0"
ONE_ORIGIN = "(work IS NOT NULL) + (question IS NOT NULL) + (chat IS NOT NULL)"
WORKING = "level = 'task' AND state IN ('in_progress', 'code_review', 'qa_review', 'ci', 'release'"

LEVELED = "level TEXT NOT NULL, state TEXT NOT NULL"
FINDING = "settled TEXT"
TICKET = "level TEXT NOT NULL, source TEXT, from_improvement INTEGER NOT NULL, approval TEXT NOT NULL, turn INTEGER"
RUN = "work INTEGER, question INTEGER, chat TEXT"


def by_level(epic: str, task: str) -> str:
    return (
        f"CASE level WHEN 'epic' THEN state IN ({epic}) WHEN 'story' THEN state IN ('backlog', 'ready', 'in_progress', "
        f"'product_review', 'blocked', 'done', 'cancelled') ELSE state IN ({task}) END"
    )


BY_LEVEL = by_level(STATES, OF_A_TASK)


def table(columns: str, *rules: str, index: str = "") -> Table:
    checks = "".join(f", CHECK ({rule})" for rule in rules)
    return tables(f"CREATE TABLE example ({columns}{checks}) STRICT; {index}")["example"]


def changed(
    columns: str,
    *rules: str,
    new: str = "",
    start: dict[str, Value] | None = None,
    now: dict[str, str] | None = None,
    index: str = "",
) -> Change:
    """A table with these old rules. `new` are its new columns, and `now` says which old ones have another name."""
    old = table(columns, *rules, index=index)
    names = now or {}
    values: dict[str, Old | Constant] = {names.get(one.name, one.name): Old(one.name) for one in old.columns}
    values |= {name: Constant(value) for name, value in (start or {}).items()}
    renamed = ", ".join(f"{names.get(one.name, one.name)} {one.type}" for one in old.columns)
    return Change(table(f"{renamed}, {new}" if new else renamed), old, values)


FOUR_KINDS = f"{ONE_ORIGIN} + (fix IS NOT NULL) = 1"
SIZED = f"{ONLY_EPICS} AND size IS NULL"
HOLD = {
    "a solution for what is solved": (
        SOLVED,
        changed(FINDING, SETTLED, new="solution TEXT", start={"solution": None}),
    ),
    "a new column only for epics": (SIZED, changed(TICKET, LEVEL, ONLY_EPICS, new="size TEXT", start={"size": None})),
    "a fourth kind of run": (FOUR_KINDS, changed(RUN, f"{ONE_ORIGIN} = 1", new="fix INTEGER", start={"fix": None})),
    "a new state": (
        by_level(f"{STATES}, 'human_review'", f"{OF_A_TASK}, 'human_review'"),
        changed(LEVELED, LEVEL, BY_LEVEL),
    ),
    "a new state in the condition of an index": (
        f"NOT ({WORKING}, 'human_review')) OR ({WORKING}))",
        changed(LEVELED, LEVEL, BY_LEVEL),
    ),
}
BREAK = {
    "a value that was there already": (
        SOLVED,
        changed(FINDING, "settled IN ('accepted', 'solved')", new="solution TEXT", start={"solution": None}),
        {"settled": "solved", "solution": None},
    ),
    "a wrong start": (
        SIZED,
        changed(TICKET, LEVEL, ONLY_EPICS, new="size TEXT", start={"size": "big"}),
        {"size": "big"},
    ),
    "a state taken away": (
        by_level(STATES, OF_A_TASK.replace("'ci', ", "")),
        changed(LEVELED, LEVEL, BY_LEVEL),
        {"level": "task", "state": "ci"},
    ),
    "an old state in the condition of an index": (
        f"NOT ({WORKING}, 'blocked')) OR ({WORKING}))",
        changed(LEVELED, LEVEL, BY_LEVEL),
        {"level": "task", "state": "blocked"},
    ),
}


@pytest.mark.parametrize("case", HOLD)
def test_what_the_old_rules_guarantee_holds(case: str):
    rule, change = HOLD[case]
    found = guaranteed(rule, change)
    assert isinstance(found, Holds)
    assert 0 < found.combinations < 10_000


@pytest.mark.parametrize("case", BREAK)
def test_what_an_old_row_can_break_has_an_example(case: str):
    rule, change, row = BREAK[case]
    found = guaranteed(rule, change)
    assert isinstance(found, Broken)
    assert found.example.items() >= row.items()


MANY = "files TEXT, epic INTEGER NOT NULL, id INTEGER NOT NULL, text TEXT, a INTEGER, b INTEGER, state TEXT, n INTEGER"


@pytest.mark.parametrize(
    "rule",
    [
        *("json_type(files) = 'array'", "epic = id", "length(text) > 3", "a + b = 1", "'x' = state", "n < 5"),
        *("a", "a = b = 1", "state = 'a' || 'b'", "a = 1 + 1", "-a = 1", "(a) = 1", "a IS TRUE", "a IN (1, b)"),
        *("a = -b", "a IS NOT DISTINCT FROM 1", "state = 'x' COLLATE NOCASE", "CASE a WHEN b THEN 1 END", "abs(a = 1)"),
        *("missing = 1", 'state = "x"', "a BETWEEN 1 AND 2", "a IS NULL = 1", "(a = 1"),
    ],
)  # fmt: skip
def test_a_rule_that_compares_anything_else_is_unknown(rule: str):
    assert isinstance(guaranteed(rule, changed(MANY)), Unknown)


@pytest.mark.parametrize("rule", ["epic = {}", "json_type({}) = 'array'"])
def test_the_same_rule_over_renamed_columns_holds(rule: str):
    change = changed(MANY, rule.format("files"), now={"files": "paths"})
    assert guaranteed(rule.format("paths"), change) == Holds(0)
    assert guaranteed(rule.format('"paths"'), change) == Holds(0)


def test_the_same_rule_over_a_new_column_isnt_the_same():
    old = "json_type(files) = 'array'"
    change = changed(MANY, old, now={"files": "paths"}, new="files TEXT", start={"files": "none"})
    assert isinstance(guaranteed(old, change), Unknown)


def test_the_same_rule_over_swapped_columns_isnt_the_same():
    change = changed(MANY, "a > b", now={"a": "b", "b": "a"})
    assert guaranteed("b > a", change) == Holds(0)
    assert isinstance(guaranteed("a > b", change), Unknown)


def test_a_calculated_column_is_the_same_when_its_formula_is():
    columns = "state TEXT, came_from TEXT, {} TEXT AS (coalesce(came_from, {})) VIRTUAL"
    old = table(columns.format("counts_as", "state"), "length(counts_as) > 1")
    new = table(columns.replace("state TEXT", "status TEXT").format("counts", "status"))
    change = Change(new, old, {"status": Old("state"), "came_from": Old("came_from")})
    assert guaranteed("length(counts) > 1", change) == Holds(0)
    swapped = Change(new, old, {"status": Old("came_from"), "came_from": Old("state")})
    assert isinstance(guaranteed("length(counts) > 1", swapped), Unknown)


def test_a_required_column_is_never_null_in_a_combination():
    assert guaranteed("n IS NOT NULL", changed("n INTEGER NOT NULL")) == Holds(1)
    assert guaranteed("n IS NOT NULL", changed("n INTEGER")) == Broken({"n": None})


def test_a_rule_that_is_null_is_met():
    assert isinstance(guaranteed("n = 1 OR n IN (2, NULL)", changed("n INTEGER", "n = 1 OR n = 2")), Holds)
    # and an old one guarantees nothing about a row without a value
    assert guaranteed("n IS 1", changed("n INTEGER", "n = 1")) == Broken({"n": None})


def test_values_are_compared_as_the_column_does():
    assert isinstance(guaranteed("n <> '05'", changed("n INTEGER NOT NULL", "n <> 5")), Holds)
    assert guaranteed("n <> '5'", changed("n INTEGER NOT NULL", "n <> 6")) == Broken({"n": 5})
    assert isinstance(guaranteed("n <> 'x'", changed("n INTEGER NOT NULL")), Holds)
    assert isinstance(guaranteed("t <> 'A'", changed("t TEXT COLLATE NOCASE", "t <> 'a'")), Holds)
    assert isinstance(guaranteed("t <> 'A'", changed("t TEXT", "t <> 'a'")), Broken)
    assert isinstance(guaranteed("r <> 1", changed("r REAL", "r <> 1.0")), Holds)
    assert isinstance(guaranteed("n <> -1", changed("n INTEGER NOT NULL", "n <> 1")), Broken)


def test_old_rules_about_other_columns_count_when_they_are_connected():
    rules = ("a = 1 OR b = 1", "b = 1 OR n = 1", "n = 2")
    needed = "a INTEGER NOT NULL, b INTEGER NOT NULL, n INTEGER NOT NULL"
    assert isinstance(guaranteed("a = 1", changed(needed, *rules)), Broken)
    rules = ("a = 1 OR b = 1", "b <> 1 OR n = 1", "n = 2")
    assert isinstance(guaranteed("a = 1", changed(needed, *rules)), Holds)


def test_an_old_rule_that_cant_be_tried_is_no_assumption():
    assert isinstance(guaranteed("n <> 5", changed("n INTEGER NOT NULL", "n < 5")), Broken)


def test_more_than_a_million_combinations_are_unknown():
    names = [f"c{number}" for number in range(20)]
    change = changed(", ".join(f"{name} INTEGER" for name in names))
    found = guaranteed(" OR ".join(f"{name} = 1" for name in names), change)
    assert isinstance(found, Unknown)
    assert "combinations" in found.why


def unique(columns: str, where: str | None = None) -> Unique:
    return Unique("one", tuple(columns.split(", ")), where)


INDEXED = "epic INTEGER, turn INTEGER, state TEXT NOT NULL"


def test_a_unique_index_over_more_columns_holds():
    change = changed(INDEXED, index="CREATE UNIQUE INDEX one ON example (epic)", now={"epic": "of"})
    assert still_unique(unique("of, turn"), change) == Holds(0)
    assert still_unique(unique("of", "state = 'open'"), change) == Holds(0)
    keyed = changed("id INTEGER PRIMARY KEY, epic INTEGER")
    assert still_unique(unique("epic, id"), keyed) == Holds(0)


def test_a_new_unique_index_over_old_data_is_broken_or_unknown():
    change = changed(INDEXED, index="CREATE UNIQUE INDEX one ON example (epic, turn)")
    assert isinstance(still_unique(unique("epic"), change), Broken)
    assert isinstance(still_unique(unique("state, turn"), change), Broken)
    assert isinstance(still_unique(unique("epic, state", "length(state) = 1"), change), Unknown)


def test_a_unique_index_may_cover_no_row_that_the_old_one_left_out():
    index = "CREATE UNIQUE INDEX one ON example (epic) WHERE state IN ('open', 'ci')"
    change = changed(INDEXED, "state IN ('open', 'ci', 'done')", index=index)
    assert isinstance(still_unique(unique("epic", "state IN ('open', 'ci', 'new')"), change), Holds)
    assert isinstance(still_unique(unique("epic", "state = 'ci'"), change), Holds)
    assert still_unique(unique("epic", "state IN ('open', 'done')"), change) == Broken({"state": "done"})
    assert still_unique(unique("epic", "state IN('open','ci')"), change) == Holds(0)
    # a condition that is NULL leaves the row out
    change = changed(INDEXED, index="CREATE UNIQUE INDEX one ON example (epic) WHERE turn = 1")
    assert still_unique(unique("epic", "turn IS NULL OR turn = 1"), change) == Broken({"turn": None})


def test_a_unique_index_over_a_new_column_needs_null_or_an_old_one():
    index = "CREATE UNIQUE INDEX one ON example (epic)"
    change = changed(INDEXED, index=index, new="key TEXT, kind TEXT", start={"key": None, "kind": "old"})
    assert isinstance(still_unique(unique("key"), change), Holds)
    assert isinstance(still_unique(unique("kind"), change), Broken)
    assert isinstance(still_unique(unique("epic, kind"), change), Holds)
    assert isinstance(still_unique(unique("state", "kind = 'new'"), change), Holds)
