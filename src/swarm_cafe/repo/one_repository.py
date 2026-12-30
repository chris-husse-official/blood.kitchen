"""One repository of a project in the worktrees of all epics: its branches, commits and merges.

worktrees.py puts several of them together. All commits and trees here are this repository's own. It keeps no state of
its own. After a crash, everything it needs is in the central copy:

- HEAD of a worktree names a task's branch only while its files belong to that task. While they're being changed, and
  while a merge is being checked, it names a commit.
- The facts say for which ticket and work a commit was made, and whether it's unfinished. For one from before there were
  any, the lines at the end of its message do.

Agents can write everywhere among the worktrees, so before anything is done in one, it has to be a folder and no link
(git.py).
"""

import os
import shutil
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from swarm_cafe.home import remove_folder
from swarm_cafe.repo import lfs
from swarm_cafe.repo.central import LINK, NOTHING, Central, Made, matches, names
from swarm_cafe.repo.folders import Folders, NotCheckedOut, is_something_else
from swarm_cafe.repo.git import GitFailed, LedAway, is_folder, make_sure

_ANY_COMMIT = "1" * 40  # Git doesn't look for it
NOTHING_CHANGED = "nothing changed; ask if there is nothing to do"


@dataclass(frozen=True)
class Merge:
    commit: str | None  # None: there are conflicts
    tree: str | None
    onto: str
    conflicts: tuple[str, ...]


