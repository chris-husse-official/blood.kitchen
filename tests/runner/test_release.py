"""The release of an epic that changes several repositories: they are merged one after the other."""

import re
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.connectors.merge_requests import Blocked
from swarm_cafe.home import Home, write_whole
from swarm_cafe.repo.git import Git
from swarm_cafe.runner import release as looking
from swarm_cafe.settings import SCRIPTS
from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD
from tests.repo.conftest import Project
from tests.runner.conftest import each_kill
from tests.support.containers import Local
from tests.support.fake_github import MOVED, NOT_ALLOWED, VIOLATED, FakeGitHub, Request
from tests.support.swarms import (
    HAND_IN,
    SECRET,
    SwarmUnderTest,
    configure,
    gives,
    plan,
    running,
    says,
)

BOTH = ("api", "web")
ABOUT_PROTECTED = "https://docs.github.com/articles/about-protected-branches/"
APPROVAL = "At least 1 approving review is required by reviewers with write access."
COMPLETES = "echo two > web/two\nswarm hand-in --message 'Complete it'"  # in a release, no task covers a rule
type Release = Callable[..., AbstractContextManager[SwarmUnderTest]]


@pytest.fixture
def projects(tmp_path: Path) -> dict[str, Project]:
    return {name: Project(tmp_path / name) for name in BOTH}


@pytest.fixture
def github(projects: dict[str, Project]) -> Generator[dict[str, FakeGitHub]]:
    """Both are there. Bob and Carol may write to them."""
    with FakeGitHub(Git(projects["api"].path / ".git"), "acme/api") as api:
        there = {"api": api, "web": api.also(Git(projects["web"].path / ".git"), "acme/web")}
        for one in there.values():
            one.required_checks = ("verify",)
            one.ci = lambda commit, one=one: one.check("verify", commit, "success")
            one.person("bob")
            one.person("carol")
        yield there


@pytest.fixture
def release(tmp_path: Path, projects: dict[str, Project], github: dict[str, FakeGitHub], containers: Local) -> Release:
    @contextmanager
    def opened(
        on_github: Sequence[str] = BOTH,
        check: str = "echo checking\n",
        verify: str = "echo all of it\n",
        needs: Mapping[str, Sequence[str]] | None = None,
        **others: Any,
    ) -> Generator[SwarmUnderTest]:
        home = Home(tmp_path / "home", "default")
        where = {
            name: f"https://github.com/acme/{name}" if name in on_github else projects[name].address for name in BOTH
        }
        there: list[dict[str, Any]] = [{"name": name, "address": address} for name, address in where.items()]
        if needs is not None:  # they're given in its order
            there = [{"name": name, "address": where[name], "needs": list(needs[name])} for name in needs]
        given: dict[str, Any] = {"protected": []} | others
        settings = configure(home, where["api"], repositories=there, **given).settings
        for name, script in zip(SCRIPTS, (check, verify), strict=True):
            write_whole(settings / "gates" / name, script, 0o755)
        for provider in ("scripted", "other"):
            home.save_sign_in(provider, SECRET)
        home.save_sign_in("github", '{"way": "account"}')
        with running(SwarmUnderTest(home.root, containers, [], github=github["api"].url)) as swarm:
            yield swarm

    return opened


@pytest.fixture
def there(release: Release) -> Generator[SwarmUnderTest]:
    with release() as swarm:
        yield swarm


def writes(repository: str, file: str = "one") -> str:
    return f"echo {file} > {repository}/{file}\n{HAND_IN}"


def an_epic(there: SwarmUnderTest, *release: dict[str, Any], text: str = "What it's for") -> int:
    """It changes both. `release`: what the dev lead plans for it, in its review."""
    if release:
        tasks = [{"text": "", **task} for task in release]
        plans = f'{gives("plan.json", {"tasks": tasks})}\nswarm plan "$HOME/plan.json"\nswarm review --text Fine'
        text += f"\n\n```script {DEV_LEAD}\n{plans}\n```"
    return there.epic(writes("api"), writes("web"), chained=True, repositories=BOTH, text=text)


def merge(repository: str, *after: int) -> dict[str, Any]:
    return {"title": f"Merge {repository}", "kind": "merge", "repository": repository, "after": after}


def wait(command: str | None, *after: int) -> dict[str, Any]:
    there = {"title": "Wait for it", "kind": "wait", "text": "It has to be there", "after": after}
    return there if command is None else {**there, "command": command}


def change(script: str, *after: int) -> dict[str, Any]:
    there = {"title": "Complete it", "kind": "change", "repository": "web", "after": after}
    return {**there, "text": plan(script)}


def until_done(there: SwarmUnderTest, *epics: int) -> None:
    there.until(lambda: all(there.state(epic) == "done" for epic in epics) and not there.tick())


def landed(project: Project) -> list[str]:
    """What the swarm merged there, the first one first."""
    return project.git("log", "--reverse", "--first-parent", "--format=%s", "v1..main").splitlines()


def request_of(github: FakeGitHub, epic: int) -> Request:
    (found,) = [one for one in github.requests.values() if one.branch == f"swarm/epic-{epic}"]
    return found


