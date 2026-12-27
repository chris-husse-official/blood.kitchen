"""A scripted employee talks in the chat from inside a real container."""

from pathlib import Path

import pytest

from tests.docker.conftest import containers_of, real_swarm
from tests.repo.conftest import Project
from tests.support.swarms import does

pytestmark = pytest.mark.docker

ANSWER = "It reads the old table"
DOES = does(f"swarm thread {{here}}\nswarm search import table\nswarm message {{here}} '{ANSWER}'")


@pytest.mark.parametrize("point", [None, "agent works", "message sent"])
def test_an_employee_reads_searches_and_answers_once(tmp_path: Path, project: Project, point: str | None):
    """Also when the swarm is killed before or after its answer, and its container goes on without it."""
    with real_swarm(tmp_path, project) as there:
        there.you("#dev", "The import has a new table")
        there.you("#general", "Is the import slow?")
        there.until(lambda: not there.tick())
        thread = str(there.one("SELECT id FROM chat_message WHERE channel = 'general'"))
        there.you(thread, f"@ada why is that?\n\n{DOES}")
        if point is not None:
            there.kill(point)
            assert containers_of(there.namespace) != []
            there.restart()
            assert containers_of(there.namespace) == []
        there.until(lambda: not there.tick())
        assert [author for author, _ in there.said(thread)] == ["human", "human", "Ada"]
        assert there.said(thread)[-1] == ("Ada", ANSWER)
        sessions = there.sessions("Ada")
        ends = [there.one("SELECT how FROM run WHERE id = ?", run) for run in sessions]
        assert ends == (["handed_in"] if point is None else ["interrupted", "handed_in"])
        heard = "".join(map(there.heard_in, sessions))  # what has an answer already does nothing more
        assert "Is the import slow?" in heard and "The import has a new table" in heard
        handled = "SELECT text FROM chat_message WHERE id IN (SELECT message FROM chat_handled) AND text LIKE '@ada%'"
        assert len(there.all(handled)) == 1
