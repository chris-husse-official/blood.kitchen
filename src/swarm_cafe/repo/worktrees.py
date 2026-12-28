"""The worktree manager: the only one that creates worktrees, switches branches, commits and merges.

It keeps no state of its own but which reading worktrees are taken, and a start frees those. After a crash, everything
it needs is in the central copy:

- HEAD of a worktree names a task's branch only while its files belong to that task. While they're being changed, and
  while a merge is being checked, it names a commit.
- The lines at the end of a commit's message say for which ticket and work it was made, and whether it's unfinished.

Which epic has which worktree is in a folder of its own. Agents can write everywhere among the worktrees, so nothing
there is believed: before anything is done in a worktree, it has to be a folder and no link (git.py).
"""

import os
import shutil
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import count
from pathlib import Path, PurePosixPath

from swarm_cafe.home import remove_folder
from swarm_cafe.repo.central import LINK, NOTHING, Central, is_address, message_for, names, shown
from swarm_cafe.repo.git import GitFailed, LedAway, is_folder, make_sure

_FREE = ""
_ANY_COMMIT = "1" * 40  # Git doesn't look for it
SOLVED = "refs/swarm/solved/"  # with the number of a finding: the product manager's solution of its conflict


class NotCheckedOut(Exception):
    """The worktree is missing, or it has something else in it than the task it was asked about."""


@dataclass(frozen=True)
class Checkout:
    path: Path
    conflicts: tuple[str, ...]  # files the coder has to solve


@dataclass(frozen=True)
class Merge:
    commit: str | None  # None: there are conflicts
    tree: str | None
    onto: str
    conflicts: tuple[str, ...]


