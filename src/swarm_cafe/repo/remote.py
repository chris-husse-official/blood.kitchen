"""The swarm's branches on a service such as GitHub. Nothing here ever touches a commit of somebody else.

Every method can raise `Unreachable` and `SignInRefused`, and `GitFailed` when the service refuses something.
"""

from swarm_cafe.repo import lfs
from swarm_cafe.repo.central import Central


class Remote:
    def __init__(self, central: Central):
        self._central = central

    def at(self, branch: str) -> str | None:
        """The commit it's at there."""
        return self._central.there(branch)

    def push(self, commit: str, branch: str, expected: str | None) -> bool:
        """`expected`: what the branch is there. None: it must be new. It can be done again.

        False: somebody else's commit is there, and it stays. What Git LFS keeps of it is there before the branch is.
        """
        lfs.push(self._central, commit)
        return self._central.move(branch, commit, expected)

    def delete(self, branch: str, commit: str) -> bool:
        """Only while it's at this commit. Again, it changes nothing. False: somebody else's commit is there."""
        return self._central.move(branch, None, commit)

    def fetch(self, commit: str) -> None:
        """This commit, also when no branch has it, and with what Git LFS keeps of it."""
        if self._central.commit(commit) is None:
            self._central.reach(
                "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--", self._central.project, commit
            )
        lfs.fetch(self._central, commit)
