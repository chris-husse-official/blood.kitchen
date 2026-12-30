"""The connector's tests on the real GitHub, and what the fake one (tests/support/fake_github.py) claims about it."""

from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, override

import pytest

from swarm_cafe.connectors.github import GitHub
from swarm_cafe.connectors.github_api import Denied
from swarm_cafe.connectors.heard import Heard, heard_in
from swarm_cafe.connectors.merge_requests import (
    Approvals,
    Blocked,
    ChangesRequested,
    Comment,
    Interfered,
    MergedAs,
    MergeRequests,
    News,
    SomebodyPushed,
)
from tests.connectors.suite import EPIC, ConnectorTests, Service
from tests.support.real_github import REPOSITORY, SECOND, AnotherRun, RealMain, Trial, Who, only_run, only_there, until

COLLEAGUE = "bob"  # as these tests call them, whatever their name is there
WORKFLOW = ".github/workflows/ci.yml"
# Of two jobs in one run, `verify` only passes when it's run again
FAILS_ONCE = """\
name: ci
on: pull_request
permissions:
  contents: read
jobs:
  check:
    runs-on: ubuntu-24.04
    steps:
      - run: echo all is well
  verify:
    runs-on: ubuntu-24.04
    steps:
      - run: |
          echo no space left on device
          test "$GITHUB_RUN_ATTEMPT" != 1
"""


@dataclass
class _Service(Service[GitHub]):
    trial: Trial = field(kw_only=True)
    who: Who = field(kw_only=True)
    names: set[str] = field(default_factory=set[str])  # the colleague's

    @property
    def real(self) -> RealMain:
        assert isinstance(self.main, RealMain)
        return self.main

    @property
    def branch(self) -> str:
        return f"{self.real.prefix}epic-{EPIC}"

    def number(self, epic: int = EPIC) -> int:
        number = self.trial.api("account").find(f"{self.real.prefix}epic-{epic}")
        assert number is not None
        return number

    def ask(self, verb: str, path: str, **given: Any) -> Any:
        """As the colleague."""
        answer = self.trial.ask(verb, path, given or None)
        if "user" in answer:
            self.names.add(answer["user"]["login"])
        return answer

    @override
    def comment(self, epic: int, author: str, text: str) -> None:
        assert author == COLLEAGUE
        number = self.number(epic)
        said = self.ask("POST", f"/issues/{number}/comments", body=text)["id"]
        api = self.trial.api(self.who)
        until("a comment", lambda: said in [one.id for one in api.comments(number)])

    def review(self, event: str, text: str = "", lines: str = "") -> int:
        """`lines`: what it says about the first line of the epic's file."""
        number = self.number()
        given: dict[str, Any] = {"event": event, "body": text}
        if lines:
            given["comments"] = [{"path": f"epic-{EPIC}.txt", "line": 1, "body": lines}]
        review = self.ask("POST", f"/pulls/{number}/reviews", **given)["id"]
        api = self.trial.api(self.who)
        until("a review", lambda: review in [one.id for one in api.reviews(number)])
        return review

    @override
    def approve(self, epic: int, commit: str) -> None:
        self.review("APPROVE")

    @override
    def number_of_requests(self) -> int:
        there = self.trial.ask("GET", "/pulls?state=open&per_page=100")
        return sum(one["head"]["ref"].startswith(f"{self.real.prefix}epic-") for one in there)

    @override
    def commit(self, epic: int) -> str:
        at = self.real.remote.at(f"{self.real.prefix}epic-{epic}")
        assert at is not None
        return at

    @override
    def listen(self, after: int = 0) -> list[News]:
        self.requests.look()
        found = self.requests.listen(after)
        return [
            replace(one, what=replace(one.what, author=COLLEAGUE))
            if isinstance(one.what, Comment | ChangesRequested) and one.what.author in self.names
            else one
            for one in found
        ]

    def news(self) -> list[object]:
        return [one.what for one in self.listen()]

    def push(self, files: dict[str, str], title: str) -> str:
        """The colleague's commit on top of the epic's branch."""
        there = self.trial.central(self.real.git.repo, self.real.branch, self.real.prefix, "account")
        before = self.commit(EPIC)
        commit = self.main.commit(files, before, title)
        there.reach("push", "--quiet", "--", there.project, f"{commit}:refs/heads/{self.branch}")
        return commit


