"""How epics follow main: from their beginning, over every new version of it, until they are merged or cancelled.

No agent is needed for any of this. Like the worktree manager, it keeps no state but what is in the central copy.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from swarm_cafe.repo.central import NOTHING, Commit, message_for, shown
from swarm_cafe.repo.worktrees import SOLVED, Checkout, Worktrees


@dataclass(frozen=True)
class BroughtIn:
    commit: str | None  # the epic with main in it. None: there are conflicts
    tree: str | None
    onto: str  # where the epic's branch was
    conflicts: tuple[str, ...]  # the names as Git has them
    replayed: bool  # its commits are new ones, on top of main


@dataclass(frozen=True)
class Misfits:
    main: str  # the version that the epic's branch doesn't have
    files: tuple[str, ...]


class Epics:
    def __init__(self, worktrees: Worktrees):
        self._worktrees = worktrees
        self._central = worktrees.central
        self._git = worktrees.central.git

    # ---- before anything is built -----------------------------------------------------------------------------------

    def begin(self, epic: int) -> str:
        """The commit that the epic is now, in a worktree of its own. It has the latest main, as long as nobody has
        built anything.

        What the product manager has changed before is put on top of a newer main. If that doesn't fit, the branch stays
        as it was, `misfits` names the files, and the conflict comes up again when main is brought in.
        """
        ref = self._central.epic(epic)
        main = self.main()  # before the lock, since a service can take long to answer
        with self._central.lock:
            tip = self._central.commit(ref)
            if tip is None:
                self._git.run("update-ref", ref, main, NOTHING)
            elif not self._central.contains(tip, main):
                since = self._central.commits(main, tip)
                if all(one.ticket == str(epic) and len(one.parents) == 1 for one in since):
                    new, _ = self._replay(since, main)
                    if new is not None:
                        self._git.run("update-ref", ref, new, tip)
        self._worktrees.take(epic)
        return self._worktrees.tip(epic)

    def misfits(self, epic: int) -> Misfits | None:
        """Where the epic doesn't fit on main as it was fetched last. None: it does, or it has it already."""
        main = self._central.commit(self._central.main)
        assert main is not None  # `begin` has fetched it
        there = self.bring_in(epic, main)
        return None if there.commit is not None else Misfits(main, tuple(shown(name) for name in there.conflicts))

    def main(self) -> str:
        """The latest one."""
        self._central.sync()
        commit = self.last_main()
        assert commit is not None  # fetching it would have failed
        return commit

    def last_main(self) -> str | None:
        """As it was fetched last. None: it never was."""
        return self._central.commit(self._central.main)

    # ---- bringing in main -------------------------------------------------------------------------------------------

    def bring_in(self, epic: int, base: str) -> BroughtIn:
        """The epic with this version of main. No branch is moved, that's `Worktrees.advance`.

        Its commits are replayed on main. Once main was merged into it, that would bring the conflicts of then up again,
        so main is merged from then on. A version that doesn't fit is kept, since it comes in with a task later.
        """
        there = self._with_main(epic, base)
        if there.commit is None:
            self._central.keep(epic, base)
        return there

    def _with_main(self, epic: int, base: str) -> BroughtIn:
        tip = self._worktrees.tip(epic)
        if self._central.contains(tip, base):
            return BroughtIn(tip, self._central.tree(tip), tip, (), False)
        since = self._central.commits(base, tip)
        tree, conflicts = self._central.merge_trees(tip, base)
        there = BroughtIn(None, None, tip, conflicts, False)
        if any(self._central.contains(base, parent) for one in since for parent in one.parents[1:]):
            if conflicts:
                return there
            commit = self._central.commit_tree(tree, (tip, base), message_for("Bring in main", epic))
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
            onto = self._central.commit_tree(tree, (onto,), self._central.message(one.id), one.author)
        return onto, ()

    # ---- conflicts in protected files --------------------------------------------------------------------------------

    def solve(self, epic: int, base: str) -> Checkout:
        """The epic's worktree with this version of main merged into the files, and the conflicts in them."""
        tree, conflicts = self._central.merge_trees(self._worktrees.tip(epic), base)
        checkout = self._worktrees.with_merge(epic, tree, base)
        return replace(checkout, conflicts=tuple(shown(name) for name in conflicts))

    def refusals(self, epic: int, base: str, tree: str, files: tuple[str, ...]) -> list[str]:
        """Why this tree doesn't solve the conflict in these files, and only that."""
        merged, _ = self._central.merge_trees(self._worktrees.tip(epic), base)
        marked = {shown(name) for name in self._worktrees.with_marks(tree)}
        wrong = [
            f"{shown(name)} isn't one of the protected files with a conflict. Put it back as it was"
            for name in self._central.changed(merged, tree)
            if shown(name) not in files
        ]
        return wrong + [
            f"{name} still has conflict marks. Solve the conflict and remove them" for name in files if name in marked
        ]

    def solved(self, epic: int, finding: int, base: str, work: int, employee: str, message: str, tree: str) -> str:
        """Main merged into the epic, with the solution. It's kept, and no branch is moved: that's `advance`."""
        text = message_for(message, epic, work)
        commit = self._central.commit_tree(tree, (self._worktrees.tip(epic), base), text, employee)
        self._git.run("update-ref", f"{SOLVED}{finding}", commit)
        return commit

    # ---- the end ----------------------------------------------------------------------------------------------------

    def as_one(self, epic: int, commit: str, base: str, title: str, tasks: Sequence[str]) -> str:
        """All of the epic as one commit on this version of main, with the content of `commit`, which has main in it.

        `commit` is kept, and no branch is moved: that's `Worktrees.advance`. If it's that one commit already, it stays.
        """
        text = "\n".join([_line(title), "", *(f"- {_line(task)}" for task in tasks)])
        message = message_for(text, epic, fixes=self._central.fixes(base, commit))
        if self._central.parents(commit) == (base,) and self._central.message(commit) == message:
            return commit
        self._central.keep(epic, commit)
        return self._central.commit_tree(self._central.tree(commit), (base,), message)

    def to_land(self, epic: int, commit: str, base: str, title: str, how: Literal["rebase", "commit"]) -> str:
        """What main becomes: the commit that passed, or a merge commit with exactly its content. It's kept."""
        if how == "commit":
            commit = self._central.commit_tree(
                self._central.tree(commit), (base, commit), message_for(_line(title), epic)
            )
        self._central.keep(epic, commit)
        return commit

    def end(self, epic: int, tasks: Iterable[int] = ()) -> None:
        """Removes everything of an epic that is merged or cancelled, and of these tasks. Its worktree is free then."""
        for task in tasks:
            self._worktrees.drop_task(task)
        self._worktrees.release(epic)
        found = self._git.run("for-each-ref", "--format=%(refname) %(trailers:key=Swarm-Ticket,valueonly)", SOLVED)
        for line in found.decode().splitlines():
            ref, _, ticket = line.partition(" ")
            if ref and ticket == str(epic):
                self._git.run("update-ref", "-d", ref)
        self._central.drop_kept(epic)
        if self._central.commit(self._central.epic(epic)) is not None:
            self._git.run("update-ref", "-d", self._central.epic(epic))

    def known(self) -> list[int]:
        """Those that have a branch or a worktree."""
        ref = self._central.epic(0).removesuffix("0")
        found = self._git.run("for-each-ref", "--format=%(refname)", f"{ref}*").decode().split()
        numbers = {int(number) for one in found if (number := one.removeprefix(ref)).isdecimal()}
        return sorted(numbers | set(self._worktrees.epics()))


def _line(title: str) -> str:
    return " ".join(title.split())
