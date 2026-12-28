"""What somebody else does to the swarm's branches and pull requests, and what you decide about it."""

from collections.abc import Callable, Generator
from contextlib import AbstractContextManager
from threading import Event
from typing import Any

import pytest

from swarm_cafe.repo.git import Git
from swarm_cafe.workflow.types import CODER, DEV_LEAD, PRODUCT_MANAGER, QA_LEAD
from tests.repo.conftest import Project
from tests.runner.conftest import Opens
from tests.support.fake_github import FakeGitHub, Request
from tests.support.swarms import HAND_IN, SwarmUnderTest, says

ONE, TWO = f"echo one > one\n{HAND_IN}", f"echo two > two\n{HAND_IN}"
TAGGED = f"echo one > one\n{HAND_IN} --require-ci"
KEEP, DROP = "Keep them", f"Throw them away\n\n{says({'import-wanted': False})}"


@pytest.fixture
def github(project: Project) -> Generator[FakeGitHub]:
    """Bob may write there."""
    with FakeGitHub(Git(project.path / ".git")) as fake:
        fake.required_checks = ("verify",)
        fake.ci = lambda commit: fake.check("verify", commit, "success")
        fake.person("bob")
        yield fake


@pytest.fixture
def on_github(opens: Opens, github: FakeGitHub) -> Callable[..., AbstractContextManager[SwarmUnderTest]]:
    return lambda **settings: opens(on_github=github, **settings)


@pytest.fixture
def there(on_github: Callable[..., AbstractContextManager[SwarmUnderTest]]) -> Generator[SwarmUnderTest]:
    with on_github() as swarm:
        yield swarm


@pytest.fixture
def only_there(on_github: Callable[..., AbstractContextManager[SwarmUnderTest]]) -> Generator[SwarmUnderTest]:
    """The whole suite only runs in the project's CI, so a task is there as a draft."""
    check = {"check": {"command": "sh check.sh"}, "verify": {"command": "sh verify.sh", "where": "project"}}
    with on_github(gates=check) as swarm:
        yield swarm


def until_done(there: SwarmUnderTest, *epics: int) -> None:
    there.until(lambda: all(there.state(epic) == "done" for epic in epics) and not there.tick())


def until_asked(there: SwarmUnderTest, ticket: int, times: int = 1) -> None:
    there.until(lambda: there.moves(ticket).count("interfered") == times and there.state(ticket) == "blocked")
    there.until(lambda: len(asked(there, ticket)) == times)


def asked(there: SwarmUnderTest, ticket: int) -> list[str]:
    """What you were asked on the ticket, as it's written there."""
    return [text for _, text in there.said(f"#{ticket}") if "Should" in text]


def said(there: SwarmUnderTest, ticket: int) -> str:
    return "\n".join(text for _, text in there.said(f"#{ticket}"))


def request_of(github: FakeGitHub, branch: str) -> Request:
    (found,) = [one for one in github.requests.values() if one.branch == branch]
    return found


def in_ci(there: SwarmUnderTest, github: FakeGitHub, *tasks: Any) -> tuple[int, Request, int]:
    """An epic, its pull request, and the check that runs there. What is pushed after that passes at once."""
    checks: list[int] = []
    github.ci = lambda commit: checks.append(github.check("verify", commit, None))
    epic = there.epic(*(tasks or (ONE,)))
    there.until(lambda: checks)
    github.ci = lambda commit: github.check("verify", commit, "success")
    return epic, request_of(github, f"swarm/epic-{epic}"), checks[0]


def merges(github: FakeGitHub, request: Request) -> None:
    """Bob may do that whatever main requires."""
    required, github.required_checks = github.required_checks, ()
    github.merge_by_hand("bob", request.number)
    github.required_checks = required


def some_turns(there: SwarmUnderTest, github: FakeGitHub) -> None:
    before = len(github.asked)
    there.until(lambda: len(github.asked) > before + 10)
    for _ in range(5):
        there.tick()


