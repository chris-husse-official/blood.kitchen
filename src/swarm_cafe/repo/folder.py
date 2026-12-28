"""The project's folder: it has the main branch checked out and nothing else in it, and the swarm keeps it that way.

It's yours too, at any moment. So whatever isn't committed there stays as it is, none of its hooks run, and your own Git
settings count: they say, for example, which files are ignored.
"""

import json
import os
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
from typing import Concatenate, cast

from swarm_cafe.repo import lfs
from swarm_cafe.repo.central import names, shown
from swarm_cafe.repo.git import Git, GitFailed

SETTINGS = {
    "core.hooksPath": "/dev/null",
    "core.fsmonitor": "false",
    "gc.auto": "0",
    "maintenance.auto": "false",
    "protocol.version": "2",  # with it, a commit can be fetched that no branch names
    "submodule.recurse": "false",
}
PAUSE = 0.05  # seconds between two looks at a lock
PAUSES = 10  # after so many, a lock is in the way. Most of Git's own are gone long before
# What Git leaves in its own folder while something isn't finished
UNFINISHED = {
    "MERGE_HEAD": "an unfinished merge",
    "rebase-merge": "an unfinished rebase",
    "rebase-apply": "an unfinished rebase",
    "CHERRY_PICK_HEAD": "an unfinished cherry-pick",
    "REVERT_HEAD": "an unfinished revert",
    "sequencer": "an unfinished cherry-pick or revert",
    "BISECT_LOG": "an unfinished bisect",
}


class State(str):
    """Something in the way that is no file, such as an unfinished merge."""


class InTheWay(Exception):
    def __init__(self, files: tuple[str, ...]):
        changed = ", ".join(one for one in files if not isinstance(one, State))
        others = "; ".join(one for one in files if isinstance(one, State))
        changes = changed and f"uncommitted changes in the project's folder: {changed}"
        super().__init__("; ".join(part for part in (changes, others and f"in the project's folder: {others}") if part))
        self.files = files


def _alone[**P, R](method: Callable[Concatenate[ProjectFolder, P], R]) -> Callable[Concatenate[ProjectFolder, P], R]:
    """Waits until no other thread uses the folder, and keeps the others out meanwhile."""

    @wraps(method)
    def waits(self: ProjectFolder, *args: P.args, **kwargs: P.kwargs) -> R:
        with self.lock:
            return method(self, *args, **kwargs)

    return waits


