"""The names in the TLA+ models: their actions and assumptions, and how an action is named after a transition."""

import re
from pathlib import Path

from checks.document import Document

_DEFINITION = re.compile(r"^(?:RECURSIVE .*|(\w+)(?:\([^)=]*\))? ==(.*))$")
_EACH = re.compile(r"\\E \w+ \\in ")
_CALL = re.compile(r"(\w+)(?:\([^()]*\))?")


def action(level: str, transition: str) -> str:
    """`qa-findings-to-lead` of a task is `TaskQaFindingsToLead`. Without a level, only the transition counts."""
    return "".join(word.capitalize() for word in [level, *transition.split("-")])


def actions(tla: Path) -> set[str]:
    """The steps `Next` can take, named as TLC does it: it looks through choices, and stops at anything else."""
    defined = {name: body for name, body, _ in _definitions(tla)}
    found: set[str] = set()

    def follow(expression: str, name: str) -> None:
        for choice in _choices(expression):
            call = _CALL.fullmatch(choice)
            if call and call[1] in defined:
                follow(defined[call[1]], call[1])
            elif name != "Next":  # what `Next` does itself is only the standstill at the end
                found.add(name)

    follow(defined["Next"], "Next")
    return found


def assumptions(tla: Path) -> set[str]:
    """Everything that is defined below a heading `---- invariants`."""
    return {name for name, _, heading in _definitions(tla) if heading.startswith("invariants")}


def differences(document: Document, workflow: Path, epics: Path) -> list[str]:
    """Transitions and assumptions that only the ticket workflow or only one of its models has."""
    late = {"ci", "release", "blocked"}  # everything before is `building` in the model of several epics
    of_epics = document.machines["epic"].transitions.values()
    pairs = {
        workflow.name: (
            {action(level, name) for level, machine in document.machines.items() for _, name in machine.transitions},
            {name for name in actions(workflow) if not name.startswith("Work")},
        ),
        epics.name: (
            {action("", t.name) for t in of_epics if t.source in late or t.target in late - {"blocked"}},
            {name for name in actions(epics) if not name.startswith("Work")},
        ),
        "the assumptions of the models": (
            {name for name, by_code in document.assumptions.items() if not by_code},
            assumptions(workflow) | assumptions(epics),
        ),
    }
    wrong: list[str] = []
    for where, (written, modelled) in pairs.items():
        wrong += [f"{name} is in the ticket workflow, but not in {where}" for name in sorted(written - modelled)]
        wrong += [f"{name} is in {where}, but not in the ticket workflow" for name in sorted(modelled - written)]
    return wrong


def _definitions(tla: Path) -> list[tuple[str, str, str]]:
    """Each definition's name, its body without comments, and the heading it's under."""
    found: list[tuple[str, list[str], str]] = []
    heading = ""
    for line in tla.read_text().splitlines():
        title = re.match(r"\\\* -+ (.*?)[ -]*$", line)
        if title:
            heading = title[1]
        line = re.sub(r"\\\*.*", "", line).rstrip()
        start = _DEFINITION.match(line)
        if start and start[1]:
            found.append((start[1], [start[2]], heading))
        elif start or line.startswith(("----", "====")):
            continue
        elif found:
            found[-1][1].append(line)
    return [(name, "\n".join(body).strip(), under) for name, body, under in found]


def _choices(expression: str) -> list[str]:
    """What is left of an expression without its outer brackets, `\\E` and `\\/`. A list of conditions is one choice."""
    expression = expression.strip()
    while _whole(expression):
        expression = expression[1:-1].strip()
    each = _EACH.match(expression)
    if each:
        return _choices(expression[expression.index(" : ", each.end()) + 3 :])
    parts = [part for part in _split(expression) if part.strip()]
    if expression.startswith("/\\") or len(parts) == 1 and not expression.startswith("\\/"):
        return [expression]
    return [choice for part in parts for choice in _choices(part)]


def _whole(expression: str) -> bool:
    """Whether its first bracket closes at its end."""
    depth = 0
    for place, sign in enumerate(expression):
        depth += (sign == "(") - (sign == ")")
        if depth == 0:
            return sign == ")" and place == len(expression) - 1
    return False


def _split(expression: str) -> list[str]:
    parts: list[str] = []
    depth = start = 0
    for place, sign in enumerate(expression):
        depth += (sign == "(") - (sign == ")")
        if depth == 0 and expression.startswith("\\/", place):
            parts.append(expression[start:place])
            start = place + 2
    return [*parts, expression[start:]]
