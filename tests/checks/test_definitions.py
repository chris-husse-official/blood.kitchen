"""What a model reads about a transition is what the ticket workflow says."""

from pathlib import Path

import pytest

from checks import definitions, document
from swarm_cafe.runner import decide

WORKFLOW, SHIPPED = definitions.WORKFLOW, definitions.SHIPPED


def test_they_are_the_same_now():
    assert definitions.wrong(WORKFLOW, SHIPPED) == []
    llm = {
        t.name
        for machine in document.read(WORKFLOW).machines.values()
        for t in machine.transitions.values()
        if t.definition
    }
    assert set(decide.definitions()) == llm


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ("Ok, merge it.", "Ok, do it.", "approved: `example_applies`"),
        ("[agreed]", "[agrees]", "agreed: "),
        ("[agreed]", "[agrees]", "agrees: "),
    ],
)
def test_what_differs_is_named(tmp_path: Path, old: str, new: str, said: str):
    text = SHIPPED.read_text()
    assert old in text
    other = tmp_path / "transitions.toml"
    other.write_text(text.replace(old, new))
    assert any(line.startswith(said) for line in definitions.wrong(WORKFLOW, other))


def test_a_part_that_is_missing_is_named(tmp_path: Path):
    other = tmp_path / "transitions.toml"
    other.write_text("\n".join(line for line in SHIPPED.read_text().splitlines() if not line.startswith("not =")))
    assert "approved: `not` isn't there" in definitions.wrong(WORKFLOW, other)
