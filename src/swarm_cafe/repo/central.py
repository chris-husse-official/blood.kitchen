"""The central copy of a project's repository: its branches and commits, and what they are compared by.

Everything that needs no worktree is here. worktrees.py and epics.py build on it.
"""

import os
import re
import tempfile
import threading
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from swarm_cafe.connectors.merge_requests import SignInRefused, Unreachable
from swarm_cafe.repo import lfs
from swarm_cafe.repo.git import Git, GitFailed

NOTHING = "0" * 40  # as the old value of a branch: it must not exist yet
_FIX = "Swarm-Fix"
_KEPT = "refs/swarm/kept/"  # with an epic and a commit
_COMING = "refs/coming/main"  # what is fetched, until all of it is here
LINK = "160000"  # how a tree has a folder that is a repository of its own: only with the id of a commit
_ON_GITHUB = re.compile(
    r"(?:https://(?:www\.)?github\.com/|ssh://(?:[^@/]+@)?(?:ssh\.)?github\.com(?::\d+)?/|(?:[^@/:]+@)?github\.com:/?)"
    r"([\w.-]+/[\w.-]+?)(?:\.git)?/?",
    re.IGNORECASE | re.ASCII,
)
# what Git says about an answer of a web server, and about none at all
_ANSWERED = re.compile(r"(?:HTTP|returned error:) (\d{3})")
# Git LFS has words for some, and says what the service said instead of a number when that is JSON
_IN_WORDS = {
    "too many authentication attempts": 401,
    "Authorization error": 403,
    "not found: http": 404,
    "Rate limit exceeded: http": 429,
    "Server error: http": 500,
}
_LFS_ANSWER = "batch response: "
_LIMIT = re.compile(r"rate limit|too many requests|abuse detection", re.IGNORECASE)  # with a 403
_NO_ANSWER = re.compile(
    r"could not resolve|no such host|(?:failed|couldn't|could not) (?:to )?connect"
    r"|connection (?:was )?(?:refused|reset|closed)|timed out|timeout|empty reply|too slow|: EOF\b"
    r"|(?:recv|send) failure|transfer closed|early eof|hung up|disconnect"
    r"|\bssl\b|\btls\b|gnutls|network is unreachable|RPC failed; curl",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Access:
    """How the swarm's own Git gets into a project on a service."""

    url: str  # over HTTPS, whatever kind of address the settings have
    service: str  # the only place that gets the token
    token: Callable[[], str]
    forget: Callable[[str], None]  # hears of a token that was refused
    sign_in: str  # the command that signs in again
    noted: Callable[[Exception | None], None] = lambda _: None  # hears whether it has answered


@dataclass(frozen=True)
class Commit:
    id: str
    parents: tuple[str, ...]
    author: str
    ticket: str
    work: str
    unfinished: bool


class Central:
    def __init__(self, repo: Path, project: str, main_branch: str, prefix: str, access: Access | None = None):
        """`access`: for a project on a service. Without it, the project is a folder, or an address for anybody."""
        self._access = access
        if access is not None:
            self.git = Git(repo, access.token, access.service, access.forget, lfs.settings(access.url))
            self.project = access.url
        elif is_address(project):
            self.git = Git(repo)
            self.project = project
        else:
            self.project = str(Path(project).absolute())
            self.git = Git(repo, settings=lfs.settings(Path(self.project).as_uri()))
        self.main_branch = main_branch
        self.main = f"refs/remotes/origin/{main_branch}"
        self.prefix = prefix
        self.lock = threading.RLock()  # for which worktree belongs to whom
        self._fetching = threading.Lock()  # one of its own, since a service can take long to answer
        self._unlocked = False

    def sync(self) -> None:
        """Fetches main. For a project on a service it can raise `Unreachable` and `SignInRefused`."""
        with self.lock:
            self.git.repo.mkdir(parents=True, exist_ok=True)
            self.git.run("init", "--quiet", "--bare", "--template=")
            self._remove_old_locks()
            self.git.run("symbolic-ref", "HEAD", self.main)
        with self._fetching:
            self.reach("fetch", "--quiet", "--", self.project, f"+refs/heads/{self.main_branch}:{_COMING}")
            lfs.fetch(self, _COMING)  # main only moves once everything of it is here
            self.git.run("update-ref", "--stdin", input=f"update {self.main} {_COMING}\ndelete {_COMING}\n".encode())
            # a tag named like one of the swarm's branches would be taken for it
            tags = self.git.run("for-each-ref", "--format=%(refname)", f"refs/tags/{self.prefix}*").decode().split()
            for tag in tags:
                self.git.run("update-ref", "-d", tag)

    def newest_only(self, repo: Path) -> Central:
        """Another copy of the same project, only with the files of main as it is now."""
        there = Central(repo, self.project, self.main_branch, self.prefix, self._access)
        repo.mkdir(parents=True)
        there.git.run("init", "--quiet", "--bare", "--template=")
        branch = f"+refs/heads/{self.main_branch}:{self.main}"
        there.reach("fetch", "--quiet", "--depth=1", "--no-tags", "--", self.project, branch)
        return there

    def reach(self, *args: str) -> bytes:
        """Git on the project itself. When that is on a service, no answer is something else than a refusal."""
        if self._access is None:
            return self.git.run(*args)
        try:
            answer = self.git.run(*args)
        except GitFailed as failed:
            wrong = _meaning(str(failed), self._access)
            if wrong is None:
                if _answers(str(failed)):  # a no is an answer too
                    self._access.noted(None)
                raise
            self._access.noted(wrong)
            raise wrong from None
        except (Unreachable, SignInRefused) as error:  # there is no token
            self._access.noted(error)
            raise
        self._access.noted(None)
        return answer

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

    def kept(self, epic: int) -> list[str]:
        return self.git.run("for-each-ref", "--format=%(objectname)", f"{_KEPT}{epic}/").decode().split()

    def drop_kept(self, epic: int) -> None:
        for ref in self.git.run("for-each-ref", "--format=%(refname)", f"{_KEPT}{epic}/").decode().split():
            self.git.run("update-ref", "-d", ref)

    def parents(self, commit: str) -> tuple[str, ...]:
        return tuple(self.git.run("log", "-1", "--format=%P", commit).decode().split())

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

    def common(self, one: str, other: str) -> str:
        """The newest commit that both have."""
        return self.git.run("merge-base", one, other).decode().strip()

    def diff(self, before: str, after: str, files: Sequence[str]) -> str:
        """How these files differ, for people and agents. The names are those that Git has."""
        if not files:
            return ""
        paths = [f":(top,literal){name}" for name in files]
        options = ("--no-color", "--no-ext-diff", "--no-textconv", "--no-renames")
        return self.git.run("diff", *options, before, after, "--", *paths).decode(errors="replace")

    def titles(self, since: str, until: str) -> tuple[str, ...]:
        """Of the commits in between, the oldest first."""
        log = self.git.run("log", "--reverse", "--no-merges", "--format=%s", until, f"^{since}", "--")
        return tuple(log.decode(errors="replace").splitlines())

    def author(self, commit: str) -> str:
        return self.git.run("log", "-1", "--format=%an", commit).decode(errors="replace").strip() or "somebody"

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
        attributes = ours if lfs.uses_lfs(self, ours) else None
        tree, *conflicts = names(self.git.run("merge-tree", *options, ours, theirs, ok=(0, 1), attributes=attributes))
        return tree, tuple(conflicts)

    def with_files(self, tree: str, solution: str, files: tuple[str, ...]) -> str:
        """The tree with these files as they are in the solution, which can also be that they are gone."""
        wanted = [name for name in self.changed(tree, solution) if shown(name) in files]
        if not wanted:
            return tree
        with tempfile.TemporaryDirectory(prefix="swarm-cafe-") as folder:
            index = Path(folder) / "index"
            self.git.run("read-tree", tree, index=index)
            for name in wanted:
                entry = self.git.run("ls-tree", "-z", "--full-tree", solution, "--", f":(top,literal){name}")
                gone = f"0 {NOTHING}\t{name}\0".encode(errors="surrogateescape")
                # an entry is `<mode> <type> <id>\t<name>`
                self.git.run("update-index", "-z", "--index-info", index=index, input=gone + entry)
            return self.git.run("write-tree", index=index).decode().strip()

    def message(self, commit: str) -> str:
        """With the lines at its end."""
        return self.git.run("log", "-1", "--format=%B", commit).decode(errors="replace").strip() + "\n"

    def commit_tree(self, tree: str, parents: Iterable[str], message: str, author: str = "swarm") -> str:
        options = [part for parent in parents for part in ("-p", parent)]
        text = message.encode(errors="replace")
        return self.git.run("commit-tree", tree, *options, input=text, author=author).decode().strip()


def _answers(said: str) -> set[int]:
    """The numbers of what a web server answered, as Git tells them."""
    return {int(number) for number in _ANSWERED.findall(said)} | {n for words, n in _IN_WORDS.items() if words in said}


def _meaning(said: str, access: Access) -> Unreachable | SignInRefused | None:
    """Of what Git said about a service. None: it's a refusal, or something here is wrong."""
    answers = _answers(said)
    if 401 in answers or "Authentication failed" in said:
        how = f"Sign in again with `{access.sign_in}`"
        return SignInRefused(f"{access.service} doesn't accept the sign-in any more. {how}")
    away = any(number == 429 or number >= 500 for number in answers)
    refused = 403 in answers or not answers and _LFS_ANSWER in said
    if away or refused and _LIMIT.search(said) or not answers and _NO_ANSWER.search(said):
        return Unreachable(f"{access.service} can't be reached: {said}")
    return None


def is_address(project: str) -> bool:
    """As Git sees it: `host:path` is one too, unless a slash comes before the colon."""
    return "://" in project or ":" in project.split("/")[0]


def github_repository(project: str) -> str | None:
    """`owner/name`, when it's an address on GitHub, over HTTPS or SSH."""
    found = _ON_GITHUB.fullmatch(project)
    return found[1] if found else None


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


def matches(name: str, globs: tuple[str, ...]) -> bool:
    """A glob that names a folder means everything in it."""
    path = PurePosixPath(name)
    return any(one.full_match(glob.strip("/")) for glob in globs for one in (path, *path.parents[:-1]))


def shown(name: str) -> str:
    """For people and agents. A line break or bytes that are no text are written as in Python."""
    return name if name.isprintable() else repr(name)
