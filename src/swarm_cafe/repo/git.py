"""Running Git so that nothing in a worktree, and none of your own settings, decides what runs."""

import os
import stat
import subprocess
from pathlib import Path

SETTINGS = {
    "core.hooksPath": "/dev/null",
    "core.fsmonitor": "false",
    # Git reads these two from your home folder even without your settings
    "core.attributesFile": "/dev/null",
    "core.excludesFile": "/dev/null",
    # cleaning up in the background would go on after a stop
    "gc.autoDetach": "false",
    "maintenance.autoDetach": "false",
}


class GitFailed(Exception):
    pass


class LedAway(GitFailed):
    """In place of a worktree there is something else, such as a link to another folder. Nothing there is touched."""


def is_folder(path: Path) -> bool:
    """A link to one isn't."""
    try:
        return stat.S_ISDIR(path.lstat().st_mode)
    except FileNotFoundError, NotADirectoryError:
        return False


def make_sure(worktree: Path) -> None:
    """Agents can put something else in its place, such as a link to a folder of yours."""
    if not is_folder(worktree):
        raise LedAway(f"{worktree} isn't a folder of the swarm any more")


class Git:
    """Git on one central copy, which doesn't have to exist yet."""

    def __init__(self, repo: Path):
        self.repo = repo.absolute()

    def folder(self, worktree: Path) -> Path:
        """What Git keeps about a worktree. It's in the central copy, where no agent can write."""
        return self.repo / "worktrees" / worktree.name

    def run(
        self,
        *args: str,
        worktree: Path | None = None,
        head_of: Path | None = None,
        index: Path | None = None,
        input: bytes | None = None,
        ok: tuple[int, ...] = (0,),
        author: str = "swarm",
    ) -> bytes:
        """`head_of`: a worktree of which only HEAD is read or changed. Its files don't matter for that."""
        if worktree is not None:
            make_sure(worktree)
        settings = [part for name, value in SETTINGS.items() for part in ("-c", f"{name}={value}")]
        done = subprocess.run(
            ["git", *settings, *args],
            cwd=worktree or "/",
            env=self._variables(worktree, head_of, index, author),
            input=b"" if input is None else input,
            capture_output=True,
            process_group=0,  # Ctrl-C is for the swarm, which then still has work to save
        )
        if done.returncode not in ok:
            said = done.stderr.decode(errors="replace").strip() or f"exit code {done.returncode}"
            raise GitFailed(f"git {args[0]} failed: {said}")
        return done.stdout

    def _variables(
        self, worktree: Path | None, head_of: Path | None, index: Path | None, author: str
    ) -> dict[str, str]:
        variables = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        about = worktree or head_of
        email = f"{author}@swarm.cafe.invalid"
        variables |= {
            "GIT_DIR": str(self.folder(about) if about else self.repo),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_ATTR_NOSYSTEM": "1",
            # nothing may wait for somebody to type a password
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": "",
            "GIT_SSH_COMMAND": "ssh -o BatchMode=yes",
            "GIT_AUTHOR_NAME": author,
            "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_NAME": author,
            "GIT_COMMITTER_EMAIL": email,
            "LC_ALL": "C",
        }
        if worktree:
            variables["GIT_WORK_TREE"] = str(worktree)
        if index:
            variables["GIT_INDEX_FILE"] = str(index)
        return variables
