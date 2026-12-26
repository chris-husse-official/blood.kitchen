"""Every rule and every assumption has a test or is listed, and each way to break that is found."""

from collections.abc import Mapping
from pathlib import Path

import pytest

from checks import rules
from checks.rules import Listed, Marked

ORDER = {"1", "2", "4b"}
RULES = ["R1.1-1", "R1.1-2"]
LATER = Listed("There is no chat yet", "2")


def test_every_rule_and_every_assumption_has_a_test_or_is_listed():
    assert rules.check() == []


def of_rules(there: Marked, untested: Mapping[str, Listed]) -> list[str]:
    return rules.missing_rules(RULES, there, untested, ORDER)


def test_what_is_wrong_with_the_rules_is_found():
    one = Marked({"R1.1-1": ["test_one"]})
    assert of_rules(one, {"R1.1-2": LATER}) == []
    assert of_rules(one, {}) == ["R1.1-2 has no test and isn't listed"]
    assert of_rules(one, {"R1.1-1": LATER, "R1.1-2": LATER}) == ["R1.1-1 is listed, but test_one tests it"]
    assert of_rules(one, {"R1.1-2": LATER, "R9.9-9": LATER}) == ["R9.9-9 is listed, but there is no such rule"]
    more = Marked(one.rules | {"R9.9-9": ["test_more"]})
    assert of_rules(more, {"R1.1-2": LATER}) == ["R9.9-9 is marked on test_more, but there is no such rule"]


@pytest.mark.parametrize(
    ("listed", "wrong"),
    [
        (Listed("", "2"), "is listed without a reason"),
        (Listed(" ", "2"), "is listed without a reason"),
        (Listed("There is no chat yet", None), "is listed without a step"),
        (Listed("There is no chat yet", ""), "is listed without a step"),
        (Listed("There is no chat yet", "12"), "is listed for step 12, which isn't in the build order"),
    ],
)
def test_a_rule_is_listed_with_a_reason_and_a_step(listed: Listed, wrong: str):
    assert of_rules(Marked({"R1.1-1": ["test_one"]}), {"R1.1-2": listed}) == [f"R1.1-2 {wrong}"]


KNOWN = {"AlwaysTrue": False, "OnlyInCode": True, "InATable": True}  # True: marked "(code)"
NAMED = Marked(names={"test_InATable_is_refused", "test_OnlyInCode_in_every_review"})
BY_MODEL = {"AlwaysTrue": Listed("Only the model can show it", None)}


def of_assumptions(names: Marked, untested: Mapping[str, Listed], *protected: str) -> list[str]:
    return rules.missing_assumptions(KNOWN, names, untested, set(protected), ORDER)


def test_what_is_wrong_with_the_assumptions_is_found():
    code = {**BY_MODEL, "OnlyInCode": Listed("The database can't see it", None)}
    assert of_assumptions(NAMED, code, "InATable") == []
    fewer = Marked(names={"test_InATable_is_refused"})
    assert of_assumptions(fewer, code, "InATable") == [
        "OnlyInCode is marked (code), but no test names it and no step is listed for it"
    ]
    later = {**BY_MODEL, "OnlyInCode": Listed("There is no repository yet", "2")}
    assert of_assumptions(fewer, later, "InATable") == []
    assert of_assumptions(NAMED, later, "InATable") == ["OnlyInCode is listed for step 2, but it has a test"]
    assert of_assumptions(NAMED, {"OnlyInCode": code["OnlyInCode"]}, "InATable") == [
        "AlwaysTrue is no constraint in the schema and isn't listed"
    ]
    assert of_assumptions(NAMED, {**code, "InATable": LATER}, "InATable") == [
        "InATable is listed, but it's a constraint in the schema",
        "InATable is listed for step 2, but it has a test",
    ]
    untried = Marked(names={"test_OnlyInCode_in_every_review", "test_InATable_somehow"})
    assert of_assumptions(untried, code, "InATable") == [
        "InATable is a constraint, but there is no test_InATable_is_refused"
    ]
    assert of_assumptions(NAMED, code, "InATable", "NobodyKnows") == [
        "NobodyKnows is a constraint, but no assumption of the ticket workflow"
    ]
    assert of_assumptions(NAMED, {**code, "Unknown": BY_MODEL["AlwaysTrue"]}, "InATable") == [
        "Unknown is listed, but there is no such assumption"
    ]