class Worktrees:
    def __init__(self, repo: Path, folder: Path, project: str, main_branch: str, prefix: str, *, owners: Path):
        self.central = Central(repo, project, main_branch, prefix)
        self._git = self.central.git
        self._folder = folder.absolute()
        self._owned = owners.absolute()  # the files that say whose they are, and which ones are finished
        self._taken: set[Path] = set()  # the reading worktrees that somebody has
        self._lock = self.central.lock

    # ---- the project ------------------------------------------------------------------------------------------------

    def problems(self) -> list[str]:
        """Why this project can't be used. Changes nothing."""
        name, branch = self.central.project, self.central.main_branch
        if not is_address(name) and not Path(name).exists():
            return [f"project: there is no folder {name}. Give the path of a folder with a Git repository"]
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
        """Fetches main. The first time after an update it also takes over what the version before left."""
        with self._lock:
            self._take_over()
            self.central.sync()

    def _take_over(self) -> None:
        """That version kept the files with the owners beside the worktrees, where agents can write now.

        So it's done once: from then on, such files there mean nothing. When it's killed in between, the next start goes
        on with it.
        """
        if not self._owned.exists():
            new = self._owned.with_name(f".{self._owned.name}.new")
            new.mkdir(parents=True, exist_ok=True)
            for file in list(self._folder.glob("*.epic")):
                os.replace(file, new / file.name)
            os.replace(new, self._owned)
        for folder in (self._folder, self._git.repo / "worktrees"):
            for small in list(folder.glob("small-*")):  # the reading worktrees are there instead
                self._remove(self._folder / small.name)

    # ---- before a run -----------------------------------------------------------------------------------------------

    def prepare(
        self,
        epic: int,
        task: int,
        *,
        coder: bool = True,
        main: str | None = None,
        solution: str | None = None,
        solved: tuple[str, ...] = (),
    ) -> Checkout:
        """The task's branch in its epic's worktree. Only for a coder, what's new in the epic comes into it first.

        `main`: this version of it comes in too, before the epic. `solution`: a commit that has the files `solved` as
        the product manager wants them.
        """
        path = self._take(epic)
        self._detach(path)  # the branch moves before the files do
        ref = self.central.task(task)
        tip = self.tip(epic)
        before = self.central.commit(ref)
        if before is None:
            before = tip
            self._git.run("update-ref", ref, before, NOTHING)
        elif coder and not self.central.contains(before, tip) and self.central.contains(tip, before):
            self._git.run("update-ref", ref, tip, before)
            before = tip
        wanted: list[tuple[str, str, str]] = []  # what comes in: its commit, its name in conflict marks, and for people
        if coder and main is not None and not self.central.contains(tip, main):
            wanted.append((main, main, "main"))
        if coder:
            name = self.central.short(self.central.epic(epic))
            wanted.append((tip, name, name))
        merging: tuple[str, str] | None = None  # a tree with conflicts, and what comes in with it
        conflicts: tuple[str, ...] = ()
        for theirs, name, called in wanted:
            if self.central.contains(before, theirs):
                continue
            merged, conflicts = self.central.merge_trees(self.central.short(ref), name)
            if theirs == main and solution is not None:
                merged = self._with_files(merged, solution, solved)
                conflicts = tuple(name for name in conflicts if shown(name) not in solved)
            if conflicts:  # the rest comes in with the next run, once these are solved
                merging = merged, theirs
                break
            message = message_for(f"Bring in {called}", task)
            commit = self.central.commit_tree(merged, (before, theirs), message)
            self._git.run("update-ref", ref, commit, before)
            before = commit
        self._put(path, before)
        if merging is not None:
            self._git.run("read-tree", "--reset", "-u", merging[0], worktree=path)
            self._begin_merge(path, merging[1])
        self._git.run("symbolic-ref", "HEAD", ref, worktree=path)  # last: from here on, the files are the task's
        tree = f"{before}^{{tree}}" if merging is None else merging[0]
        sides = self._sides(epic, task, path)
        left = [*self._marked(epic, self._own(sides, tree), tree), *self._unsolved(epic, ref, tree)]
        unsolved = {shown(name) for name in (*conflicts, *left)} - set(solved)
        return Checkout(path, tuple(sorted(unsolved)))

    def _with_files(self, tree: str, solution: str, files: tuple[str, ...]) -> str:
        """The tree with these files as they are in the solution, which can also be that they are gone."""
        wanted = [name for name in self.central.changed(tree, solution) if shown(name) in files]
        if not wanted:
            return tree
        with tempfile.TemporaryDirectory(prefix="swarm-cafe-") as folder:
            index = Path(folder) / "index"
            self._git.run("read-tree", tree, index=index)
            for name in wanted:
                entry = self._git.run("ls-tree", "-z", "--full-tree", solution, "--", f":(top,literal){name}")
                gone = f"0 {NOTHING}\t{name}\0".encode(errors="surrogateescape")
                # an entry is `<mode> <type> <id>\t<name>`
                self._git.run("update-index", "-z", "--index-info", index=index, input=gone + entry)
            return self._git.run("write-tree", index=index).decode().strip()

    # ---- for those who only read ------------------------------------------------------------------------------------

    def reading(self, commit: str, files_of: Path | None = None) -> Checkout:
        """A free worktree with only the source. Nobody else gets it until `give_back`, or until the next start.

        `files_of`: a worktree in which somebody is working on this commit. The files are as they are there now, but
        without what Git ignores.
        """
        with self._lock:
            paths = (self._folder / f"read-{number}" for number in count(1))
            path = next(path for path in paths if path not in self._taken)
            self._taken.add(path)
        try:
            self._put_for_reading(path, commit)
            if files_of is not None:
                self._git.run("read-tree", "--reset", "-u", self.tree_of(files_of), worktree=path)
                self._git.run("reset", "--quiet", "--mixed", worktree=path)  # so that Git shows what isn't committed
        except BaseException:
            if not _is_something_else(path):  # else the next one would fail there too
                self._free(path)
            raise
        return Checkout(path, ())

    def _put_for_reading(self, path: Path, commit: str) -> None:
        """Only the files that differ are written. One that can't be put in order is made again."""
        ready = self._owned / f"{path.name}.ready"
        with self._lock:
            self._have(path, commit, ready)
        try:
            self._put(path, commit, ignored=False)
        except LedAway:
            raise
        except GitFailed, OSError:
            with self._lock:
                ready.unlink()
                self._have(path, commit, ready)

    def copy(self, path: Path) -> Checkout:
        """A reading one with the commit and the files that this worktree has now, while somebody is working there."""
        commit = self._git.run("rev-parse", "--verify", "HEAD^{commit}", worktree=path).decode().strip()
        return self.reading(commit, files_of=path)

    def give_back(self, checkout: Checkout) -> None:
        """What is in it is removed when the next one gets it."""
        self._free(checkout.path)

    def _free(self, path: Path) -> None:
        with self._lock:
            self._taken.discard(path)

    # ---- CI ---------------------------------------------------------------------------------------------------------

    def ci(self, path: Path, commit: str) -> Checkout:
        """CI's own worktree with exactly this commit, beside what was built in it before. No epic ever gets it.

        Only when no job is left in it: a lock there is then one of a Git that was killed with its job.
        """
        with self._lock:
            self._have(path, commit, path.with_name(f"{path.name}.ready"))
        for lock in list(self._git.folder(path).glob("*.lock")):
            lock.unlink()
        self._put(path, commit)
        return Checkout(path, ())

    def _have(self, path: Path, commit: str, ready: Path) -> None:
        """Creates it, unless it's there. `ready`: one without this file was never finished."""
        if not ready.exists() or not self._git.folder(path).exists() or not os.path.lexists(path):
            ready.unlink(missing_ok=True)
            self._create(path, commit)
            ready.parent.mkdir(parents=True, exist_ok=True)
            ready.touch()

    def refusals_of_ci(self, commit: str, tree: str, protected: tuple[str, ...]) -> list[str]:
        """Why CI can't put its fixes on the epic's branch as they are."""
        links = self.central.links(tree)
        changed = self.central.changed(commit, tree)
        wrong = [_nested_in(name) for name in changed if name in links]
        return wrong + [_is_protected(name) for name in changed if matches(name, protected)]

    def fix(
        self, epic: int, path: Path, onto: str, work: int, employee: str, fixes: tuple[str, ...], tree: str
    ) -> str | None:
        """Puts this tree on the epic's branch, with what it fixes. None: the branch isn't at `onto` any more.

        `onto`: what was checked out there. HEAD can be another commit by now, since the CI agent can use Git on the
        machine. Until the suite's result is handed in, only the commit says what was fixed.
        """
        text = message_for("\n\n".join(fixes), epic, work, fixes=fixes)
        commit = self.central.commit_tree(tree, (onto,), text, employee)
        if not self.advance(epic, onto, commit):
            return None
        self._stay_at(path, commit)
        return commit

    def put_branch_back(self, epic: int, commit: str, work: int | None = None) -> None:
        """The epic's branch at this commit again, wherever it is: the CI agent can move it with Git on the machine.

        `work`: a fix that the swarm committed for this work right on top of it stays.
        """
        ref = self.central.epic(epic)
        now = self.central.commit(ref)
        if now is None or now != commit and not self._is_fix(now, commit, work):
            self._git.run("update-ref", ref, commit)

    def _is_fix(self, commit: str, onto: str, work: int | None) -> bool:
        found = self.central.commits(onto, commit) if work is not None else []
        return [(one.id, one.parents, one.work) for one in found] == [(commit, (onto,), str(work))]

    def newest(self, epic: int, task: int | None = None) -> str:
        """What there is of a task. Before it's begun that's its epic, and before that one is, main."""
        refs = [self.central.epic(epic), self.central.main]
        if task is not None:
            refs.insert(0, self.central.task(task))
        found = next((commit for ref in refs if (commit := self.central.commit(ref)) is not None), None)
        if found is None:
            raise GitFailed(f"there is no branch {self.central.main_branch} yet")
        return found

    def review(self, epic: int, commit: str) -> Checkout:
        """The epic's worktree with exactly this commit. `put_back` removes what is changed there."""
        path = self.check_out(epic, commit)
        return Checkout(path, ())

    def with_merge(self, epic: int, tree: str, other: str) -> Checkout:
        """The epic's worktree with a merge of `other` in the files, as this tree has it."""
        path = self.check_out(epic, self.tip(epic))
        self._git.run("read-tree", "--reset", "-u", tree, worktree=path)
        self._begin_merge(path, other)
        return Checkout(path, ())

    def put_back(self, epic: int) -> None:
        """Removes what was changed on a commit. A worktree that a coder left on its branch isn't touched."""
        path = next((path for path, owner in self._owners().items() if owner == str(epic)), None)
        if path is not None and not self._head(path):
            self._put(path, "HEAD")

    # ---- handing in -------------------------------------------------------------------------------------------------

    def tree(self, epic: int) -> str:
        """All files as they are now. `refusals` says whether it may be committed."""
        return self.tree_of(self._path(epic))

    def tree_of(self, path: Path) -> str:
        """The same for any worktree."""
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
                there = ["update-index", "--add", "--cacheinfo", f"{LINK},{_ANY_COMMIT},{name}"]
                self._git.run(*there, worktree=path, index=index)
            return self._git.run("write-tree", worktree=path, index=index).decode().strip()

    def changed(self, before: str, after: str) -> list[str]:
        """The files that differ between two trees or commits."""
        return [shown(name) for name in self.central.changed(before, after)]

    def refusals(
        self,
        epic: int,
        task: int,
        tree: str,
        protected: tuple[str, ...],
        *,
        solution: str | None = None,
        solved: tuple[str, ...] = (),
    ) -> list[str]:
        """Why this tree can't be handed in, for the one who wants to. The files may be others by now.

        `solution` and `solved` are those that `prepare` got.
        """
        path = self._path_of(epic, task)
        epics, main = sides = self._sides(epic, task, path)
        changed = self._own(sides, tree)
        # when main comes in with this task, that alone is something to hand in
        if main is None and not changed or not self._anything_new(epic, task, path, tree):
            return ["nothing changed; ask if there is nothing to do"]
        theirs = changed if main is None else self._own([self.central.merge_trees(epics, main)[0]], tree, changed)
        links = self.central.links(tree)
        wrong = [_nested_in(name) for name in changed if name in links]
        wrong += [_is_protected(name) for name in theirs if matches(name, protected) and shown(name) not in solved]
        if solution is not None:  # also when it's as in the epic or in main: that would drop the solution
            wrong += [
                f"{shown(name)} is protected, and the product manager has solved its conflict. "
                f"Put it back as it is in commit {solution}"
                for name in self.central.changed(solution, tree)
                if shown(name) in solved
            ]
        wrong += [
            f"{shown(name)} still has conflict marks. Solve the conflict and remove them"
            for name in self._marked(epic, changed, tree)
        ]
        return wrong

    def commit(self, epic: int, task: int, work: int, employee: str, message: str, tree: str) -> str:
        """Commits this tree, whatever is in the worktree by now."""
        done = self.committed(task, work)
        if done is not None:
            return done
        return self._save(task, tree, message_for(message, task, work), employee, self._path_of(epic, task))

    def committed(self, task: int, work: int) -> str | None:
        """What this work handed in. Unfinished work isn't."""
        if self.central.commit(self.central.task(task)) is None:
            return None
        for one in self.central.commits(self.central.main, self.central.task(task)):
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
        if tree == self.central.tree(self.central.task(task)) and self._merging(path, self.central.task(task)) is None:
            return None
        message = message_for(f"Unfinished: {how}", task, work, unfinished=True)
        return self._save(task, tree, message, employee, path)

    # ---- the product manager ----------------------------------------------------------------------------------------

    def protected(self, commit: str, tree: str, protected: tuple[str, ...]) -> list[str]:
        """The protected files that were changed since this commit."""
        return [shown(name) for name in self.central.changed(commit, tree) if matches(name, protected)]

    def refusals_of_protected(self, commit: str, tree: str, protected: tuple[str, ...]) -> list[str]:
        """Why the changes since this commit aren't only those of protected files."""
        changed = self.central.changed(commit, tree)
        if not changed:
            return ["nothing changed"]
        links = self.central.links(tree)
        wrong = [_nested_in(name) for name in changed if name in links]
        return wrong + [
            f"{shown(name)} isn't protected, so it's for a coder to change. Put it back as it was"
            for name in changed
            if name not in links and not matches(name, protected)
        ]

    def commit_protected(self, epic: int, work: int, employee: str, message: str, tree: str) -> str:
        """Only the commit, on top of the epic's branch. It's kept, and `advance` and `move_to` follow."""
        commit = self.central.commit_tree(tree, (self.tip(epic),), message_for(message, epic, work), employee)
        self.central.keep(epic, commit)
        return commit

    def move_to(self, epic: int, commit: str) -> None:
        """The worktree is at this commit now, with its files as they are."""
        self._stay_at(self._path(epic), commit)

    def _stay_at(self, path: Path, commit: str) -> None:
        self._git.run("update-ref", "--no-deref", "HEAD", commit, worktree=path)
        self._git.run("reset", "--quiet", "--mixed", worktree=path)  # also ends a merge

    # ---- reviews ----------------------------------------------------------------------------------------------------

    def base(self, epic: int, commit: str, *, task: bool) -> str:
        """What a task's or an epic's commit is compared with: the epic it was built on, or main."""
        return (
            self._git.run("merge-base", self.central.epic(epic) if task else self.central.main, commit).decode().strip()
        )

    def changed_since(self, epic: int, before: str, commit: str, *, task: bool) -> list[str]:
        """The files of a task or an epic that differ from what was reviewed before.

        What only came in with a newer base isn't its own, also when the branch was rebased since.
        """
        own: set[str] = set()
        for one in (before, commit):
            own.update(self.central.changed(self.base(epic, one, task=task), one))
        return [shown(name) for name in self.central.changed(before, commit) if name in own]

    def keep_reviewed(self, ticket: int, role: str, commit: str) -> None:
        """So that the next review can be compared with it, whatever happens to the branch."""
        self._git.run("update-ref", f"refs/swarm/reviewed/{ticket}/{role}", commit)

    def drop_reviewed(self, ticket: int) -> None:
        found = self._git.run("for-each-ref", "--format=%(refname)", f"refs/swarm/reviewed/{ticket}/").decode()
        for ref in found.split():
            self._git.run("update-ref", "-d", ref)

    # ---- merging ----------------------------------------------------------------------------------------------------

    def merge(self, epic: int, task: int, title: str) -> Merge:
        """The task as one commit on top of the epic's branch. No branch is moved, that's `advance`.

        When main came in with the task, it's a parent too: from then on it's part of the epic.
        """
        onto = self.tip(epic)
        tree, conflicts = self.central.merge_trees(
            self.central.short(self.central.epic(epic)), self.central.short(self.central.task(task))
        )
        if conflicts:
            return Merge(None, None, onto, tuple(shown(name) for name in conflicts))
        handed_in = (
            one.author for one in self.central.commits(onto, self.central.task(task)) if one.work and not one.unfinished
        )
        author = next(handed_in, "swarm")
        main = self._brings_main(epic, self.central.task(task))
        parents = (onto,) if main is None else (onto, main)
        return Merge(self.central.commit_tree(tree, parents, message_for(title, task), author), tree, onto, ())

    def check_out(self, epic: int, commit: str) -> Path:
        path = self._take(epic)
        self._put(path, commit)
        return path

    def advance(self, epic: int, onto: str, commit: str, *, replayed: bool = False) -> bool:
        """Whether the epic's branch is at `commit` now. It isn't when it had left `onto`.

        Only commits that were `replayed` on another version of main can leave out what the branch had.
        """
        if not replayed and not self.central.contains(commit, onto):
            raise GitFailed(f"{commit} doesn't have everything that the branch of epic {epic} had")
        try:
            self._git.run("update-ref", self.central.epic(epic), commit, onto)
        except GitFailed:
            now = self.tip(epic)
            if now == onto:
                raise
            return now == commit
        return True

    def merged(self, epic: int, task: int) -> str | None:
        """The commit that the task became on its epic's branch."""
        if self.central.commit(self.central.epic(epic)) is None:
            return None
        found = (
            one.id
            for one in self.central.commits(self.central.main, self.central.epic(epic))
            if one.ticket == str(task)
        )
        return next(found, None)

    def tip(self, epic: int) -> str:
        return self._git.run("rev-parse", "--verify", f"{self.central.epic(epic)}^{{commit}}").decode().strip()

    def drop_task(self, task: int) -> None:
        """Removes what was kept of its reviews, and its branch.

        The branch goes last: after a crash, `tasks` finds what is left by it.
        """
        ref = self.central.task(task)
        with self._lock:
            for path in self._owners():
                if self._head(path) == ref:  # a branch that's gone would come back with the next checkout
                    self._detach(path)
            self.drop_reviewed(task)
            if self.central.commit(ref) is not None:
                self._git.run("update-ref", "-d", ref)

    def release(self, epic: int) -> None:
        """Its worktree is free for the next epic. Its branch stays: only `Epics.end` removes that."""
        with self._lock:
            for path, owner in self._owners().items():
                if owner == str(epic):
                    self._detach(path)
                    self._give(path, _FREE)
        self.drop_reviewed(epic)

    def branch(self, task: int) -> str:
        return self.central.short(self.central.task(task))

    def tasks(self) -> list[int]:
        """Those that have a branch."""
        found = self._git.run(
            "for-each-ref", "--format=%(refname)", self.central.task(0).removesuffix("0") + "*"
        ).decode()
        numbers = (ref.rpartition("-")[2] for ref in found.split())
        return sorted(int(number) for number in numbers if number.isdecimal())

    def epics(self) -> list[int]:
        """Those that have a worktree."""
        return sorted(int(owner) for owner in self._owners().values() if owner != _FREE)

    # ---- which worktree ---------------------------------------------------------------------------------------------

    def _owners(self) -> dict[Path, str]:
        """The epic of each worktree. One without this file was never finished."""
        files = sorted(self._owned.glob("*.epic"), key=lambda file: int(file.stem))
        return {self._folder / file.stem: file.read_text().strip() for file in files}

    def _give(self, path: Path, owner: str) -> None:
        self._owned.mkdir(parents=True, exist_ok=True)
        new = self._owned / f".{path.name}.new"
        new.write_text(owner)
        os.replace(new, self._owned / f"{path.name}.epic")

    def take(self, epic: int) -> None:
        """Gives a worktree to an epic that has a branch."""
        self._take(epic)

    def _take(self, epic: int) -> Path:
        with self._lock:
            owners = self._owners()
            for path, owner in owners.items():
                if owner == str(epic):
                    make_sure(path)
                    return path
            for path, owner in owners.items():
                if owner == _FREE and is_folder(path):
                    self._give(path, str(epic))
                    return path
            paths = (self._folder / str(number) for number in count(1))
            path = next(path for path in paths if path not in owners and not _is_something_else(path))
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
        if self._head(path) != self.central.task(task):
            raise NotCheckedOut(f"task {task} isn't checked out in the worktree of epic {epic}")
        return path

    def _create(self, path: Path, commit: str) -> None:
        if _is_something_else(path):
            make_sure(path)
        self._remove(path)
        self._folder.mkdir(parents=True, exist_ok=True)
        self._git.run("worktree", "add", "--quiet", "--detach", str(path), commit)

    def _remove(self, path: Path) -> None:
        """A link is removed too, but not what it leads to."""
        for folder in (path, self._git.folder(path)):
            if is_folder(folder):
                remove_folder(folder)
            else:
                _delete(folder)

    # ---- what's in a worktree ---------------------------------------------------------------------------------------

    def _put(self, path: Path, commit: str, *, ignored: bool = True) -> None:
        """Exactly this commit, beside what's ignored, unless that has to go too. HEAD names no branch afterwards."""
        make_sure(path)
        self._detach(path)
        (self._git.folder(path) / "MERGE_HEAD").unlink(missing_ok=True)
        git_file, content = path / ".git", f"gitdir: {self._git.folder(path)}\n"
        if git_file.is_symlink() or not git_file.is_file() or git_file.read_text(errors="replace") != content:
            _delete(git_file)
            with git_file.open("x") as file:  # never through a link that somebody puts there meanwhile
                file.write(content)
        self._git.run("checkout", "--quiet", "--force", "--detach", commit, worktree=path)
        self._remove_nested(path)
        self._git.run("clean", "--quiet", "-ffd" if ignored else "-ffdx", worktree=path)

    def _head(self, path: Path) -> str:
        """The branch, or '' for a commit."""
        return self._git.run("symbolic-ref", "--quiet", "HEAD", head_of=path, ok=(0, 1)).decode().strip()

    def _detach(self, path: Path) -> None:
        self._git.run("update-ref", "--no-deref", "HEAD", "HEAD^{commit}", head_of=path)

    def _nested(self, path: Path) -> list[str]:
        """Folders with a .git of their own, but not what Git ignores: build output may have some."""
        make_sure(path)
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
        given = b"".join(os.fsencode(name) + b"\0" for name in found)
        ignored = self._git.run("check-ignore", "--no-index", "-z", "--stdin", worktree=path, input=given, ok=(0, 1))
        return sorted(set(found) - set(names(ignored)))

    def _remove_nested(self, path: Path) -> None:
        for name in self._nested(path):
            _delete(path / name / ".git")

    def _begin_merge(self, path: Path, commit: str) -> None:
        """What is in the files is a merge with this commit, and so is what's committed next."""
        (self._git.folder(path) / "MERGE_HEAD").write_text(commit + "\n")

    def _merging(self, path: Path, ref: str) -> str | None:
        """The epic's commit or the version of main that comes into the task with the next commit."""
        try:
            commit = (self._git.folder(path) / "MERGE_HEAD").read_text().strip()
        except FileNotFoundError:
            return None
        return None if self.central.contains(ref, commit) else commit

    def _sides(self, epic: int, task: int, path: Path) -> tuple[str, str | None]:
        """What the task's work is compared with: the epic's commit, and the version of main that comes in with it."""
        ref = self.central.task(task)
        merging = self._merging(path, ref)
        if merging is not None and self.central.contains(self.central.epic(epic), merging):
            return merging, self._brings_main(epic, ref)
        base = self._git.run("merge-base", self.central.epic(epic), ref).decode().strip()
        return base, merging or self._brings_main(epic, ref)

    def _brings_main(self, epic: int, ref: str) -> str | None:
        """The version of main in a task's branch that the epic doesn't have yet."""
        main = self._git.run("merge-base", self.central.main, ref).decode().strip()
        return None if self.central.contains(self.central.epic(epic), main) else main

    def _own(self, sides: Iterable[str | None], tree: str, among: list[str] | None = None) -> list[str]:
        """The files that differ from all sides. What is as on one of them came from there."""
        found = among
        for side in sides:
            if side is not None:
                changed = self.central.changed(side, tree)
                differs = set(changed)
                found = changed if found is None else [name for name in found if name in differs]
        return found or []

    def _anything_new(self, epic: int, task: int, path: Path, tree: str) -> bool:
        """Since the last hand-in. What somebody else left unfinished is new too, and so is main."""
        ref = self.central.task(task)
        if tree != self.central.tree(ref) or self._merging(path, ref) is not None:
            return True
        main = self._brings_main(epic, ref)
        for one in self.central.commits(self.central.epic(epic), ref):
            if one.unfinished or main is not None and main in one.parents[1:]:
                return True
            if one.work:
                return False
        return False

    def _marked(self, epic: int, changed: list[str], tree: str) -> list[str]:
        """Those of the changed files in which a conflict with the epic's branch or with main isn't solved."""
        marked = self.with_marks(tree, self.central.short(self.central.epic(epic)))
        return [one for one in changed if one in marked]

    def with_marks(self, tree: str, *others: str) -> set[str]:
        """The files with marks of a conflict with `others`, as Git was given their names, or with any commit."""
        names_of = "|".join(["[0-9a-f]{40}", *(other.replace(".", "[.]") for other in others)])
        tree = self._git.run("rev-parse", "--verify", tree).decode().strip()
        found = self._git.run("grep", "-z", "-l", "-a", "-E", "-e", f"^>{{7,}} ({names_of})", tree, ok=(0, 1))
        return {one.removeprefix(f"{tree}:") for one in names(found)}

    def _unsolved(self, epic: int, ref: str, tree: str) -> set[str]:
        """The files with conflicts that unfinished work since the last hand-in left as Git had merged them.

        This is for those without marks, such as binary files. Git writes other names into the marks here than in
        `prepare`, so files with marks always differ, and `_marked` finds them.
        """
        found: set[str] = set()
        for one in self.central.commits(self.central.epic(epic), ref):
            if one.work and not one.unfinished:
                break
            if one.unfinished and len(one.parents) == 2:
                merged, conflicts = self.central.merge_trees(*one.parents)
                found |= set(conflicts) - set(self.central.changed(merged, tree))
        return found

    # ---- commits and branches ---------------------------------------------------------------------------------------

    def _save(self, task: int, tree: str, message: str, employee: str, path: Path) -> str:
        ref = self.central.task(task)
        before, merging = self.central.commit(ref), self._merging(path, ref)
        assert before is not None  # HEAD names it
        commit = self.central.commit_tree(tree, (before, merging) if merging else (before,), message, employee)
        self._git.run("update-ref", ref, commit, before)
        self._git.run("reset", "--quiet", "--mixed", worktree=path)  # also ends the merge
        return commit


def matches(name: str, globs: tuple[str, ...]) -> bool:
    """A glob that names a folder means everything in it."""
    path = PurePosixPath(name)
    return any(one.full_match(glob.strip("/")) for glob in globs for one in (path, *path.parents[:-1]))


def _nested_in(name: str) -> str:
    return f"{shown(name)}/.git is a Git repository inside the project. Remove that .git, or the whole folder"


def _is_protected(name: str) -> str:
    return f"{shown(name)} is protected, and only the product manager changes it. Put it back as it was"


def _is_something_else(path: Path) -> bool:
    """Where a worktree is or would be."""
    return os.path.lexists(path) and not is_folder(path)


def _delete(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)
