"""What every connector for merge requests has to pass. A test file runs it with a fixture `service` of its own."""

from dataclasses import dataclass, field
from pathlib import Path

import pytest

from swarm_cafe.connectors.merge_requests import Approvals, Blocked, Comment, Merged, MergedAs, MergeRequests, News
from swarm_cafe.repo.git import Git

EPIC = 1
MAIN = "refs/heads/main"


class Main:
    """The project's repository, as far as a merge has to do with it."""

    def __init__(self, repo: Path, files: dict[str, str] | None = None):
        self.git = Git(repo)
        repo.mkdir(parents=True)
        self._run("init", "--quiet", "--bare", "--initial-branch=main")
        self.first = self.commit(files or {"README.md": "A shop\n"}, None)
        self.move(self.first)

    @property
    def at(self) -> str:
        return self._run("rev-parse", "--verify", MAIN)

    @property
    def versions(self) -> list[str]:
        """The first one first."""
        return self._run("rev-list", "--first-parent", "--reverse", MAIN).split()

    def commit(self, files: dict[str, str], parent: str | None, message: str = "A change") -> str:
        """These files on top of what is in its parent. No branch has it yet."""
        index = self.git.repo / "index-of-a-test"
        self.git.run("read-tree", *([parent] if parent else ["--empty"]), index=index)
        for name, text in files.items():
            blob = self._run("hash-object", "-w", "--stdin", input=text.encode())
            self.git.run("update-index", "--add", "--cacheinfo", f"100644,{blob},{name}", index=index)
        tree = self.git.run("write-tree", index=index).decode().strip()
        return self._run("commit-tree", tree, *(["-p", parent] if parent else []), input=message.encode())

    def move(self, to: str) -> None:
        self._run("update-ref", MAIN, to)

    def land(self, commit: str, base: str) -> Blocked | None:
        """What a remote does: main only moves from `base`, and again it changes nothing."""
        if self.at == base:
            self.move(commit)
        elif commit not in self.versions:
            return Blocked(f"main isn't at {base} any more")
        return None

    def tree(self, commit: str) -> str:
        return self._run("rev-parse", "--verify", f"{commit}^{{tree}}")

    def _run(self, *args: str, input: bytes | None = None) -> str:
        return self.git.run(*args, input=input).decode().strip()


@dataclass
class Service[Connector: MergeRequests]:
    """A connector, and how a test plays the people who use the service."""

    requests: Connector
    main: Main
    tested: dict[int, str] = field(default_factory=dict[int, str])  # a commit for each epic, on the first main
    with_fix: dict[int, str] = field(default_factory=dict[int, str])

    def comment(self, epic: int, author: str, text: str) -> None:
        raise NotImplementedError

    def approve(self, epic: int, commit: str) -> None:
        raise NotImplementedError

    def number_of_requests(self) -> int:
        """Those of epics that are open."""
        raise NotImplementedError

    def commit(self, epic: int) -> str:
        """That its merge request is about now."""
        raise NotImplementedError

    def listen(self, after: int = 0) -> list[News]:
        """Once everything that has happened was noticed."""
        return self.requests.listen(after)

    def work(self, epic: int = EPIC) -> str:
        """What the swarm has built and tested for the epic."""
        if epic not in self.tested:
            self.tested[epic] = self.main.commit({f"epic-{epic}.txt": "done\n"}, self.main.first, f"Epic {epic}")
        return self.tested[epic]

    def fixed(self, epic: int = EPIC) -> str:
        """The same with a fix, still as one commit."""
        if epic not in self.with_fix:
            files = {f"epic-{epic}.txt": "done and fixed\n"}
            self.with_fix[epic] = self.main.commit(files, self.main.first, f"Epic {epic}")
        return self.with_fix[epic]

    def open(
        self,
        id: str = "epic-1-visit-5-open",
        epic: int = EPIC,
        commit: str | None = None,
        *,
        waits_for_approval: bool = False,
    ) -> str:
        given = (id, epic, "An epic", "What it's for", commit or self.work(epic), self.main.first)
        return self.requests.open(*given, waits_for_approval=waits_for_approval)

    def merge(self, id: str = "epic-1-visit-8-merge", commit: str | None = None) -> MergedAs | Blocked:
        return self.requests.merge(id, EPIC, commit or self.work(), self.main.first)