def some_turns(there: SwarmUnderTest, github: dict[str, FakeGitHub]) -> None:
    """Every pull request is looked at a few times from now on, and the swarm has had time to act on it."""

    def looks() -> int:
        return sum("/reviews" in one.path for one in github["api"].asked + github["web"].asked)

    before = looks()
    there.until(lambda: looks() > before + 4)
    for _ in range(5):
        there.tick()


def runs_again(there: SwarmUnderTest, github: FakeGitHub) -> None:
    """Until its failed CI runs once more. Then that passes."""
    before = len([one for one in github.asked if "rerun" in one.path])
    there.until(lambda: len([one for one in github.asked if "rerun" in one.path]) > before)
    for one in [one for one in github._checks if one["conclusion"] is None]:  # pyright: ignore[reportPrivateUsage]
        github.ends(one["id"], "success")


def runs_of(github: FakeGitHub) -> int:
    return len(github._runs)  # pyright: ignore[reportPrivateUsage]


def of_kind(there: SwarmUnderTest, epic: int, kind: str) -> list[int]:
    query = """SELECT t.id FROM ticket t JOIN current_place p ON p.task = t.id
      WHERE t.epic = ? AND p.kind = ? ORDER BY t.id"""
    return [row[0] for row in there.all(query, epic, kind)]


def failures(there: SwarmUnderTest) -> list[Any]:
    return there.all("SELECT ticket, text FROM result WHERE kind = 'failure'")


# ---- one after the other --------------------------------------------------------------------------------------------


@pytest.mark.rule("R7.4-1", "R7.4-10", "R7.4-11")
@pytest.mark.parametrize("on_github", [BOTH, ("api",), ("web",), ()], ids=["both", "api", "web", "none"])
def test_both_are_merged(release: Release, projects: dict[str, Project], on_github: tuple[str, ...]):
    with release(on_github) as there:
        epic = an_epic(there)
        until_done(there, epic)
        for name, project in projects.items():
            assert landed(project) == ["An epic"] and project.git("show", "main:one") == "one", name
        assert there.gates(epic, "verify") == [1] and failures(there) == []
        merged = there.all("SELECT repository FROM repository_merged ORDER BY id")
        assert merged == [("api",), ("web",)] and "main-moved" not in there.moves(epic)
        for name, repo in ((one.name, one.central.git.repo) for one in there.worktrees.each.values()):
            assert Git(repo).run("for-each-ref", "refs/heads", "refs/swarm") == b"", name


@pytest.mark.rule("R9.4-4")
def test_an_epic_that_changes_the_gates_is_released(there: SwarmUnderTest, projects: dict[str, Project]):
    """The settings get the new check right after the first repository, and nothing of it gets into any of them."""
    stricter = f"echo 'test -e web/one || exit 1' >> gates/check\n{HAND_IN}"
    where = [*BOTH, "gates"]
    epic = there.epic(writes("api"), writes("web"), stricter, chained=True, repositories=where)
    until_done(there, epic)
    merged = there.all("SELECT repository FROM repository_merged ORDER BY id")
    assert merged == [("api",), ("gates",), ("web",)] and failures(there) == []
    settings = there.home.of.settings
    assert (there.home.settings / "gates" / "check").read_text().endswith("test -e web/one || exit 1\n")
    git = Git(settings / ".git")
    assert git.run("show", "HEAD:shop/gates/check").decode().endswith("test -e web/one || exit 1\n")
    assert git.run("status", "--porcelain", inside=settings) == b""
    for project in projects.values():
        assert landed(project) == ["An epic"] and "gates" not in project.git("ls-tree", "--name-only", "main")


@pytest.mark.rule("R7.4-12")
@pytest.mark.parametrize("on_github", [BOTH, ("api",)], ids=["both", "web is elsewhere"])
def test_the_plan_of_the_spec(
    release: Release, projects: dict[str, Project], tmp_path: Path, on_github: tuple[str, ...]
):
    """`api` is merged, a wait looks for what comes of that until it's there, `web` is completed with it, and merged."""
    tries = tmp_path / "tries"
    command = f"echo try >> {tries}; test $(wc -l < {tries}) -ge 3"

    def tried() -> int:
        return len(tries.read_text().splitlines()) if tries.exists() else 0

    with release(on_github) as there:
        done = change(COMPLETES, 1)
        epic = an_epic(there, merge("api"), wait(command, 0), done, merge("web", 2))
        for number in (1, 2):
            there.until(lambda number=number: tried() == number and not there.tick())
            assert there.state(epic) == "release" and landed(projects["api"]) == ["An epic"]
            assert landed(projects["web"]) == []
            there.move_clock(4)
            assert not there.tick() and tried() == number  # it isn't looked for all the time
            there.move_clock(1)
        until_done(there, epic)
        (task,) = of_kind(there, epic, "change")
        assert tried() == 3 and {"code-approved", "qa-approved"} <= set(there.moves(task))
        assert landed(projects["web"]) == ["An epic"] and landed(projects["api"]) == ["An epic"]
        assert [projects["web"].git("show", f"main:{name}") for name in ("one", "two")] == ["one", "two"]
        assert there.gates(epic, "verify") == [1, 1] and failures(there) == []