def failures(there: SwarmUnderTest) -> list[Any]:
    return there.all("SELECT ticket, text FROM result WHERE kind = 'failure'")


def reviewed(there: SwarmUnderTest, ticket: int) -> list[str]:
    query = "SELECT role FROM result WHERE ticket = ? AND kind = 'review' ORDER BY id"
    return [role for (role,) in there.all(query, ticket)]


def in_main(there: SwarmUnderTest) -> set[str]:
    """The files that it has now."""
    there.worktrees.sync()
    return set(there.files("refs/remotes/origin/main"))


def kept(there: SwarmUnderTest) -> list[Any]:
    """What still has to be done about somebody's commits."""
    return there.all("SELECT id FROM outbox WHERE kind = 'theirs' AND sent_at IS NULL")


# ---- commits --------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R9.1-7", "R9.1-3")
def test_commits_block_the_epic(there: SwarmUnderTest, github: FakeGitHub):
    """Nothing is pushed or merged, and the next epic goes on."""
    epic, request, _ = in_ci(there, github)
    theirs = github.push("bob", request.branch, {"bobs.txt": "bob\n"}, "What Bob needs")
    until_asked(there, epic)
    (question,) = asked(there, epic)
    assert "bob pushed a commit to its branch: What Bob needs." in question
    second = there.epic(TWO)
    until_done(there, second)
    some_turns(there, github)
    assert there.state(epic) == "blocked" and len(asked(there, epic)) == 1
    assert github.at(request.branch) == theirs and request.merged_as is None and request.open


def test_import(there: SwarmUnderTest, github: FakeGitHub):
    """The epic has the commits, and goes through all three reviews and CI again."""
    epic, request, _ = in_ci(there, github)
    before = there.one("SELECT max(id) FROM event")
    github.push("bob", request.branch, {"bobs.txt": "bob\n"}, "What Bob needs")
    until_asked(there, epic)
    there.answer(epic, KEEP)
    until_done(there, epic)
    assert reviewed(there, epic) == [PRODUCT_MANAGER, DEV_LEAD, QA_LEAD] * 2
    passed = "SELECT count(*) FROM result WHERE ticket = ? AND kind = 'ci' AND ok = 1 AND id > ?"
    assert there.one(passed, epic, before) == 1
    assert {"one", "bobs.txt"} <= in_main(there) and request.merged_as is not None
    assert len(github.requests) == 1 and failures(there) == [] and kept(there) == []


@pytest.mark.rule("R9.2-2")
def test_import_leaves_protected_files_out(there: SwarmUnderTest, github: FakeGitHub):
    """The product manager gets those changes in its review, and you're told the files."""
    epic, request, _ = in_ci(there, github)
    rules = {"docs/design/rules.md": "# As Bob wants it\n", "bobs.txt": "bob\n"}
    github.push("bob", request.branch, rules, "What Bob needs")
    until_asked(there, epic)
    there.answer(epic, KEEP)
    until_done(there, epic)
    main = in_main(there)
    assert "bobs.txt" in main and "docs/design/rules.md" not in main
    shown = there.requests(epic, role=PRODUCT_MANAGER)[0]
    assert "docs/design/rules.md" in shown and "+# As Bob wants it" in shown
    (told,) = [text for _, text in there.said(f"#{epic}") if "left out" in text]
    assert "docs/design/rules.md" in told and "bobs.txt" not in told and "product manager" in told
    assert failures(there) == []


def test_import_of_what_doesnt_fit(there: SwarmUnderTest, github: FakeGitHub):
    """Bob's change is on a line that has changed since. Somebody builds it in."""
    epic, request, _ = in_ci(there, github)
    follow_up = there.tasks(epic)[0] + 1  # nothing else gets a number meanwhile
    there.script(CODER, follow_up, "echo three > one\nas usual")
    github.review("bob", request.number, "CHANGES_REQUESTED", "Three is right")
    there.until(lambda: follow_up in there.tasks(epic) and there.state(follow_up) == "done")
    github.push("bob", request.branch, {"one": "bob\n", "bobs.txt": "bob\n"}, "What Bob needs")
    until_asked(there, epic)
    there.answer(epic, KEEP)
    until_done(there, epic)
    assert "bobs.txt" in in_main(there)
    finding = there.one("SELECT what FROM finding WHERE ticket = ? ORDER BY id DESC LIMIT 1", epic)
    assert "bob" in finding and "one" in finding and len(there.tasks(epic)) == 3
    assert failures(there) == []


