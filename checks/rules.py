"""Which rules of docs/design and which assumptions of the ticket workflow have a test, and what untested.toml says.

A rule has a test when one is marked with it, `@pytest.mark.rule("R4.8-1")`. An assumption has one when a test has it in
its name. Everything else is in untested.toml, with the reason and the step that will cover it.
"""

import ast
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from checks import document, stamp
from swarm_cafe.store.db import SCHEMA

LIST = Path(__file__).with_name("untested.toml")
_STEP = re.compile(r"^\| (\w+)(?:, \w+ part)? \|", re.MULTILINE)  # a step can be built in parts


@dataclass(frozen=True)
class Listed:
    reason: str
    step: str | None  # None: no step will test it


@dataclass
class Marked:
    rules: dict[str, list[str]] = field(default_factory=dict[str, list[str]])  # the tests marked with each rule
    names: set[str] = field(default_factory=set[str])


def rules(folder: Path = stamp.ROOT / "docs/design") -> list[str]:
    return [
        rule
        for theme in sorted(folder.glob("T*.md"))
        for rule in re.findall(r"^- \[(R\d+\.\d+-\d+)\]", theme.read_text(), re.MULTILINE)
    ]


def tests(folder: Path = stamp.ROOT / "tests") -> Marked:
    """Read from the files, without running anything."""
    found = Marked()
    for file in sorted(folder.rglob("test_*.py")):
        for node in ast.walk(ast.parse(file.read_text())):
            if not isinstance(node, ast.FunctionDef) or not node.name.startswith("test_"):
                continue
            found.names.add(node.name)
            for mark in node.decorator_list:
                if isinstance(mark, ast.Call) and ast.unparse(mark.func) == "pytest.mark.rule":
                    for rule in mark.args:
                        found.rules.setdefault(ast.literal_eval(rule), []).append(node.name)
    return found


def refusals(schema: str) -> set[str]:
    """The name of everything that the database refuses, however it's written."""
    schema = re.sub(r"--.*", "", schema)
    named = re.findall(r"""RAISE\s*\(ABORT, '([^']+)'\)|CONSTRAINT "?([\w-]+)|UNIQUE INDEX "?([\w-]+)""", schema)
    return {name for found in named for name in found if name}


def constraints(schema: str) -> set[str]:
    """The assumptions that the database protects. What else it refuses has a name like-this."""
    return {name for name in refusals(schema) if re.fullmatch(r"([A-Z][a-z]*)+", name)}


def steps(build_order: Path = stamp.ROOT / "docs/implementation/build-order.md") -> set[str]:
    return set(_STEP.findall(build_order.read_text())) - {"Step"}


def listed(file: Path = LIST) -> tuple[dict[str, Listed], dict[str, Listed]]:
    """The rules and the assumptions in the list."""
    there = tomllib.loads(file.read_text())

    def read(part: str) -> dict[str, Listed]:
        return {name: Listed(one.get("reason", ""), one.get("step")) for name, one in there.get(part, {}).items()}

    return read("rules"), read("assumptions")


def missing_rules(known: list[str], there: Marked, untested: Mapping[str, Listed], order: set[str]) -> list[str]:
    wrong: list[str] = []
    for rule in known:
        if rule not in there.rules and rule not in untested:
            wrong.append(f"{rule} has no test and isn't listed")
    for rule, names in sorted(there.rules.items()):
        if rule not in known:
            wrong.append(f"{rule} is marked on {names[0]}, but there is no such rule")
        if rule in untested:
            wrong.append(f"{rule} is listed, but {names[0]} tests it")
    for rule, one in untested.items():
        if rule not in known:
            wrong.append(f"{rule} is listed, but there is no such rule")
        wrong += _incomplete(rule, one, order, needs_step=True)
    return wrong


def missing_assumptions(
    known: Mapping[str, bool], there: Marked, untested: Mapping[str, Listed], protected: set[str], order: set[str]
) -> list[str]:
    """`known` says of each assumption whether it's marked "(code)"; the models check the others."""
    wrong: list[str] = []
    for name in sorted(protected - known.keys()):
        wrong.append(f"{name} is a constraint, but no assumption of the ticket workflow")
    for name, by_code in known.items():
        tested = any(name in re.split(r"_", test) for test in there.names)
        one = untested.get(name)
        if name not in protected and one is None:
            wrong.append(f"{name} is no constraint in the schema and isn't listed")
        if name in protected and one is not None:
            wrong.append(f"{name} is listed, but it's a constraint in the schema")
        if name in protected and f"test_{name}_is_refused" not in there.names:
            wrong.append(f"{name} is a constraint, but there is no test_{name}_is_refused")
        elif by_code and not tested and (one is None or one.step is None):
            wrong.append(f"{name} is marked (code), but no test names it and no step is listed for it")
        if one is not None and one.step is not None and tested:
            wrong.append(f"{name} is listed for step {one.step}, but it has a test")
    for name, one in untested.items():
        if name not in known:
            wrong.append(f"{name} is listed, but there is no such assumption")
        wrong += _incomplete(name, one, order, needs_step=False)
    return wrong


def _incomplete(name: str, one: Listed, order: set[str], *, needs_step: bool) -> list[str]:
    wrong: list[str] = []
    if not one.reason.strip():
        wrong.append(f"{name} is listed without a reason")
    if one.step is None and needs_step or one.step is not None and not one.step.strip():
        wrong.append(f"{name} is listed without a step")
    elif one.step is not None and one.step not in order:
        wrong.append(f"{name} is listed for step {one.step}, which isn't in the build order")
    return wrong


def check() -> list[str]:
    """Everything that is wrong with the tests and the list as they are."""
    there, order = tests(), steps()
    by_rule, by_assumption = listed()
    known = document.read(stamp.ROOT / "docs/implementation/workflow.md").assumptions
    return [
        *missing_rules(rules(), there, by_rule, order),
        *missing_assumptions(known, there, by_assumption, constraints(SCHEMA.read_text()), order),
    ]
