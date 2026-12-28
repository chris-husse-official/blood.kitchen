"""Waiting for the project's own CI, on GitHub: what counts there, how long it takes, and what follows for the epic."""

import sqlite3
from collections.abc import Generator, Mapping
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from threading import Event
from typing import Any, Literal, cast, override

import pytest

from swarm_cafe.connectors.github import judged
from swarm_cafe.connectors.github_api import Check
from swarm_cafe.connectors.merge_requests import Checks
from swarm_cafe.core.shown import PROJECT_CI
from swarm_cafe.repo.folder import NoFolder
from swarm_cafe.repo.git import Git
from swarm_cafe.runner.desk import Shop
from swarm_cafe.runner.project_ci import wait_for_ci
from swarm_cafe.runner.service import Service
from swarm_cafe.workflow.types import CI_AGENT
from tests.repo.conftest import Project
from tests.runner.conftest import Opens
from tests.support.fake_github import FakeGitHub
from tests.support.swarms import HAND_IN, SwarmUnderTest

START = datetime(2026, 12, 28, tzinfo=UTC)
COMMIT = "c" * 40
type State = Literal["running", "passed", "failed"]


# ---- what counts, and how long it takes -----------------------------------------------------------------------------


@dataclass(eq=False)
class _Waiting(Event):
    """It's also the service. The clock only moves while somebody waits.

    `plan`: what the checks are from a minute on.
    """

    plan: Mapping[float, Mapping[str, State]]
    required: tuple[str, ...] = ()
    later: tuple[float, tuple[str, ...]] | None = None  # from this minute on, main requires these instead
    away: tuple[float, float] | None = None  # minutes in which nobody can look
    ends: float = 24 * 60  # the minute in which the swarm is stopped
    now: datetime = START
    told: list[str] = field(default_factory=list[str])
    told_at: list[float] = field(default_factory=list[float])

    def __post_init__(self) -> None:
        super().__init__()
        self._last = Checks(COMMIT, "none", (), START, START)
        self._seen: Mapping[str, State] = {}

    @property
    def minutes(self) -> float:
        return (self.now - START).total_seconds() / 60

    @override
    def wait(self, timeout: float | None = None) -> bool:
        assert timeout is not None and 0 < timeout <= 5
        self.now += timedelta(seconds=timeout)
        if self.minutes >= self.ends:
            self.set()
        return self.is_set()

    def checks(self, commit: str) -> Checks:
        assert commit == COMMIT
        if self.away is None or not self.away[0] <= self.minutes < self.away[1]:
            there = [states for minute, states in self.plan.items() if minute <= self.minutes]
            seen = there[-1] if there else {}
            found = [Check(id=str(n), name=name, state=state) for n, (name, state) in enumerate(seen.items())]
            required = self.later[1] if self.later and self.later[0] <= self.minutes else self.required
            state, failed = judged(found, required, set())
            since = self._last.since if seen == self._seen else self.now
            self._last, self._seen = Checks(COMMIT, state, failed, since, self.now, required), seen
        return self._last

    def outcome(self, *, merges: bool = True, only_there: bool = False) -> str:
        def tell(text: str) -> None:
            self.told.append(text)
            self.told_at.append(self.minutes)

        requests: Any = self
        given: dict[str, Any] = {"merges": merges, "only_there": only_there}
        return wait_for_ci(requests, COMMIT, self, lambda: self.now, tell, **given)


def test_only_required_checks_count():
    plan: dict[float, Mapping[str, State]]
    plan = {1: {"verify": "running", "lint": "failed"}, 9: {"verify": "passed", "lint": "failed"}}
    there = _Waiting(plan, ("verify",))
    assert there.outcome() == "passed" and 9 <= there.minutes < 9.1
    plan = {1: {"verify": "running", "lint": "passed"}, 9: {"verify": "failed", "lint": "passed"}}
    there = _Waiting(plan, ("verify",))
    assert there.outcome() == "failed" and 9 <= there.minutes < 9.1


def test_a_required_check_that_is_missing_keeps_it_waiting():
    lint: dict[str, State] = {"lint": "passed"}
    there = _Waiting({1: lint, 25: {**lint, "verify": "passed"}}, ("lint", "verify"))
    assert there.outcome() == "passed" and 25 <= there.minutes < 25.1
    there = _Waiting({}, ("verify",), ends=300)  # also when there is no check at all, since it can't be merged then
    assert there.outcome() == "stopped" and len(there.told) == 1


