"""Running Git so that nothing in a worktree, and none of your own settings, decides what runs."""

import os
import re
import stat
import subprocess
from collections.abc import Callable, Mapping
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
_REMOTE = ("fetch", "push", "ls-remote", "lfs fetch", "lfs push")  # what can need a token
# a connection that went dead without a word ends after a minute, else nothing would ever be tried again
_PATIENCE = {"http.lowSpeedLimit": "1", "http.lowSpeedTime": "60"}
_TOKEN = "SWARM_GIT_TOKEN"
# at the first question, or once the upload began. The last one is from Git LFS
_REFUSED = re.compile(rb"Authentication failed|HTTP 401|too many authentication attempts")
_SIGNED = re.compile(r"(https?://[^\s\"'?]+)\?[^\s\"']*")  # an address where Git LFS keeps a file can let anybody in
# Git asks it for a name and a password, and it has them from the environment. `get` is what Git calls it with then
_HELPER = f'!f() {{ test "$1" = get && echo username=x-access-token && echo "password=${_TOKEN}"; }}; f'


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

    def __init__(
        self,
        repo: Path,
        token: Callable[[], str] | None = None,
        service: str = "https://github.com",
        forget: Callable[[str], None] = lambda _: None,
        settings: Mapping[str, str] | None = None,
    ):
        """`token` is asked for before everything that reaches a remote, and what it raises gets through. `service`:
        the only place that gets the token, since files of a project can name others. `forget` hears of a token that
        was refused, before `token` is asked for another one. `settings`: those of the project (lfs.py)."""
        self.repo = repo.absolute()
        self._token = token
        self._service = service
        self._forget = forget
        self._settings = SETTINGS | dict(settings or {})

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
        attributes: str | None = None,
    ) -> bytes:
        """`head_of`: a worktree of which only HEAD is read or changed. Its files don't matter for that.

        `attributes`: the commit whose `.gitattributes` count, for what is done without a worktree. Else none do.
        """
        if worktree is not None:
            make_sure(worktree)
        token = self._token() if self._token is not None and _reaches_a_remote(args) else None
        done = self._started(args, worktree, head_of, index, input, author, attributes, token)
        if token is not None and self._token is not None and _REFUSED.search(done.stderr):
            self._forget(token)
            another = self._token()  # it can have ended meanwhile, and then nothing has been changed there
            if another != token:
                done = self._started(args, worktree, head_of, index, input, author, attributes, another)
        if done.returncode not in ok:
            said = done.stderr.decode(errors="replace").strip() or f"exit code {done.returncode}"
            said = _SIGNED.sub(r"\1", said)
            raise GitFailed(f"git {args[0]} failed: {said}")
        return done.stdout

    def _started(
        self,
        args: tuple[str, ...],
        worktree: Path | None,
        head_of: Path | None,
        index: Path | None,
        input: bytes | None,
        author: str,
        attributes: str | None,
        token: str | None,
    ) -> subprocess.CompletedProcess[bytes]:
        settings, variables = self._settings, self._variables(worktree, head_of, index, author)
        if _reaches_a_remote(args):
            settings = settings | _PATIENCE
        if attributes is not None:
            variables["GIT_ATTR_SOURCE"] = attributes
        if token is not None:
            settings = settings | {f"credential.{self._service}.helper": _HELPER}
            variables[_TOKEN] = token
        options = [part for name, value in settings.items() for part in ("-c", f"{name}={value}")]
        return subprocess.run(
            ["git", *options, *args],
            cwd=worktree or ("/" if attributes is None else self.repo),  # a merge can need a place for its own files
            env=variables,
            input=b"" if input is None else input,
            capture_output=True,
            process_group=0,  # Ctrl-C is for the swarm, which then still has work to save
        )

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


def _reaches_a_remote(args: tuple[str, ...]) -> bool:
    return " ".join(args[:2] if args[0] == "lfs" else args[:1]) in _REMOTE
