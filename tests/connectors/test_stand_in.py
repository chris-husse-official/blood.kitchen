"""The stand-in for a service with merge requests, in memory and in a file."""

from pathlib import Path

import pytest

from swarm_cafe.connectors.merge_requests import MergedAs
from swarm_cafe.connectors.stand_in import StandIn
from tests.connectors.suite import EPIC, ConnectorTests, Main, Service


class _Service(Service[StandIn]):
    def comment(self, epic: int, author: str, text: str) -> None:
        self.requests.comment(epic, author, text)

    def approve(self, epic: int, commit: str) -> None:
        self.requests.approve(epic, commit)

    def number_of_requests(self) -> int:
        return len(self.requests.opened())

    def commit(self, epic: int) -> str:
        (commit,) = [request.commit for request in self.requests.opened() if request.epic == epic]
        return commit


@pytest.fixture(params=["file", "memory"])
def service(request: pytest.FixtureRequest, tmp_path: Path) -> _Service:
    main = Main()
    path = tmp_path / "new" / "merge-requests.db" if request.param == "file" else None
    return _Service(StandIn(path, main.land), main)


class TestStandIn(ConnectorTests):
    pass


def test_a_merge_that_main_has_already_is_only_written_down(service: _Service):
    service.open()
    service.requests.merged("epic-1-visit-8-merge", EPIC, "merge-1")
    assert service.main.at == "main-1"  # it isn't asked for anything
    (request,) = service.requests.opened()
    assert request.merged == "merge-1"


def test_a_file_outlives_the_swarm(tmp_path: Path):
    """Also when it was killed after main had moved, and before that was written down."""
    main, path = Main(), tmp_path / "merge-requests.db"
    before = _Service(StandIn(path, main.land), main)
    number = before.open()
    before.comment(EPIC, "bob", "Why?")
    main.land("merge-1", "main-1")
    after = _Service(StandIn(path, main.land), main)
    assert after.open() == number and len(after.requests.listen(0)) == 1
    assert after.requests.merge("epic-1-visit-8-merge", EPIC, "merge-1", "main-1") == MergedAs("merge-1")
    assert main.versions == ["main-1", "merge-1"]
    (request,) = after.requests.opened()
    assert (request.epic, request.title, request.commit, request.merged) == (EPIC, "An epic", "tested", "merge-1")
