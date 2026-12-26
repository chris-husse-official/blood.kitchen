"""Compares what a model reads about each transition with the ticket workflow, word for word: `python -m
checks.definitions`."""

import sys
import tomllib
from pathlib import Path

from checks import document, stamp

WORKFLOW = stamp.ROOT / "docs/implementation/workflow.md"
SHIPPED = stamp.ROOT / "src/swarm_cafe/runner/texts/transitions.toml"


def main() -> int:
    found = wrong(WORKFLOW, SHIPPED)
    for line in found:
        print(line)
    if found:
        print(f"{SHIPPED.relative_to(stamp.ROOT)} has to say the same as {WORKFLOW.relative_to(stamp.ROOT)}")
    return 1 if found else 0


def wrong(workflow: Path, shipped: Path) -> list[str]:
    """What only one of the two has, or what differs, each with its transition."""
    there: dict[str, dict[str, str]] = {}
    for machine in document.read(workflow).machines.values():
        for transition in machine.transitions.values():
            if (one := transition.definition) is not None:
                parts = (one.applies_when, one.not_when, one.example_applies, one.example_not)
                there[transition.name] = dict(
                    zip(("applies", "not", "example_applies", "example_not"), parts, strict=True)
                )
    here = tomllib.loads(shipped.read_text(encoding="utf-8"))
    found = [f"{name}: it has no definition for models" for name in there if name not in here]
    found += [f"{name}: the ticket workflow has no such transition for a model" for name in here if name not in there]
    for name in there.keys() & here.keys():
        for part, text in there[name].items():
            if part not in here[name]:
                found.append(f"{name}: `{part}` isn't there")
            elif here[name][part] != text:
                found.append(f"{name}: `{part}` is {here[name][part]!r}, and the ticket workflow says {text!r}")
        found += [f"{name}: `{part}` isn't known" for part in here[name] if part not in there[name]]
    return sorted(found)


if __name__ == "__main__":
    sys.exit(main())