def test_without_required_checks_all_count():
    """Once none has come and none has changed for a minute, since nobody knows how many there will be."""
    lints: tuple[State, State] = ("passed", "failed")
    for lint in lints:
        one: Mapping[str, State] = {"lint": lint}
        there = _Waiting({1: one, 1.5: {**one, "verify": "running"}, 4: {**one, "verify": "passed"}})
        assert there.outcome() == lint and 5 <= there.minutes < 5.1


def test_nothing_ran_after_10_minutes():
    there = _Waiting({})
    assert there.outcome() == "nothing_ran" and 10 <= there.minutes < 10.1 and there.told == []
    there = _Waiting({9.9: {"verify": "running"}, 12: {"verify": "passed"}})
    assert there.outcome() == "passed"
    there = _Waiting({}, ("verify",))  # what is never merged doesn't need the required ones
    assert there.outcome(merges=False) == "nothing_ran" and 10 <= there.minutes < 10.1


def test_you_are_told_once_when_it_takes_long():
    there = _Waiting({1: {"verify": "running"}, 200: {"verify": "passed"}}, ("verify",))
    assert there.outcome() == "passed" and 200 <= there.minutes < 200.1
    (at,), (text,) = there.told_at, there.told
    assert 30 <= at < 30.1 and "30 minutes" in text and "goes on waiting" in text


def test_nothing_is_concluded_while_nobody_can_look():
    """GitHub may have started something meanwhile, or finished it."""
    there = _Waiting({5: {"verify": "running"}, 60: {"verify": "passed"}}, away=(2, 50))
    assert there.outcome() == "passed" and 61 <= there.minutes < 61.1
    assert len(there.told) == 1 and there.told_at[0] >= 50
    there = _Waiting({1: {"lint": "passed"}, 1.5: {"lint": "passed", "verify": "failed"}}, away=(1.2, 20))
    assert there.outcome() == "failed" and 21 <= there.minutes < 21.1


def test_main_stops_requiring_checks():
    lint: Mapping[str, State] = {"lint": "passed"}
    plans: list[dict[float, Mapping[str, State]]] = [{}, {1: lint}]
    for plan in plans:  # what is there would be enough now, but nothing says that the suite is in it
        there = _Waiting(plan, ("verify",), later=(5, ()))
        assert there.outcome(only_there=True) == "none_required" and 5 <= there.minutes < 5.1
    there = _Waiting({}, ("verify",), later=(40, ()))  # the suite has passed on the machine
    assert there.outcome() == "nothing_ran" and 40 <= there.minutes < 40.1
    there = _Waiting({1: lint}, ("verify",), later=(5, ()))
    assert there.outcome() == "passed" and 5 <= there.minutes < 5.1


def test_main_begins_to_require_a_check():
    there = _Waiting({20: {"verify": "passed"}}, later=(5, ("verify",)))
    assert there.outcome() == "passed" and 20 <= there.minutes < 20.1
    lint: Mapping[str, State] = {"lint": "passed"}
    there = _Waiting({1: lint, 20: {**lint, "verify": "failed"}}, later=(1.5, ("verify",)))
    assert there.outcome() == "failed" and 20 <= there.minutes < 20.1


def test_it_ends_with_the_swarm():
    there = _Waiting({1: {"verify": "running"}}, ends=5)
    assert there.outcome() == "stopped" and there.minutes < 5.1


# ---- an epic --------------------------------------------------------------------------------------------------------

ONE = f"echo one > one\n{HAND_IN}"
# it passes on the machine, and fails there
RED_THERE = f"echo one > one; echo no > only-there\n{HAND_IN}"
FIXES = "rm only-there\nswarm hand-in --fix 'Removed what fails there'"
ONLY_THERE = {"check": {"command": "sh check.sh"}, "verify": {"command": "sh verify.sh", "where": "project"}}


@pytest.fixture
def github(project: Project) -> Generator[FakeGitHub]:
    """Its CI fails when the file `only-there` is there, or what the whole suite fails on."""
    with FakeGitHub(Git(project.path / ".git")) as fake:

        def ci(commit: str) -> None:
            there = {"only-there", "broken"} & set(files(project, commit))
            log = "".join(f"line {n}\n" for n in range(500)) + f"{', '.join(there)} is there"
            fake.check("verify", commit, "failure" if there else "success", log)

        fake.required_checks, fake.ci = ("verify",), ci
        yield fake


