"""Git runs with no settings but the swarm's own, and what kind of project it can read."""

import subprocess
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.repo.git import Git, GitFailed, LedAway
from tests.repo.conftest import EPIC, Manager, Project, write
from tests.support.git_over_http import GitOverHttp, git_over_http


def test_a_failure_says_what_git_said(tmp_path: Path):
    git = Git(tmp_path / "repo.git")
    with pytest.raises(GitFailed, match="git rev-parse failed: .*not a git repository"):
        git.run("rev-parse", "HEAD")
    git.run("init", "--quiet", "--bare")
    assert git.run("rev-parse", "--verify", "--quiet", "HEAD", ok=(1,)) == b""


def test_your_own_settings_and_variables_dont_count(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    write(tmp_path, {"home/.gitconfig": "[user]\nname = Me\n", "home/.config/git/ignore": "*.txt\n"})
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Somebody")
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "elsewhere"))
    git = Git(tmp_path / "repo.git")
    git.run("init", "--quiet", "--bare")
    assert git.run("config", "--get", "user.name", ok=(1,)) == b""
    assert git.run("var", "GIT_AUTHOR_IDENT", author="Ada").startswith(b"Ada <Ada@swarm.cafe.invalid>")
    write(tmp_path / "tree", {"a.txt": "a"})
    git.run("--work-tree", str(tmp_path / "tree"), "add", "--all", ":/")
    assert git.run("ls-files") == b"a.txt\n"


def test_hooks_settings_and_filters_of_a_worktree_never_run(manager: Manager, tmp_path: Path):
    ran = tmp_path / "ran"
    hook = f"#!/bin/sh\ntouch {ran}\n"
    names = ["pre-commit", "post-checkout", "reference-transaction", "post-index-change"]
    write(tmp_path, {f"home/hooks/{name}": hook for name in names})
    checkout = manager.prepare(EPIC, 3)
    (checkout.path / ".git").unlink()
    write(checkout.path, {f".git/hooks/{name}": hook for name in names})
    settings = f'[filter "x"]\nclean = touch {ran}\nsmudge = touch {ran}\n[core]\nfsmonitor = touch {ran}\n'
    write(checkout.path, {".git/config": settings, ".git/HEAD": "ref: refs/heads/x\n"})
    write(checkout.path, {".gitattributes": "* filter=x\n"})
    (checkout.path / ".git/objects").mkdir()
    (checkout.path / ".git/refs").mkdir()
    for file in [*checkout.path.glob(".git/hooks/*"), *(tmp_path / "home/hooks").iterdir()]:
        file.chmod(0o755)
    write(tmp_path / "home", {".gitconfig": f"{settings}hooksPath = {tmp_path / 'home/hooks'}\n"})

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("HOME", str(tmp_path / "home"))
        commit = manager.hand_in(3)
        checkout = manager.prepare(EPIC, 3)
        manager.finish(3)
    assert not ran.exists()
    assert ".gitattributes" in manager.files(commit)
    assert (checkout.path / ".git").read_text() == f"gitdir: {manager.repo}/worktrees/1\n"


def test_a_changed_git_file_leads_the_swarm_nowhere(manager: Manager, tmp_path: Path):
    """It names another repository, whose hooks and settings would run something."""
    ran, other = tmp_path / "ran", tmp_path / "other"
    subprocess.run(["git", "init", "--quiet", str(other)], check=True, capture_output=True)
    script = tmp_path / "script"
    write(tmp_path, {"script": f"#!/bin/sh\ntouch {ran}\n"})
    write(other, {f".git/hooks/{name}": script.read_text() for name in ("post-checkout", "post-index-change")})
    for file in [script, *(other / ".git/hooks").iterdir()]:
        file.chmod(0o755)
    with (other / ".git/config").open("a") as settings:
        settings.write(f"[core]\nfsmonitor = {script}\n")
    checkout = manager.prepare(EPIC, 3)
    (checkout.path / ".git").write_text(f"gitdir: {other}/.git\n")
    subprocess.run(["git", "status"], cwd=checkout.path, check=True, capture_output=True)
    assert ran.exists()  # an ordinary Git would run it
    ran.unlink()

    write(checkout.path, {"b.txt": "b\n"})
    manager.hand_in(3)
    checkout = manager.prepare(EPIC, 3)
    assert not ran.exists()
    assert (checkout.path / ".git").read_text() == f"gitdir: {manager.repo}/worktrees/1\n"

    target = tmp_path / "target"
    target.write_text("yours\n")
    (checkout.path / ".git").unlink()
    (checkout.path / ".git").symlink_to(target)
    checkout = manager.prepare(EPIC, 3)
    assert target.read_text() == "yours\n" and not (checkout.path / ".git").is_symlink()


def test_git_never_runs_in_what_is_no_folder_of_the_swarm(tmp_path: Path):
    git = Git(tmp_path / "repo.git")
    (tmp_path / "folder").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "folder")
    (tmp_path / "file").touch()
    for name in ("link", "file", "nothing"):
        with pytest.raises(LedAway, match=f"{name} isn't a folder of the swarm any more"):
            git.run("status", worktree=tmp_path / name)


# ---- a service that wants a token -----------------------------------------------------------------------------------