@pytest.mark.rule("R7.4-12")
def test_you_say_that_a_wait_is_over(there: SwarmUnderTest, projects: dict[str, Project]):
    """It has no command, so nobody else can know it."""
    epic = an_epic(there, merge("api"), wait(None, 0), merge("web", 1))
    (task,) = _until_it_waits(there, epic)
    assert any("It has to be there" in text for _, text in there.said(f"#{task}"))
    there.you(f"#{task}", f"It's there\n\n{says({})}")
    until_done(there, epic)
    assert landed(projects["web"]) == ["An epic"]


def _until_it_waits(there: SwarmUnderTest, epic: int) -> list[int]:
    there.until(lambda: there.all("SELECT 1 FROM repository_merged WHERE epic = ?", epic) and not there.tick())
    return of_kind(there, epic, "wait")


@pytest.mark.rule("R7.4-6")
def test_a_wait_lets_others_through(there: SwarmUnderTest, projects: dict[str, Project]):
    """But not one that changes what the epic still has to merge."""
    epic = an_epic(there, merge("api"), wait(None, 0), merge("web", 1))
    (task,) = _until_it_waits(there, epic)
    same, other = (there.epic(writes(name, "two"), repositories=[name]) for name in ("web", "api"))
    until_done(there, other)
    assert there.state(same) != "done" and len(landed(projects["api"])) == 2
    there.you(f"#{task}", f"It's there\n\n{says({})}")
    until_done(there, epic, same)
    assert len(landed(projects["web"])) == 2


def test_the_wait_has_no_sign_in(release: Release, containers: Local, tmp_path: Path):
    """It needs no slot either."""
    go, seen = tmp_path / "go", tmp_path / "seen"
    slow = f"test ! -e web/slow || while test ! -e {go}; do sleep 0.05; done\n"
    with release(check=slow, gates={"check": {"command": "", "slots": 1}, "verify": {"command": ""}}) as there:
        epic = an_epic(there, merge("api"), wait(f"env > {seen}; test -e {go}", 0), merge("web", 1))
        there.until(lambda: seen.exists() and there.state(epic) == "release")
        other = there.epic(writes("web", "slow"), repositories=["web"])
        (coding,) = there.tasks(other)
        there.until(lambda: any(job.name.startswith(f"check-{coding}-") for job in containers.jobs))
        seen.unlink()
        there.move_clock(5)
        there.until(seen.exists)
        go.touch()
        there.move_clock(5)
        until_done(there, epic, other)
        waits = [job for job in containers.jobs if job.name.startswith("wait-")]
        assert len(waits) == 3 and all(job.secrets == {} for job in waits)
        assert SECRET not in seen.read_text() and "a-token" not in seen.read_text()


