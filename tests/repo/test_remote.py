"""What the swarm does with its branches on a service, over HTTP and with a token as on GitHub."""

from collections.abc import Callable, Generator
from pathlib import Path

import pytest

from swarm_cafe.connectors.merge_requests import Blocked, SignInRefused, Unreachable
from swarm_cafe.repo.central import Access, Central
from swarm_cafe.repo.git import Git, GitFailed
from swarm_cafe.repo.remote import Remote
from tests.repo.conftest import Project
from tests.support.git_daemon import daemon
from tests.support.git_over_http import GitOverHttp, git_over_http

BRANCH = "swarm/epic-1"


class There:
    def __init__(self, central: Central, server: GitOverHttp, noted: list[Exception | None]):
        self.central = central
        self.server = server
        self.noted = noted  # what was heard of whether it answers
        self.remote = Remote(central)
        self.git = Git(server.folder / "shop.git")  # the service's own

    def commit(self, text: str, *, by: Git | None = None) -> str:
        git = by or self.central.git
        blob = git.run("hash-object", "-w", "--stdin", input=text.encode()).decode().strip()
        tree = git.run("mktree", input=f"100644 blob {blob}\tone\n".encode()).decode().strip()
        return git.run("commit-tree", tree, input=text.encode()).decode().strip()

    def at(self, branch: str = BRANCH) -> str | None:
        found = self.git.run("for-each-ref", "--format=%(objectname)", f"refs/heads/{branch}")
        return found.decode().strip() or None

    def somebody_pushes(self, text: str = "theirs") -> str:
        commit = self.commit(text, by=self.git)
        self.git.run("update-ref", f"refs/heads/{BRANCH}", commit)
        return commit


@pytest.fixture
def there(tmp_path: Path, project: Project) -> Generator[There]:
    (tmp_path / "there").mkdir()
    project.git("clone", "--quiet", "--bare", str(project.path), str(tmp_path / "there/shop.git"))
    with git_over_http(tmp_path / "there", "a-token") as server:
        noted: list[Exception | None] = []
        access = Access(
            f"{server.url}/shop.git",
            server.url,
            lambda: "a-token",
            lambda _: None,
            "swarmcafe login github",
        )
        central = Central(tmp_path / "repo.git", "git@github.com:acme/shop.git", "main", "swarm/", access)
        central.noted = noted.append
        central.sync()
        yield There(central, server, noted)


def test_the_address_of_the_settings_isnt_what_git_uses(there: There, project: Project):
    assert there.central.commit(there.central.main) == project.git("rev-parse", "main")


def test_a_file_of_a_commit_is_read_once_and_that_of_a_branch_each_time(there: There, monkeypatch: pytest.MonkeyPatch):
    central, asked = there.central, list[tuple[str, ...]]()
    first, second = there.commit("first"), there.commit("second")
    central.git.run("update-ref", "refs/heads/somebody", first)
    assert (central.text("somebody", "one"), central.text(first, "one"), central.text(first, "two")) == (
        "first",
        "first",
        None,
    )
    central.git.run("update-ref", "refs/heads/somebody", second)
    assert central.text("somebody", "one") == "second"

    monkeypatch.setattr(central.git, "run", lambda *args, **_: asked.append(args))
    assert central.text(first, "one") == "first" and central.text(first, "two") is None and not asked


def test_a_file_is_found_once_its_commit_is_fetched(there: There):
    theirs = there.somebody_pushes()
    assert there.central.text(theirs, "one") is None
    there.central.git.run("fetch", "--quiet", str(there.git.repo), theirs)
    assert there.central.text(theirs, "one") == "theirs"


def test_push_a_new_branch(there: There):
    ours = there.commit("ours")
    assert there.remote.push(ours, BRANCH, None)
    assert there.at() == there.remote.at(BRANCH) == ours


def test_push_over_our_own_commit(there: There):
    first, second = there.commit("first"), there.commit("second")
    assert there.remote.push(first, BRANCH, None) and there.remote.push(second, BRANCH, first)
    assert there.at() == second


@pytest.mark.parametrize("expected", ["ours", "nothing"])
def test_push_over_somebody_elses_commit(there: There, expected: str):
    first, second = there.commit("first"), there.commit("second")
    assert there.remote.push(first, BRANCH, None)
    theirs = there.somebody_pushes()
    assert not there.remote.push(second, BRANCH, first if expected == "ours" else None)
    assert there.at() == theirs


def test_push_again_after_it_was_done(there: There):
    """Its answer was lost, so what is expected there is what was before."""
    first, second = there.commit("first"), there.commit("second")
    for _ in range(2):
        assert there.remote.push(first, BRANCH, None)
    for _ in range(2):
        assert there.remote.push(second, BRANCH, first)
    assert there.at() == second


def test_delete_twice(there: There):
    ours = there.commit("ours")
    assert there.remote.push(ours, BRANCH, None)
    assert there.remote.delete(BRANCH, ours) and there.at() is None
    assert there.remote.delete(BRANCH, ours)


def test_delete_leaves_somebody_elses_commit(there: There):
    ours = there.commit("ours")
    assert there.remote.push(ours, BRANCH, None)
    theirs = there.somebody_pushes()
    assert not there.remote.delete(BRANCH, ours)
    assert there.at() == theirs


