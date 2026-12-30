"""How epics follow main: from their beginning, over every new version of it, until they are merged or cancelled.

No agent is needed for any of this. Like the worktree manager, it keeps no state but what is in the central copy.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from swarm_cafe.repo.central import Commit, Made, shown
from swarm_cafe.repo.one_repository import OneRepository
from swarm_cafe.repo.worktrees import Checkout, Worktrees

SOLVED = "refs/swarm/solved/"  # with the number of a finding: the product manager's solution of its conflict


@dataclass(frozen=True)
class BroughtIn:
    commit: str | None  # the epic with main in it. None: there are conflicts
    tree: str | None
    onto: str  # where the epic's branch was
    conflicts: tuple[str, ...]  # the names as Git has them, after the repository's when there are several
    replayed: bool  # its commits are new ones, on top of main


@dataclass(frozen=True)
class Misfits:
    main: str  # the version that the epic's branch doesn't have, as agents can look it up
    files: tuple[str, ...]
    shows: tuple[str, ...]  # the commands that show a file of it


type Built = tuple[str, str | None]  # the title of a task, and its repository. None: the project's first one


class Epics:
    def __init__(self, worktrees: Worktrees):
        self._worktrees = worktrees
        self._central = worktrees.central
        self._each = {name: _InOne(one) for name, one in worktrees.each.items()}
        self._only = next(iter(self._each.values())) if len(self._each) == 1 else None

    # ---- before anything is built -----------------------------------------------------------------------------------

    def begin(self, epic: int) -> str:
        """The commit that the epic is now, in a folder of its own. It has the latest main, as long as nobody has
        built anything.

        What the product manager has changed before is put on top of a newer main. If that doesn't fit in one of the
        repositories, the branch stays as it was in all of them, `misfits` names the files, and the conflict comes up
        again when main is brought in.
        """
        there = self._worktrees
        main = self.main()  # before the lock, since a service can take long to answer
        with self._central.lock:
            if self._central.commit(self._central.epic(epic)) is None:
                there.move(epic, None, main)
            elif not there.versions.contains(tip := there.tip(epic), main):
                theirs, new = there.parts(main), dict[str, str]()
                for name, commit in there.parts(tip).items():
                    if (moved := self._each[name].on_newer(epic, commit, theirs[name])) is None:
                        break
                    new[name] = moved
                else:
                    there.move(epic, tip, there.together(epic, tip, new))
        there.take(epic)
        return there.tip(epic)

    def misfits(self, epic: int) -> Misfits | None:
        """Where the epic doesn't fit on main as it was fetched last. None: it does, or it has it already."""
        main = self.last_main()
        assert main is not None  # `begin` has fetched it
        there = self.bring_in(epic, main)
        if there.commit is not None:
            return None
        files = tuple(shown(name) for name in there.conflicts)
        return Misfits(self._worktrees.called(main, files), files, self._worktrees.shows(main, files))

    def main(self) -> str:
        """The latest one, of all repositories."""
        self._worktrees.sync()
        commit = self.last_main()
        assert commit is not None  # fetching it would have failed
        return commit

    def last_main(self) -> str | None:
        """As it was fetched last. None: it never was."""
        return self._worktrees.main()

    # ---- bringing in main -------------------------------------------------------------------------------------------

    def bring_in(self, epic: int, base: str, version: str | None = None) -> BroughtIn:
        """The epic with this version of main, in all repositories or in none. No branch is moved, that's
        `Worktrees.advance`. `version`: that of one of its tasks instead, to test it.

        Its commits are replayed on main. Once main was merged into it, that would bring the conflicts of then up again,
        so main is merged from then on. A version that doesn't fit is kept, since it comes in with a task later.
        """
        there = self._worktrees
        tip, theirs = version or there.tip(epic), there.parts(base)
        found = {name: self._each[name].with_main(epic, one, theirs[name]) for name, one in there.parts(tip).items()}
        conflicts = tuple(
            there.each[name].central.before + file
            for name, one in found.items()
            if one.commit is None
            for file in one.conflicts
        )
        if conflicts:
            there.keep(epic, base)
            return BroughtIn(None, None, tip, conflicts, False)
        new = {name: one.commit for name, one in found.items() if one.commit is not None}
        commit = there.together(epic, tip, new)
        return BroughtIn(commit, there.versions.content(commit), tip, (), any(one.replayed for one in found.values()))

    # ---- conflicts in protected files --------------------------------------------------------------------------------

    def solve(self, epic: int, base: str) -> Checkout:
        """The epic's folder with this version of main merged into the files, and the conflicts in them."""
        there = self._worktrees
        theirs, trees, conflicts = there.parts(base), dict[str, str](), list[str]()
        for name, tip in there.parts(there.tip(epic)).items():
            central = there.each[name].central
            trees[name], files = central.merge_trees(tip, theirs[name])
            conflicts += map(central.shown, files)
        checkout = there.with_merge(epic, there.versions.of_trees(trees), base)
        return replace(checkout, conflicts=tuple(conflicts))

    def refusals(self, epic: int, base: str, tree: str, files: tuple[str, ...]) -> list[str]:
        """Why this tree doesn't solve the conflict in these files, and only that."""
        there = self._worktrees
        tips, theirs = there.parts(there.tip(epic)), there.parts(base)
        wrong, marked = list[str](), set[str]()
        for name, new in there.parts(tree).items():
            one = there.each[name]
            merged, _ = one.central.merge_trees(tips[name], theirs[name])
            marked |= {one.central.shown(file) for file in one.with_marks(new)}
            wrong += [
                f"{file} isn't one of the protected files with a conflict. Put it back as it was"
                for file in one.changed(merged, new)
                if file not in files
            ]
        return wrong + [
            f"{name} still has conflict marks. Solve the conflict and remove them" for name in files if name in marked
        ]

    def solved(self, epic: int, finding: int, base: str, work: int, employee: str, message: str, tree: str) -> str:
        """Main merged into the epic, with the solution. It's kept, and no branch is moved: that's `advance`."""
        there = self._worktrees
        tip, theirs, trees, new = there.tip(epic), there.parts(base), there.parts(tree), dict[str, str]()
        its = Made(epic, work, employee)
        for name, ours in there.parts(tip).items():
            central = there.each[name].central
            if self._only is None and central.contains(ours, theirs[name]):
                continue  # it has main already, so there was no conflict
            new[name] = central.save(trees[name], (ours, theirs[name]), message, its)
            central.git.run("update-ref", f"{SOLVED}{finding}", new[name])
        return there.together(epic, tip, new)

    # ---- the end ----------------------------------------------------------------------------------------------------

    def as_one(self, epic: int, commit: str, base: str, title: str, tasks: Sequence[Built]) -> str:
        """All of the epic as one commit on this version of main, with the content of `commit`, which has main in it.
        With several repositories, that is one in each that it changes. The others are as in main. When it changes
        none, the first has a commit without a change. Each names only the tasks that worked there.

        `commit` is kept, and no branch is moved: that's `Worktrees.advance`. If it's that one commit already, it stays.
        """
        there = self._worktrees
        parts, theirs = there.parts(commit), there.parts(base)
        centrals = {name: there.each[name].central for name in parts}
        changed = [name for name, one in parts.items() if centrals[name].tree(one) != centrals[name].tree(theirs[name])]
        # One that ends up changing nothing is merged too, or it would never be over
        new = dict(theirs) | {
            name: self._each[name].as_one(epic, parts[name], theirs[name], self._text(name, title, tasks))
            for name in changed or list(parts)[:1]
        }
        if new != there.parts(commit):
            there.keep(epic, commit)
        return there.together(epic, commit, new)

    def _text(self, repository: str, title: str, tasks: Sequence[Built]) -> str:
        first = next(iter(self._each))
        its = [title for title, where in tasks if self._only is not None or (where or first) == repository]
        return "\n".join([_line(title), "", *(f"- {_line(task)}" for task in its)])

    def to_land(
        self, epic: int, commit: str, base: str, title: str, how: Literal["rebase", "commit"], repository: str
    ) -> str:
        """What main becomes in this repository: the commit that passed, or a merge commit with exactly its content. All
        others stay as they are in `commit`. It's kept."""
        there = self._worktrees
        if how == "commit":
            one, theirs = there.commit_in(commit, repository), there.commit_in(base, repository)
            if self._only is not None or one != theirs:
                central = there.each[repository].central
                new = central.save(central.tree(one), (theirs, one), _line(title), Made(epic))
                commit = there.together(epic, commit, {repository: new})
        there.keep(epic, commit)
        return commit

    def end(self, epic: int, tasks: Iterable[int] = ()) -> None:
        """Removes everything of an epic that is merged or cancelled, and of these tasks. Its folder is free then.

        `known` finds what is left by its branches, so those go last."""
        there = self._worktrees
        for task in tasks:
            there.drop_task(task)
        there.release(epic)
        there.versions.drop_kept(epic)
        there.versions.remove(self._central.epic(epic))
        for one in self._each.values():
            one.end(epic)

    def known(self) -> list[int]:
        """Those that have a branch or a folder."""
        there = {epic for one in self._each.values() for epic in one.known()}
        return sorted(there | set(self._worktrees.epics()))


