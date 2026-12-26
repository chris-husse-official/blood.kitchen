"""The central copy of a project's repository: its branches and commits, and what they are compared by.

Everything that needs no worktree is here. worktrees.py and epics.py build on it.
"""

import os
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from swarm_cafe.repo.git import Git

NOTHING = "0" * 40  # as the old value of a branch: it must not exist yet
_FIX = "Swarm-Fix"
_KEPT = "refs/swarm/kept/"  # with an epic and a commit
LINK = "160000"  # how a tree has a folder that is a repository of its own: only with the id of a commit


@dataclass(frozen=True)
class Commit:
    id: str
    parents: tuple[str, ...]
    author: str
    ticket: str
    work: str
    unfinished: bool


class Central:
    def __init__(self, repo: Path, project: str, main_branch: str, prefix: str):
        self.git = Git(repo)
        self.project = project if is_address(project) else str(Path(project).absolute())
        self.main_branch = main_branch
        self.main = f"refs/remotes/origin/{main_branch}"
        self.prefix = prefix
        self.lock = threading.RLock()  # for which worktree belongs to whom, and for fetching
        self._unlocked = False

    def sync(self) -> None:
        with self.lock:
            self.git.repo.mkdir(parents=True, exist_ok=True)
            self.git.run("init", "--quiet", "--bare", "--template=")
            self._remove_old_locks()
            self.git.run("symbolic-ref", "HEAD", self.main)
            self.git.run("fetch", "--quiet", "--", self.project, f"+refs/heads/{self.main_branch}:{self.main}")
            # a tag named like one of the swarm's branches would be taken for it
            tags = self.git.run("for-each-ref", "--format=%(refname)", f"refs/tags/{self.prefix}*").decode().split()
            for tag in tags:
                self.git.run("update-ref", "-d", tag)

    def _remove_old_locks(self) -> None:
        """Those of a Git that was killed. Only once: later ones belong to a Git that is still running."""
        if not self._unlocked:
            repo = self.git.repo
            for locks in (repo.glob("*.lock"), repo.glob("worktrees/*/*.lock"), repo.glob("refs/**/*.lock")):
                for lock in list(locks):
                    lock.unlink()
            self._unlocked = True

    def epic(self, epic: int) -> str:
        return f"refs/heads/{self.prefix}epic-{epic}"

    def task(self, task: int) -> str:
        return f"refs/heads/{self.prefix}task-{task}"

    def short(self, ref: str) -> str:
        """Conflict marks have the name that Git was given."""
        return ref.removeprefix("refs/heads/")

    def commit(self, ref: str) -> str | None:
        found = self.git.run("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", ok=(0, 1, 128))
        return found.decode().strip() or None

    def tree(self, commit: str) -> str:
        return self.git.run("rev-parse", "--verify", f"{commit}^{{tree}}").decode().strip()

    def contains(self, commit: str, older: str) -> bool:
        count = self.git.run("rev-list", "--count", "--max-count=1", older, f"^{commit}")
        return count.strip() == b"0"

    def has(self, commit: str, older: str) -> bool:
        """The same for a commit that can be gone: Git removes what no branch has."""
        return self.commit(older) is not None and self.contains(commit, older)

    def keep(self, epic: int, commit: str) -> None:
        """Until the epic ends, whatever happens to the branches. For what is saved outside of Git and used later."""
        self.git.run("update-ref", f"{_KEPT}{epic}/{commit}", commit)

    def drop_kept(self, epic: int) -> None:
        for ref in self.git.run("for-each-ref", "--format=%(refname)", f"{_KEPT}{epic}/").decode().split():
            self.git.run("update-ref", "-d", ref)

    def commits(self, since: str, until: str) -> list[Commit]:
        """The newest first, and of a merge only the side it was made on."""
        keys = ("Swarm-Ticket", "Swarm-Work", "Swarm-Unfinished")
        lines = "%x00".join(f"%(trailers:key={key},valueonly,separator=%x20)" for key in keys)
        log = self.git.run("log", "--first-parent", f"--format=%H%x00%P%x00%an%x00{lines}", until, f"^{since}", "--")
        found: list[Commit] = []
        for line in log.decode(errors="replace").split("\n"):
            if line:
                id, parents, author, ticket, work, unfinished = line.split("\0")
                found.append(Commit(id, tuple(parents.split()), author, ticket, work, bool(unfinished)))
        return found

    def fixes(self, since: str, until: str) -> list[str]:
        """What CI put right in these commits, the first one first."""
        lines = f"--format=%(trailers:key={_FIX},valueonly)"
        log = self.git.run("log", "--first-parent", "--reverse", lines, until, f"^{since}", "--")
        return [line for line in log.decode(errors="replace").split("\n") if line]

    def changed(self, before: str, after: str) -> list[str]:
        return names(self.git.run("diff-tree", "-r", "-z", "--no-renames", "--name-only", before, after))

    def links(self, tree: str) -> set[str]:
        """The folders in it that are repositories of their own."""
        entries = (one.partition("\t") for one in names(self.git.run("ls-tree", "-r", "-z", "--full-tree", tree)))
        return {name for about, _, name in entries if about.startswith(LINK)}

    def merge_trees(self, ours: str, theirs: str, base: str | None = None) -> tuple[str, tuple[str, ...]]:
        """The merged tree and the files with conflicts, which have both sides in them.

        `base`: what both are compared with, when it isn't the newest commit that they share.
        """
        options = ["--write-tree", "-z", "--name-only", "--no-messages"]
        if base is not None:
            options.append(f"--merge-base={base}")
        tree, *conflicts = names(self.git.run("merge-tree", *options, ours, theirs, ok=(0, 1)))
        return tree, tuple(conflicts)

    def message(self, commit: str) -> str:
        """With the lines at its end."""
        return self.git.run("log", "-1", "--format=%B", commit).decode(errors="replace").strip() + "\n"

    def commit_tree(self, tree: str, parents: Iterable[str], message: str, author: str = "swarm") -> str:
        options = [part for parent in parents for part in ("-p", parent)]
        text = message.encode(errors="replace")
        return self.git.run("commit-tree", tree, *options, input=text, author=author).decode().strip()


def is_address(project: str) -> bool:
    """As Git sees it: `host:path` is one too, unless a slash comes before the colon."""
    return "://" in project or ":" in project.split("/")[0]


def message_for(
    text: str, ticket: int, work: int | None = None, *, unfinished: bool = False, fixes: Iterable[str] = ()
) -> str:
    """The lines at the end are a paragraph of their own, so nothing in the text can pass for one of them.

    `fixes`: what CI put right with this commit, each in one line.
    """
    lines = [f"Swarm-Ticket: {ticket}"]
    if work is not None:
        lines.append(f"Swarm-Work: {work}")
    if unfinished:
        lines.append("Swarm-Unfinished: yes")
    lines += [f"{_FIX}: {fix}" for fix in fixes]
    return text.replace("\0", "").strip() + "\n\n" + "\n".join(lines) + "\n"


def names(out: bytes) -> list[str]:
    return [os.fsdecode(name) for name in out.split(b"\0") if name]


def shown(name: str) -> str:
    """For people and agents. A line break or bytes that are no text are written as in Python."""
    return name if name.isprintable() else repr(name)
