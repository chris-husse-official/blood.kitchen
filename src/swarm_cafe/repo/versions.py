"""One ID for the commits of all repositories of a project.

A version is a commit in a small repository of the project's own, `versions.git`. Its tree has a link for each
repository, with the commit that it's at. The content of a version is a tree of the same kind, whose links are the trees
of those commits. So the workflow and the database work with one ID, however many repositories there are.

An ID that isn't there is one of the project's first repository. That is so for everything from before a project could
have several, and for a project that needs only one.
"""

import threading
from collections.abc import Mapping, Sequence
from pathlib import Path

from swarm_cafe.repo.central import LINK, NOTHING, Central
from swarm_cafe.repo.git import Git, GitFailed, remove_old_locks

_KEPT = "refs/swarm/kept/"  # with an epic and a version
_PUSHED = "refs/swarm/pushed/"  # with an epic and a commit of one repository, as others see it
_OF_TASKS = "refs/swarm/tasks/"  # with a task and the commit that it made
# the same commits after the same versions are the same version, whenever it's made
_BY = "swarm <swarm@swarm.cafe.invalid> 0 +0000"


class Versions:
    def __init__(self, repo: Path, centrals: Mapping[str, Central]):
        """`centrals`: the copies of all repositories, by their names. The first one is the project's first."""
        self.git = Git(repo)
        self._centrals = centrals
        self._first = next(iter(centrals))
        self._lock = threading.Lock()
        self._known: dict[str, Mapping[str, str]] = {}  # they never change

    def make_ready(self) -> None:
        """Creates the repository, or puts it in order after a crash."""
        with self._lock:
            there = self.git.repo.exists()
            self._create()
            if there:
                remove_old_locks(self.git.repo)

    def _create(self) -> None:
        self.git.repo.mkdir(parents=True, exist_ok=True)
        self.git.run("init", "--quiet", "--bare", "--template=")

    # ---- what a version is ------------------------------------------------------------------------------------------

    def make(self, commits: Mapping[str, str], parents: Sequence[str]) -> str:
        """`parents`: the versions that it comes from. One of the first repository alone is that commit itself."""
        if list(commits) == [self._first]:
            return commits[self._first]
        lines = [f"tree {self._tree(commits)}", *(f"parent {one}" for one in parents if self._links(one) is not None)]
        text = "\n".join([*lines, f"author {_BY}", f"committer {_BY}", "", "A version\n"])
        return self.git.run("hash-object", "-t", "commit", "-w", "--stdin", input=text.encode()).decode().strip()

    def commits(self, version: str) -> Mapping[str, str]:
        """By the names of the repositories. It has none of those that came into the project later."""
        links = self._links(version)
        return {self._first: version} if links is None else links

    def content(self, version: str) -> str:
        """The same for the same files in all repositories, whatever their commits."""
        return self.of_trees({name: self._centrals[name].tree(one) for name, one in self.commits(version).items()})

    def of_trees(self, trees: Mapping[str, str]) -> str:
        """The content that has these. `commits` gives them back."""
        return trees[self._first] if list(trees) == [self._first] else self._tree(trees)

    def contains(self, version: str, older: str) -> bool:
        """Whether each repository's commit contains the older one's."""
        there = self.commits(version)
        return all(
            name in there and self._centrals[name].contains(there[name], one)
            for name, one in self.commits(older).items()
        )

    def _tree(self, links: Mapping[str, str]) -> str:
        if not self.git.repo.exists():
            with self._lock:
                self._create()
        lines = "".join(f"{LINK} commit {one}\t{name}\0" for name, one in links.items())
        return self.git.run("mktree", "-z", input=lines.encode()).decode().strip()

    def _links(self, id: str) -> Mapping[str, str] | None:
        """Of a version or a content. None: it isn't there."""
        if id in self._known:
            return self._known[id]
        if not self.git.repo.exists():
            return None
        try:
            listed = self.git.run("ls-tree", "-z", "--full-tree", id)
        except GitFailed:
            return None
        entries = (one.partition("\t") for one in listed.decode().split("\0") if one)
        there = {name: about.split()[2] for about, _, name in entries}
        self._known[id] = {name: there[name] for name in self._centrals if name in there}
        return self._known[id]

    # ---- which of them is kept, and where an epic is ----------------------------------------------------------------

    def at(self, branch: str) -> str | None:
        """The version that this branch is at, over all repositories. None: it's only one of the first repository."""
        if not self.git.repo.exists():
            return None
        found = self.git.run("rev-parse", "--verify", "--quiet", f"{branch}^{{commit}}", ok=(0, 1, 128))
        return found.decode().strip() or None

    def move(self, branch: str, to: str, expected: str | None) -> None:
        """Raises `GitFailed` when it isn't at `expected`. None: it doesn't exist yet."""
        self.git.run("update-ref", branch, to, expected or NOTHING)

    def remove(self, branch: str) -> None:
        if self.at(branch) is not None:
            self.git.run("update-ref", "-d", branch)

    def branches(self) -> list[str]:
        return self._refs("refs/heads/")

    def keep(self, epic: int, version: str) -> None:
        """Until the epic ends."""
        self.git.run("update-ref", f"{_KEPT}{epic}/{version}", version)

    def drop_kept(self, epic: int) -> None:
        self._drop(f"{_KEPT}{epic}/")
        self._drop(f"{_PUSHED}{epic}/")

    def keep_pushed(self, epic: int, commit: str, version: str) -> None:
        """This commit is on a service for that version, which only knows the commit. Until the epic ends."""
        self.git.run("update-ref", f"{_PUSHED}{epic}/{commit}", version)

    def of_pushed(self, epic: int, commit: str) -> str | None:
        return self.at(f"{_PUSHED}{epic}/{commit}")

    def keep_of_task(self, task: int, commit: str, version: str) -> None:
        """`commit`: what the task made in its repository."""
        self.git.run("update-ref", f"{_OF_TASKS}{task}/{commit}", version)

    def of_task(self, task: int, commit: str) -> str | None:
        return self.at(f"{_OF_TASKS}{task}/{commit}")

    def drop_of_task(self, task: int) -> None:
        self._drop(f"{_OF_TASKS}{task}/")

    def _drop(self, prefix: str) -> None:
        for ref in self._refs(prefix):
            self.git.run("update-ref", "-d", ref)

    def _refs(self, prefix: str) -> list[str]:
        if not self.git.repo.exists():
            return []
        return self.git.run("for-each-ref", "--format=%(refname)", prefix).decode().split()