@pytest.fixture
def there(opens: Opens, github: FakeGitHub) -> Generator[SwarmUnderTest]:
    with opens(on_github=github) as swarm:
        yield swarm


@pytest.fixture
def only_there(opens: Opens, github: FakeGitHub) -> Generator[SwarmUnderTest]:
    """Verify only runs in the project's CI."""
    with opens(on_github=github, gates=ONLY_THERE) as swarm:
        yield swarm


def files(project: Project, commit: str) -> list[str]:
    return project.git("ls-tree", "-r", "--name-only", commit).split()


def until_done(there: SwarmUnderTest, *epics: int) -> None:
    there.until(lambda: all(there.state(epic) == "done" for epic in epics) and not there.tick())


def results(there: SwarmUnderTest, ticket: int) -> list[Any]:
    return there.all("SELECT ok, tested FROM result WHERE ticket = ? AND kind = 'ci' ORDER BY id", ticket)


def failures(there: SwarmUnderTest) -> list[Any]:
    return there.all("SELECT ticket, text FROM result WHERE kind = 'failure'")


def reruns(github: FakeGitHub) -> int:
    return sum(one.path.endswith("/rerun-failed-jobs") for one in github.asked)


@pytest.mark.rule("R7.3-1", "R8.5-1")
def test_both_have_to_pass(there: SwarmUnderTest, github: FakeGitHub):
    checks: list[int] = []
    github.ci = lambda commit: checks.append(github.check("verify", commit, None))
    before: list[Any] = []

    def at(point: str) -> None:
        if point == "pushed":  # in the thread of the epic, so it can't ask the swarm
            with closing(sqlite3.connect(there.home.database)) as con:
                before.extend(con.execute("SELECT ok FROM gate_run WHERE ticket = ? AND gate = 'verify'", (epic,)))

    epic = there.epic(ONE)
    there.at = at
    there.until(lambda: checks)
    assert before == [(1,)]  # it had passed on the machine
    tree = there.git("rev-parse", f"{next(iter(github.requests.values())).head}^{{tree}}")
    passed = "SELECT DISTINCT gate FROM gate_run WHERE ok = 1 AND tree = ? ORDER BY gate"
    assert there.all(passed, tree) == [("check",), ("verify",)]
    for _ in range(10):
        there.tick()
    assert there.state(epic) == "ci" and results(there, epic) == []
    github.ends(checks[0], "success")
    until_done(there, epic)
    assert results(there, epic) == [(1, "machine")] and failures(there) == []


def test_red_there_starts_the_ci_agent(there: SwarmUnderTest, github: FakeGitHub, project: Project):
    epic = there.epic(RED_THERE)
    there.script(CI_AGENT, epic, FIXES)
    until_done(there, epic)
    (asked,) = there.requests(epic, role=CI_AGENT)
    assert "the project's own CI" in asked and "verify:" in asked and "only-there is there" in asked
    assert "line 499" in asked and "line 200\n" not in asked and "use `swarm again`" in asked
    assert there.gates(epic, "verify") == [1, 1] and there.ends(epic, CI_AGENT) == ["handed_in"]
    assert results(there, epic) == [(1, "machine")] and failures(there) == []
    assert there.core.listed_fixes(epic) == ["Removed what fails there"]
    (request,) = github.requests.values()
    assert request.merged_as is not None and "only-there" not in files(project, "main")
    assert github.checks(request.head) == {"verify": "success"}


def test_the_ci_agent_runs_the_job_again(there: SwarmUnderTest, github: FakeGitHub):
    """It wasn't the epic's fault, so nothing is fixed."""
    github.ci = lambda commit: github.check("verify", commit, "failure", "no space left on device")
    epic = there.epic(ONE)
    there.script(CI_AGENT, epic, "swarm hand-in\nswarm again\nnext run\nswarm again")
    there.until(lambda: reruns(github) == 1 and there.ends(epic, CI_AGENT) == ["handed_in"])
    (request,) = github.requests.values()

    def ends(how: str) -> None:
        (running,) = [one["id"] for one in github._checks if one["conclusion"] is None]  # pyright: ignore[reportPrivateUsage]
        github.ends(running, how)

    ends("failure")
    there.until(lambda: reruns(github) == 2)
    ends("success")
    until_done(there, epic)
    assert "`swarm again`" in there.heard(epic, 0, CI_AGENT) and there.ends(epic, CI_AGENT) == ["handed_in"] * 2
    assert results(there, epic) == [(1, "machine")] and there.gates(epic, "verify") == [1]
    assert there.core.listed_fixes(epic) == [] and failures(there) == [] and len(github.requests) == 1
    assert request.merged_as is not None