@pytest.mark.parametrize("closed", [False, True])
def test_drop(there: SwarmUnderTest, github: FakeGitHub, closed: bool):
    """The swarm's own commit is back there, and CI goes on."""
    epic, request, check = in_ci(there, github)
    ours = request.head
    github.push("bob", request.branch, {"bobs.txt": "bob\n"}, "What Bob needs")
    if closed:
        github.close("bob", request.number)
    until_asked(there, epic)
    github.ends(check, "success")
    there.until(lambda: "closed" in said(there, epic)) if closed else None
    back: list[object] = []
    there.at = lambda point: back.append(github.at(request.branch)) if point == "commits are dropped" else None
    there.answer(epic, DROP)
    until_done(there, epic)
    assert back == [ours] and "drop-wanted" in there.moves(epic)
    assert "bobs.txt" not in in_main(there) and request.merged_as is not None
    assert reviewed(there, epic) == [PRODUCT_MANAGER, DEV_LEAD, QA_LEAD] and len(github.requests) == 1
    assert failures(there) == [] and kept(there) == []


def test_drop_in_in_progress(there: SwarmUnderTest, github: FakeGitHub):
    """It goes on there."""
    epic, request, _ = in_ci(there, github)
    ours = request.head
    github.review("bob", request.number, "CHANGES_REQUESTED", "Say more")
    there.until(lambda: there.state(epic) == "in_progress")
    github.push("bob", request.branch, {"bobs.txt": "bob\n"})
    until_asked(there, epic)
    back: list[object] = []
    there.at = lambda point: back.append(github.at(request.branch)) if point == "commits are dropped" else None
    there.answer(epic, DROP)
    until_done(there, epic)
    assert back == [ours] and "bobs.txt" not in in_main(there) and failures(there) == []


@pytest.mark.parametrize("when", ["before the answer", "after it"])
def test_newer_commits_arent_dropped(there: SwarmUnderTest, github: FakeGitHub, when: str):
    """You're asked again, about all of them."""
    epic, request, check = in_ci(there, github)
    ours, newest = request.head, list[str]()

    def pushes(point: str = "") -> None:
        if point in ("", "commits will be dropped") and not newest:
            newest.append(github.push("bob", request.branch, {"bobs.txt": "2\n"}, "The second thing"))

    github.push("bob", request.branch, {"bobs.txt": "1\n"}, "The first thing")
    until_asked(there, epic)
    github.ends(check, "success")
    if when == "after it":
        there.at = pushes
        there.answer(epic, DROP)
    else:
        pushes()
    until_asked(there, epic, 2)
    some_turns(there, github)
    assert github.at(request.branch) == newest[0] and there.state(epic) == "blocked"
    assert "The first thing; The second thing" in asked(there, epic)[1]
    there.at = lambda point: None
    back: list[object] = []
    there.at = lambda point: back.append(github.at(request.branch)) if point == "commits are dropped" else None
    there.answer(epic, DROP)
    until_done(there, epic)
    assert back == [ours] and "bobs.txt" not in in_main(there) and failures(there) == []


@pytest.mark.parametrize("point", ["commits are fetched", "commits are in", "commits are imported"])
def test_killed_while_it_imports(there: SwarmUnderTest, github: FakeGitHub, point: str):
    epic, request, _ = in_ci(there, github)
    rules = {"docs/design/rules.md": "# As Bob wants it\n", "bobs.txt": "bob\n"}
    github.push("bob", request.branch, rules, "What Bob needs")
    until_asked(there, epic)
    there.answer(epic, KEEP)
    there.kill(point)
    there.restart()
    until_done(there, epic)
    assert "bobs.txt" in in_main(there) and kept(there) == []
    assert there.one("SELECT count(*) FROM note WHERE ticket = ?", epic) == 1
    assert len([text for _, text in there.said(f"#{epic}") if "left out" in text]) == 1
    assert len(asked(there, epic)) == 1 and failures(there) == []


