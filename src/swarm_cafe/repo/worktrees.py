"""The worktree manager: the only one that creates worktrees, switches branches, commits and merges.

An epic works in all repositories of its project. What is called a commit here is a version, which names one commit for
each of them, and a tree is the content of one (versions.py). What is done in a single repository is in
one_repository.py. A task works in one repository, so its branch is only there.

It keeps no state of its own but which reading worktrees are taken, and a start frees those. With several
repositories, an epic is where `versions.git` says. That moves first and in one step, and then its branch in each
repository follows. So after a crash, either none of them has moved or the next start moves the rest.
"""

import os
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from swarm_cafe.repo import lfs
from swarm_cafe.repo.central import NOTHING, Access, Central, Facts
from swarm_cafe.repo.folders import Folders, NotCheckedOut, is_something_else
from swarm_cafe.repo.git import GitFailed, Person, person_of_machine
from swarm_cafe.repo.one_repository import NOTHING_CHANGED, Merge, OneRepository, remove
from swarm_cafe.repo.settings_repository import BY_HAND, Gates, SettingsRepository
from swarm_cafe.repo.versions import Versions
from swarm_cafe.settings import SCRIPTS
from swarm_cafe.workflow.types import GATES

if TYPE_CHECKING:
    from swarm_cafe.home import ProjectHome
    from swarm_cafe.settings import Settings

__all__ = ["Checkout", "Compared", "Merge", "NotCheckedOut", "Source", "Worktrees", "worktrees_of"]


@dataclass(frozen=True)
class Source:
    """A repository of a project."""

    name: str  # in the project
    repo: Path  # its central copy
    address: str
    branch: str  # its main one
    access: Access | None = None


@dataclass(frozen=True)
class Checkout:
    path: Path  # where an agent works: the only repository's worktree, or with several, the folder with all of them
    folder: Path  # with the worktrees of all repositories beside each other
    repositories: Mapping[str, Path]
    conflicts: tuple[str, ...] = ()  # files the coder has to solve


@dataclass(frozen=True)
class Compared:
    """How somebody who works in a checkout sees what differs between two versions."""

    commands: tuple[str, ...]  # one for each repository that differs
    text: str  # what no command shows there: the copy of the settings repository is in no container


