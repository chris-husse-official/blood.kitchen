"""Git runs with no settings but the swarm's own, and what kind of project it can read."""

import subprocess
import threading
from collections.abc import Callable, Generator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from swarm_cafe.repo.git import Git, GitFailed, LedAway
from tests.repo.conftest import EPIC, Manager, Project, write


@pytest.fixture
def private() -> Generator[str]:
    """The address of a server that wants a sign-in, as GitHub does for a private project."""

    class Refuse(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="private"')
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Refuse)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/me/shop.git"
    server.shutdown()
    server.server_close()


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


# ---- projects -------------------------------------------------------------------------------------------------------


def test_what_kind_of_project_is_refused(tmp_path: Path, project: Project, private: str):
    def problems(address: str, main_branch: str = "main") -> str:
        (problem,) = Manager(tmp_path / "new", address, main_branch).problems()
        return problem

    assert Manager(tmp_path / "new", str(project.path)).problems() == []
    assert "there is no folder" in problems(str(tmp_path / "nowhere"))
    (tmp_path / "empty").mkdir()
    assert "can't be read as a Git repository" in problems(str(tmp_path / "empty"))
    assert "there is no branch master in" in problems(str(project.path), "master")
    assert "can't sign in over HTTPS yet. Use its address over SSH" in problems(private)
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