@pytest.mark.parametrize("point", ["commits will be dropped", "pushed", "commits are dropped"])
def test_killed_while_it_drops(there: SwarmUnderTest, github: FakeGitHub, point: str):
    epic, request, check = in_ci(there, github)
    github.push("bob", request.branch, {"bobs.txt": "bob\n"})
    until_asked(there, epic)
    github.ends(check, "success")
    there.answer(epic, DROP)
    there.kill(point)
    there.restart()
    until_done(there, epic)
    assert "bobs.txt" not in in_main(there) and kept(there) == []
    assert len(asked(there, epic)) == 1 and failures(there) == []


# ---- closed, deleted and merged -------------------------------------------------------------------------------------


@pytest.mark.parametrize("deleted", [False, True])
def test_closed_or_deleted_and_reopened(there: SwarmUnderTest, github: FakeGitHub, deleted: bool):
    """It's the same pull request afterwards."""
    epic, request, check = in_ci(there, github)
    if deleted:
        github.delete_branch("bob", request.branch)
    else:
        github.close("bob", request.number)
    until_asked(there, epic)
    github.ends(check, "success")
    (question,) = asked(there, epic)
    assert f"bob {'deleted its branch' if deleted else 'closed its merge request'}." in question
    assert not request.open
    there.answer(epic, "That was a mistake, open it again")
    until_done(there, epic)
    assert len(github.requests) == 1 and request.merged_as is not None and failures(there) == []


@pytest.mark.parametrize("where", ["needs-approval", "release", "in_progress"])
def test_merged_by_hand(
    on_github: Callable[..., AbstractContextManager[SwarmUnderTest]], github: FakeGitHub, where: str
):
    """The epic is done, and what was still open in it is cancelled."""
    begins, go = Event(), Event()
    with on_github(**({"approval": "owner"} if where == "needs-approval" else {})) as there:
        if where == "needs-approval":
            epic = there.epic(ONE)
            there.until(lambda: there.state(epic) == "blocked" and not there.tick())
            request = request_of(github, f"swarm/epic-{epic}")
        elif where == "release":  # the swarm is just about to merge it
            there.at = lambda point: (begins.set(), go.wait(20), None)[2] if point == "merge begins" else None
            epic = there.epic(ONE)
            there.until(begins.is_set)
            request = request_of(github, f"swarm/epic-{epic}")
        else:
            epic, request, _ = in_ci(there, github)
            there.script(DEV_LEAD, epic, "sleep 600")  # nobody plans it meanwhile
            github.review("bob", request.number, "CHANGES_REQUESTED", "Say more")
            there.until(lambda: there.state(epic) == "in_progress")
        merges(github, request)
        if where == "release":
            assert there.state(epic) == "release"
            there.until(lambda: there.all("SELECT 1 FROM merged_by_hand"))
            go.set()
        until_done(there, epic)
        passed = "hadn't" if where == "in_progress" else "had"
        assert f"bob merged it, and not the swarm. It {passed} passed CI." in said(there, epic)
        assert "merged-by-hand" in there.moves(epic) and failures(there) == []
        assert there.one("SELECT count(*) FROM ticket WHERE state NOT IN ('done', 'cancelled')") == 0