class ProjectFolder:
    def __init__(self, path: Path, branch: str, central: Git, note: Path):
        """`note`: a file that is there while the folder is being updated, and says from where to where."""
        self._path = path.absolute()
        self._name = branch
        self._branch = f"refs/heads/{branch}"
        self._central = central
        self._note = note
        self.lock = threading.RLock()  # the loop looks while the thread of an epic merges

    def reached(self, point: str) -> None:
        """Does nothing. Tests stop it here."""

    @contextmanager
    def unless_busy(self) -> Generator[bool]:
        """Whether no other thread uses the folder now. Then none does until the end of this. It never waits."""
        free = self.lock.acquire(blocking=False)
        try:
            yield free
        finally:
            if free:
                self.lock.release()

    def problems(self) -> list[str]:
        """Why it can't be the folder of a project. Changes nothing."""
        if self._git("rev-parse", "--is-bare-repository").strip() == b"true":
            where = f"project: {self._path} is a repository without any files checked out"
            return [f"{where}. Give the path of an ordinary folder of it"]
        return []

    @_alone
    def look(self) -> tuple[str, ...]:
        """What is in the way, and nothing if the main branch is checked out now without any changes.

        Before that, it finishes an update of its own that was interrupted, and switches a clean folder to the branch.
        """
        lock = self._lock()
        if lock is not None:  # Git couldn't change anything here, so what was interrupted can't be finished either
            return (lock,) if self._note.exists() else (lock, *self._unfinished(), *self._uncommitted())
        yours = self._finish()
        if yours:
            return yours
        found = [*self._unfinished(), *self._uncommitted()]
        here = self._here()
        if here == self._branch:
            return tuple(found)
        if here is None and not self._on_a_branch():
            commit = self._commit("HEAD")
            assert commit is not None  # HEAD names it
            found.append(State(f"the commit {commit[:12]}, which is on no branch"))
        if found:
            return tuple(found)
        return self._switch()

    @_alone
    def take(self, new: str, old: str) -> bool:
        """Moves the main branch and the files from `old` to `new`, unless it isn't at `old` any more.

        `InTheWay` when something is. It can be done again after a crash.
        """
        if files := self.look():
            raise InTheWay(files)
        self.reached("looked")
        now = self._commit(self._branch)
        if now != old:
            return self._has(new)
        self.reached("compared")
        self._fetch(new)
        self.reached("fetched")
        if files := self._hidden(old, new):
            raise InTheWay(files)
        self._write_note(old, new)
        self.reached("noted")
        try:
            self._git("merge", "--quiet", "--ff-only", "--no-autostash", "--no-overwrite-ignore", new)
        except GitFailed:
            self._give_up(old, new)
            files = self.look()  # which finishes it after all, if a part of it was done
            if self._commit(self._branch) == old:
                if files:
                    raise InTheWay(files) from None
                raise
        self.reached("merged")
        self._note.unlink(missing_ok=True)
        return self._commit(self._branch) == new or self._has(new)

    @_alone
    def half_done(self) -> str | None:
        """What the main branch becomes once an update that was interrupted is finished. `look` tries that."""
        note = self._read_note()
        return None if note is None else note[1]

    # ---- what is in the way -----------------------------------------------------------------------------------------

    def _lock(self) -> State | None:
        """That of another Git, which may still be running. It's never removed: only you know whether it is."""
        lock, pauses = self._git_folder() / "index.lock", 0
        while lock.exists():
            if pauses == PAUSES:
                how = "Another Git is using the folder, or was killed there. If none is running any more, remove"
                return State(f"a lock of Git. {how} {lock}")
            time.sleep(PAUSE)
            pauses += 1
        return None

    def _git_folder(self) -> Path:
        return Path(os.fsdecode(self._git("rev-parse", "--absolute-git-dir")).rstrip("\n"))

    def _unfinished(self) -> list[str]:
        folder = self._git_folder()
        return [State(what) for what in dict.fromkeys(w for name, w in UNFINISHED.items() if (folder / name).exists())]

    def _uncommitted(self) -> list[str]:
        """Changed, staged, new and deleted files. A new folder is only named itself."""
        options = ("--porcelain=v1", "-z", "--no-renames", "--untracked-files=normal", "--ignore-submodules=dirty")
        return [shown(entry[3:]) for entry in names(self._git("status", *options))]

    def _here(self) -> str | None:
        """The branch that is checked out."""
        return self._git("symbolic-ref", "--quiet", "HEAD", ok=(0, 1)).decode().strip() or None

    def _on_a_branch(self) -> bool:
        there = ("refs/heads", "refs/remotes")
        return bool(self._git("for-each-ref", "--count=1", "--contains=HEAD", "--format=%(refname)", *there).strip())

    @_alone
    def overwritten(self, new: str, old: str) -> tuple[str, ...]:
        """The ignored files that `take` with these two would find in the way. `look` doesn't see them."""
        if self._commit(self._branch) != old or self._commit(new) is None:
            return ()
        return self._hidden(old, new)

    def _hidden(self, old: str, new: str) -> tuple[str, ...]:
        """Ignored files where `new` has one of its own. They aren't changes, but they would be overwritten."""
        there: set[str] = set()
        for name in self._changed(old, new, only="A"):
            above = Path(name).parents[:-1]
            there |= {one for one in (name, *map(str, above)) if self._is_something(one, or_folder=one == name)}
        if not there:
            return ()
        found = names(self._git("--literal-pathspecs", "ls-files", "--others", "-z", "--", *sorted(there)))
        return tuple(sorted(shown(name) for name in found))

    def _is_something(self, name: str, *, or_folder: bool) -> bool:
        path = self._path / name
        return os.path.lexists(path) and (or_folder or path.is_symlink() or not path.is_dir())

    # ---- changing it ------------------------------------------------------------------------------------------------

    def _switch(self) -> tuple[str, ...]:
        """To the main branch. Nothing is uncommitted, and the other branch stays."""
        old, new = self._commit("HEAD"), self._commit(self._branch)
        if new is None:
            raise GitFailed(f"there is no branch {self._name} in {self._path}")
        if old is not None:
            if files := self._hidden(old, new):
                return files
            self._write_note(old, new)
        try:
            self._git("switch", "--quiet", "--no-guess", "--no-overwrite-ignore", self._name)
        except GitFailed:
            if old is not None:
                self._give_up(old, new)
            raise
        self._note.unlink(missing_ok=True)
        return ()

    def _write_note(self, old: str, new: str) -> None:
        """It's on the disk before anything else is."""
        self._note.parent.mkdir(parents=True, exist_ok=True)
        half = self._note.with_name(f".{self._note.name}.new")
        with half.open("w") as file:
            file.write(json.dumps({"old": old, "new": new}))
            file.flush()
            os.fsync(file.fileno())
        os.replace(half, self._note)
        folder = os.open(self._note.parent, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)

    def _read_note(self) -> tuple[str, str] | None:
        """From which commit to which one."""
        try:
            said = cast(dict[str, str], json.loads(self._note.read_text()))
        except FileNotFoundError:
            return None
        return said["old"], said["new"]

    def _give_up(self, old: str, new: str) -> None:
        """Git refused an update. It looks before it touches anything, so usually nothing is half done."""
        between = self._changed(old, new)
        if not (self._differs(old, between) & set(between)) - self._differs(new, between):
            self._note.unlink(missing_ok=True)

    def _finish(self) -> tuple[str, ...]:
        """Finishes an update that was interrupted. What is in the way of that is given back, and nothing is touched."""
        note = self._read_note()
        if note is None:
            return ()
        (old, new), branch = note, self._commit(self._branch)
        # The files come before the branch. So once HEAD isn't at `old` any more, they are all there, or it was you
        if self._commit("HEAD") == old != new and branch in (old, new):
            if self._commit(new) is None:  # no branch has it yet, so you can have cleaned it up
                self._fetch(new)
            if yours := self._neither(old, new):
                return yours
            self._git("read-tree", "--reset", "-u", new)
            if branch == old:
                self._git("update-ref", "-m", "swarm.cafe: finish an update", self._branch, new, old)
            self._git("symbolic-ref", "-m", "swarm.cafe: finish an update", "HEAD", self._branch)
        self._note.unlink()
        return ()

    def _neither(self, old: str, new: str) -> tuple[str, ...]:
        """What is neither as in `old` nor as in `new`, in the files or staged."""
        between = self._changed(old, new)
        files = self._differs(old, between) & self._differs(new, between)
        staged = set(self._staged(old)) & set(self._staged(new))
        return tuple(sorted(shown(name) for name in files | staged))

    def _differs(self, commit: str, between: list[str]) -> set[str]:
        """The files that aren't as in this commit, and new ones."""
        with self._index(commit) as index:
            self._git("update-index", "-q", "--really-refresh", index=index, ok=(0, 1))
            found = names(self._git("diff-files", "--name-only", "-z", "--ignore-submodules=dirty", index=index))
            found += names(self._git("ls-files", "--others", "--exclude-standard", "-z", index=index))
            has = set(names(self._git("ls-files", "-z", index=index)))
        # Git doesn't name a new file that is ignored
        return set(found) | {name for name in between if name not in has and os.path.lexists(self._path / name)}

    def _staged(self, commit: str) -> list[str]:
        return names(self._git("diff-index", "--cached", "--name-only", "-z", "--no-renames", commit))

    @contextmanager
    def _index(self, commit: str) -> Generator[Path]:
        """As if this commit was checked out, beside the real one."""
        with tempfile.TemporaryDirectory(prefix="swarm-cafe-") as folder:
            index = Path(folder) / "index"
            self._git("read-tree", commit, index=index)
            yield index

    # ---- Git --------------------------------------------------------------------------------------------------------

    def _fetch(self, commit: str) -> None:
        """From the central copy, with what Git LFS keeps of it. Whether you see that content or only where it's kept,
        your own settings say."""
        fetch = ("fetch", "--quiet", "--no-tags", "--no-prune", "--no-write-fetch-head", "--no-recurse-submodules")
        self._git(*fetch, "--", str(self._central.repo), commit)
        lfs.push_to_folder(self._central, commit)

    def _has(self, new: str) -> bool:
        """Whether this commit is in the main branch."""
        if self._commit(new) is None:
            return False
        count = self._git("rev-list", "--count", "--max-count=1", new, f"^{self._branch}")
        return count.strip() == b"0"

    def _commit(self, name: str) -> str | None:
        found = self._git("rev-parse", "--verify", "--quiet", f"{name}^{{commit}}", ok=(0, 1, 128))
        return found.decode().strip() or None

    def _changed(self, old: str, new: str, only: str = "") -> list[str]:
        which = [f"--diff-filter={only}"] if only else []
        return names(self._git("diff-tree", "-r", "-z", "--no-renames", "--name-only", *which, old, new))

    def _git(self, *args: str, index: Path | None = None, ok: tuple[int, ...] = (0,)) -> bytes:
        settings = [part for name, value in SETTINGS.items() for part in ("-c", f"{name}={value}")]
        variables = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        # Without a lock where one can be left out, so that it's never in the way of what you do there
        variables |= {"GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
        if index is not None:
            variables["GIT_INDEX_FILE"] = str(index)
        done = subprocess.run(
            ["git", *settings, *args],
            cwd=self._path,
            env=variables,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            process_group=0,  # Ctrl-C is for the swarm, and this is finished first
        )
        if done.returncode not in ok:
            said = done.stderr.decode(errors="replace").strip() or f"exit code {done.returncode}"
            raise GitFailed(f"git {args[0]} failed in {self._path}: {said}")
        return done.stdout


class NoFolder:
    """For a project on a service: nothing is ever in the way there, and nothing is half done."""

    @contextmanager
    def unless_busy(self) -> Generator[bool]:
        yield True

    def look(self) -> tuple[str, ...]:
        return ()

    def overwritten(self, new: str, old: str) -> tuple[str, ...]:
        return ()

    def half_done(self) -> str | None:
        return None