def test_fetch_a_commit_that_no_branch_has(there: There):
    theirs = there.commit("theirs", by=there.git)
    assert there.central.commit(theirs) is None
    for _ in range(2):
        there.remote.fetch(theirs)
    assert there.central.commit(theirs) == theirs


def _each(there: There) -> list[Callable[[], object]]:
    ours = there.commit("ours")
    remote = there.remote
    return [
        there.central.sync,
        lambda: remote.push(ours, BRANCH, None),
        lambda: remote.delete(BRANCH, ours),
        lambda: remote.fetch("1" * 40),
        lambda: remote.at(BRANCH),
    ]


@pytest.mark.parametrize("how", ["no server", "no answer", "502", "429"])
def test_an_outage_is_no_answer(there: There, how: str):
    if how == "no server":
        there.server.stop()
    else:
        there.server.fails = 0 if how == "no answer" else int(how)
    for call in _each(there):
        with pytest.raises(Unreachable):
            call()


def test_an_outage_in_the_middle_of_a_push(there: There):
    there.server.uploads_fail = 503
    with pytest.raises(Unreachable):
        there.remote.push(there.commit("ours"), BRANCH, None)


def test_a_sign_in_that_doesnt_work_any_more_says_what_to_do(there: There):
    there.server.token = "another"
    for call in _each(there):
        with pytest.raises(SignInRefused, match="`swarmcafe login github`"):
            call()


def test_a_refusal_is_an_answer(there: There):
    there.server.fails = 403
    for call in _each(there):
        there.noted.clear()
        with pytest.raises(GitFailed, match="403"):
            call()
        assert there.noted and set(there.noted) == {None}  # so an outage before it is over


@pytest.mark.parametrize(
    "says",
    [
        "You have exceeded a secondary rate limit. Please wait a few minutes before you try again.",
        "API rate limit exceeded for installation ID 1.",
        "You have triggered an abuse detection mechanism.",
    ],
)
def test_a_403_that_says_a_limit_is_reached_is_an_outage(there: There, says: str):
    there.server.fails, there.server.says = 403, says
    for call in _each(there):
        there.noted.clear()
        with pytest.raises(Unreachable):
            call()
        assert [type(one) for one in there.noted] == [Unreachable]


def test_a_failure_here_says_nothing_about_the_service(there: There):
    there.noted.clear()
    with pytest.raises(GitFailed):
        there.central.reach("fetch", "--no-such-option")
    assert there.noted == []


def test_a_push_that_the_service_doesnt_take(there: There):
    hook = there.server.folder / "shop.git/hooks/pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho 'GH013: Repository rule violations found' >&2\nexit 1\n")
    hook.chmod(0o755)
    with pytest.raises(GitFailed, match="GH013"):
        there.remote.push(there.commit("ours"), BRANCH, None)
    assert there.at() is None


# ---- main on a remote that nothing more is known of -----------------------------------------------------------------


@pytest.fixture
def plain(tmp_path: Path, project: Project) -> Central:
    """What an epic would be is the commit `lands`, on the `main` of `project`."""
    central = Central(tmp_path / "plain.git", project.address, "main", "swarm/")
    central.sync()
    return central


def lands(central: Central, text: str = "an epic\n") -> tuple[str, str]:
    """The commit, and the one that it was tested on."""
    tested = central.commit(central.main)
    assert tested is not None
    return central.commit_tree(central.tree(tested), [tested], text), tested


def test_main_gets_what_was_tested(plain: Central, project: Project):
    commit, tested = lands(plain)
    assert plain.land(commit, tested) is None and project.git("rev-parse", "main") == commit
    assert plain.land(commit, tested) is None  # after a lost answer it's done again
    project.save({"yours": "yours\n"}, "Yours")
    assert plain.land(commit, tested) is None  # also when somebody came right after it
    assert project.git("log", "-1", "--format=%s", "main") == "Yours"


def test_main_that_has_moved_stays(plain: Central, project: Project):
    commit, tested = lands(plain)
    project.save({"yours": "yours\n"}, "Yours")
    yours = project.git("rev-parse", "main")
    assert plain.land(commit, tested) == Blocked(f"main isn't at {tested} any more")
    assert project.git("rev-parse", "main") == yours


def test_a_remote_that_refuses_main_says_why(plain: Central, project: Project):
    hook = project.path / ".git/hooks/pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho 'main is protected' >&2\nexit 1\n")
    hook.chmod(0o755)
    commit, tested = lands(plain)
    blocked = plain.land(commit, tested)
    assert blocked is not None and blocked.refused and "main is protected" in blocked.why and "\n" not in blocked.why
    assert project.git("rev-parse", "main") == tested


def test_a_remote_that_hangs_up_without_a_word_is_away(plain: Central, project: Project):
    commit, tested = lands(plain)
    there = str(project.path / ".git")
    daemon().gone.add(there)
    try:
        with pytest.raises(Unreachable, match="127.0.0.1 can't be reached"):
            plain.land(commit, tested)
    finally:
        daemon().gone.discard(there)
    assert project.git("rev-parse", "main") == tested