class _InOne:
    """The same in one of the repositories, with its own commits."""

    def __init__(self, one: OneRepository):
        self._central = one.central
        self._git = one.central.git

    def on_newer(self, epic: int, tip: str, main: str) -> str | None:
        """What was changed before anything was built, on this version of main. None: it doesn't fit, or something is
        built already."""
        if self._central.contains(tip, main):
            return tip
        since = self._central.commits(main, tip)
        if any(one.ticket != epic or len(one.parents) != 1 for one in since):
            return None
        return self._replay(since, main)[0]

    def with_main(self, epic: int, tip: str, base: str) -> BroughtIn:
        if self._central.contains(tip, base):
            return BroughtIn(tip, self._central.tree(tip), tip, (), False)
        since = self._central.commits(base, tip)
        tree, conflicts = self._central.merge_trees(tip, base)
        there = BroughtIn(None, None, tip, conflicts, False)
        if any(self._central.contains(base, parent) for one in since for parent in one.parents[1:]):
            if conflicts:
                return there
            commit = self._central.save(tree, (tip, base), "Bring in main", Made(epic))
            return replace(there, commit=commit, tree=tree)
        commit, failed = self._replay(since, base)
        if commit is None:
            # whoever solves it gets both sides at once, so those are the files that count
            return there if conflicts else replace(there, conflicts=failed)
        return BroughtIn(commit, self._central.tree(commit), tip, (), True)

    def _replay(self, commits: list[Commit], onto: str) -> tuple[str | None, tuple[str, ...]]:
        """These commits, of which the newest is the first, one after the other on top of another one.

        Without a commit, one of them has conflicts in these files.
        """
        for one in reversed(commits):
            tree, conflicts = self._central.merge_trees(onto, one.id, base=one.parents[0])
            if conflicts:
                return None, conflicts
            message = self._central.message(one.id)
            if one.made is None:
                onto = self._central.commit_tree(tree, (onto,), message, one.author)
            else:
                onto = self._central.save_as(tree, (onto,), message, one.made)
        return onto, ()

    def as_one(self, epic: int, commit: str, base: str, text: str) -> str:
        central, tree = self._central, self._central.tree(commit)
        its = Made(epic, fixes=tuple(central.fixes(base, commit)))
        message = central.message_of(tree, text, its)
        there = central.about(commit)
        if (there.parents, there.made) == ((base,), its) and central.message(commit) == message:
            return commit
        return central.save_as(tree, (base,), message, its)

    def end(self, epic: int) -> None:
        found = self._git.run("for-each-ref", "--format=%(refname) %(objectname)", SOLVED)
        for line in found.decode().splitlines():
            ref, commit = line.split()
            if self._central.about(commit).ticket == epic:
                self._git.run("update-ref", "-d", ref)
        self._central.drop_kept(epic)
        if self._central.commit(self._central.epic(epic)) is not None:
            self._git.run("update-ref", "-d", self._central.epic(epic))

    def known(self) -> set[int]:
        ref = self._central.epic(0).removesuffix("0")
        found = self._git.run("for-each-ref", "--format=%(refname)", f"{ref}*").decode().split()
        return {int(number) for one in found if (number := one.removeprefix(ref)).isdecimal()}


def _line(title: str) -> str:
    return " ".join(title.split())