class ConnectorTests:
    def test_opening_twice_is_one_request(self, service: Service[MergeRequests]):
        number = service.open()
        assert service.open() == number  # again, after a crash
        assert service.open("epic-1-visit-9-open", commit=service.fixed()) == number  # it's updated
        assert service.number_of_requests() == 1
        assert service.open("epic-2-visit-7-open", epic=2) != number and service.number_of_requests() == 2

    def test_opening_with_the_same_id_updates_it(self, service: Service[MergeRequests]):
        """The CI agent has fixed something in the same visit."""
        number = service.open()
        assert service.commit(EPIC) == service.work()
        assert service.open(commit=service.fixed()) == number
        assert service.commit(EPIC) == service.fixed() and service.number_of_requests() == 1

    def test_merging_twice_is_one_merge(self, service: Service[MergeRequests]):
        service.open()
        merged = service.merge()
        assert merged == MergedAs(service.main.at) and service.merge() == merged
        first, second = service.main.versions
        assert first == service.main.first and service.main.tree(second) == service.main.tree(service.work())
        assert [one.what for one in service.listen()] == [Merged(second)]

    def test_a_merge_that_main_has_already_is_noted_once(self, service: Service[MergeRequests]):
        """The swarm was killed during it."""
        service.open()
        service.main.land(service.work(), service.main.first)
        for _ in range(2):
            service.requests.merged("epic-1-visit-8-merge", EPIC, service.work())
        assert [one.what for one in service.listen()] == [Merged(service.work())]
        assert service.merge() == MergedAs(service.work())
        assert service.main.versions == [service.main.first, service.work()] and len(service.listen()) == 1

    def test_it_doesnt_merge_onto_another_main(self, service: Service[MergeRequests]):
        service.open()
        yours = service.main.commit({"yours.txt": "yours\n"}, service.main.first)
        service.main.move(yours)
        blocked = service.merge()
        assert isinstance(blocked, Blocked) and service.main.first in blocked.why
        assert service.main.at == yours and service.listen() == []
        # what was blocked isn't remembered as done
        again = service.main.commit({"epic-1.txt": "done\n"}, yours)
        service.requests.open("epic-1-visit-9-open", EPIC, "An epic", "What it's for", again, yours)
        merged = service.requests.merge("epic-1-visit-10-merge", EPIC, again, yours)
        assert merged == MergedAs(service.main.at) and service.main.tree(service.main.at) == service.main.tree(again)

    def test_listen_goes_on_where_it_stopped(self, service: Service[MergeRequests]):
        service.open()
        service.comment(EPIC, "bob", "Why cents?")
        service.approve(EPIC, service.work())
        first, second = service.listen()
        assert (first.epic, first.what) == (EPIC, Comment("bob", "Why cents?"))
        needed = service.requests.needs().approvals > 0
        assert (second.epic, second.what) == (EPIC, Approvals(service.work(), True, needed))
        assert service.listen(first.number) == [second] and service.listen(second.number) == []
        service.comment(EPIC, "bob", "And why now?")
        (third,) = service.listen(second.number)
        assert third.what == Comment("bob", "And why now?")

    def test_news_says_which_epic_its_about(self, service: Service[MergeRequests]):
        service.open()
        service.open("epic-2-visit-7-open", epic=2)
        service.comment(2, "bob", "Why cents?")
        service.comment(EPIC, "bob", "Why now?")
        found = {(one.epic, one.what) for one in service.listen()}
        assert found == {(2, Comment("bob", "Why cents?")), (EPIC, Comment("bob", "Why now?"))}

    def test_a_reply_is_there_once_and_is_no_news(self, service: Service[MergeRequests]):
        service.open()
        service.comment(EPIC, "bob", "Why cents?")
        (news,) = service.listen()
        for _ in range(2):
            service.requests.reply("reply-1", EPIC, news.number, "They don't get rounded")
        assert service.listen() == [news]

    def test_what_was_never_opened_cant_be_merged(self, service: Service[MergeRequests]):
        with pytest.raises(LookupError, match="epic 1"):
            service.merge()
        assert service.main.at == service.main.first

    def test_landed_says_what_main_became(self, service: Service[MergeRequests]):
        assert service.requests.landed(EPIC) is None
        service.open()
        assert service.requests.landed(EPIC) is None
        assert service.merge() == service.requests.landed(EPIC) == MergedAs(service.main.at)

    def test_closing_twice_is_closing_once(self, service: Service[MergeRequests]):
        service.requests.close(EPIC)  # it was cancelled before it had one
        number = service.open()
        for _ in range(2):
            service.requests.close(EPIC)
        assert service.number_of_requests() == 0 and service.listen() == []  # we did it ourselves
        assert service.main.at == service.main.first
        assert service.open() == number and service.number_of_requests() == 1  # the same one again

    def test_a_draft_is_no_epics_request(self, service: Service[MergeRequests]):
        service.open()
        task = 12
        assert service.requests.drafts() == []
        number = service.requests.draft("task-12-visit-3-draft", task, "Not for merging: a task", service.work(task))
        again = service.requests.draft("task-12-visit-5-draft", task, "Not for merging: a task", service.fixed(task))
        assert number == again and service.number_of_requests() == 1
        assert service.requests.drafts() == [task]
        for _ in range(2):
            service.requests.end_draft(task)
            assert service.requests.drafts() == []
        assert service.listen() == [] and service.main.at == service.main.first
        assert service.number_of_requests() == 1

    def test_without_a_check_there_is_none(self, service: Service[MergeRequests]):
        service.open()
        service.listen()
        checks = service.requests.checks(service.work())
        assert (checks.commit, checks.state, checks.failed) == (service.work(), "none", ())
        assert service.requests.log(service.work()) == ""

    def test_nothing_is_required_by_default(self, service: Service[MergeRequests]):
        needs = service.requests.needs()
        assert (needs.approvals, needs.checks, needs.up_to_date, needs.known) == (0, (), False, True)
        assert "rebase" in needs.methods

    def test_no_approvals_can_be_renewed(self, service: Service[MergeRequests]):
        service.open()
        service.requests.renew_approvals(EPIC, "CI has fixed something")
        assert service.listen() == []