def test_a_job_that_still_has_others_beside_it_runs_again_later(there: SwarmUnderTest, github: FakeGitHub):
    """GitHub refuses it until then. The agent has ended long ago."""
    beside: list[int] = []

    def ci(commit: str) -> None:
        failed = github.check("verify", commit, "failure", "no space left on device")
        beside.append(github.check("docs", commit, None, beside=failed))

    github.ci = ci
    epic = there.epic(ONE)
    there.script(CI_AGENT, epic, "swarm again")
    there.until(lambda: there.ends(epic, CI_AGENT) == ["handed_in"])
    for _ in range(20):
        there.tick()
    (request,) = github.requests.values()
    assert reruns(github) == 0 and set(github.checks(request.head).values()) == {"failure", None}
    there.close()  # the wish isn't forgotten
    there.restart()
    github.ends(beside[0], "success")
    there.until(lambda: list(github.checks(request.head).values()).count(None) == 1)
    (running,) = [one["id"] for one in github._checks if one["conclusion"] is None]  # pyright: ignore[reportPrivateUsage]
    github.ends(running, "success")
    until_done(there, epic)
    assert there.ends(epic, CI_AGENT) == ["handed_in"] and failures(there) == []


def test_nothing_can_run_again(there: SwarmUnderTest, github: FakeGitHub):
    """The check isn't one of GitHub's own jobs, so the agent has to do something else about it."""
    github.ci = lambda commit: github.check("verify", commit, "failure", own=False)
    epic = there.epic(ONE)
    problem = '{"problems": [{"what": "It fails", "tests": ["t"], "place": "one", "fix": "Look", "check": "A test"}]}'
    lines = f'swarm again\nprintf %s \'{problem}\' > "$HOME/p.json"\nswarm problems "$HOME/p.json"'
    there.script(CI_AGENT, epic, lines)
    there.until(lambda: results(there, epic))
    assert "no failed job of this commit that can run again" in there.heard(epic, role=CI_AGENT)
    assert results(there, epic) == [(0, "machine")]


def test_after_three_failures_only_problems_are_left(there: SwarmUnderTest, github: FakeGitHub):
    epic = there.epic(RED_THERE)
    tries = [f"echo {n} > try-{n}\nswarm hand-in --fix 'Try {n}'" for n in range(1, 5)]
    there.script(CI_AGENT, epic, "\nnext run\n".join([*tries[:3], f"{tries[3]}\nswarm again\n{HOLDS}"]))
    there.until(lambda: len(there.ends(epic, CI_AGENT)) == 4)
    there.until(lambda: there.heard(epic, role=CI_AGENT).count("Hand in what is left with `swarm problems`") == 2)
    assert there.ends(epic, CI_AGENT)[:3] == ["handed_in"] * 3 and there.gates(epic, "verify") == [1] * 4
    there.let_go()


HOLDS = 'while [ ! -e "$SCRIPTED/go" ]; do sleep 0.02; done'


def test_with_where_project_only_check_runs_here(only_there: SwarmUnderTest, github: FakeGitHub):
    there = only_there
    epic = there.epic(f"echo one > one; echo no > broken\n{HAND_IN}")
    hand_in = "swarm hand-in --fix 'Removed it'"
    lines = f"swarm verify\nrm broken\n{hand_in}\nswarm run 'sh verify.sh'\n{hand_in}"
    there.script(CI_AGENT, epic, lines)
    until_done(there, epic)
    assert there.all("SELECT DISTINCT gate FROM gate_run") == [("check",), (PROJECT_CI,)]
    assert there.gates(epic, "verify") == [] and results(there, epic) == [(1, "project")]
    said = there.heard(epic, role=CI_AGENT).split("$ swarm ")
    assert "That isn't for this request: verify. Here you have the commands " in said[1]
    assert "swarm run" in said[2] and there.ends(epic, CI_AGENT) == ["handed_in"]
    (request,) = github.requests.values()
    assert request.merged_as is not None and there.core.listed_fixes(epic) == ["Removed it"]


