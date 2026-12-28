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
        return sum(not request.closed for request in self.requests.opened())

    def commit(self, epic: int) -> str:
        (commit,) = [request.commit for request in self.requests.opened() if request.epic == epic]
        return commit


@pytest.fixture(params=["file", "memory"])
def service(request: pytest.FixtureRequest, tmp_path: Path) -> _Service:
    main = Main(tmp_path / "project.git")
    path = tmp_path / "new" / "merge-requests.db" if request.param == "file" else None
    return _Service(StandIn(path, main.land), main)


class TestStandIn(ConnectorTests):
    pass


def test_a_merge_that_main_has_already_is_only_written_down(service: _Service):
    service.open()
    service.requests.merged("epic-1-visit-8-merge", EPIC, service.work())
    assert service.main.at == service.main.first  # it isn't asked for anything
    (request,) = service.requests.opened()
    assert request.merged == service.work()


def test_a_file_outlives_the_swarm(tmp_path: Path):
    """Also when it was killed after main had moved, and before that was written down."""
    main, path = Main(tmp_path / "project.git"), tmp_path / "merge-requests.db"
    before = _Service(StandIn(path, main.land), main)
    number = before.open()
    before.comment(EPIC, "bob", "Why?")
    main.land(before.work(), main.first)
    after = _Service(StandIn(path, main.land), main, before.tested)
    assert after.open() == number and len(after.requests.listen(0)) == 1
    assert after.merge() == MergedAs(before.work())
    assert main.versions == [main.first, before.work()]
    (request,) = after.requests.opened()
    assert (request.epic, request.title) == (EPIC, "An epic")
    assert request.commit == request.merged == before.work()
