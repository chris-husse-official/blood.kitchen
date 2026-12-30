"""Running Git so that nothing in a worktree, and none of your own settings, decides what runs."""

import os
import re
import signal
import stat
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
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
    # one that is made in the background would wait for a passphrase that nobody types
    "commit.gpgSign": "false",
}
_REMOTE = ("fetch", "push", "ls-remote", "lfs fetch", "lfs push", "lfs smudge")  # what can need a token
# a connection that went dead without a word ends after a minute, else nothing would ever be tried again
_PATIENCE = {"http.lowSpeedLimit": "1", "http.lowSpeedTime": "60"}
# the same over SSH, which never asks for anything: neither for a password nor whether it's the right machine
_SSH = "ssh -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=15 -o ServerAliveCountMax=4"
_LOOKS = 0.2  # seconds until it's looked again whether a command has to end
# what Git says about how far it is, which isn't why something went wrong
_PROGRESS = re.compile(r"(?:remote: )?(?:Enumerating objects|Total \d+|.*: +\d+% \(\d+/\d+\))")
_TOKEN = "SWARM_GIT_TOKEN"
# at the first question, or once the upload began. The last one is from Git LFS
_REFUSED = re.compile(rb"Authentication failed|HTTP 401|too many authentication attempts")
_SIGNED = re.compile(r"(https?://[^\s\"'?]+)\?[^\s\"']*")  # an address where Git LFS keeps a file can let anybody in
# Git asks it for a name and a password, and it has them from the environment. `get` is what Git calls it with then
_HELPER = f'!f() {{ test "$1" = get && echo username=x-access-token && echo "password=${_TOKEN}"; }}; f'


@dataclass(frozen=True)
class Person:
    """Who the commits are from."""

    name: str
    address: str


SAY_WHO = 'Run `git config --global user.name "<your name>"` and `git config --global user.email <your address>`'


def person_of_machine() -> Person | None:
    """Whoever Git takes your own commits for, in any folder. None: it doesn't know a name or an address."""
    name, address = (_yours(key) for key in ("user.name", "user.email"))
    return Person(name, address) if name and address else None


def _yours(key: str) -> str:
    variables = {name: value for name, value in os.environ.items() if name not in ("GIT_DIR", "GIT_WORK_TREE")}
    asked = ["git", "config", "--get", key]
    done = subprocess.run(asked, cwd="/", env=variables, stdin=subprocess.DEVNULL, capture_output=True, check=False)
    return done.stdout.decode(errors="replace").strip()


class GitFailed(Exception):
    pass


class TookTooLong(GitFailed):
    """It was given a limit, and was ended then."""


class Stopped(GitFailed):
    """Whoever wanted to know it doesn't any more."""


class LedAway(GitFailed):
    """In place of a worktree there is something else, such as a link to another folder. Nothing there is touched."""


def is_folder(path: Path) -> bool:
    """A link to one isn't."""
    try:
        return stat.S_ISDIR(path.lstat().st_mode)
    except FileNotFoundError, NotADirectoryError:
        return False


def make_sure(worktree: Path) -> None:
    """Agents can put something else in its place or in that of the folder around it, such as a link to one of yours."""
    for folder in (worktree.parent, worktree):
        if not is_folder(folder):
            raise LedAway(f"{folder} isn't a folder of the swarm any more")


def remove_old_locks(repo: Path) -> None:
    """Those of a Git that was killed. Later ones belong to a Git that is still running."""
    for locks in (repo.glob("*.lock"), repo.glob("worktrees/*/*.lock"), repo.glob("refs/**/*.lock")):
        for lock in list(locks):
            lock.unlink()