type Opens = Callable[..., AbstractContextManager[_Service]]


@pytest.fixture
def opens(tmp_path: Path, trial: Trial, name: str) -> Opens:
    @contextmanager
    def opened(who: Who = "app", files: dict[str, str] | None = None, protected: bool = False) -> Generator[_Service]:
        main = RealMain(tmp_path / "project.git", trial, name, who, files)
        if protected:
            trial.protect(main.branch)

        def push(commit: str, branch: str, expected: str | None) -> None:
            if not main.remote.push(commit, branch, expected):
                raise SomebodyPushed(branch)

        heard = Heard(heard_in(tmp_path / "github.db", "shop"), "shop")
        api = trial.api(who)
        requests = GitHub(api, heard, REPOSITORY, "rebase", push, main=main.branch, prefix=main.prefix)
        yield _Service(requests, main, trial=trial, who=who)
        requests.stop()

    return opened


def test_no_other_repository_is_asked():
    """Not on the real GitHub: the requests of the connector's tests go through this. The small epics only know
    `REPOSITORY` and `SECOND`."""
    for path in ("", "/pulls/1", "?per_page=2"):
        only_there(f"/repos/{REPOSITORY}{path}")
        only_there(f"/repos/{SECOND}{path}")
    only_there("https://api.github.com/graphql")
    for path in (
        "/user",
        f"/repos/{REPOSITORY}-3",
        f"/repos/{SECOND}2",
        "/repos/acme/shop/pulls",
        f"/repos/{REPOSITORY}/../shop",
        "/orgs/x",
    ):
        with pytest.raises(AssertionError, match="may not ask"):
            only_there(path)


def test_only_one_run_at_a_time(tmp_path: Path):
    """Not on the real GitHub. A second run would take the first one for killed, and delete its branches."""
    lock = tmp_path / "cache" / "lock"
    first = only_run(lock)
    with pytest.raises(AnotherRun, match="is going on"):
        only_run(lock)
    first.close()  # as when its process ends, however it does
    only_run(lock).close()


@pytest.mark.github
class TestRealGitHub(ConnectorTests):
    @pytest.fixture
    def service(self, opens: Opens, request: pytest.FixtureRequest) -> Generator[_Service]:
        approves = request.function.__name__ == "test_listen_goes_on_where_it_stopped"
        with opens(protected=approves) as service:
            yield service


@pytest.mark.github
class TestYourOwnAccount(ConnectorTests):
    """The swarm and the colleague are the same person there."""

    @pytest.fixture
    def service(self, opens: Opens) -> Generator[_Service]:
        with opens("account") as service:
            yield service

    @override
    def test_listen_goes_on_where_it_stopped(self, service: Service[MergeRequests]):
        """GitHub lets nobody approve their own pull request. What they say there counts, though."""
        service.open()
        service.comment(EPIC, "bob", "Why cents?")
        (first,) = service.listen()
        assert first.what == Comment("bob", "Why cents?") and service.listen(first.number) == []
        with pytest.raises(Denied, match="your own pull request"):
            service.approve(EPIC, service.work())


# ---- what the fake one claims ---------------------------------------------------------------------------------------


@pytest.mark.github
def test_somebody_pushes_closes_and_deletes(opens: Opens):
    with opens() as service:
        service.open()
        theirs = service.push({"b.txt": "b\n"}, "One thing")
        api, number = service.trial.api("app"), service.number()
        until("who pushed", lambda: api.who_pushed(service.branch, theirs))
        until("the commit of the request", lambda: api.pull(number).commit == theirs)
        ((pushed),) = service.news()
        assert isinstance(pushed, Interfered)
        assert (pushed.what, pushed.commit, pushed.commits) == ("commits", theirs, ("One thing",))
        with pytest.raises(SomebodyPushed):
            service.open(commit=service.fixed())
        assert service.requests.put_back(EPIC, theirs, service.work()) and service.commit(EPIC) == service.work()

        # closed before it has seen the last push, a request could never be opened again
        until("the commit of the request", lambda: api.pull(number).commit == service.work())
        service.ask("PATCH", f"/pulls/{number}", state="closed")
        until("it's closed", lambda: not api.pull(number).open)
        *_, closed = service.news()
        assert closed == Interfered("closed", pushed.by, None, ())
        assert int(service.open()) == number

        service.trial.ask("DELETE", f"/git/refs/heads/{service.branch}")
        until("it's closed", lambda: not api.pull(number).open)
        *_, deleted = service.news()
        assert deleted == Interfered("branch_deleted", pushed.by, None, ())
        assert int(service.open(commit=service.fixed())) == number and service.commit(EPIC) == service.fixed()