def test_a_look_that_takes_too_long_is_killed(release: Release, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Then nobody knows whether it's over, so it's tried again later like any other."""
    monkeypatch.setattr(looking, "LOOK_AGAIN", timedelta(seconds=0.3))  # only how long it may take
    seen, go = tmp_path / "seen", tmp_path / "go"
    command = f"test -e {go} && exit; echo $$ >> {seen}; sleep 300"
    with release(()) as there:
        epic = an_epic(there, merge("api"), wait(command, 0), merge("web", 1))
        there.until(lambda: seen.exists() and seen.read_text().endswith("\n"))
        (began,) = seen.read_text().split()
        there.until(lambda: not Path(f"/proc/{began}").exists())
        (task,) = of_kind(there, epic, "wait")
        assert there.state(task) != "done" and there.state(epic) == "release"
        go.touch()
        there.until(lambda: not there.tick())
        there.move_clock(5)
        until_done(there, epic)


# ---- the CI of each repository --------------------------------------------------------------------------------------


@pytest.mark.rule("R7.4-11")
def test_a_dependents_ci_is_red_until_its_turn(
    there: SwarmUnderTest, projects: dict[str, Project], github: dict[str, FakeGitHub]
):
    """That is no finding. It runs again once `api` is merged, and then it has to pass."""

    def ci(commit: str) -> None:
        github["web"].check("verify", commit, "success" if landed(projects["api"]) else "failure")

    github["web"].ci = ci
    epic = an_epic(there)
    runs_again(there, github["web"])
    until_done(there, epic)
    asked = [one.path for one in github["api"].asked + github["web"].asked if one.verb == "POST"]
    assert len([path for path in asked if "rerun" in path]) == 1
    assert there.ends(epic, CI_AGENT) == [] and there.all("SELECT 1 FROM finding") == []
    assert landed(projects["web"]) == ["An epic"] and there.gates(epic, "verify") == [1]


@pytest.mark.rule("R7.4-11", "R7.4-14")
def test_a_dependents_ci_that_still_fails_is_a_real_problem(
    there: SwarmUnderTest, projects: dict[str, Project], github: dict[str, FakeGitHub]
):
    """A CI agent looks at it, and what it finds is a task between the merges."""

    def ci(commit: str) -> None:
        files = projects["web"].git("ls-tree", "--name-only", commit).split()
        github["web"].check("verify", commit, "success" if "two" in files else "failure", log="two is missing")

    github["web"].ci = ci
    github["web"].starts_jobs = False
    problem = {"what": "two is missing", "place": "web", "fix": "Make it", "check": "It's there", "tests": ["two"]}
    found = {"problems": [{**problem, "repository": "web"}]}
    fixes = f'{gives("problems.json", found)}\nswarm problems "$HOME/problems.json"'
    epic = an_epic(there, text=f"What it's for\n\n```script {CI_AGENT}\n{fixes}\n```")
    there.until(lambda: any("rerun" in one.path for one in github["web"].asked))
    github["web"].starts_jobs = True
    github["web"].start_jobs()
    for one in list(github["web"]._checks):  # pyright: ignore[reportPrivateUsage]
        if one["conclusion"] is None:
            github["web"]._logs[one["id"]] = "two is missing"  # pyright: ignore[reportPrivateUsage]
            github["web"].ends(one["id"], "failure")
    there.until(lambda: of_kind(there, epic, "change"))
    (task,) = of_kind(there, epic, "change")
    there.script(CODER, task, COMPLETES)
    until_done(there, epic)
    assert there.ends(epic, CI_AGENT) == ["handed_in"] and landed(projects["web"]) == ["An epic"]
    assert "two is missing" in there.requests(epic, role=CI_AGENT)[0]
    assert landed(projects["api"]) == ["An epic"] and {"code-approved", "qa-approved"} <= set(there.moves(task))


@pytest.mark.rule("R7.3-1", "R8.5-1")
def test_nothing_is_pushed_before_the_suite_has_passed(
    release: Release, projects: dict[str, Project], github: dict[str, FakeGitHub], tmp_path: Path
):
    """It passes once, on this machine and for both together. Then each has its pull request."""
    begun, go = tmp_path / "begun", tmp_path / "go"
    verify = f"test -e api/one && test -e web/one && touch {begun}\nwhile test ! -e {go}; do sleep 0.02; done\n"
    with release(verify=verify) as there:
        epic = an_epic(there)
        there.until(begun.exists)
        for name, one in github.items():
            assert one.requests == {} and projects[name].git("branch", "--list", "swarm/*") == ""
        go.touch()
        until_done(there, epic)
        assert there.gates(epic, "verify") == [1]
        for one in github.values():
            assert request_of(one, epic).merged_by == one.me


@pytest.mark.rule("R7.4-11")
def test_an_independent_ci_is_awaited_before_the_first_merge(
    there: SwarmUnderTest, projects: dict[str, Project], github: dict[str, FakeGitHub], tmp_path: Path
):
    github["web"].ci = lambda commit: github["web"].check("verify", commit, "failure", log="The network was away")
    go = tmp_path / "go"
    agent = f"while test ! -e {go}; do sleep 0.02; done\nswarm again"
    epic = an_epic(there, merge("api"), merge("web"), text=f"What it's for\n\n```script {CI_AGENT}\n{agent}\n```")
    there.until(lambda: there.ends(epic, CI_AGENT) == [None])
    assert there.state(epic) == "ci" and landed(projects["api"]) == [] == landed(projects["web"])
    go.touch()
    runs_again(there, github["web"])
    until_done(there, epic)
    assert landed(projects["api"]) == ["An epic"] == landed(projects["web"])


@pytest.mark.rule("R7.4-11")
def test_two_that_need_no_other_one_are_both_awaited_before_the_first_merge(
    release: Release, projects: dict[str, Project], github: dict[str, FakeGitHub], tmp_path: Path
):
    """Nobody has planned the release. What they need says it."""
    github["web"].ci = lambda commit: github["web"].check("verify", commit, "failure", log="The network was away")
    go = tmp_path / "go"
    agent = f"while test ! -e {go}; do sleep 0.02; done\nswarm again"
    with release(needs={"api": [], "web": []}) as there:
        epic = an_epic(there, text=f"What it's for\n\n```script {CI_AGENT}\n{agent}\n```")
        there.until(lambda: there.ends(epic, CI_AGENT) == [None])
        assert there.state(epic) == "ci" and landed(projects["api"]) == [] == landed(projects["web"])
        go.touch()
        runs_again(there, github["web"])
        until_done(there, epic)
        assert landed(projects["api"]) == ["An epic"] == landed(projects["web"])


@pytest.mark.rule("R7.4-11")
def test_what_another_one_needs_is_merged_first_however_they_were_given(
    release: Release, projects: dict[str, Project], github: dict[str, FakeGitHub]
):
    """The CI of `web` can only pass with the new `api`, and doesn't hold that up."""

    def ci(commit: str) -> None:
        github["web"].check("verify", commit, "success" if landed(projects["api"]) else "failure")

    github["web"].ci = ci
    with release(needs={"web": ["api"], "api": []}) as there:
        epic = an_epic(there)
        there.until(lambda: landed(projects["api"]) == ["An epic"])
        assert landed(projects["web"]) == []
        runs_again(there, github["web"])
        until_done(there, epic)
        assert there.all("SELECT repository FROM repository_merged ORDER BY id") == [("api",), ("web",)]
        assert there.ends(epic, CI_AGENT) == [] and landed(projects["web"]) == ["An epic"]
        (review,) = there.requests(epic, role=DEV_LEAD)
        assert "this order holds: `api`, `web`." in review and "- `web`: needs `api`" in review


# ---- the pull requests ----------------------------------------------------------------------------------------------


@pytest.mark.rule("R7.4-10")
def test_pull_requests_link_to_each_other(there: SwarmUnderTest, github: dict[str, FakeGitHub]):
    epic = an_epic(there)
    until_done(there, epic)
    assert "acme/web#1" in request_of(github["api"], epic).text
    assert "acme/api#1" in request_of(github["web"], epic).text


@pytest.mark.rule("R7.4-4", "R7.4-11")
@pytest.mark.parametrize("approval", ["merge_request", "none"], ids=["the settings too", "only GitHub"])
def test_each_repository_has_its_approvals(
    release: Release, projects: dict[str, Project], github: dict[str, FakeGitHub], approval: str
):
    """Nothing is merged before all of them are there. A repository that requires none doesn't need one."""
    for one in github.values():
        one.required_approvals = 1
    with release(approval=approval) as there:
        epic = an_epic(there)
        there.until(lambda: there.state(epic) == "blocked")
        github["api"].review("bob", request_of(github["api"], epic).number, "APPROVED")
        some_turns(there, github)
        assert there.state(epic) == "blocked" and landed(projects["api"]) == []
        github["web"].review("carol", request_of(github["web"], epic).number, "APPROVED")
        until_done(there, epic)
        assert landed(projects["api"]) == ["An epic"] == landed(projects["web"])

        github["web"].required_approvals = 0
        epic = there.epic(writes("api", "two"), writes("web", "two"), chained=True, repositories=BOTH)
        there.until(lambda: there.state(epic) == "blocked")
        github["api"].review("bob", request_of(github["api"], epic).number, "APPROVED")
        until_done(there, epic)


@pytest.mark.rule("R7.4-4", "R7.4-11")
def test_an_approval_that_is_needed_half_way_holds_the_next_merge(
    there: SwarmUnderTest, projects: dict[str, Project], github: dict[str, FakeGitHub]
):
    epic = an_epic(there, merge("api"), wait(None, 0), merge("web", 1))
    (task,) = _until_it_waits(there, epic)
    github["web"].required_approvals = 1
    some_turns(there, github)
    there.you(f"#{task}", f"It's there\n\n{says({})}")
    there.until(lambda: there.state(task) == "done")
    some_turns(there, github)
    assert landed(projects["web"]) == [] and there.state(epic) != "done"
    github["web"].review("bob", request_of(github["web"], epic).number, "APPROVED")
    until_done(there, epic)
    assert landed(projects["web"]) == ["An epic"]


# ---- a merge that is refused ----------------------------------------------------------------------------------------


@pytest.mark.rule("R7.4-13", "R7.4-6")
@pytest.mark.parametrize("which", BOTH, ids=["the first one", "half way"])
def test_for_good_blocks_and_lets_others_through(
    there: SwarmUnderTest, projects: dict[str, Project], github: dict[str, FakeGitHub], which: str
):
    """You're asked, and after your answer it's tried again."""
    github[which].methods = {"merge"}
    epic = an_epic(there)
    there.until(lambda: there.state(epic) == "blocked" and not there.tick())
    said = [text for _, text in there.said(f"#{epic}") if "Rebase merges are not allowed" in text]
    asked = [text for text in said if "waits for your answer" in text]
    assert len(said) == 2 and "`swarm require`" in said[0]  # which is for the dev lead
    assert len(asked) == 1 and which in asked[0] and "trying again changes nothing" in asked[0]
    assert landed(projects["api"]) == (["An epic"] if which == "web" else []) and landed(projects["web"]) == []
    if which == "web":
        other = there.epic(writes("api", "two"), repositories=["api"])
        until_done(there, other)
        assert there.state(epic) == "blocked"
    github[which].methods = {"rebase"}
    there.answer(epic, "It's allowed now")
    until_done(there, epic)
    assert landed(projects["web"]) == ["An epic"] and landed(projects["api"])[0] == "An epic"
    assert failures(there) == []


@pytest.mark.rule("R7.4-13")
def test_the_dev_lead_hears_of_each_refusal_for_good(
    there: SwarmUnderTest, projects: dict[str, Project], github: dict[str, FakeGitHub]
):
    """Of the same one only once, but of another reason and of another repository too."""
    api, web = github["api"], github["web"]
    api.methods = web.methods = {"merge"}
    epic = an_epic(there)

    def blocked(times: int) -> list[str]:
        def asked() -> list[str]:
            return [text for _, text in there.said(f"#{epic}") if "waits for your answer" in text]

        there.until(lambda: len(asked()) == times and there.state(epic) == "blocked" and not there.tick())
        return [text for _, text in there.said(f"#{epic}") if "`swarm require`" in text]

    assert len(blocked(1)) == 1
    there.answer(epic, "Try it")
    assert len(blocked(2)) == 1
    api.methods, api.protects = {"rebase"}, "Changes must be made through the merge queue"
    there.answer(epic, "Try it again")
    assert ["merge queue" in text for text in blocked(3)] == [False, True]
    api.protects = None
    there.answer(epic, "And again")
    assert ["web" in text for text in blocked(4)] == [False, False, True]
    web.methods = {"rebase"}
    there.answer(epic, "It's allowed now")
    until_done(there, epic)


@pytest.mark.rule("R7.4-13")
@pytest.mark.parametrize(
    ("why", "for_good"),
    [
        *((said, True) for said in NOT_ALLOWED.values()),
        (f"{VIOLATED}This branch must not contain merge commits.", True),
        (f"{VIOLATED}Changes must be made through the merge queue", True),
        (f"{VIOLATED}Cannot update this protected ref.", True),
        (f"You're not authorized to push to this branch. Visit {ABOUT_PROTECTED} for more information.", True),
        ("Must have push access to repository", True),
        ("Must have admin rights to Repository.", True),
        ("Repository was archived so is read-only.", True),
        ("Resource not accessible by integration", True),
        ("This repository was archived so it is read-only.", True),
        ("The bot can't push, since it doesn't have the permission. That isn't new.", True),
        (MOVED, False),
        ("Pull Request is not mergeable", False),
        (f"{VIOLATED}At least 1 approving review is required by reviewers with write access.", False),
        (f"{VIOLATED}A conversation must be resolved before this pull request can be merged.", False),
        ('Required status check "permissions" is expected.', False),
        ('Required status check "read-only" is expected.\n\nRequired status check "archived" is expected.', False),
        ("Required status check `protected branch` is expected.", False),
        ("failed to push some refs to '/srv/archived/shop.git'", False),
    ],
)
def test_names_say_nothing_about_a_refusal(why: str, *, for_good: bool):
    assert looking.is_for_good(Blocked(why, refused=True)) == for_good
    assert not looking.is_for_good(Blocked(why))


@pytest.mark.parametrize(
    ("why", "requires"),
    [
        (APPROVAL, True),
        (f'{VIOLATED}{APPROVAL}\n\nRequired status check "verify" is in progress.', True),
        ("velvet has to approve; failed to push some refs to '/srv/shop.git'", True),
        (MOVED, False),
        ("Head branch was modified. Review and try the merge again.", False),
        ("Pull Request is not mergeable", False),
        (f"{VIOLATED}2 of 2 required status checks are in progress.", False),
        ("the head branch is not up to date with the base branch", False),
        ("failed to push some refs to '/srv/shop.git'", False),
    ],
)
def test_what_passes_by_itself_is_no_requirement(why: str, *, requires: bool):
    assert looking.says_a_requirement(why) == requires


def for_the_dev_lead(there: SwarmUnderTest, epic: int) -> list[str]:
    return [text for _, text in there.said(f"#{epic}") if "`swarm require`" in text]


def merges_asked(github: dict[str, FakeGitHub]) -> int:
    asked = github["api"].asked + github["web"].asked
    return sum(one.verb == "PUT" and one.path.endswith("/merge") for one in asked)


@pytest.mark.rule("R9.3-6", "R7.4-2")
@pytest.mark.parametrize("which", BOTH, ids=["the first one", "half way"])
def test_the_dev_lead_hears_of_a_missing_approval(
    there: SwarmUnderTest, projects: dict[str, Project], github: dict[str, FakeGitHub], which: str
):
    """Once you're told, and only for the first epic that is refused for it. Nobody asks you."""
    github[which].protects = APPROVAL
    epic = an_epic(there)
    there.until(lambda: merges_asked(github) >= 5 and there.sessions("Dev"))
    (said,) = for_the_dev_lead(there, epic)
    assert APPROVAL.rstrip(".") in said and which in said
    # its row is there before its agent is told anything
    there.until(lambda: any("`swarm require`" in told for told in there.told_in(there.sessions("Dev")[0])))
    assert there.state(epic) != "blocked"
    there.close()
    there.restart()
    before = merges_asked(github)
    there.until(lambda: merges_asked(github) >= before + 3)
    assert len(for_the_dev_lead(there, epic)) == 1
    github[which].protects = None
    until_done(there, epic)
    github[which].protects = APPROVAL
    other = there.epic(writes(which, "two"), repositories=[which])
    there.until(lambda: any("doesn't let this epic into" in text for _, text in there.said(f"#{other}")))
    assert for_the_dev_lead(there, other) == []
    github[which].protects = None
    until_done(there, other)


def test_the_dev_lead_hears_nothing_of_what_passes(there: SwarmUnderTest, github: dict[str, FakeGitHub]):
    """You're told all the same when it goes on."""
    github["api"].protects = 'Required status check "verify" is in progress.'
    epic = an_epic(there)
    there.until(lambda: any("doesn't let this epic into" in text for _, text in there.said(f"#{epic}")))
    there.until(lambda: merges_asked(github) >= 4)
    assert for_the_dev_lead(there, epic) == []
    github["api"].protects = None
    until_done(there, epic)


@pytest.mark.rule("R9.3-6")
def test_killed_before_you_are_asked(there: SwarmUnderTest, github: dict[str, FakeGitHub]):
    """The dev lead has heard of it by then, and hears of it only once."""
    github["api"].methods = {"merge"}
    epic = an_epic(there)
    there.kill("told the dev lead")
    there.restart()
    assert len(for_the_dev_lead(there, epic)) == 1 and there.state(epic) != "blocked"
    there.until(lambda: there.state(epic) == "blocked" and there.sessions("Dev") and not there.tick())
    assert len(for_the_dev_lead(there, epic)) == 1
    github["api"].methods = {"rebase"}
    there.answer(epic, "It's allowed now")
    until_done(there, epic)


@pytest.mark.parametrize("which", BOTH, ids=["the first one", "half way"])
def test_an_open_conversation_is_tried_again(
    there: SwarmUnderTest, projects: dict[str, Project], github: dict[str, FakeGitHub], which: str
):
    """It's over once somebody resolves it, so nobody asks you."""

    def refused() -> int:
        asked = github["api"].asked + github["web"].asked
        return sum(one.verb == "PUT" and one.path.endswith("/merge") for one in asked)

    github[which].open_conversation = True
    epic = an_epic(there)
    there.until(lambda: refused() >= 4)
    assert there.state(epic) != "blocked" and landed(projects["web"]) == []
    github[which].open_conversation = False
    until_done(there, epic)
    assert landed(projects["api"]) == ["An epic"] == landed(projects["web"]) and failures(there) == []


@pytest.mark.rule("R7.4-2", "R7.4-14")
def test_main_moves_half_way(there: SwarmUnderTest, projects: dict[str, Project]):
    """Only what isn't merged yet is brought up to date and tested again, together with all the rest."""
    epic = an_epic(there, merge("api"), wait(None, 0), merge("web", 1))
    (task,) = _until_it_waits(there, epic)
    before = projects["api"].git("rev-parse", "main")
    projects["web"].save({"yours": "yours\n"}, "Yours")
    there.you(f"#{task}", f"It's there\n\n{says({})}")
    until_done(there, epic)
    assert landed(projects["web"]) == ["Yours", "An epic"] and projects["api"].git("rev-parse", "main") == before
    assert there.gates(epic, "verify") == [1, 1] and there.state(epic) == "done"


@pytest.mark.rule("R7.4-3", "R7.4-14")
def test_a_conflict_half_way_is_a_task_there(there: SwarmUnderTest, projects: dict[str, Project]):
    epic = an_epic(there, merge("api"), wait(None, 0), merge("web", 1))
    (task,) = _until_it_waits(there, epic)
    projects["web"].save({"one": "yours\n"}, "Yours")
    there.you(f"#{task}", f"It's there\n\n{says({})}")
    there.until(lambda: of_kind(there, epic, "change"))
    (fix,) = of_kind(there, epic, "change")
    there.script(CODER, fix, "echo both > web/one\nswarm hand-in --message 'Both of it'")
    until_done(there, epic)
    assert landed(projects["web"]) == ["Yours", "An epic"] and projects["web"].git("show", "main:one") == "both"
    assert "conflict with main in web/one" in there.requests(fix)[0] and landed(projects["api"]) == ["An epic"]


# ---- what somebody else does ----------------------------------------------------------------------------------------


@pytest.mark.rule("R9.1-7", "R7.4-14")
@pytest.mark.parametrize("keep", [True, False], ids=["import", "drop"])
def test_theirs_in_one_repository(
    there: SwarmUnderTest, projects: dict[str, Project], github: dict[str, FakeGitHub], keep: bool
):
    """Half way, what you want of it goes through the reviews in a task of its own. What you don't want is thrown away,
    and only the CI of that repository runs again."""
    epic = an_epic(there, merge("api"), wait(None, 0), merge("web", 1))
    (task,) = _until_it_waits(there, epic)
    github["web"].push("bob", f"swarm/epic-{epic}", {"theirs": "theirs\n"}, "Something of Bob's")
    there.until(lambda: there.state(epic) == "blocked")
    there.until(lambda: any("bob pushed a commit" in text for _, text in there.said(f"#{epic}")))
    runs, web = {name: runs_of(one) for name, one in github.items()}, github["web"]
    passes, pushed = web.ci, list[str]()
    if not keep:
        web.ci = pushed.append  # GitHub needs a moment until the run is there
    there.you(f"#{epic}", "Keep it" if keep else f"Throw it away\n\n{says({'import-wanted-half-way': False})}")
    there.until(lambda: there.state(epic) == "release")
    there.you(f"#{task}", f"It's there\n\n{says({})}")
    if not keep:  # the commit has passed before, and that doesn't count any more
        there.until(lambda: there.state(task) == "done")
        for _ in range(5):  # else it could be merged only a moment later
            some_turns(there, github)
        assert pushed == [request_of(web, epic).head] and landed(projects["web"]) == []
        check = web.check("verify", pushed[0], None)
        some_turns(there, github)
        assert landed(projects["web"]) == [] and runs_of(web) == runs["web"] + 1
        web.ends(check, "success")
        web.ci = passes
    until_done(there, epic)
    changes = of_kind(there, epic, "change")
    files = projects["web"].git("ls-tree", "--name-only", "main").split()
    assert ("theirs" in files, len(changes)) == ((True, 1) if keep else (False, 0))
    assert landed(projects["web"]) == ["An epic"] and landed(projects["api"]) == ["An epic"]
    if not keep:
        assert there.gates(epic, "verify") == [1]
        assert runs_of(web) == runs["web"] + 1
    assert runs_of(github["api"]) == runs["api"]


@pytest.mark.rule("R7.4-10")
def test_somebody_else_merges_the_rest(
    there: SwarmUnderTest, projects: dict[str, Project], github: dict[str, FakeGitHub]
):
    """Everything was ready for that, so it counts."""
    epic = an_epic(there, merge("api"), wait(None, 0), merge("web", 1))
    _until_it_waits(there, epic)
    github["web"].merge_by_hand("bob", request_of(github["web"], epic).number)
    until_done(there, epic)
    assert landed(projects["web"]) == ["An epic"] and there.state(epic) == "done"


@pytest.mark.rule("R7.4-7", "R7.4-14")
def test_a_change_that_a_colleague_wants_half_way(
    there: SwarmUnderTest, projects: dict[str, Project], github: dict[str, FakeGitHub]
):
    """It becomes a task in that repository, and `api` isn't opened again."""
    epic = an_epic(there, merge("api"), wait(None, 0), merge("web", 1))
    (task,) = _until_it_waits(there, epic)
    number = request_of(github["web"], epic).number
    review = github["web"].review("bob", number, "CHANGES_REQUESTED", "Please add two")
    there.until(lambda: of_kind(there, epic, "change"))
    (fix,) = of_kind(there, epic, "change")
    there.script(CODER, fix, COMPLETES)
    github["web"].withdraw("bob", review)
    there.you(f"#{task}", f"It's there\n\n{says({})}")
    until_done(there, epic)
    assert projects["web"].git("show", "main:two") == "two" and len(github["api"].requests) == 1


# ---- after a crash --------------------------------------------------------------------------------------------------

POINTS = (
    *("one is open", "epic is open", "merge begins", "main has it", "merge handed in", "it was looked for"),
    *("pushed", "asked github to merge", "github has merged", "epic work taken"),
)
# reached all the time, also long before the release. So here the first merge has to be over before the kill
AFTER_THE_FIRST = ("commit known", "news saved")
NO_CHANGE = dict.fromkeys(("mr-findings", "mr-findings-while-waiting", "mr-findings-half-way"), False)


def both_are_merged_once(
    there: SwarmUnderTest,
    epic: int,
    projects: dict[str, Project],
    github: dict[str, FakeGitHub],
    on_github: tuple[str, ...],
) -> None:
    until_done(there, epic)
    for name, project in projects.items():
        assert landed(project) == ["An epic"] and project.git("show", "main:one") == "one"
        made = [request.merged_by for request in github[name].requests.values()]
        assert made == ([github[name].me] if name in on_github else [])
    assert there.core.sending("merge") == [] and there.core.open_work() == [] and failures(there) == []


@pytest.mark.parametrize("on_github", [BOTH, ("web",)], ids=["both", "api is elsewhere"])
@pytest.mark.parametrize("point", each_kill(POINTS, "main has it"))
def test_killed_between_any_two_steps(
    release: Release,
    projects: dict[str, Project],
    github: dict[str, FakeGitHub],
    point: str,
    on_github: tuple[str, ...],
):
    """The next start goes on from there, and both are merged exactly once."""
    with release(on_github) as there:
        epic = an_epic(there, merge("api"), wait("true", 0), merge("web", 1))
        there.kill(point)
        there.restart()
        both_are_merged_once(there, epic, projects, github, on_github)


@pytest.mark.slow
@pytest.mark.parametrize("on_github", [BOTH, ("web",)], ids=["both", "api is elsewhere"])
@pytest.mark.parametrize("point", AFTER_THE_FIRST)
def test_killed_after_the_first_merge(
    release: Release,
    projects: dict[str, Project],
    github: dict[str, FakeGitHub],
    point: str,
    on_github: tuple[str, ...],
):
    with release(on_github) as there:
        epic = an_epic(there, merge("api"), change(COMPLETES, 0), merge("web", 1))
        for at in ("merge handed in", point):
            if at == "news saved":  # that of the first merge can be saved already, and the next would be that of `web`
                text = f"Nice\n\n{says({**NO_CHANGE, 'asks': False})}"
                github["web"].comment("bob", request_of(github["web"], epic).number, text)
            there.kill(at)
            there.restart()
            assert (landed(projects["api"]), landed(projects["web"])) == (["An epic"], [])
        both_are_merged_once(there, epic, projects, github, on_github)
        assert projects["web"].git("show", "main:two") == "two"


def test_no_other_points_are_reached(there: SwarmUnderTest):
    """Between a merge and the next one, so that no kill is missing above."""
    seen: list[str] = []
    there.at = seen.append
    epic = an_epic(there, merge("api"), wait("true", 0), merge("web", 1))
    until_done(there, epic)
    first = seen.index("merge begins")
    new = [point for point in dict.fromkeys(seen[first:]) if not re.match(r"decision|call|session|told|letter", point)]
    assert set(new) <= {*POINTS, *AFTER_THE_FIRST}
