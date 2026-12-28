"""Small epics of a whole swarm on the real GitHub, with scripted agents, a real CI and a real colleague."""

from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, override

import pytest

from swarm_cafe.connectors.github_api import Pull
from swarm_cafe.home import Home
from swarm_cafe.runner.service import OnGitHub, Pauses
from swarm_cafe.workflow.types import CI_AGENT
from tests.runner.conftest import containers as containers  # a fixture
from tests.support.containers import Local
from tests.support.real_github import PAGE, REPOSITORY, RealMain, SignIn, Trial, Who, until
from tests.support.swarms import CHECK, HAND_IN, SECRET, VERIFY, SwarmUnderTest, settings_for

pytestmark = pytest.mark.github

ONE = f"echo one > one\n{HAND_IN}"
MINUTES = 60
PAUSES = Pauses(first=1, longest=10, looks=lambda failed: 3, news=10)
CI = """\
name: ci
on: pull_request
permissions:
  contents: read
jobs:
  check:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
      - run: sh check.sh
  verify:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
      - run: sh verify.sh
"""
ONLY_THE_SECOND_TIME = '      - run: test "$GITHUB_RUN_ATTEMPT" != 1\n'  # as when the first machine had no space left


@dataclass
class _Swarm(SwarmUnderTest):
    main: RealMain = field(kw_only=True)
    trial: Trial = field(kw_only=True)
    who: Who = field(kw_only=True)

    @override
    def on_github(self) -> OnGitHub:
        return OnGitHub(SignIn(self.root, self.who), REPOSITORY, self.clock, page=PAGE, pauses=PAUSES)

    def pull(self, epic: int) -> Pull:
        api = self.trial.api("account")
        number = api.find(f"{self.main.prefix}epic-{epic}")
        assert number is not None
        return api.pull(number)

    def until_ci(self, epic: int, state: str) -> None:
        """Its main requires no checks. So the swarm waits another minute whether more come, and here that's now."""
        requests = self.swarm._service.requests
        self.until(lambda: (commit := requests.pushed(epic)) and requests.checks(commit).state == state)
        self.move_clock(1)

    def review(self, epic: int, event: str, text: str = "") -> str:
        """Gives back the colleague's name."""
        given = {"event": event, "body": text}
        return self.trial.ask("POST", f"/pulls/{self.pull(epic).number}/reviews", given)["user"]["login"]

    def until_done(self, *tasks: int) -> None:
        """And everything of it is put away."""
        self.until(lambda: all(self.state(task) == "done" for task in tasks) and not self.tick())

    def is_merged_once(self, epic: int) -> None:
        """What is in main is what was tested, in one commit, and the epic's branch is gone."""
        first, landed = self.main.versions
        pull = self.pull(epic)
        assert first == self.main.first and pull.merged_as == landed
        assert self.main.tree(landed) == self.main.tree(pull.commit)
        assert self.main.git.run("show", f"{landed}:one") == b"one\n"
        assert self.main.remote.at(f"{self.main.prefix}epic-{epic}") is None
        assert self.all("SELECT text FROM result WHERE kind = 'failure'") == []


type Opens = Callable[..., AbstractContextManager[_Swarm]]


@pytest.fixture
def opens(tmp_path: Path, trial: Trial, name: str, containers: Local) -> Opens:
    @contextmanager
    def opened(who: Who = "app", ci: str = CI, protected: bool = False, **settings: Any) -> Generator[_Swarm]:
        files = {"check.sh": CHECK, "verify.sh": VERIFY, ".github/workflows/ci.yml": ci}
        main = RealMain(tmp_path / "project.git", trial, name, who, files)
        if protected:
            trial.protect(main.branch)
        home = Home(tmp_path / "home", "default")
        home.create()
        where = {"main_branch": main.branch, "branch_prefix": main.prefix}
        home.config.write_text(settings_for(f"https://github.com/{REPOSITORY}", **where, **settings))
        home.save_sign_in("scripted", SECRET)
        about = {"main": main, "trial": trial, "who": who, "patience": 6 * MINUTES}
        there = _Swarm(home.root, containers, [], **about)
        there.open()
        try:
            yield there
            assert there.all("SELECT ticket, transition, assumption FROM refusal") == []
            assert not [line for line in there.says if "bug" in line], there.says
        finally:
            there.close()

    return opened


def test_it_is_merged_by_itself(opens: Opens):
    with opens() as there:
        epic = there.epic(ONE)
        there.until_ci(epic, "passed")
        there.until_done(epic)
        there.is_merged_once(epic)


def test_a_colleague_approves_it(opens: Opens):
    with opens(protected=True, approval="merge_request") as there:
        epic = there.epic(ONE)
        there.until(lambda: there.state(epic) == "blocked")
        assert there.main.at == there.main.first
        there.review(epic, "APPROVE")
        there.until_done(epic)
        there.is_merged_once(epic)


def test_a_colleague_requests_a_change(opens: Opens):
    with opens(protected=True, approval="merge_request") as there:
        epic = there.epic(ONE)
        there.until(lambda: there.state(epic) == "blocked")
        colleague = there.review(epic, "REQUEST_CHANGES", "Too short")
        finding = "SELECT what FROM finding WHERE ticket = ?"
        there.until(lambda: there.all(finding, epic) == [(f"{colleague}: Too short",)])
        there.until(lambda: there.state(epic) != "blocked")
        there.until(lambda: there.state(epic) == "blocked")
        asked = f"/pulls/{there.pull(epic).number}/requested_reviewers"
        users = until("the colleague is asked again", lambda: there.trial.ask("GET", asked)["users"])
        assert [user["login"] for user in users] == [colleague]
        there.review(epic, "APPROVE")
        there.until_done(epic)
        there.is_merged_once(epic)


def test_a_job_runs_again(opens: Opens):
    """With your own account, since the trial app may not start a job. One that `swarmcafe login github` makes may."""
    with opens("account", CI + ONLY_THE_SECOND_TIME) as there:
        epic = there.epic(ONE)
        there.script(CI_AGENT, epic, "swarm again")
        there.until_ci(epic, "failed")
        there.until_ci(epic, "passed")
        there.until_done(epic)
        there.is_merged_once(epic)
        assert there.ends(epic, CI_AGENT) == ["handed_in"] and there.core.listed_fixes(epic) == []
