"""The swarm's branches on a service such as GitHub. Nothing here ever touches a commit of somebody else.

Every method can raise `Unreachable` and `SignInRefused`, and `GitFailed` when the service refuses something.
"""

from swarm_cafe.repo import lfs
from swarm_cafe.repo.central import Central
from swarm_cafe.repo.git import GitFailed


class Remote:
    def __init__(self, central: Central):
        self._central = central

    def at(self, branch: str) -> str | None:
        """The commit it's at there."""
        said = self._central.reach("ls-remote", "--", self._central.project, _ref(branch)).decode()
        found = [line.split("\t") for line in said.splitlines()]
        return next((commit for commit, name in found if name == _ref(branch)), None)

    def push(self, commit: str, branch: str, expected: str | None) -> bool:
        """`expected`: what the branch is there. None: it must be new. It can be done again.

        False: somebody else's commit is there, and it stays. What Git LFS keeps of it is there before the branch is.
        """
        lfs.push(self._central, commit)
        return self._change(branch, commit, expected)

    def delete(self, branch: str, commit: str) -> bool:
        """Only while it's at this commit. Again, it changes nothing. False: somebody else's commit is there."""
        return self._change(branch, None, commit)

    def fetch(self, commit: str) -> None:
        """This commit, also when no branch has it, and with what Git LFS keeps of it."""
        if self._central.commit(commit) is None:
            self._central.reach(
                "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--", self._central.project, commit
            )
        lfs.fetch(self._central, commit)

    def _change(self, branch: str, to: str | None, expected: str | None) -> bool:
        """The service itself compares the branch with `expected`, in the moment in which it moves."""
        lease = f"--force-with-lease={_ref(branch)}:{expected or ''}"
        try:
            self._central.reach("push", "--quiet", lease, "--", self._central.project, f"{to or ''}:{_ref(branch)}")
        except GitFailed:
            there = self.at(branch)
            if there == to:
                return True
            if there == expected:
                raise  # it's as it should be, so it was refused for another reason
            return False
        return True


def _ref(branch: str) -> str:
    return f"refs/heads/{branch}"