def test_each_fix_needs_a_test_that_passed_here(only_there: SwarmUnderTest, github: FakeGitHub):
    """Also after check failed on the fix before it, since the project's CI is what this work began with."""
    there = only_there
    epic = there.epic(f"echo one > one; echo no > broken\n{HAND_IN}")
    test, second = "swarm run 'sh verify.sh'", "swarm hand-in --fix 'Removed both'"
    first = f"rm broken; echo l > left; echo r > right\n{test}\nswarm hand-in --fix 'Removed it'"
    there.script(CI_AGENT, epic, f"{first}\nrm left right\n{second}\n{test}\n{second}")
    until_done(there, epic)
    said = there.heard(epic, role=CI_AGENT).split("$ swarm ")
    assert "it still fails" in said[2] and "left and right are there" in said[2]
    assert "no test has passed on the files as they are now" in said[3]
    assert there.ends(epic, CI_AGENT) == ["handed_in"] and there.gates(epic, "verify") == []
    assert there.core.listed_fixes(epic) == ["Removed it", "Removed both"] and failures(there) == []


def test_where_github_requires_no_check_the_suite_runs_here(only_there: SwarmUnderTest, github: FakeGitHub):
    """Main stopped requiring them after the start, so nothing guarantees that verify runs there."""
    github.required_checks = ()
    epic = only_there.epic(ONE)
    only_there.until(lambda: github.requests)
    assert only_there.gates(epic, "verify") == [1]
    only_there.until(lambda: only_there.move_clock(1) or only_there.state(epic) == "done")
    assert failures(only_there) == []


@pytest.mark.parametrize("others", ["passed", "none"])
def test_main_stops_requiring_checks_during_the_wait(only_there: SwarmUnderTest, github: FakeGitHub, others: str):
    """Verify never ran there, so it runs here. What did run there doesn't say anything about it."""
    there = only_there
    github.ci = lambda commit: github.check("lint", commit, "success") if others == "passed" else None
    epic = there.epic(ONE)
    there.until(lambda: github.requests)
    for _ in range(20):
        there.tick()
    assert there.state(epic) == "ci" and there.gates(epic, "verify") == []
    github.required_checks = ()
    there.until(lambda: there.gates(epic, "verify") == [1])
    there.until(lambda: there.move_clock(1) or there.state(epic) == "done")
    assert results(there, epic) == [(1, "machine")] and failures(there) == [] and len(github.requests) == 1


def test_main_begins_to_require_a_check_during_the_wait(there: SwarmUnderTest, github: FakeGitHub):
    """Without it, GitHub wouldn't merge the epic."""
    github.required_checks, github.ci = (), lambda commit: None
    epic = there.epic(ONE)
    there.until(lambda: github.requests)
    for _ in range(10):
        there.tick()
    github.required_checks = ("verify",)
    (request,) = github.requests.values()
    asked = len(github.asked)
    there.until(lambda: len(github.asked) > asked + 20)
    there.move_clock(11)
    for _ in range(20):
        there.tick()
    assert there.state(epic) == "ci" and results(there, epic) == []
    github.check("verify", request.head, "success")
    until_done(there, epic)
    assert results(there, epic) == [(1, "machine")] and failures(there) == []


def test_only_a_pass_that_was_heard_counts(
    only_there: SwarmUnderTest, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
):
    def passed(*_: object, **__: object) -> str:
        return "passed"

    monkeypatch.setattr("swarm_cafe.runner.project_ci.wait_for_ci", passed)
    there, github.ci = only_there, lambda commit: None
    epic = there.epic(ONE)
    there.until(lambda: failures(there))
    assert "nobody has seen the project's CI pass on this commit" in failures(there)[0][1]
    assert results(there, epic) == [] and there.state(epic) == "ci"


def test_main_stops_requiring_checks_while_it_waits(only_there: SwarmUnderTest, github: FakeGitHub):
    """And the swarm is restarted meanwhile. It finds out, and the project's CI still has to pass."""
    there = only_there
    checks: list[int] = []
    github.ci = lambda commit: checks.append(github.check("verify", commit, None))
    epic = there.epic(ONE)
    there.until(lambda: checks)
    there.close()
    github.required_checks = ()
    there.restart()
    there.until(lambda: there.gates(epic, "verify") == [1])
    for _ in range(20):
        there.tick()
    assert there.state(epic) == "ci" and results(there, epic) == []
    github.ends(checks[0], "success")
    there.until(lambda: there.move_clock(1) or there.state(epic) == "done")
    assert results(there, epic) == [(1, "machine")] and failures(there) == [] and len(checks) == 1