@pytest.mark.rule("R4.8-1")
def test_merged_by_hand_while_a_tasks_merge_runs(there: SwarmUnderTest, github: FakeGitHub):
    """That is finished first. What comes after it is cancelled, and you're told what."""
    epic, request, _ = in_ci(there, github)
    go = Event()
    there.at = lambda point: (go.wait(20), None)[1] if point == "merge computed" else None
    github.review("bob", request.number, "CHANGES_REQUESTED", "Say more")
    there.until(lambda: len(there.tasks(epic)) == 2 and there.state(there.tasks(epic)[1]) == "release")
    merges(github, request)
    there.until(lambda: there.all("SELECT 1 FROM merged_by_hand"))
    for _ in range(20):  # nothing is asked there any more
        there.tick()
    assert there.state(epic) == "in_progress"
    go.set()
    until_done(there, epic)
    assert there.state(there.tasks(epic)[1]) == "done" and failures(there) == []


# ---- the draft of a task --------------------------------------------------------------------------------------------


def as_draft(there: SwarmUnderTest, github: FakeGitHub) -> tuple[int, int, Request, list[int]]:
    """An epic, its task in CI, the draft of that, and the check that runs there."""
    checks: list[int] = []
    github.ci = lambda commit: checks.append(github.check("verify", commit, None))
    epic = there.epic(TAGGED)
    there.until(lambda: checks)
    github.ci = lambda commit: github.check("verify", commit, "success")
    (task,) = there.tasks(epic)
    return epic, task, request_of(github, f"swarm/ci-{task}"), checks


@pytest.mark.parametrize("answer", ["import", "drop", "reopen"])
def test_the_same_for_a_draft_of_a_task(only_there: SwarmUnderTest, github: FakeGitHub, answer: str):
    """What is imported becomes part of the task, which is reviewed again."""
    there = only_there
    epic, task, draft, checks = as_draft(there, github)
    ours = draft.head
    if answer == "reopen":
        github.close("bob", draft.number)
    else:
        rules = {"docs/design/rules.md": "# As Bob wants it\n", "bobs.txt": "bob\n"}
        theirs = github.push("bob", draft.branch, rules, "What Bob needs")
    until_asked(there, task)
    github.ends(checks[0], "success")
    some_turns(there, github)
    assert there.state(task) == "blocked" and there.state(epic) == "in_progress" and "the task" in asked(there, task)[0]
    if answer != "reopen":
        assert github.at(draft.branch) == theirs  # pyright: ignore[reportPossiblyUnboundVariable]
    back: list[object] = []
    there.at = lambda point: back.append(github.at(draft.branch)) if point == "commits are dropped" else None
    there.script(CODER, task, f"cat bobs.txt\n{HAND_IN}")
    there.answer(task, {"import": KEEP, "drop": DROP, "reopen": "Open it again"}[answer])
    there.until_done(task)
    there.until(lambda: not draft.open and github.at(draft.branch) is None)
    until_done(there, epic)
    main = in_main(there)
    assert ("bobs.txt" in main) is (answer == "import") and "docs/design/rules.md" not in main
    assert back == ([ours] if answer == "drop" else []) and failures(there) == [] and kept(there) == []
    assert reviewed(there, task) == [DEV_LEAD, QA_LEAD] * (2 if answer == "import" else 1)
    if answer == "import":
        assert "bob" in there.requests(task)[0] and "What Bob needs" in there.requests(task)[0]
        assert "+# As Bob wants it" in there.requests(epic, role=PRODUCT_MANAGER)[-1]
        assert "docs/design/rules.md" in said(there, task)


def test_commits_on_a_draft_that_isnt_needed_any_more(only_there: SwarmUnderTest, github: FakeGitHub):
    """You're told, and they stay there."""
    there = only_there
    epic, task, draft, checks = as_draft(there, github)
    theirs: list[str] = []

    def at(point: str) -> None:
        if point == "the project's CI has ended" and not theirs:
            theirs.append(github.push("bob", draft.branch, {"bobs.txt": "bob\n"}, "What Bob needs"))

    there.at = at
    github.ends(checks[0], "success")
    until_done(there, epic)
    there.until(lambda: "bob" in said(there, task))
    assert "What Bob needs" in said(there, task) and draft.branch in said(there, task)
    assert github.at(draft.branch) == theirs[0] and failures(there) == []
    assert "bobs.txt" not in in_main(there)