class OneRepository:
    def __init__(self, name: str, central: Central, folders: Folders):
        """`name`: in the project, and of its worktree in each folder."""
        self.name = name
        self.central = central
        self._git = central.git
        self._folders = folders
        self._shown = central.shown

    # ---- its worktrees ----------------------------------------------------------------------------------------------

    def usable(self, folder: Path) -> bool:
        """Whether nobody has put something else where its worktree is or would be."""
        return not is_something_else(folder / self.name)

    def have(self, folder: Path, commit: str) -> None:
        """Creates its worktree in this folder, unless it's there. One that was never finished is made again."""
        path, ready = folder / self.name, self._folders.ready(folder, self.name)
        if not ready.exists() or not self._git.folder(path).exists() or not os.path.lexists(path):
            ready.unlink(missing_ok=True)
            self._create(path, commit)
            ready.parent.mkdir(parents=True, exist_ok=True)
            ready.touch()

    def _create(self, path: Path, commit: str) -> None:
        """Git calls a worktree by the last part of its path. That would be the same in every folder, so it's created
        in a place that has the folder's name, and moved."""
        folder, aside = path.parent, path.with_name(f".{self.name}.new")
        if os.path.lexists(folder):  # nothing is removed where a link leads
            make_sure(folder)
        if is_something_else(path):
            make_sure(path)
        for old in (path, aside, self._git.folder(path)):
            remove(old)
        folder.mkdir(parents=True, exist_ok=True)
        make_sure(folder)
        self._git.run("worktree", "add", "--quiet", "--detach", str(aside / folder.name), commit)
        self._git.run("worktree", "move", str(aside / folder.name), str(path))
        remove(aside)

    def take_in(self, folder: Path) -> None:
        """Until projects had several repositories, this folder was itself the worktree. It becomes a part of itself,
        with everything built and unfinished in it. When that's killed in between, the next start goes on with it."""
        path, ready = folder / self.name, self._folders.ready(folder, self.name)
        if ready.exists() or not self._git.folder(path).exists():
            return
        aside = folder.with_name(f".{folder.name}.before")
        if is_folder(folder) and (folder / ".git").is_file():
            remove(aside)
            os.replace(folder, aside)
        if is_folder(aside):
            folder.mkdir(exist_ok=True)
            make_sure(folder)
            remove(path)
            os.replace(aside, path)
        if is_folder(folder) and is_folder(path):
            (self._git.folder(path) / "gitdir").write_text(f"{path}/.git\n")
            ready.parent.mkdir(parents=True, exist_ok=True)
            ready.touch()

    def _path(self, epic: int) -> Path:
        return self._folders.of(epic) / self.name

    def _path_of(self, epic: int, task: int) -> Path:
        path = self._path(epic)
        if self._head(path) != self.central.task(task):
            raise NotCheckedOut(f"task {task} isn't checked out in the worktree of epic {epic}")
        return path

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
    ) -> tuple[str, ...]:
        """The task's branch in its epic's worktree. Only for a coder, what's new in the epic comes into it first.

        `main`: this version of it comes in too, before the epic. `solution`: a commit that has the files `solved` as
        the product manager wants them. Gives back the files with conflicts, which the coder has to solve.
        """
        path = self._path(epic)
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
            wanted.append((tip, self.central.short(self.central.epic(epic)), "the rest of the epic"))
        merging: tuple[str, str] | None = None  # a tree with conflicts, and what comes in with it
        conflicts: tuple[str, ...] = ()
        for theirs, name, called in wanted:
            if self.central.contains(before, theirs):
                continue
            merged, conflicts = self.central.merge_trees(self.central.short(ref), name)
            if theirs == main and solution is not None:
                merged = self.central.with_files(merged, solution, solved)
                conflicts = tuple(name for name in conflicts if self._shown(name) not in solved)
            if conflicts:  # the rest comes in with the next run, once these are solved
                merging = merged, theirs
                break
            commit = self.central.save(merged, (before, theirs), f"Bring in {called}", Made(task))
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
        unsolved = {self._shown(name) for name in (*conflicts, *left)} - set(solved)
        return tuple(sorted(unsolved))

    # ---- for those who only read ------------------------------------------------------------------------------------

    def read(self, folder: Path, commit: str, files_of: Path | None = None) -> None:
        """Only the source, in a folder that nobody else has. `files_of`: as in `Worktrees.reading`."""
        path = folder / self.name
        self._put_for_reading(folder, commit)
        if files_of is not None:
            self._git.run("read-tree", "--reset", "-u", self.tree_of(files_of / self.name), worktree=path)
            self._git.run("reset", "--quiet", "--mixed", worktree=path)  # so that Git shows what isn't committed

    def _put_for_reading(self, folder: Path, commit: str) -> None:
        """Only the files that differ are written. One that can't be put in order is made again."""
        with self._folders.lock:
            self.have(folder, commit)
        try:
            self._put(folder / self.name, commit, ignored=False)
        except LedAway:
            raise
        except GitFailed, OSError:
            with self._folders.lock:
                self._folders.ready(folder, self.name).unlink()
                self.have(folder, commit)

    def at(self, folder: Path) -> str:
        """The commit that its worktree there is at."""
        path = folder / self.name
        return self._git.run("rev-parse", "--verify", "HEAD^{commit}", worktree=path).decode().strip()

    # ---- CI ---------------------------------------------------------------------------------------------------------

    def ci(self, folder: Path, commit: str) -> None:
        """Exactly this commit there, beside what was built in it before.

        Only when no job is left in it: a lock there is then one of a Git that was killed with its job.
        """
        path = folder / self.name
        with self._folders.lock:
            self.have(folder, commit)
        for lock in list(self._git.folder(path).glob("*.lock")):
            lock.unlink()
        self._put(path, commit)

    def refusals_of_ci(self, commit: str, tree: str, protected: tuple[str, ...]) -> list[str]:
        """Why CI can't put its fixes on the epic's branch as they are."""
        links = self.central.links(tree)
        changed = self.central.changed(commit, tree)
        wrong = [self._nested_in(name) for name in changed if name in links]
        return wrong + [self._is_protected(name) for name in changed if self._matches(name, protected)]

    def with_fixes(self, epic: int, onto: str, work: int, employee: str, fixes: tuple[str, ...], tree: str) -> str:
        """A commit of this tree, with what it fixes. Until the suite's result is handed in, only that says so."""
        return self.central.save(tree, (onto,), "\n\n".join(fixes), Made(epic, work, employee, fixes=fixes))

    def put_branch_back(self, epic: int, commit: str, work: int | None = None) -> None:
        """The epic's branch at this commit again, wherever it is: the CI agent can move it with Git on the machine.

        `work`: a fix that the swarm committed for this work right on top of it stays, also when it's a part of the
        epic's one commit already (`Epics.as_one`).
        """
        ref = self.central.epic(epic)
        now = self.central.commit(ref)
        if now is None or now != commit and not self.has_fix(epic, now, commit, work):
            self._git.run("update-ref", ref, commit)

    def has_fix(self, epic: int, commit: str, onto: str, work: int | None) -> bool:
        if self._is_fix(commit, onto, work):
            return True
        base = self.base(epic, onto, task=False)
        if work is None or self.central.parents(commit) != (base,):
            return False
        return any(  # what became one commit is kept
            self._is_fix(kept, onto, work)
            and self.central.tree(kept) == self.central.tree(commit)
            and self.central.fixes(base, kept) == self.central.fixes(base, commit)
            for kept in self.central.kept(epic)
        )

    def _is_fix(self, commit: str, onto: str, work: int | None) -> bool:
        found = self.central.commits(onto, commit) if work is not None else []
        return [(one.id, one.parents, one.work) for one in found] == [(commit, (onto,), work)]

    def with_merge(self, epic: int, tree: str, other: str) -> None:
        """The epic's worktree with a merge of `other` in the files, as this tree has it."""
        self.check_out(epic, self.tip(epic))
        path = self._path(epic)
        self._git.run("read-tree", "--reset", "-u", tree, worktree=path)
        self._begin_merge(path, other)

    def put_back(self, epic: int) -> None:
        """Removes what was changed on a commit. A worktree that a coder left on its branch isn't touched."""
        path = self._path(epic)
        if not self._head(path):
            self._put(path, "HEAD")

    # ---- handing in -------------------------------------------------------------------------------------------------

    def tree_of(self, path: Path) -> str:
        """All files of a worktree as they are now. `refusals` says whether it may be committed."""
        with tempfile.TemporaryDirectory(prefix="swarm-cafe-") as folder:
            index = Path(folder) / "index"
            # with its times, by which Git knows what it has to read again
            shutil.copy2(self._git.folder(path) / "index", index)
            nested = self._nested(path)
            without = [f":(top,exclude,literal){name}" for name in nested]
            lfs.add(self._git, "--all", "--", ":/", *without, worktree=path, index=index)
            for name in nested:
                # Git can't add what's in there, so the tree only says that it's there
                gone = ["rm", "-r", "--quiet", "--force", "--cached", "--ignore-unmatch", "--", f":(top,literal){name}"]
                self._git.run(*gone, worktree=path, index=index)
                there = ["update-index", "--add", "--cacheinfo", f"{LINK},{_ANY_COMMIT},{name}"]
                self._git.run(*there, worktree=path, index=index)
            return self._git.run("write-tree", worktree=path, index=index).decode().strip()

    def changed(self, before: str, after: str) -> list[str]:
        """The files that differ between two trees or commits, as they're called for people and agents."""
        return [self._shown(name) for name in self.central.changed(before, after)]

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
            return [NOTHING_CHANGED]
        theirs = changed if main is None else self._own([self.central.merge_trees(epics, main)[0]], tree, changed)
        links = self.central.links(tree)
        wrong = [self._nested_in(name) for name in changed if name in links]
        wrong += [
            self._is_protected(name)
            for name in theirs
            if self._matches(name, protected) and self._shown(name) not in solved
        ]
        if solution is not None:  # also when it's as in the epic or in main: that would drop the solution
            wrong += [
                f"{self._shown(name)} is protected, and the product manager has solved its conflict. "
                f"Put it back as it is in commit {solution}"
                for name in self.central.changed(solution, tree)
                if self._shown(name) in solved
            ]
        wrong += [
            f"{self._shown(name)} still has conflict marks. Solve the conflict and remove them"
            for name in self._marked(epic, changed, tree)
        ]
        return wrong

    def commit(
        self, epic: int, task: int, work: int, employee: str, message: str, tree: str, made: Callable[[str], object]
    ) -> str:
        """Commits this tree, whatever is in the worktree by now. `made` hears of the commit before the branch moves."""
        done = self.committed(task, work)
        if done is not None:
            return done
        return self._save(tree, message, Made(task, work, employee), self._path_of(epic, task), made)

    def committed(self, task: int, work: int) -> str | None:
        """What this work handed in. Unfinished work isn't."""
        if self.central.commit(self.central.task(task)) is None:
            return None
        for one in self.central.commits(self.central.main, self.central.task(task)):
            if (one.ticket, one.work, one.unfinished) == (task, work, False):
                return one.id
        return None

    def save_unfinished(
        self, epic: int, task: int, work: int, employee: str, how: str, made: Callable[[str], object]
    ) -> str | None:
        """`how` the run ended. None: there is nothing to save, or the run never got its worktree."""
        try:
            path = self._path_of(epic, task)
        except NotCheckedOut:
            return None
        self._remove_nested(path)  # the files in there are kept
        tree = self.tree_of(path)
        if tree == self.central.tree(self.central.task(task)) and self._merging(path, self.central.task(task)) is None:
            return None
        return self._save(tree, f"Unfinished: {how}", Made(task, work, employee, unfinished=True), path, made)

    # ---- the product manager ----------------------------------------------------------------------------------------

    def protected(self, commit: str, tree: str, protected: tuple[str, ...]) -> list[str]:
        """The protected files that were changed since this commit."""
        return [self._shown(name) for name in self.central.changed(commit, tree) if self._matches(name, protected)]

    def refusals_of_protected(self, commit: str, tree: str, protected: tuple[str, ...]) -> list[str]:
        """Why the changes since this commit aren't only those of protected files."""
        changed = self.central.changed(commit, tree)
        links = self.central.links(tree)
        wrong = [self._nested_in(name) for name in changed if name in links]
        return wrong + [
            f"{self._shown(name)} isn't protected, so it's for a coder to change. Put it back as it was"
            for name in changed
            if name not in links and not self._matches(name, protected)
        ]

    def commit_protected(self, epic: int, work: int, employee: str, message: str, tree: str) -> str:
        """Only the commit, on top of the epic's branch. It's kept, and no branch is moved."""
        commit = self.central.save(tree, (self.tip(epic),), message, Made(epic, work, employee))
        self.central.keep(epic, commit)
        return commit

    def stay_at(self, path: Path, commit: str) -> None:
        """The worktree is at this commit now, with its files as they are."""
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
        return [self._shown(name) for name in self.central.changed(before, commit) if name in own]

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
            return Merge(None, None, onto, tuple(self._shown(name) for name in conflicts))
        handed_in = (
            one.author for one in self.central.commits(onto, self.central.task(task)) if one.work and not one.unfinished
        )
        author = next(handed_in, None)
        main = self._brings_main(epic, self.central.task(task))
        parents = (onto,) if main is None else (onto, main)
        return Merge(self.central.save(tree, parents, title, Made(task, employee=author)), tree, onto, ())

    def check_out(self, epic: int, commit: str) -> None:
        """The epic's worktree with exactly this commit."""
        self._put(self._path(epic), commit)

    def advance(self, epic: int, onto: str, commit: str) -> bool:
        """Whether the epic's branch is at `commit` now. It isn't when it had left `onto`."""
        try:
            self._git.run("update-ref", self.central.epic(epic), commit, onto)
        except GitFailed:
            now = self.tip(epic)
            if now == onto:
                raise
            return now == commit
        return True

    def advance_task(self, task: int, onto: str, commit: str) -> bool:
        """The same for the branch of a task that nobody works on."""
        try:
            self._git.run("update-ref", self.central.task(task), commit, onto)
        except GitFailed:
            now = self.central.commit(self.central.task(task))
            if now == onto:
                raise
            return now == commit
        return True

    def merged(self, epic: int, task: int) -> str | None:
        """The commit that the task became on its epic's branch."""
        if self.central.commit(self.central.epic(epic)) is None:
            return None
        found = (
            one.id for one in self.central.commits(self.central.main, self.central.epic(epic)) if one.ticket == task
        )
        return next(found, None)

    def newest_of(self, task: int) -> str:
        return self._git.run("rev-parse", "--verify", f"{self.central.task(task)}^{{commit}}").decode().strip()

    def tip(self, epic: int) -> str:
        return self._git.run("rev-parse", "--verify", f"{self.central.epic(epic)}^{{commit}}").decode().strip()

    def drop_task(self, task: int) -> None:
        """Removes what was kept of its reviews, and its branch.

        The branch goes last: after a crash, `tasks` finds what is left by it.
        """
        ref = self.central.task(task)
        with self._folders.lock:
            for path in self._paths():
                if self._head(path) == ref:  # a branch that's gone would come back with the next checkout
                    self._detach(path)
            self.drop_reviewed(task)
            if self.central.commit(ref) is not None:
                self._git.run("update-ref", "-d", ref)

    def leave(self, folder: Path) -> None:
        """Its worktree there belongs to no branch any more."""
        path = folder / self.name
        if self._git.folder(path).exists():
            self._detach(path)

    def branch(self, task: int) -> str:
        return self.central.short(self.central.task(task))

    def tasks(self) -> list[int]:
        """Those that have a branch."""
        found = self._git.run(
            "for-each-ref", "--format=%(refname)", self.central.task(0).removesuffix("0") + "*"
        ).decode()
        numbers = (ref.rpartition("-")[2] for ref in found.split())
        return sorted(int(number) for number in numbers if number.isdecimal())

    def _paths(self) -> list[Path]:
        """Its worktrees that epics have or had."""
        paths = [folder / self.name for folder in self._folders.owners()]
        return [path for path in paths if self._git.folder(path).exists()]

    # ---- what's in a worktree ---------------------------------------------------------------------------------------

    def _put(self, path: Path, commit: str, *, ignored: bool = True) -> None:
        """Exactly this commit, beside what's ignored, unless that has to go too. HEAD names no branch afterwards."""
        make_sure(path)
        self._detach(path)
        (self._git.folder(path) / "MERGE_HEAD").unlink(missing_ok=True)
        git_file, content = path / ".git", f"gitdir: {self._git.folder(path)}\n"
        if git_file.is_symlink() or not git_file.is_file() or git_file.read_text(errors="replace") != content:
            remove(git_file)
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
            remove(path / name / ".git")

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
        main = self.central.common(self.central.main, ref)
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

    def _save(self, tree: str, message: str, its: Made, path: Path, made: Callable[[str], object]) -> str:
        ref = self.central.task(its.ticket)
        before, merging = self.central.commit(ref), self._merging(path, ref)
        assert before is not None  # HEAD names it
        commit = self.central.save(tree, (before, merging) if merging else (before,), message, its)
        made(commit)
        self._git.run("update-ref", ref, commit, before)
        self._git.run("reset", "--quiet", "--mixed", worktree=path)  # also ends the merge
        return commit

    # ---- what is said about a file ----------------------------------------------------------------------------------

    def _matches(self, name: str, globs: tuple[str, ...]) -> bool:
        return matches(self.central.before + name, globs)

    def _nested_in(self, name: str) -> str:
        there = self._shown(name)
        return f"{there}/.git is a Git repository inside the project. Remove that .git, or the whole folder"

    def _is_protected(self, name: str) -> str:
        there = self._shown(name)
        return f"{there} is protected, and only the product manager changes it. Put it back as it was"


def remove(path: Path) -> None:
    """Whatever is there. A link is removed too, but not what it leads to."""
    if is_folder(path):
        remove_folder(path)
    else:
        path.unlink(missing_ok=True)