def test_main_stops_requiring_checks_and_nothing_ran(only_there: SwarmUnderTest, github: FakeGitHub):
    """The pass on the machine is only enough once no check has started for 10 minutes, and the epic says so."""
    there, github.ci = only_there, lambda commit: None
    epic = there.epic(ONE)
    there.until(lambda: github.requests)
    there.close()
    github.required_checks = ()
    there.restart()
    there.until(lambda: there.gates(epic, "verify") == [1])
    for _ in range(20):
        there.tick()
    assert there.state(epic) == "ci" and results(there, epic) == []
    there.move_clock(11)
    until_done(there, epic)
    said = [text for _, text in there.said(f"#{epic}") if "no check" in text.lower()]
    assert len(said) == 1 and "on your machine" in said[0]
    assert results(there, epic) == [(1, "machine")] and failures(there) == []


def test_nothing_ran_there(there: SwarmUnderTest, github: FakeGitHub):
    github.required_checks, github.ci = (), lambda commit: None
    epic = there.epic(ONE)
    there.until(lambda: github.requests)
    for _ in range(10):
        there.tick()
    assert there.state(epic) == "ci"
    there.move_clock(11)
    until_done(there, epic)
    said = [text for _, text in there.said(f"#{epic}") if "no check" in text.lower()]
    assert len(said) == 1 and "on your machine" in said[0] and results(there, epic) == [(1, "machine")]
    assert there.says.count(f"for you: #{epic}: {said[0]}") == 1


def test_the_terminal_says_it_once_also_when_the_work_starts_again():
    class Desk:
        def ask(self, call: object) -> None:
            pass

    says, nobody = list[str](), cast(Any, None)
    service = Service(NoFolder(), nobody, lambda: None)
    shop = Shop(
        cast(Any, Desk()), nobody, nobody, nobody, nobody, nobody, nobody, nobody, service,
        lambda: START, says.append, lambda point: None,
    )  # fmt: skip
    for _ in range(2):
        shop.tell(3, "slow-ci-1", "It takes long.")
    assert says == ["for you: #3: It takes long."]


def test_skipped_and_neutral_checks_have_passed(there: SwarmUnderTest, github: FakeGitHub):
    github.required_checks = ("verify", "docs")

    def ci(commit: str) -> None:
        github.check("verify", commit, "neutral")
        github.check("docs", commit, "skipped")

    github.ci = ci
    epic = there.epic(ONE)
    until_done(there, epic)
    assert there.ends(epic, CI_AGENT) == [] and results(there, epic) == [(1, "machine")]


def test_it_takes_long(there: SwarmUnderTest, github: FakeGitHub):
    """You're told once, also over a restart."""
    checks: list[int] = []
    github.ci = lambda commit: checks.append(github.check("verify", commit, None))
    epic = there.epic(ONE)
    there.until(lambda: checks)

    def told() -> list[str]:
        return [text for _, text in there.said(f"#{epic}") if "30 minutes" in text]

    for _ in range(2):
        for _ in range(10):
            there.tick()
        there.move_clock(31)
        there.until(told)
        there.close()
        there.restart()
    there.move_clock(31)
    for _ in range(10):
        there.tick()
    assert len(told()) == 1 and there.state(epic) == "ci"
    github.ends(checks[0], "success")
    until_done(there, epic)


def test_waiting_needs_no_slot(there: SwarmUnderTest, github: FakeGitHub):
    """Nor CI's worktree: the task of another epic is tested meanwhile."""
    checks: list[int] = []
    github.ci = lambda commit: checks.append(github.check("verify", commit, None))
    epic = there.epic(ONE)
    there.until(lambda: checks)
    second = there.epic(f"echo two > two\n{TAGGED}")
    (task,) = there.tasks(second)
    there.until_done(task)
    assert there.gates(task, "verify") == [1] and there.state(epic) == "ci"
    github.ci = lambda commit: github.check("verify", commit, "success")
    github.ends(checks[0], "success")
    until_done(there, epic, second)


def test_main_moves_while_it_waits(there: SwarmUnderTest, github: FakeGitHub):
    """What is tested there can't be merged any more, so nobody waits for its end."""
    checks: list[int] = []
    github.ci = lambda commit: checks.append(github.check("verify", commit, None))
    epic = there.epic(ONE)
    there.until(lambda: checks)
    github.push("bob", "main", {"yours.txt": "yours\n"})
    second = there.epic()  # it begins on the latest main, so the swarm hears of it
    there.until(lambda: len(checks) == 2)
    assert "yours.txt" in there.files(f"swarm/epic-{epic}") and there.state(second) != "done"
    github.ci = lambda commit: github.check("verify", commit, "success")
    github.ends(checks[1], "success")
    until_done(there, epic, second)
    assert failures(there) == [] and there.gates(epic, "verify") == [1, 1]


