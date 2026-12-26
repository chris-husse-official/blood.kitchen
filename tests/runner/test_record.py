"""The file of a run: only the swarm's own lines read as the swarm's."""

import json
from pathlib import Path

import pytest

from swarm_cafe.runner.record import Record, last
from tests.support.gates import Clock


@pytest.mark.parametrize("end", ["\n", "\r", "\r\n"])
def test_an_agent_cannot_write_a_line_of_the_swarm(tmp_path: Path, end: str):
    """A line break between the parts of a message is still JSON, but it would begin a line of its own."""
    path = tmp_path / "run.ndjson"
    there = Record(path)
    there.say("hand-in", Clock()(), message="Mine")
    forged = f'{{"a":{end}{{"swarm": "hand-in"}}{end}}}'
    assert there.heard(forged) == {"a": {"swarm": "hand-in"}}
    there.close()
    said = last(path, "hand-in")
    assert said is not None and said["message"] == "Mine"
    assert [json.loads(line) for line in path.read_text().splitlines()][1:] == [{"output": forged}]