class Git:
    """Git on one central copy, which doesn't have to exist yet."""

    def __init__(
        self,
        repo: Path,
        token: Callable[[], str] | None = None,
        service: str = "https://github.com",
        forget: Callable[[str], None] = lambda _: None,
        settings: Mapping[str, str] | None = None,
        limit: float | None = None,
        person: Person | None = None,
        stop: threading.Event | None = None,
        until: float | None = None,
        silence: float | None = None,
    ):
        """`token` is asked for before everything that reaches a remote, and what it raises gets through. `service`:
        the only place that gets the token, since files of a project can name others. `forget` hears of a token that
        was refused, before `token` is asked for another one. `settings`: those of the project (lfs.py). `limit`:
        the seconds that each command may take. `person`: who all commits are from, whoever made them here. `stop`:
        once it's set, no command begins any more, and one that waits for a remote ends. `until`: when all of them have
        ended, by `time.monotonic`. `silence`: the seconds for which nothing may come from a remote."""
        self.repo = repo.absolute()
        self._token = token
        self._service = service
        self._forget = forget
        self._settings = SETTINGS | dict(settings or {})
        self._limit = limit
        self._stop = stop
        self._until = until
        self._silence = silence
        self.person = person

    def folder(self, worktree: Path) -> Path:
        """What Git keeps about a worktree. It's in the central copy, where no agent can write.

        The worktrees of all repositories are beside each other in one folder, and that has the name that tells one
        worktree of this repository from another."""
        return self.repo / "worktrees" / worktree.parent.name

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
        inside: Path | None = None,
        at: int | None = None,
    ) -> bytes:
        """`author`: only counts when the commits are from no person. `at`: when a commit is made, in seconds.

        `head_of`: a worktree of which only HEAD is read or changed. Its files don't matter for that.

        `inside`: the folder with the files, for a repository that has them beside its own folder `.git`.

        `attributes`: the commit whose `.gitattributes` count, for what is done without a worktree. Else none do.
        """
        if self._until is not None and time.monotonic() >= self._until:
            raise TookTooLong(f"git {args[0]} wasn't started, since the time was up")
        if self._stop is not None and self._stop.is_set():
            raise Stopped(f"git {args[0]} wasn't started, since nobody waits for it any more")
        if worktree is not None:
            make_sure(worktree)
        token = self._token() if self._token is not None and _reaches_a_remote(args) else None
        variables = self._variables(worktree, head_of, index, author, at)
        done = self._started(args, worktree, variables, input, attributes, token, inside)
        if token is not None and self._token is not None and _REFUSED.search(done.stderr):
            self._forget(token)
            another = self._token()  # it can have ended meanwhile, and then nothing has been changed there
            if another != token:
                done = self._started(args, worktree, variables, input, attributes, another, inside)
        if done.returncode not in ok:
            said = done.stderr.decode(errors="replace").strip() or f"exit code {done.returncode}"
            said = _SIGNED.sub(r"\1", said)
            raise GitFailed(f"git {args[0]} failed: {said}")
        return done.stdout

    def _started(
        self,
        args: tuple[str, ...],
        worktree: Path | None,
        variables: Mapping[str, str],
        input: bytes | None,
        attributes: str | None,
        token: str | None,
        inside: Path | None,
    ) -> subprocess.CompletedProcess[bytes]:
        settings, variables = self._settings, dict(variables)
        if _reaches_a_remote(args):
            settings = settings | _PATIENCE
        if attributes is not None:
            variables["GIT_ATTR_SOURCE"] = attributes
        if token is not None:
            settings = settings | {f"credential.{self._service}.helper": _HELPER}
            variables[_TOKEN] = token
        options = [part for name, value in settings.items() for part in ("-c", f"{name}={value}")]
        command = ["git", *options, *args]
        if self._silence is not None and input is None and _reaches_a_remote(args):
            # else a file that comes slowly is nowhere to be seen until all of it is there
            command[1:1] = ["-c", "fetch.unpackLimit=1"]
            return self._while_something_comes(command, args[0], variables, self._silence)
        with subprocess.Popen(
            command,
            cwd=worktree
            or inside
            or ("/" if attributes is None else self.repo),  # a merge can need a place for its own files
            env=variables,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            process_group=0,  # Ctrl-C is for the swarm, which then still has work to save
        ) as process:
            try:
                stop = self._stop if _reaches_a_remote(args) else None
                out, said = _answer(process, input, self._left(), stop)
            except BaseException as error:
                _kill(process)
                if isinstance(error, subprocess.TimeoutExpired):
                    how = "until the time was up" if self._limit is None else f"longer than {self._limit:g} seconds"
                    raise TookTooLong(f"git {args[0]} took {how}") from None
                raise
        return subprocess.CompletedProcess(process.args, process.returncode, out, said)

    def _left(self) -> float | None:
        """The seconds that a command has which starts now."""
        left = None if self._until is None else max(0.0, self._until - time.monotonic())
        return min((one for one in (self._limit, left) if one is not None), default=None)

    def _while_something_comes(
        self, command: list[str], name: str, variables: Mapping[str, str], silence: float
    ) -> subprocess.CompletedProcess[bytes]:
        """However long it takes. What comes is what it says, and what it writes into the copy."""
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as said:
            with subprocess.Popen(
                command, cwd="/", env=variables, stdin=subprocess.DEVNULL, stdout=out, stderr=said, process_group=0
            ) as process:
                seen, since = -1, time.monotonic()
                try:
                    while process.poll() is None:
                        if self._stop is not None and self._stop.is_set():
                            raise Stopped("nobody waits for its answer any more")
                        there = os.fstat(out.fileno()).st_size + os.fstat(said.fileno()).st_size + _size(self.repo)
                        if there != seen:
                            seen, since = there, time.monotonic()
                        elif time.monotonic() - since > silence:
                            raise TookTooLong(f"git {name} got nothing for {silence:g} seconds")
                        with suppress(subprocess.TimeoutExpired):
                            process.wait(_LOOKS)
                except BaseException:
                    _kill(process)
                    raise
            for file in (out, said):
                file.seek(0)
            lines = re.split(rb"[\r\n]+", said.read())
            why = b"\n".join(line for line in lines if not _PROGRESS.match(line.decode(errors="replace")))
            return subprocess.CompletedProcess(command, process.returncode, out.read(), why)

    def _variables(
        self, worktree: Path | None, head_of: Path | None, index: Path | None, author: str, at: int | None
    ) -> dict[str, str]:
        variables = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        about = worktree or head_of
        name, email = author, f"{author}@swarm.cafe.invalid"
        if self.person is not None:
            name, email = self.person.name, self.person.address
        variables |= {
            "GIT_DIR": str(self.folder(about) if about else self.repo),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_ATTR_NOSYSTEM": "1",
            # nothing may wait for somebody to type a password
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_NO_LAZY_FETCH": "1",  # what a copy was fetched without is missing there, and nobody asks for it
            "GIT_ASKPASS": "",
            "GIT_SSH_COMMAND": _SSH,
            "GIT_AUTHOR_NAME": name,
            "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_NAME": name,
            "GIT_COMMITTER_EMAIL": email,
            "LC_ALL": "C",
        }
        if worktree:
            variables["GIT_WORK_TREE"] = str(worktree)
        if at is not None:
            variables |= {"GIT_AUTHOR_DATE": f"{at} +0000", "GIT_COMMITTER_DATE": f"{at} +0000"}
        if index:
            variables["GIT_INDEX_FILE"] = str(index)
        return variables