def test_a_folder_waits_for_no_ci(opens: Opens, monkeypatch: pytest.MonkeyPatch):
    def never(*_: object, **__: object) -> str:
        raise AssertionError("there is no CI to wait for")

    monkeypatch.setattr("swarm_cafe.runner.project_ci.wait_for_ci", never)
    with opens() as there:
        epic = there.epic(ONE)
        until_done(there, epic)
        assert results(there, epic) == [(1, "machine")] and there.gates(epic, "verify") == [1]


def test_check_fails_with_the_main_that_ci_brings_in(there: SwarmUnderTest, github: FakeGitHub, project: Project):
    """It runs again in CI, and nothing is pushed before it passes."""
    pushed: list[str] = []

    def at(point: str) -> None:
        if point == "epic work taken" and there.state(epic) == "ci" and not pushed:
            pushed.append(github.push("bob", "main", {"right": "right\n"}))

    epic = there.epic(f"echo left > left\n{HAND_IN}")
    there.script(CI_AGENT, epic, "rm left\nswarm hand-in --fix 'Removed left'")
    there.at = at
    until_done(there, epic)
    (asked,) = there.requests(epic, role=CI_AGENT)
    assert "check failed on it" in asked and "left and right are there" in asked and "use `swarm again`" not in asked
    assert there.gates(epic, "verify") == [1] and {"left", "right"} & set(files(project, "main")) == {"right"}
    assert failures(there) == [] and len(github.requests) == 1


@pytest.mark.rule("R8.5-2")
def test_only_your_settings_say_where_the_suite_runs(there: SwarmUnderTest, github: FakeGitHub):
    """An agent can change every file of the project, and none of it is read as settings."""
    before, wants = there.home.config.read_text(), "gates: {verify: {command: sh verify.sh, where: project}}"
    epic = there.epic(f"mkdir .swarm; echo '{wants}' | tee {there.home.config.name} > .swarm/config.yaml\n{HAND_IN}")
    until_done(there, epic)
    assert there.gates(epic, "verify") == [1] and results(there, epic) == [(1, "machine")]
    assert there.home.config.read_text() == before


@pytest.mark.parametrize("point", ["the project's CI has ended", "epic is open"])
def test_killed_while_it_waits(there: SwarmUnderTest, github: FakeGitHub, point: str):
    epic = there.epic(ONE)
    there.kill(point)
    there.restart()
    until_done(there, epic)
    assert results(there, epic) == [(1, "machine")] and there.gates(epic, "verify") == [1]
    assert failures(there) == [] and len(github.requests) == 1


# ---- a task that asks for CI ----------------------------------------------------------------------------------------

TAGGED = f"{HAND_IN} --require-ci"


def drafts(github: FakeGitHub) -> list[Any]:
    return [request for request in github.requests.values() if request.draft]


def is_gone(github: FakeGitHub) -> bool:
    return all(not one.open and github.at(one.branch) is None for one in drafts(github))


@pytest.mark.rule("R6.5-2")
def test_a_task_runs_there_as_a_draft(only_there: SwarmUnderTest, github: FakeGitHub):
    there = only_there
    epic = there.epic(f"echo two > two; echo no > broken\n{TAGGED}\nnext run\nrm broken\n{HAND_IN}")
    github.push("bob", "main", {"yours.txt": "yours\n"})
    (task,) = there.tasks(epic)
    there.until_done(task)
    there.until(lambda: is_gone(github))
    (draft,) = drafts(github)
    assert draft.title.startswith("Not for merging: ") and draft.branch == f"swarm/ci-{task}"
    assert draft.merged_as is None
    assert {"two", "yours.txt"} <= set(there.files(draft.head))
    assert draft.head != there.commit_of(task) and "yours.txt" not in there.files(there.commit_of(task))
    assert results(there, task) == [(0, "project"), (1, "project")] and there.gates(task, "verify") == []
    assert there.one("SELECT sha FROM result WHERE ticket = ? AND kind = 'ci' AND ok", task) == there.commit_of(task)
    assert "broken is there" in there.requests(task)[0] and there.ends(task, CI_AGENT) == []
    until_done(there, epic)
    assert failures(there) == [] and is_gone(github)


