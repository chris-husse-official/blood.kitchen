"""The worktree manager: the only one that creates worktrees, switches branches, commits and merges.

It keeps no state of its own. After a crash, everything it needs is in the central copy:

- HEAD of a worktree names a task's branch only while its files belong to that task. While they're being changed, and
  while a merge is being checked, it names a commit.
- The lines at the end of a commit's message say for which ticket and work it was made, and whether it's unfinished.
"""

import os
import shutil
import tempfile
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from swarm_cafe.repo.git import Git, GitFailed

_NOTHING = "0" * 40  # as the old value of a branch: it must not exist yet
_FREE = ""
_LINK = "160000"  # how a tree has a folder that is a repository of its own: only with the id of a commit
_ANY_COMMIT = "1" * 40  # Git doesn't look for it


class NotCheckedOut(Exception):
    """The worktree is missing, or it has something else in it than the task it was asked about."""


@dataclass(frozen=True)
class Checkout:
    path: Path
    git_file: Path  # read-only for agents, like the central copy
    conflicts: tuple[str, ...]  # files the coder has to solve


@dataclass(frozen=True)
class Merge:
    commit: str | None  # None: there are conflicts
    tree: str | None
    onto: str
    conflicts: tuple[str, ...]


@dataclass(frozen=True)
class _Commit:
    id: str
    parents: tuple[str, ...]
    author: str
    ticket: str
    work: str
    unfinished: bool