@pytest.mark.github
def test_a_branch_is_only_deleted_at_its_commit(opens: Opens):
    with opens() as service:
        service.requests.draft("task-12-visit-3-draft", 12, "Not for merging: a task", service.work(12))
        branch, api = f"{service.real.prefix}ci-12", service.trial.api("app")
        with pytest.raises(Denied, match="isn't at"):
            api.remove_branch(branch, service.main.first)  # one that GitHub has
        assert service.real.remote.at(branch) == service.work(12)
        for _ in range(2):
            api.remove_branch(branch, service.work(12))
            assert service.real.remote.at(branch) is None


@pytest.mark.github
def test_a_page_that_was_full_is_read_on(opens: Opens):
    """GitHub answers "nothing new" for a full page also when another one follows by now."""
    with opens() as service:
        service.open()
        service.comment(EPIC, "bob", "1")
        service.comment(EPIC, "bob", "2")
        assert len(service.listen()) == 2
        service.comment(EPIC, "bob", "3")
        assert [one.what for one in service.listen()] == [Comment("bob", text) for text in "123"]


@pytest.mark.github
def test_approvals_and_requested_changes(opens: Opens):
    with opens(protected=True) as service:
        api = service.trial.api("app")
        service.open()
        needs = service.requests.needs()
        assert (needs.approvals, needs.checks, needs.up_to_date) == (1, ("check", "verify"), True)
        assert needs.methods == {"merge", "rebase"} and not needs.known  # the trial app may not read older protection
        blocked = service.merge()
        assert isinstance(blocked, Blocked) and blocked.refused
        assert "At least 1 approving review is required" in blocked.why and "required status check" in blocked.why
        service.review("REQUEST_CHANGES", "Too short", "Say more")
        assert service.news() == [
            ChangesRequested("bob", f"Too short\n\nepic-{EPIC}.txt:1: Say more"),
            Approvals(service.work(), False),
        ]
        service.review("APPROVE")
        assert service.news()[-1] == Approvals(service.work(), True)
        service.requests.renew_approvals(EPIC, "CI has fixed something")
        states = [one.state for one in api.reviews(service.number())]
        assert "APPROVED" not in states and len(states) == 2
        asked = service.ask("GET", f"/pulls/{service.number()}/requested_reviewers")["users"]
        assert {one["login"] for one in asked} == service.names
        assert service.news()[-1] == Approvals(service.work(), False)


@pytest.mark.github
def test_a_failed_job_says_why_and_runs_again(opens: Opens):
    """With your own account, since the trial app may not start a job. One that `swarmcafe login github` makes may."""
    with opens("account", {WORKFLOW: FAILS_ONCE}) as service:
        service.open()
        commit = service.work()

        def ended() -> bool:
            service.requests.look()
            return service.requests.checks(commit).state in ("passed", "failed")

        until("its CI", ended, 120)
        checks = service.requests.checks(commit)
        assert (checks.state, checks.failed) == ("failed", ("verify",))
        log = service.requests.log(commit)
        assert log.startswith("verify:\n") and "no space left on device" in log and "all is well" not in log
        api = service.trial.api("account")
        until("the end of the run", lambda: not api.goes_on(commit), 60)
        service.requests.run_again(commit)
        until("its CI", ended, 120)
        assert service.requests.checks(commit).state == "passed"
        assert service.merge() == MergedAs(service.main.at)