def test_a_draft_that_conflicts_with_main_runs_here(only_there: SwarmUnderTest, github: FakeGitHub):
    there = only_there
    epic = there.epic(f"echo two > two\n{TAGGED}")
    github.push("bob", "main", {"two": "bobs\n"})
    (task,) = there.tasks(epic)
    there.until_done(task)
    assert drafts(github) == [] and there.gates(task, "verify") == [1] and results(there, task) == [(1, "machine")]
    (said,) = [text for _, text in there.said(f"#{task}") if "on your machine" in text]
    assert "conflict" in said and "two" in said


def test_a_draft_without_checks_runs_here(only_there: SwarmUnderTest, github: FakeGitHub):
    there, github.ci = only_there, lambda commit: None
    epic = there.epic(f"echo two > two\n{TAGGED}")
    (task,) = there.tasks(epic)
    there.until(lambda: drafts(github))
    for _ in range(10):
        there.tick()
    there.move_clock(11)
    there.until_done(task)
    there.until(lambda: is_gone(github))
    assert there.gates(task, "verify") == [1] and results(there, task) == [(1, "machine")]
    assert len([text for _, text in there.said(f"#{task}") if "on your machine" in text]) == 1


def test_a_draft_runs_here_once_main_requires_no_checks(only_there: SwarmUnderTest, github: FakeGitHub):
    there, github.ci = only_there, lambda commit: github.check("lint", commit, "success")
    epic = there.epic(f"echo two > two\n{TAGGED}")
    (task,) = there.tasks(epic)
    there.until(lambda: drafts(github))
    github.required_checks = ()
    there.until(lambda: results(there, task))
    there.until(lambda: is_gone(github))
    assert there.gates(task, "verify") == [1] and results(there, task) == [(1, "machine")]
    (said,) = [text for _, text in there.said(f"#{task}") if "on your machine" in text]
    assert "requires no checks" in said


def test_a_cancelled_task_leaves_no_draft(only_there: SwarmUnderTest, github: FakeGitHub):
    there = only_there
    github.ci = lambda commit: github.check("verify", commit, None)
    epic = there.epic(f"echo two > two\n{TAGGED}")
    there.until(lambda: drafts(github))
    there.cancel(epic)
    there.until(lambda: there.state(epic) == "cancelled" and not there.tick())
    assert is_gone(github) and len(drafts(github)) == 1


def test_a_killed_swarm_leaves_no_draft(only_there: SwarmUnderTest, github: FakeGitHub):
    """It was cancelled and killed before the draft was gone."""
    there = only_there
    github.ci = lambda commit: github.check("verify", commit, None)
    epic = there.epic(f"echo two > two\n{TAGGED}")
    there.until(lambda: drafts(github))
    github.away = True
    there.cancel(epic)
    for _ in range(10):
        there.tick()
    there.close()
    github.away = False
    there.restart()
    there.until(lambda: is_gone(github) and not there.tick())


@pytest.mark.parametrize("point", ["pushed", "draft is open"])
def test_a_killed_swarm_goes_on_with_its_draft(only_there: SwarmUnderTest, github: FakeGitHub, point: str):
    there = only_there
    epic = there.epic(f"echo two > two\n{TAGGED}")
    (task,) = there.tasks(epic)
    there.kill(point)
    there.restart()
    until_done(there, epic)
    assert results(there, task) == [(1, "project")] and len(drafts(github)) == 1 and is_gone(github)
    (draft,) = drafts(github)
    assert list(github.checks(draft.head)) == ["verify"]


def test_comments_on_a_draft_dont_count(only_there: SwarmUnderTest, github: FakeGitHub):
    there = only_there
    checks: list[int] = []
    github.ci = lambda commit: checks.append(github.check("verify", commit, None))
    epic = there.epic(f"echo two > two\n{TAGGED}")
    (task,) = there.tasks(epic)
    there.until(lambda: checks)
    bob, (draft,) = github.person("bob"), drafts(github)
    github.comment(bob, draft.number, "Use three instead")
    github.review(bob, draft.number, "CHANGES_REQUESTED", "Not like this")
    asked = len(github.asked)
    there.until(lambda: len(github.asked) > asked + 20)
    assert there.state(task) == "ci" and there.all("SELECT 1 FROM change_request") == []
    assert not [text for _, text in there.said(f"#{task}") if "three" in text or "Not like this" in text]
    github.ci = lambda commit: github.check("verify", commit, "success")
    github.ends(checks[0], "success")
    until_done(there, epic)