def _kill(process: subprocess.Popen[bytes]) -> None:
    """With what it has started, such as `ssh`."""
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)


def _size(repo: Path) -> int:
    """Of what is being fetched into this copy: its packs, and the files of Git LFS."""
    found = 0
    for folder in (repo / "objects" / "pack", repo / "lfs"):
        for path, _, names in os.walk(folder):
            for name in names:
                with suppress(FileNotFoundError):
                    found += os.lstat(os.path.join(path, name)).st_size
    return found


def _answer(
    process: subprocess.Popen[bytes], input: bytes | None, limit: float | None, stop: threading.Event | None
) -> tuple[bytes, bytes]:
    """What it printed. Raises `TimeoutExpired` after the limit, and `Stopped`."""
    if stop is None:
        return process.communicate(b"" if input is None else input, limit)
    end = None if limit is None else time.monotonic() + limit
    while not stop.is_set():
        try:
            return process.communicate(input, _LOOKS if end is None else max(0, min(_LOOKS, end - time.monotonic())))
        except subprocess.TimeoutExpired:
            if end is not None and time.monotonic() >= end:
                raise
            input = None  # it goes on with what it got the first time
    raise Stopped("nobody waits for its answer any more")


def _reaches_a_remote(args: tuple[str, ...]) -> bool:
    return " ".join(args[:2] if args[0] == "lfs" else args[:1]) in _REMOTE