class Worktrees:
    def __init__(self, repo: Path, folder: Path, project: str, main_branch: str, prefix: str):
        self._git = Git(repo)
        self._folder = folder.absolute()
        self._project = project if _is_address(project) else str(Path(project).absolute())
        self._main_branch = main_branch
        self._main = f"refs/remotes/origin/{main_branch}"
        self._prefix = prefix
        self._lock = threading.RLock()  # for which worktree belongs to whom, and for fetching
        self._unlocked = False

    # ---- the project ------------------------------------------------------------------------------------------------

    def problems(self) -> list[str]:
        """Why this project can't be used. Changes nothing."""
        name, branch = self._project, self._main_branch
        if not _is_address(name) and not Path(name).exists():
            return [f"project: there is no folder {name}. Give the path or the address of a Git repository"]
        try:
            found = self._git.run("ls-remote", "--", name, f"refs/heads/{branch}")
        except GitFailed as failed:
            said = str(failed)
            if any(sign in said for sign in ("could not read Username", "could not read Password", "Authentication")):
                return [
                    f"project: {name} is private or doesn't exist. The swarm can't sign in over HTTPS yet. "
                    "Use its address over SSH, or the path of a copy on this machine"
                ]
            return [f"project: {name} can't be read as a Git repository. {said}"]
        if not found:
            return [f"main_branch: there is no branch {branch} in {name}. Set main_branch to one that exists"]
        return []

    def sync(self) -> None:
        with self._lock:
            self._git.repo.mkdir(parents=True, exist_ok=True)
            self._git.run("init", "--quiet", "--bare", "--template=")
            self._remove_old_locks()
            self._git.run("symbolic-ref", "HEAD", self._main)
            self._git.run("fetch", "--quiet", "--", self._project, f"+refs/heads/{self._main_branch}:{self._main}")
            # a tag named like one of the swarm's branches would be taken for it
            tags = self._git.run("for-each-ref", "--format=%(refname)", f"refs/tags/{self._prefix}*").decode().split()
            for tag in tags:
                self._git.run("update-ref", "-d", tag)

    # ---- before a run -----------------------------------------------------------------------------------------------

    def prepare(self, epic: int, task: int, *, coder: bool = True) -> Checkout:
        """The task's branch in its epic's worktree. Only for a coder, what's new in the epic comes into it first."""
        path = self._take(epic)
        ref = self._task(task)
        tip = self.tip(epic)
        before = self._commit(ref)
        if before is None:
            before = tip
            self._git.run("update-ref", ref, before, _NOTHING)
        merged: str | None = None
        conflicts: tuple[str, ...] = ()
        if coder and not self._contains(before, tip):
            if self._contains(tip, before):
                self._git.run("update-ref", ref, tip, before)
                before = tip
            else:
                merged, conflicts = self._merge_trees(self._short(ref), self._short(self._epic(epic)))
                if not conflicts:
                    message = _message(f"Bring in {self._short(self._epic(epic))}", task)
                    commit = self._commit_tree(merged, (before, tip), message)
                    self._git.run("update-ref", ref, commit, before)
                    before, merged = commit, None
        self._put(path, before)
        if merged is not None:
            self._git.run("read-tree", "--reset", "-u", merged, worktree=path)
            (self._git.folder(path) / "MERGE_HEAD").write_text(tip + "\n")
        self._git.run("symbolic-ref", "HEAD", ref, worktree=path)  # last: from here on, the files are the task's
        tree = merged or f"{before}^{{tree}}"
        left = [*self._marked(epic, self._base(epic, task, path), tree), *self._unsolved(epic, ref, tree)]
        return Checkout(path, path / ".git", tuple(sorted({_shown(name) for name in (*conflicts, *left)})))

    def small(self, ticket: int, commit: str) -> Path:
        """Only the source, for runs that read."""
        path = self._folder / f"small-{ticket}"
        with self._lock:
            self._create(path, commit)
        return path

    # ---- handing in -------------------------------------------------------------------------------------------------

    def tree(self, epic: int) -> str:
        """All files as they are now. `refusals` says whether it may be committed."""
        path = self._path(epic)
        with tempfile.TemporaryDirectory(prefix="swarm-cafe-") as folder:
            index = Path(folder) / "index"
            # with its times, by which Git knows what it has to read again
            shutil.copy2(self._git.folder(path) / "index", index)
            nested = self._nested(path)
            without = [f":(top,exclude,literal){name}" for name in nested]
            self._git.run("add", "--all", "--", ":/", *without, worktree=path, index=index)
            for name in nested:
                # Git can't add what's in there, so the tree only says that it's there
                gone = ["rm", "-r", "--quiet", "--force", "--cached", "--ignore-unmatch", "--", f":(top,literal){name}"]
                self._git.run(*gone, worktree=path, index=index)
                there = ["update-index", "--add", "--cacheinfo", f"{_LINK},{_ANY_COMMIT},{name}"]
                self._git.run(*there, worktree=path, index=index)
            return self._git.run("write-tree", worktree=path, index=index).decode().strip()

    def changed(self, before: str, after: str) -> list[str]:
        """The files that differ between two trees or commits."""
        return [_shown(name) for name in self._changed(before, after)]

    def refusals(self, epic: int, task: int, tree: str, protected: tuple[str, ...]) -> list[str]:
        """Why this tree can't be handed in, for the one who wants to. The files may be others by now."""
        path = self._path_of(epic, task)
        base = self._base(epic, task, path)
        changed = self._changed(base, tree)
        if not changed or not self._anything_new(epic, task, path, tree):
            return ["nothing changed; ask if there is nothing to do"]
        links = self._links(tree)
        wrong = [
            f"{_shown(name)}/.git is a Git repository inside the project. Remove that .git, or the whole folder"
            for name in changed
            if name in links
        ]
        wrong += [
            f"{_shown(name)} is protected, and only the product manager changes it. Put it back as it was"
            for name in changed
            if _matches(name, protected)
        ]
        wrong += [
            f"{_shown(name)} still has conflict marks. Solve the conflict and remove them"
            for name in self._marked(epic, base, tree)
        ]
        return wrong

    def commit(self, epic: int, task: int, work: int, employee: str, message: str, tree: str) -> str:
        """Commits this tree, whatever is in the worktree by now."""
        done = self.committed(task, work)
        if done is not None:
            return done
        return self._save(task, tree, _message(message, task, work), employee, self._path_of(epic, task))

    def committed(self, task: int, work: int) -> str | None:
        """What this work handed in. Unfinished work isn't."""
        if self._commit(self._task(task)) is None:
            return None
        for one in self._commits(self._main, self._task(task)):
            if (one.ticket, one.work, one.unfinished) == (str(task), str(work), False):
                return one.id
        return None

    def save_unfinished(self, epic: int, task: int, work: int, employee: str, how: str) -> str | None:
        """`how` the run ended. None: there is nothing to save, or the run never got its worktree."""
        try:
            path = self._path_of(epic, task)
        except NotCheckedOut:
            return None
        self._remove_nested(path)  # the files in there are kept
        tree = self.tree(epic)
        if tree == self._tree(self._task(task)) and self._merging(path, self._task(task)) is None:
            return None
        message = _message(f"Unfinished: {how}", task, work, unfinished=True)
        return self._save(task, tree, message, employee, path)

    # ---- merging ----------------------------------------------------------------------------------------------------

    def merge(self, epic: int, task: int, title: str) -> Merge:
        """The task as one commit on top of the epic's branch. No branch is moved, that's `advance`."""
        onto = self.tip(epic)
        tree, conflicts = self._merge_trees(self._short(self._epic(epic)), self._short(self._task(task)))
        if conflicts:
            return Merge(None, None, onto, tuple(_shown(name) for name in conflicts))
        handed_in = (one.author for one in self._commits(onto, self._task(task)) if one.work and not one.unfinished)
        author = next(handed_in, "swarm")
        return Merge(self._commit_tree(tree, (onto,), _message(title, task), author), tree, onto, ())

    def check_out(self, epic: int, commit: str) -> Path:
        path = self._take(epic)
        self._put(path, commit)
        return path

    def advance(self, epic: int, onto: str, commit: str) -> bool:
        """Whether the epic's branch is at `commit` now. It isn't when it had left `onto`."""
        try:
            self._git.run("update-ref", self._epic(epic), commit, onto)
        except GitFailed:
            now = self.tip(epic)
            if now == onto:
                raise
            return now == commit
        return True

    def merged(self, epic: int, task: int) -> str | None:
        """The commit that the task became on its epic's branch."""
        if self._commit(self._epic(epic)) is None:
            return None
        found = (one.id for one in self._commits(self._main, self._epic(epic)) if one.ticket == str(task))
        return next(found, None)

    def tip(self, epic: int) -> str:
        return self._git.run("rev-parse", "--verify", f"{self._epic(epic)}^{{commit}}").decode().strip()

    def drop_task(self, task: int) -> None:
        """Removes its branch and its small worktree."""
        ref = self._task(task)
        with self._lock:
            for path in self._owners():
                if self._head(path) == ref:  # a branch that's gone would come back with the next checkout
                    self._detach(path)
            if self._commit(ref) is not None:
                self._git.run("update-ref", "-d", ref)
            self._remove(self._folder / f"small-{task}")

    def release(self, epic: int) -> None:
        """Its worktree is free for the next epic. Its branch stays."""
        with self._lock:
            for path, owner in self._owners().items():
                if owner == str(epic):
                    self._detach(path)
                    self._give(path, _FREE)
            self._remove(self._folder / f"small-{epic}")

    def branch(self, task: int) -> str:
        return self._short(self._task(task))

    def tasks(self) -> list[int]:
        """Those that have a branch."""
        found = self._git.run("for-each-ref", "--format=%(refname)", self._task(0).removesuffix("0") + "*").decode()
        numbers = (ref.rpartition("-")[2] for ref in found.split())
        return sorted(int(number) for number in numbers if number.isdecimal())

    def epics(self) -> list[int]:
        """Those that have a worktree."""
        return sorted(int(owner) for owner in self._owners().values() if owner != _FREE)

    # ---- which worktree ---------------------------------------------------------------------------------------------

    def _owners(self) -> dict[Path, str]:
        """The epic of each worktree. One without this file was never finished."""
        files = sorted(self._folder.glob("*.epic"), key=lambda file: int(file.stem))
        return {file.with_suffix(""): file.read_text().strip() for file in files}

    def _give(self, path: Path, owner: str) -> None:
        new = self._folder / f".{path.name}.new"
        new.write_text(owner)
        os.replace(new, path.with_suffix(".epic"))

    def _take(self, epic: int) -> Path:
        with self._lock:
            if self._commit(self._epic(epic)) is None:
                self.sync()
                self._git.run("update-ref", self._epic(epic), self._main, _NOTHING)
            owners = self._owners()
            for wanted in (str(epic), _FREE):
                for path, owner in owners.items():
                    if owner == wanted:
                        self._give(path, str(epic))
                        return path
            number = next(n for n in range(1, len(owners) + 2) if self._folder / str(n) not in owners)
            path = self._folder / str(number)
            self._create(path, self.tip(epic))
            self._give(path, str(epic))
            return path

    def _path(self, epic: int) -> Path:
        for path, owner in self._owners().items():
            if owner == str(epic):
                return path
        raise NotCheckedOut(f"epic {epic} has no worktree")

    def _path_of(self, epic: int, task: int) -> Path:
        path = self._path(epic)
        if self._head(path) != self._task(task):
            raise NotCheckedOut(f"task {task} isn't checked out in the worktree of epic {epic}")
        return path

    def _create(self, path: Path, commit: str) -> None:
        self._remove(path)
        self._folder.mkdir(parents=True, exist_ok=True)
        self._git.run("worktree", "add", "--quiet", "--detach", str(path), commit)

    def _remove(self, path: Path) -> None:
        for folder in (path, self._git.folder(path)):
            if folder.exists():
                shutil.rmtree(folder)

    # ---- what's in a worktree ---------------------------------------------------------------------------------------

    def _put(self, path: Path, commit: str) -> None:
        """Exactly this commit, beside what's ignored. HEAD names no branch afterwards."""
        self._detach(path)
        (self._git.folder(path) / "MERGE_HEAD").unlink(missing_ok=True)
        git_file, content = path / ".git", f"gitdir: {self._git.folder(path)}\n"
        if git_file.is_symlink() or not git_file.is_file() or git_file.read_text(errors="replace") != content:
            _delete(git_file)
            git_file.write_text(content)
        self._git.run("checkout", "--quiet", "--force", "--detach", commit, worktree=path)
        self._remove_nested(path)
        self._git.run("clean", "--quiet", "-ffd", worktree=path)

    def _head(self, path: Path) -> str:
        """The branch, or '' for a commit."""
        return self._git.run("symbolic-ref", "--quiet", "HEAD", worktree=path, ok=(0, 1)).decode().strip()

    def _detach(self, path: Path) -> None:
        self._git.run("update-ref", "--no-deref", "HEAD", "HEAD^{commit}", worktree=path)

    def _nested(self, path: Path) -> list[str]:
        """Folders with a .git of their own, but not what Git ignores: build output may have some."""
        found: list[str] = []
        for folder, folders, files in os.walk(path):
            if ".git" in folders:
                folders.remove(".git")
            elif ".git" not in files:
                continue
            if Path(folder) != path:
                found.append(os.path.relpath(folder, path))
        if not found:
            return []
        names = b"".join(os.fsencode(name) + b"\0" for name in found)
        ignored = self._git.run("check-ignore", "--no-index", "-z", "--stdin", worktree=path, input=names, ok=(0, 1))
        return sorted(set(found) - set(_names(ignored)))

    def _remove_nested(self, path: Path) -> None:
        for name in self._nested(path):
            _delete(path / name / ".git")

    def _merging(self, path: Path, ref: str) -> str | None:
        """The epic's commit that comes into the task with the next commit."""
        try:
            commit = (self._git.folder(path) / "MERGE_HEAD").read_text().strip()
        except FileNotFoundError:
            return None
        return None if self._contains(ref, commit) else commit

    def _base(self, epic: int, task: int, path: Path) -> str:
        """The epic's commit that the task's work is compared with."""
        ref = self._task(task)
        return self._merging(path, ref) or self._git.run("merge-base", self._epic(epic), ref).decode().strip()

    def _anything_new(self, epic: int, task: int, path: Path, tree: str) -> bool:
        """Since the last hand-in. What somebody else left unfinished is new too."""
        ref = self._task(task)
        if tree != self._tree(ref) or self._merging(path, ref) is not None:
            return True
        for one in self._commits(self._epic(epic), ref):
            if one.unfinished:
                return True
            if one.work:
                return False
        return False

    def _marked(self, epic: int, base: str, tree: str) -> list[str]:
        """The files changed since `base` in which a conflict with the epic's branch isn't solved."""
        name = self._short(self._epic(epic)).replace(".", "[.]")
        tree = self._git.run("rev-parse", "--verify", tree).decode().strip()
        found = self._git.run("grep", "-z", "-l", "-a", "-E", "-e", f"^>{{7,}} {name}", tree, ok=(0, 1))
        marked = {one.removeprefix(f"{tree}:") for one in _names(found)}
        return [one for one in self._changed(base, tree) if one in marked]

    def _unsolved(self, epic: int, ref: str, tree: str) -> set[str]:
        """The files with conflicts that unfinished work since the last hand-in left as Git had merged them.

        This is for those without marks, such as binary files. Git writes other names into the marks here than in
        `prepare`, so files with marks always differ, and `_marked` finds them.
        """
        found: set[str] = set()
        for one in self._commits(self._epic(epic), ref):
            if one.work and not one.unfinished:
                break
            if one.unfinished and len(one.parents) == 2:
                merged, conflicts = self._merge_trees(*one.parents)
                found |= set(conflicts) - set(self._changed(merged, tree))
        return found

    # ---- commits and branches ---------------------------------------------------------------------------------------

    def _epic(self, epic: int) -> str:
        return f"refs/heads/{self._prefix}epic-{epic}"

    def _task(self, task: int) -> str:
        return f"refs/heads/{self._prefix}task-{task}"

    def _short(self, ref: str) -> str:
        """Conflict marks have the name that Git was given."""
        return ref.removeprefix("refs/heads/")

    def _commit(self, ref: str) -> str | None:
        found = self._git.run("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", ok=(0, 1, 128))
        return found.decode().strip() or None

    def _tree(self, commit: str) -> str:
        return self._git.run("rev-parse", "--verify", f"{commit}^{{tree}}").decode().strip()

    def _contains(self, commit: str, older: str) -> bool:
        count = self._git.run("rev-list", "--count", "--max-count=1", older, f"^{commit}")
        return count.strip() == b"0"

    def _commits(self, since: str, until: str) -> list[_Commit]:
        """The newest first, and of a merge only the side it was made on."""
        keys = ("Swarm-Ticket", "Swarm-Work", "Swarm-Unfinished")
        lines = "%x00".join(f"%(trailers:key={key},valueonly,separator=%x20)" for key in keys)
        log = self._git.run("log", "--first-parent", f"--format=%H%x00%P%x00%an%x00{lines}", until, f"^{since}", "--")
        found: list[_Commit] = []
        for line in log.decode(errors="replace").split("\n"):
            if line:
                id, parents, author, ticket, work, unfinished = line.split("\0")
                found.append(_Commit(id, tuple(parents.split()), author, ticket, work, bool(unfinished)))
        return found

    def _changed(self, before: str, after: str) -> list[str]:
        return _names(self._git.run("diff-tree", "-r", "-z", "--no-renames", "--name-only", before, after))

    def _links(self, tree: str) -> set[str]:
        """The folders in it that are repositories of their own."""
        entries = (one.partition("\t") for one in _names(self._git.run("ls-tree", "-r", "-z", "--full-tree", tree)))
        return {name for about, _, name in entries if about.startswith(_LINK)}

    def _merge_trees(self, ours: str, theirs: str) -> tuple[str, tuple[str, ...]]:
        """The merged tree and the files with conflicts, which have both sides in them."""
        out = self._git.run("merge-tree", "--write-tree", "-z", "--name-only", "--no-messages", ours, theirs, ok=(0, 1))
        tree, *conflicts = _names(out)
        return tree, tuple(conflicts)

    def _commit_tree(self, tree: str, parents: Iterable[str], message: str, author: str = "swarm") -> str:
        options = [part for parent in parents for part in ("-p", parent)]
        text = message.encode(errors="replace")
        return self._git.run("commit-tree", tree, *options, input=text, author=author).decode().strip()

    def _save(self, task: int, tree: str, message: str, employee: str, path: Path) -> str:
        ref = self._task(task)
        before, merging = self._commit(ref), self._merging(path, ref)
        assert before is not None  # HEAD names it
        commit = self._commit_tree(tree, (before, merging) if merging else (before,), message, employee)
        self._git.run("update-ref", ref, commit, before)
        self._git.run("reset", "--quiet", "--mixed", worktree=path)  # also ends the merge
        return commit

    def _remove_old_locks(self) -> None:
        """Those of a Git that was killed. Only once: later ones belong to a Git that is still running."""
        if not self._unlocked:
            repo = self._git.repo
            for locks in (repo.glob("*.lock"), repo.glob("worktrees/*/*.lock"), repo.glob("refs/**/*.lock")):
                for lock in list(locks):
                    lock.unlink()
            self._unlocked = True


def _is_address(project: str) -> bool:
    """As Git sees it: `host:path` is one too, unless a slash comes before the colon."""
    return "://" in project or ":" in project.split("/")[0]


def _message(text: str, ticket: int, work: int | None = None, *, unfinished: bool = False) -> str:
    """The lines at the end are a paragraph of their own, so nothing in the text can pass for one of them."""
    lines = [f"Swarm-Ticket: {ticket}"]
    if work is not None:
        lines.append(f"Swarm-Work: {work}")
    if unfinished:
        lines.append("Swarm-Unfinished: yes")
    return text.replace("\0", "").strip() + "\n\n" + "\n".join(lines) + "\n"


def _matches(name: str, globs: tuple[str, ...]) -> bool:
    """A glob that names a folder means everything in it."""
    path = PurePosixPath(name)
    return any(one.full_match(glob.strip("/")) for glob in globs for one in (path, *path.parents[:-1]))


def _names(out: bytes) -> list[str]:
    return [os.fsdecode(name) for name in out.split(b"\0") if name]


def _shown(name: str) -> str:
    """For people and agents. A line break or bytes that are no text are written as in Python."""
    return name if name.isprintable() else repr(name)


def _delete(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)