class Started:
    """Every Git that was started, with its arguments and its environment."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch):
        self.all: list[tuple[list[str], dict[str, str]]] = []
        run = subprocess.run

        def noted(command: list[str], **options: Any) -> Any:
            self.all.append((command, options["env"]))
            return run(command, **options)

        monkeypatch.setattr("swarm_cafe.repo.git.subprocess.run", noted)


@pytest.fixture
def service(tmp_path: Path) -> Generator[GitOverHttp]:
    """It has an empty repository, `shop.git`."""
    (tmp_path / "there").mkdir()
    Git(tmp_path / "there/shop.git").run("init", "--quiet", "--bare", "--initial-branch=main")
    with git_over_http(tmp_path / "there", "the-right-token") as there:
        yield there


def with_a_commit(git: Git) -> str:
    git.run("init", "--quiet", "--bare")
    tree = git.run("mktree").decode().strip()
    return git.run("commit-tree", tree, input=b"A change").decode().strip()


def test_git_gets_the_token_only_from_its_environment(
    tmp_path: Path, service: GitOverHttp, monkeypatch: pytest.MonkeyPatch
):
    started = Started(monkeypatch)
    git = Git(tmp_path / "repo.git", lambda: "the-right-token", service.url)
    commit = with_a_commit(git)
    git.run("push", "--quiet", f"{service.url}/shop.git", f"{commit}:refs/heads/main")
    assert git.run("ls-remote", f"{service.url}/shop.git", "refs/heads/main").decode().split()[0] == commit
    assert set(service.given) == {"the-right-token"}
    for command, variables in started.all:
        there = command[-1] == "refs/heads/main" or "push" in command
        assert variables.get("SWARM_GIT_TOKEN") == ("the-right-token" if there else None)  # only who needs it
        assert "the-right-token" not in " ".join(command)
        assert ("credential" in " ".join(command)) == there

    service.token = "another"
    with pytest.raises(GitFailed, match="Authentication failed") as failed:
        git.run("push", f"{service.url}/shop.git", f"{commit}:refs/heads/other")
    assert "the-right-token" not in str(failed.value)


def test_without_a_token_git_has_no_helper(tmp_path: Path, service: GitOverHttp, monkeypatch: pytest.MonkeyPatch):
    started = Started(monkeypatch)
    with pytest.raises(GitFailed):
        Git(tmp_path / "repo.git").run("ls-remote", f"{service.url}/shop.git")
    ((command, variables),) = started.all
    assert "credential" not in " ".join(command) and "SWARM_GIT_TOKEN" not in variables


def test_no_other_server_gets_the_token(tmp_path: Path, service: GitOverHttp):
    """Files of the project can name one, such as those of Git LFS."""
    with pytest.raises(GitFailed):
        Git(tmp_path / "repo.git", lambda: "the-right-token").run("ls-remote", f"{service.url}/shop.git")
    assert service.given == []


def test_a_token_that_ended_during_a_push(tmp_path: Path, service: GitOverHttp):
    tokens = iter(["one-that-ended", "the-right-token"])
    git = Git(tmp_path / "repo.git", lambda: next(tokens), service.url)
    commit = with_a_commit(git)
    git.run("push", "--quiet", f"{service.url}/shop.git", f"{commit}:refs/heads/main")
    assert service.given[0] == "one-that-ended" and service.given[-1] == "the-right-token"
    assert Git(service.folder / "shop.git").run("rev-parse", "main").decode().strip() == commit


def test_a_token_that_ended_between_the_question_and_the_upload(tmp_path: Path, service: GitOverHttp):
    """Git says it in other words then."""
    service.refuses_uploads_of = service.token
    refused, tokens = list[str](), iter(["the-right-token", "a-new-one"])

    def forget(token: str) -> None:
        refused.append(token)
        service.token = "a-new-one"

    git = Git(tmp_path / "repo.git", lambda: next(tokens), service.url, forget)
    commit = with_a_commit(git)
    git.run("push", "--quiet", f"{service.url}/shop.git", f"{commit}:refs/heads/main")
    assert refused == ["the-right-token"]
    assert Git(service.folder / "shop.git").run("rev-parse", "main").decode().strip() == commit


def test_the_same_token_isnt_tried_twice(tmp_path: Path, service: GitOverHttp):
    git = Git(tmp_path / "repo.git", lambda: "a-wrong-one", service.url)
    with pytest.raises(GitFailed, match="Authentication failed"):
        git.run("ls-remote", f"{service.url}/shop.git")
    assert service.given == ["a-wrong-one"]


# ---- projects -------------------------------------------------------------------------------------------------------


def test_what_kind_of_project_is_refused(tmp_path: Path, project: Project):
    def problems(address: str, main_branch: str = "main") -> str:
        (problem,) = Manager(tmp_path / "new", address, main_branch).problems()
        return problem

    assert Manager(tmp_path / "new", str(project.path)).problems() == []
    assert "there is no folder" in problems(str(tmp_path / "nowhere"))
    (tmp_path / "empty").mkdir()
    assert "can't be read as a Git repository" in problems(str(tmp_path / "empty"))
    assert "there is no branch master in" in problems(str(project.path), "master")
    assert not (tmp_path / "new").exists()


def test_the_central_copy_has_main_and_nobody_elses_branches(manager: Manager, project: Project):
    project.git("tag", "swarm/epic-1")  # would be taken for the branch
    manager.sync()
    assert manager.branches() == []
    assert manager.show("tag") == "v1"
    assert manager.show("rev-parse", "HEAD") == project.git("rev-parse", "main")
    project.save({"b.txt": "b\n"}, "third")
    manager.sync()
    assert manager.show("rev-parse", "HEAD") == project.git("rev-parse", "main")


def test_locks_of_a_killed_git_are_removed_at_the_start(manager: Manager, restarted: Callable[[], Manager]):
    manager.prepare(EPIC, 3)
    locks = ["worktrees/1/index.lock", "worktrees/1/HEAD.lock", "refs/heads/swarm/task-3.lock", "packed-refs.lock"]
    write(manager.repo, dict.fromkeys(locks, ""))
    after = restarted()
    after.sync()
    after.build(3, {"b.txt": "b\n"})