class Worktrees:
    def __init__(
        self,
        sources: Sequence[Source],
        folder: Path,
        prefix: str,
        *,
        owners: Path,
        versions: Path,
        gates: Central | None = None,
        person: Person | None = None,
        stop: threading.Event | None = None,
        silence: float | None = None,
    ):
        """`gates`: the copy of the project's part of the settings repository, unless all it needs is adopted.
        `person`: who the commits are from. `stop` and `silence`: end what waits for a remote (git.py)."""
        self._folders = Folders(folder, owners)
        self._lock = self._folders.lock
        centrals = {
            one.name: Central(
                *(one.repo, one.address, one.branch, prefix, one.access), person=person, stop=stop, silence=silence
            )
            for one in sources
        }
        self._alone = len(centrals) == 1  # then its files are called as in the repository
        for name, central in centrals.items():
            central.before = "" if self._alone else f"{name}/"
        if gates is not None:
            gates.before = f"../{GATES}/" if self._alone else f"{GATES}/"
            centrals[GATES] = gates
        for name, central in centrals.items():
            central.name, central.lock = name, self._lock
        self.central = next(iter(centrals.values()))  # of the project's first repository
        self.versions = Versions(versions, centrals)
        self.each = {name: OneRepository(name, central, self._folders) for name, central in centrals.items()}
        self._first = next(iter(self.each.values()))
        self._only = self._first if len(self.each) == 1 else None  # then all versions are its commits
        self._settled = False
        self.reached: Callable[[str], None] = lambda _: None  # for tests: a branch has moved, and others will

    @property
    def alone(self) -> bool:
        """Whether the project has only one repository, beside what the settings have for it."""
        return self._alone

    def know(self, facts: Facts) -> None:
        """From now on, what is known about a commit is kept there."""
        for one in self.each.values():
            one.central.facts = facts

    # ---- the project ------------------------------------------------------------------------------------------------

    def lfs_problems(self) -> list[str]:
        """Whether the project needs Git LFS and this machine doesn't have it. Changes nothing."""
        its = [one.central for name, one in self.each.items() if name != GATES]
        return list(dict.fromkeys(problem for central in its for problem in lfs.problems(central)))

    def sync(self) -> None:
        """Fetches main of all repositories. The first time it also finishes what was begun before a crash or an
        update."""
        with self._lock:
            self._take_over()
            for one in self.each.values():
                one.central.make_ready()
            self._settle()
        for one in self.each.values():
            one.central.sync()  # without the lock, since a service can take long to answer

    def _take_over(self) -> None:
        """What versions before left. They kept the files with the owners beside the worktrees, where agents can write.

        So that is done once: from then on, such files there mean nothing. When it's killed in between, the next start
        goes on with it.
        """
        owned, folder, first = self._folders.owned, self._folders.folder, self._first
        if not owned.exists():
            new = owned.with_name(f".{owned.name}.new")
            new.mkdir(parents=True, exist_ok=True)
            for file in list(folder.glob("*.epic")):
                os.replace(file, new / file.name)
            os.replace(new, owned)
        for there in self._folders.owners():
            first.take_in(there)
        of_before = [file for file in owned.glob("read-*.ready") if "." not in file.stem]
        names = {file.stem for file in of_before}
        for place in (folder, first.central.git.repo / "worktrees"):
            names |= {small.name for small in place.glob("small-*")}
        for name in names:  # those for reading are quickly made again
            remove(folder / name)
            remove(first.central.git.repo / "worktrees" / name)
        for file in of_before:
            file.unlink()

    def _settle(self) -> None:
        """Each branch of an epic follows, if a crash came before that."""
        if self._settled or self._only is not None:
            return
        self.versions.make_ready()
        for branch in self.versions.branches():
            self._follow(branch)
        self._settled = True

    def main(self) -> str | None:
        """That of all repositories, as it was fetched last. None: one never was."""
        found = {name: one.central.commit(one.central.main) for name, one in self.each.items()}
        there = {name: commit for name, commit in found.items() if commit is not None}
        return self.versions.make(there, ()) if len(there) == len(found) else None

    # ---- versions ---------------------------------------------------------------------------------------------------

    def parts(self, version: str) -> Mapping[str, str]:
        """The commit of each repository, or the tree when it's a content. One from before a repository came into the
        project has that as it is in main."""
        there = self.versions.commits(version)
        return {name: there[name] if name in there else self._main_of(one) for name, one in self.each.items()}

    def _main_of(self, one: OneRepository) -> str:
        commit = one.central.commit(one.central.main)
        if commit is None:
            raise GitFailed(f"there is no branch {one.central.main_branch} of {one.name} yet")
        return commit

    def together(self, epic: int, version: str, new: Mapping[str, str]) -> str:
        """This version of the epic with other commits in some repositories. It's kept until the epic ends."""
        before = self.parts(version)
        after = {**before, **new}
        if self._only is not None:
            return after[self._only.name]
        if after == before and self.versions.commits(version).keys() == after.keys():
            return version
        made = self.versions.make(after, (version,))
        self.keep(epic, made)
        return made

    def content(self, version: str) -> str:
        """The tree of all its files. It's the same for the same files, whatever their commits."""
        return self.versions.content(version)

    def commit_in(self, version: str, repository: str) -> str:
        return self.parts(version)[repository]

    def repository_of(self, task: int) -> str | None:
        """Where it works, once it has begun."""
        its = self._of_task(task)
        return None if its is None else its.name

    def moved(self, before: str, after: str) -> list[str]:
        """The repositories whose commits differ."""
        old, new = self.parts(before), self.parts(after)
        return [name for name in self.each if old[name] != new[name]]

    def repository_with(self, file: str) -> str:
        """The one that has a file which is named as in the epic's folder."""
        name, _, inside = file.partition("/")
        return name if inside and name in self.each and (name == GATES or not self._alone) else self._first.name

    def in_git(self, repository: str) -> str:
        """How somebody in a checkout uses Git on it."""
        return "git" if self._alone else f"git -C {repository}"

    def keep(self, epic: int, version: str) -> None:
        """Until the epic ends, whatever happens to the branches."""
        for name, commit in self.parts(version).items():
            self.each[name].central.keep(epic, commit)
        if self._only is None and self.versions.commits(version).keys() == self.each.keys():
            self.versions.keep(epic, version)

    def _same(self, one: str, other: str) -> bool:
        return one == other or self.parts(one) == self.parts(other)

    def called(self, version: str, files: Iterable[str] = ()) -> str:
        """A version for people and agents, who can only look up commits. `files`: only the repositories of these."""
        if self._alone:
            return self.parts(version)[self._first.name]
        of = {file.partition("/")[0] for file in files} or self.each.keys() - {GATES}
        return ", ".join(f"{commit} in {name}" for name, commit in self.parts(version).items() if name in of)

    def shows(self, version: str, files: Iterable[str]) -> tuple[str, ...]:
        """The commands that show a file of a version, for each repository that these files are in."""
        parts = self.parts(version)
        if self._alone:
            return (f"git show {parts[self._first.name]}:<file>",)
        of = {file.partition("/")[0] for file in files}
        return tuple(f"git -C {name} show {parts[name]}:<file in {name}>" for name in self.each if name in of)

    # ---- before a run -----------------------------------------------------------------------------------------------

    def prepare(
        self,
        epic: int,
        task: int,
        repository: str | None = None,
        *,
        coder: bool = True,
        main: str | None = None,
        solution: str | None = None,
        solved: tuple[str, ...] = (),
    ) -> Checkout:
        """The task's branch in its epic's folder. Only for a coder, what's new in the epic comes into it first.

        `repository`: the one that the task works in, which is the project's first one if nothing else is said. Later
        on, the task stays there. All others are as the epic has them. `main`: this version of it comes in too, before
        the epic, but only in that repository. `solution`: a commit that has the files `solved` as the product manager
        wants them.
        """
        folder = self._take(epic)
        its = self._of_task(task) or self.each[repository or self._first.name]
        for name, commit in self.parts(self.tip(epic)).items():
            if name != its.name:
                self.each[name].check_out(epic, commit)
        conflicts = its.prepare(
            epic,
            task,
            coder=coder,
            main=None if main is None else self.parts(main)[its.name],
            solution=None if solution is None else self.parts(solution)[its.name],
            solved=solved,
        )
        return replace(self._checkout(folder), conflicts=conflicts)

    def _of_task(self, task: int) -> OneRepository | None:
        """The repository that it works in, once it has begun."""
        return next((one for one in self.each.values() if one.central.commit(one.central.task(task))), None)

    def _its(self, task: int) -> OneRepository:
        there = self._of_task(task)
        if there is None:
            raise GitFailed(f"task {task} has no branch")
        return there

    def _checkout(self, folder: Path) -> Checkout:
        there = {name: folder / name for name in self.each}
        return Checkout(there[self._first.name] if self._alone else folder, folder, there)

    # ---- for those who only read ------------------------------------------------------------------------------------

    def reading(self, commit: str, files_of: Path | None = None) -> Checkout:
        """A free folder with only the source. Nobody else gets it until `give_back`, or until the next start.

        `files_of`: a folder in which somebody is working on this commit. The files are as they are there now, but
        without what Git ignores.
        """
        folder = self._folders.take_for_reading()
        try:
            for name, one in self.parts(commit).items():
                self.each[name].read(folder, one, files_of)
        except BaseException:
            if self._usable(folder):  # else the next one would fail there too
                self._folders.free(folder)
            raise
        return self._checkout(folder)

    def _usable(self, folder: Path) -> bool:
        return not is_something_else(folder) and all(one.usable(folder) for one in self.each.values())

    def is_still_there(self, folder: Path) -> bool:
        """The worktrees in this folder, with nothing else in the place of one."""
        return folder.is_dir() and self._usable(folder) and all((folder / name).is_dir() for name in self.each)

    def keep_reading(self, folder: Path) -> None:
        """This folder has somebody from before the start, who goes on there. Nobody else gets it."""
        self._folders.keep(folder)

    def free_reading(self, folder: Path) -> None:
        """Nobody goes on there."""
        self._folders.free(folder)

    def checked_out(self, folder: Path) -> str:
        """What is checked out there."""
        return self.versions.make({name: one.at(folder) for name, one in self.each.items()}, ())

    def copy(self, folder: Path) -> Checkout:
        """A reading one with the commit and the files that this folder has now, while somebody is working there."""
        return self.reading(self.checked_out(folder), files_of=folder)

    def give_back(self, checkout: Checkout) -> None:
        """What is in it is removed when the next one gets it."""
        self._folders.free(checkout.folder)

    # ---- CI ---------------------------------------------------------------------------------------------------------

    def ci(self, folder: Path, commit: str) -> Checkout:
        """CI's own folder with exactly this commit, beside what was built in it before. No epic ever gets it.

        Only when no job is left in it.
        """
        old = folder.with_name(f"{folder.name}.ready")  # versions before had it there
        if old.exists():
            with self._lock:
                self._first.take_in(folder)
                old.unlink()
        for name, one in self.parts(commit).items():
            self.each[name].ci(folder, one)
        return self._checkout(folder)

    def refusals_of_ci(self, commit: str, tree: str, protected: tuple[str, ...]) -> list[str]:
        """Why CI can't put its fixes on the epic's branch as they are."""
        return [
            wrong for one, old, new in self._differ(commit, tree) for wrong in one.refusals_of_ci(old, new, protected)
        ]

    def fix(
        self, epic: int, folder: Path, onto: str, work: int, employee: str, fixes: tuple[str, ...], tree: str
    ) -> str | None:
        """Puts this tree on the epic's branch, with what it fixes. None: the branch isn't at `onto` any more.

        `onto`: what was checked out there. HEAD can be another commit by now, since the CI agent can use Git on the
        machine.
        """
        changed = {
            one.name: one.with_fixes(epic, old, work, employee, fixes, new)
            for one, old, new in self._differ(onto, tree, always=self._only)
        }
        commit = self.together(epic, onto, changed)
        if not self.advance(epic, onto, commit):
            return None
        self.stay_at(folder, commit)
        return commit

    def fixes(self, base: str, commit: str) -> dict[str, list[str]]:
        """What CI put right since this version of main, by the repositories that it was in, the first one first.

        A fix that needed several of them is there in each."""
        old, new = self.parts(base), self.parts(commit)
        found = {name: one.central.fixes(old[name], new[name]) for name, one in self.each.items()}
        return {name: fixes for name, fixes in found.items() if fixes}

    def put_branch_back(self, epic: int, commit: str, work: int | None = None) -> None:
        """The epic's branch at this commit again, wherever it is: the CI agent can move it with Git on the machine.

        `work`: a fix that the swarm committed for this work right on top of it stays, also when it's a part of the
        epic's one commit already (`Epics.as_one`).
        """
        if self._only is not None:
            self._only.put_branch_back(epic, commit, work)
            return
        with self._lock:
            branch = self.central.epic(epic)
            now = self.versions.at(branch)
            if now is None or not self._has_fix(epic, now, commit, work):
                self.versions.move(branch, self.together(epic, commit, {}), now)
            self._follow(branch)

    def _has_fix(self, epic: int, now: str, commit: str, work: int | None) -> bool:
        there, before = self.parts(now), self.parts(commit)
        return all(
            there[name] == old or one.has_fix(epic, there[name], old, work)
            for (name, one), old in zip(self.each.items(), before.values(), strict=True)
        )

    # ---- commits in the epic's folder -------------------------------------------------------------------------------

    def newest(self, epic: int, task: int | None = None) -> str:
        """What there is of a task. Before it's begun that's its epic, and before that one is, main."""
        if self.has_branch(epic):
            there = self.tip(epic)
        else:  # whichever has none yet is named
            there = self.versions.make({name: self._main_of(one) for name, one in self.each.items()}, ())
        its = None if task is None else self._of_task(task)
        if task is None or its is None:
            return there
        return self.versions.make({**self.parts(there), its.name: its.newest_of(task)}, ())

    def review(self, epic: int, commit: str) -> Checkout:
        """The epic's folder with exactly this commit. `put_back` removes what is changed there."""
        return self.check_out(epic, commit)

    def check_out(self, epic: int, commit: str) -> Checkout:
        folder = self._take(epic)
        for name, one in self.parts(commit).items():
            self.each[name].check_out(epic, one)
        return self._checkout(folder)

    def with_merge(self, epic: int, tree: str, other: str) -> Checkout:
        """The epic's folder with a merge of `other` in the files, as this tree has it."""
        folder, theirs, tip = self._take(epic), self.parts(other), self.parts(self.tip(epic))
        for name, one in self.parts(tree).items():
            if self.each[name].central.contains(tip[name], theirs[name]):
                self.each[name].check_out(epic, tip[name])
            else:
                self.each[name].with_merge(epic, one, theirs[name])
        return self._checkout(folder)

    def put_back(self, epic: int) -> None:
        """Removes what was changed on a commit. A worktree that a coder left on its branch isn't touched."""
        folder = self._folders.find(epic)
        if folder is not None:
            for one in self.each.values():
                one.put_back(epic)

    # ---- handing in -------------------------------------------------------------------------------------------------

    def tree(self, epic: int) -> str:
        """All files as they are now. `refusals` says whether it may be committed."""
        return self.tree_of(self._folders.of(epic))

    def tree_of(self, folder: Path) -> str:
        """The same for any folder with worktrees."""
        return self.versions.of_trees({name: one.tree_of(folder / name) for name, one in self.each.items()})

    def _differ(
        self, before: str, after: str, always: OneRepository | None = None
    ) -> list[tuple[OneRepository, str, str]]:
        """The repositories in which something differs between two trees or commits, with those of each."""
        old, new = self.parts(before), self.parts(after)
        return [
            (one, old[name], new[name])
            for name, one in self.each.items()
            if one is always or old[name] != new[name] and one.central.changed(old[name], new[name])
        ]

    def changed(self, before: str, after: str) -> list[str]:
        """The files that differ between two trees or commits."""
        return [name for one, old, new in self._differ(before, after) for name in one.changed(old, new)]

    def diff(self, before: str, after: str) -> str:
        """How they differ, with the repository before the name of each file when there are several."""
        return "".join(
            one.central.diff(old, new, one.central.changed(old, new)) for one, old, new in self._differ(before, after)
        )

    def compare(self, before: str, after: str) -> Compared:
        """The same for somebody who can use Git in a checkout."""
        commands, text = list[str](), ""
        for one, old, new in self._differ(before, after):
            if one.name == GATES:
                text = one.central.diff(old, new, one.central.changed(old, new))
            else:
                commands.append(f"git{'' if self._alone else f' -C {one.name}'} diff {old} {new}")
        if self._alone and not commands and not text:
            commands.append(f"git diff {self.called(before)} {self.called(after)}")
        return Compared(tuple(commands), text)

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
        its, folder, now = self._its(task), self._folders.of(epic), self.parts(tree)
        others = [
            f"{file} isn't in {its.name}, and this task only works there. Put it back as it was"
            for name, one in self.each.items()
            if one is not its
            for file in one.changed(one.at(folder), now[name])
        ]
        fixed = None if solution is None else self.parts(solution)[its.name]
        wrong = its.refusals(epic, task, now[its.name], protected, solution=fixed, solved=solved)
        return others if others and wrong == [NOTHING_CHANGED] else others + wrong

    def commit(self, epic: int, task: int, work: int, employee: str, message: str, tree: str) -> str:
        """Commits this tree, whatever is in the worktree by now."""
        its = self._its(task)
        made = self._made(epic, task, its)
        commit = its.commit(epic, task, work, employee, message, self.parts(tree)[its.name], made)
        return self._of_its_commit(task, commit) or made(commit)

    def _made(self, epic: int, task: int, its: OneRepository) -> Callable[[str], str]:
        """For a commit of the task, before a branch has it: the version of the epic with that, which is kept."""

        def made(commit: str) -> str:
            version = self.together(epic, self.tip(epic), {its.name: commit})
            if self._only is None:
                self.versions.keep_of_task(task, commit, version)
            return version

        return made

    def _of_its_commit(self, task: int, commit: str) -> str | None:
        return commit if self._only is not None else self.versions.of_task(task, commit)

    def committed(self, task: int, work: int) -> str | None:
        """What this work handed in. Unfinished work isn't."""
        its = self._of_task(task)
        commit = None if its is None else its.committed(task, work)
        return None if commit is None else self._of_its_commit(task, commit) or commit

    def save_unfinished(self, epic: int, task: int, work: int, employee: str, how: str) -> str | None:
        """`how` the run ended. None: there is nothing to save, or the run never got its worktree.

        What it changed in another repository than the task's is thrown away with the next checkout.
        """
        its = self._of_task(task)
        if its is None:
            return None
        made = self._made(epic, task, its)
        commit = its.save_unfinished(epic, task, work, employee, how, made)
        return None if commit is None else self._of_its_commit(task, commit)

    # ---- the product manager ----------------------------------------------------------------------------------------

    def protected(self, commit: str, tree: str, protected: tuple[str, ...]) -> list[str]:
        """The protected files that were changed since this commit."""
        return [file for one, old, new in self._differ(commit, tree) for file in one.protected(old, new, protected)]

    def refusals_of_protected(self, commit: str, tree: str, protected: tuple[str, ...]) -> list[str]:
        """Why the changes since this commit aren't only those of protected files."""
        differ = self._differ(commit, tree)
        if not differ:
            return ["nothing changed"]
        return [wrong for one, old, new in differ for wrong in one.refusals_of_protected(old, new, protected)]

    def commit_protected(self, epic: int, work: int, employee: str, message: str, tree: str) -> str:
        """Only the commit, on top of the epic's branch. It's kept, and `advance` and `move_to` follow."""
        tip = self.tip(epic)
        changed = {
            one.name: one.commit_protected(epic, work, employee, message, new)
            for one, _, new in self._differ(tip, tree, always=self._only)
        }
        return self.together(epic, tip, changed)

    def move_to(self, epic: int, commit: str) -> None:
        """The epic's folder is at this commit now, with its files as they are."""
        self.stay_at(self._folders.of(epic), commit)

    def stay_at(self, folder: Path, commit: str) -> None:
        """The same for any folder with worktrees."""
        for name, one in self.parts(commit).items():
            self.each[name].stay_at(folder / name, one)

    # ---- reviews ----------------------------------------------------------------------------------------------------

    def base(self, epic: int, commit: str, *, task: bool) -> str:
        """What a task's or an epic's commit is compared with: the epic it was built on, or main."""
        return self.versions.make(
            {name: self.each[name].base(epic, one, task=task) for name, one in self.parts(commit).items()}, ()
        )

    def changed_since(self, epic: int, before: str, commit: str, *, task: bool) -> list[str]:
        """The files of a task or an epic that differ from what was reviewed before.

        What only came in with a newer base isn't its own, also when the branch was rebased since.
        """
        return [
            file
            for one, old, new in self._differ(before, commit)
            for file in one.changed_since(epic, old, new, task=task)
        ]

    def keep_reviewed(self, ticket: int, role: str, commit: str) -> None:
        """So that the next review can be compared with it, whatever happens to the branch."""
        for name, one in self.parts(commit).items():
            self.each[name].keep_reviewed(ticket, role, one)

    def drop_reviewed(self, ticket: int) -> None:
        for one in self.each.values():
            one.drop_reviewed(ticket)

    # ---- merging ----------------------------------------------------------------------------------------------------

    def merge(self, epic: int, task: int, title: str) -> Merge:
        """The task as one commit on top of the epic's branch in its repository. No branch is moved, that's `advance`.

        When main came in with the task, it's a parent too: from then on it's part of the epic.
        """
        its, onto = self._its(task), self.tip(epic)
        there = its.merge(epic, task, title)
        if there.commit is None:
            return replace(there, onto=onto)
        version = self._made(epic, task, its)(there.commit)
        return Merge(version, self.versions.content(version), onto, ())

    def merged(self, epic: int, task: int) -> str | None:
        """The commit that the task became on its epic's branch."""
        if not self.has_branch(epic):
            return None
        for one in self.each.values():
            if (commit := one.merged(epic, task)) is not None:
                return self._of_its_commit(task, commit) or self.tip(epic)
        return None

    def advance(self, epic: int, onto: str, commit: str, *, replayed: bool = False) -> bool:
        """Whether the epic's branch is at `commit` now. It isn't when it had left `onto`.

        Only commits that were `replayed` on another version of main can leave out what the branch had.
        """
        if not replayed and not self.versions.contains(commit, onto):
            raise GitFailed(f"{commit} doesn't have everything that the branch of epic {epic} had")
        if self._only is not None:
            return self._only.advance(epic, onto, commit)
        with self._lock:
            now = self.tip(epic)
            if not self._same(now, onto):
                if not self._same(now, commit):
                    return False
                self._follow(self.central.epic(epic))  # it can have failed the last time
                return True
            self.move(epic, now, commit)
        return True

    def move(self, epic: int, onto: str | None, commit: str) -> None:
        """The epic's branch, which is at `onto`, in all repositories. None: there is none yet."""
        branch = self.central.epic(epic)
        if self._only is not None:
            self._only.central.git.run("update-ref", branch, commit, onto or NOTHING)
            return
        with self._lock:
            self.versions.move(branch, self.together(epic, commit, {}), onto)
            self.reached("version")
            self._follow(branch)

    def _follow(self, branch: str) -> None:
        version = self.versions.at(branch)
        assert version is not None  # it was moved, or found, right before
        for name, commit in self.versions.commits(version).items():
            central = self.each[name].central
            if central.commit(branch) != commit:
                central.git.run("update-ref", branch, commit)
                self.reached(name)

    def advance_task(self, task: int, onto: str, commit: str) -> bool:
        """The same for the branch of a task that nobody works on."""
        its = self._its(task)
        there = self.parts(commit)[its.name]
        if self._only is None:
            self.versions.keep_of_task(task, there, commit)
        return its.advance_task(task, self.parts(onto)[its.name], there)

    def tip(self, epic: int) -> str:
        if self._only is not None:
            return self._only.tip(epic)
        return self.versions.at(self.central.epic(epic)) or self._come_from_before(epic)

    def _come_from_before(self, epic: int) -> str:
        """An epic that began while the project had only its first repository. It gets a branch in the others too."""
        with self._lock:
            version = self.together(epic, self._first.tip(epic), {})
            self.move(epic, None, version)
        return version

    def has_branch(self, epic: int) -> bool:
        branch = self.central.epic(epic)
        return self.versions.at(branch) is not None or self.central.commit(branch) is not None

    def drop_task(self, task: int) -> None:
        """Removes what was kept of its reviews, and its branch.

        The branch goes last: after a crash, `tasks` finds what is left by it.
        """
        self.versions.drop_of_task(task)
        for one in self.each.values():
            one.drop_task(task)

    def release(self, epic: int) -> None:
        """Its folder is free for the next epic. Its branch stays: only `Epics.end` removes that."""
        with self._lock:
            folder = self._folders.find(epic)
            if folder is not None:
                for one in self.each.values():
                    one.leave(folder)
                self._folders.release(epic)
        self.drop_reviewed(epic)

    # ---- the way into main ------------------------------------------------------------------------------------------

    def has_landed(self, main: str, commit: str, repository: str) -> bool:
        """Whether this version of main has what the commit changes in this repository. That can be gone here."""
        return self.each[repository].central.has(self.commit_in(main, repository), self.commit_in(commit, repository))

    def main_with(self, repository: str, commit: str, others: str | None = None) -> str:
        """Main when one repository is at this commit. `others`: the version with all others, or else main itself."""
        there = {name: self._main_of(one) for name, one in self.each.items()} if others is None else self.parts(others)
        return self.versions.make({**there, repository: commit}, ())

    def branch(self, task: int) -> str:
        return self.central.short(self.central.task(task))

    def tasks(self) -> list[int]:
        """Those that have a branch."""
        return sorted({task for one in self.each.values() for task in one.tasks()})

    def epics(self) -> list[int]:
        """Those that have a folder with worktrees."""
        return self._folders.epics()

    def take(self, epic: int) -> None:
        """Gives a folder with worktrees to an epic that has a branch."""
        self._take(epic)

    def _take(self, epic: int) -> Path:
        tip = self.parts(self.tip(epic))

        def fill(folder: Path) -> None:
            for name, one in self.each.items():
                one.have(folder, tip[name])

        return self._folders.take(epic, self._usable, fill)


def worktrees_of(
    home: ProjectHome,
    settings: Settings,
    access: Mapping[str, Access] | None = None,
    stop: threading.Event | None = None,
) -> Worktrees:
    """Those of a project, with what the settings have for its gates. `access`: for the repositories on GitHub. `stop`:
    ends what waits for a remote."""
    person = settings.author or person_of_machine()
    sources = [
        Source(
            one.name,
            home.repository(one.name) if at else home.repo,
            one.address,
            one.branch,
            (access or {}).get(one.name),
        )
        for at, one in enumerate(settings.repositories)
    ]
    gates = None
    if home.gates_copy.exists() or has_scripts(home):
        SettingsRepository(home.of.settings, person=person).commit(BY_HAND)
        gates = Gates(home.gates_copy, home.of.settings, home.name, settings.branch_prefix, person)
    return Worktrees(
        *(sources, home.worktrees, settings.branch_prefix),
        owners=home.owners,
        versions=home.versions,
        gates=gates,
        person=person,
        stop=stop,
    )


def has_scripts(home: ProjectHome) -> bool:
    """Whether the settings have a gate of the project. Without one, all its repositories have their own."""
    return any((home.settings / GATES / name).exists() for name in SCRIPTS)
