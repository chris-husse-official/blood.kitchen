"""What every connector for merge requests has to pass. A test file runs it with a fixture `service` of its own."""

from dataclasses import dataclass

import pytest

from swarm_cafe.connectors.merge_requests import Approvals, Blocked, Comment, Merged, MergedAs, MergeRequests

EPIC = 1


class Main:
    """The project's main branch, as far as a merge has to do with it."""

    def __init__(self) -> None:
        self.at = "main-1"
        self.versions = ["main-1"]

    def land(self, commit: str, base: str) -> bool:
        if self.at != base:
            return commit in self.versions
        self.at = commit
        self.versions.append(commit)
        return True


@dataclass
class Service[Connector: MergeRequests]:
    """A connector, and how a test plays the people who use the service."""

    requests: Connector
    main: Main

    def comment(self, epic: int, author: str, text: str) -> None:
        raise NotImplementedError

    def approve(self, epic: int, commit: str) -> None:
        raise NotImplementedError

    def number_of_requests(self) -> int:
        raise NotImplementedError

    def commit(self, epic: int) -> str:
        """That its merge request is about now."""
        raise NotImplementedError

    def open(self, id: str = "epic-1-visit-5-open", epic: int = EPIC, commit: str = "tested") -> str:
        return self.requests.open(id, epic, "An epic", "What it's for", commit, "main-1")


class ConnectorTests:
    def test_opening_twice_is_one_request(self, service: Service[MergeRequests]):
        number = service.open()
        assert service.open() == number  # again, after a crash
        assert service.open("epic-1-visit-9-open", commit="fixed") == number  # it's updated
        assert service.number_of_requests() == 1
        assert service.open("epic-2-visit-7-open", epic=2) != number and service.number_of_requests() == 2

    def test_opening_with_the_same_id_updates_it(self, service: Service[MergeRequests]):
        """The CI agent has fixed something in the same visit."""
        number = service.open()
        assert service.commit(EPIC) == "tested"
        assert service.open(commit="fixed") == number
        assert service.commit(EPIC) == "fixed" and service.number_of_requests() == 1

    def test_merging_twice_is_one_merge(self, service: Service[MergeRequests]):
        service.open()
        for _ in range(2):
            assert service.requests.merge("epic-1-visit-8-merge", EPIC, "merge-1", "main-1") == MergedAs("merge-1")
        assert service.main.versions == ["main-1", "merge-1"]
        assert [one.what for one in service.requests.listen(0)] == [Merged("merge-1")]

    def test_a_merge_that_main_has_already_is_noted_once(self, service: Service[MergeRequests]):
        """The swarm was killed during it."""
        service.open()
        service.main.land("merge-1", "main-1")
        for _ in range(2):
            service.requests.merged("epic-1-visit-8-merge", EPIC, "merge-1")
        assert [one.what for one in service.requests.listen(0)] == [Merged("merge-1")]
        assert service.requests.merge("epic-1-visit-8-merge", EPIC, "merge-1", "main-1") == MergedAs("merge-1")
        assert service.main.versions == ["main-1", "merge-1"] and len(service.requests.listen(0)) == 1

    def test_it_doesnt_merge_onto_another_main(self, service: Service[MergeRequests]):
        service.open()
        service.main.at = "yours"
        blocked = service.requests.merge("epic-1-visit-8-merge", EPIC, "merge-1", "main-1")
        assert isinstance(blocked, Blocked) and "main-1" in blocked.why
        assert service.main.at == "yours" and service.requests.listen(0) == []
        # what was blocked isn't remembered as done
        assert service.requests.merge("epic-1-visit-9-merge", EPIC, "merge-2", "yours") == MergedAs("merge-2")

    def test_listen_goes_on_where_it_stopped(self, service: Service[MergeRequests]):
        service.open()
        service.open("epic-2-visit-7-open", epic=2)
        service.comment(EPIC, "bob", "Why cents?")
        service.approve(2, "tested")
        first, second = service.requests.listen(0)
        assert (first.epic, first.what) == (EPIC, Comment("bob", "Why cents?"))
        assert (second.epic, second.what) == (2, Approvals("tested", True))
        assert service.requests.listen(first.number) == [second] and service.requests.listen(second.number) == []
        service.comment(EPIC, "bob", "And why now?")
        (third,) = service.requests.listen(second.number)
        assert third.what == Comment("bob", "And why now?")

    def test_a_reply_is_there_once_and_is_no_news(self, service: Service[MergeRequests]):
        service.open()
        service.comment(EPIC, "bob", "Why cents?")
        (news,) = service.requests.listen(0)
        for _ in range(2):
            service.requests.reply("reply-1", EPIC, news.number, "They don't get rounded")
        assert service.requests.listen(0) == [news]

    def test_what_was_never_opened_cant_be_merged(self, service: Service[MergeRequests]):
        with pytest.raises(LookupError, match="epic 1"):
            service.requests.merge("epic-1-visit-8-merge", EPIC, "merge-1", "main-1")
        assert service.main.at == "main-1"