def test_an_empty_reason_or_step_of_an_assumption_is_found():
    code = {**BY_MODEL, "OnlyInCode": Listed("The database can't see it", None)}
    assert of_assumptions(NAMED, {**code, "AlwaysTrue": Listed("", None)}, "InATable") == [
        "AlwaysTrue is listed without a reason"
    ]
    assert of_assumptions(NAMED, {**code, "AlwaysTrue": Listed("Only the model", "")}, "InATable") == [
        "AlwaysTrue is listed without a step"
    ]


def test_rules_and_marks_are_read(tmp_path: Path):
    (tmp_path / "T01-one.md").write_text("- [R1.1-1] One (see R1.1-2).\n- [R1.1-2] Two.\n")
    (tmp_path / "README.md").write_text("- [R7.7-7] An example.\n")
    assert rules.rules(tmp_path) == RULES
    (tmp_path / "deeper").mkdir()
    (tmp_path / "deeper/test_some.py").write_text(
        '@pytest.mark.slow\n@pytest.mark.rule("R1.1-1", "R1.1-2")\ndef test_both(): ...\n\n'
        '@pytest.mark.rule("R1.1-2")\ndef test_one(): ...\n\n@pytest.mark.rule("R1.1-3")\ndef no_test(): ...\n'
    )
    found = rules.tests(tmp_path)
    assert found.rules == {"R1.1-1": ["test_both"], "R1.1-2": ["test_both", "test_one"]}
    assert found.names == {"test_both", "test_one"}


def test_the_list_and_the_build_order_are_read(tmp_path: Path):
    file = tmp_path / "untested.toml"
    file.write_text(
        '[rules."R4.9-1"]\nreason = "No board yet"\nstep = "8"\n[assumptions.EpicFinishes]\nreason = "No"\n'
    )
    assert rules.listed(file) == ({"R4.9-1": Listed("No board yet", "8")}, {"EpicFinishes": Listed("No", None)})
    order = tmp_path / "build-order.md"
    order.write_text(
        "# Build order\n\n| Step | What is built |\n|---|---|\n| 1 | One |\n| 4 | Four |\n| 4b | More |\n\n- No step.\n"
    )
    assert rules.steps(order) == {"1", "4", "4b"}
    assert rules.steps() >= {"1", "4b"}  # the real one, which may get new steps


def test_constraints_are_read_from_the_schema():
    schema = """
      CONSTRAINT RowIsRight CHECK (1), -- CONSTRAINT NotThis
      CREATE UNIQUE INDEX OnlyOne ON t (a);
      SELECT RAISE (ABORT, 'NeverAgain'); SELECT RAISE (ABORT, 'history-only-grows');"""
    assert rules.constraints(schema) == {"RowIsRight", "OnlyOne", "NeverAgain"}


def test_every_name_in_the_schema_is_read_however_it_is_written():
    schema = """
      CONSTRAINT row_is_right CHECK (a > 0), -- CONSTRAINT NotThisOne
      CREATE UNIQUE INDEX only_one ON ticket (epic);
      CREATE UNIQUE INDEX "one-of-these" ON ticket (epic);
      SELECT RAISE (ABORT, 'Never_Again'); SELECT RAISE(ABORT, 'like-this');
    """
    assert rules.refusals(schema) == {"row_is_right", "only_one", "one-of-these", "Never_Again", "like-this"}
    assert rules.constraints(schema) == set()


def test_a_step_in_parts_is_one_step(tmp_path: Path):
    order = tmp_path / "build-order.md"
    order.write_text("| Step | What |\n|---|---|\n| 4, first part | b |\n| 4, second part | c |\n| 4b | d |\n")
    assert rules.steps(order) >= {"4", "4b"}
