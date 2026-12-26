"""What the swarm needs from a service with merge requests.

Every write carries an ID of ours: with the same one again, as after a crash, nothing happens twice.
Only `open` can come again with something new, and then that counts.
"""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Comment:
    author: str
    text: str


@dataclass(frozen=True)
class Approvals:
    """Whether all approvals that are needed are there for this commit."""

    commit: str
    ok: bool


@dataclass(frozen=True)
class Merged:
    commit: str


@dataclass(frozen=True)
class News:
    number: int  # later news has a higher one
    epic: int
    what: Comment | Approvals | Merged


@dataclass(frozen=True)
class MergedAs:
    commit: str  # what main is with it


@dataclass(frozen=True)
class Blocked:
    """It can't be merged as it is, and trying again doesn't change that."""

    why: str


class MergeRequests(Protocol):
    def open(self, id: str, epic: int, title: str, text: str, commit: str, base: str) -> str:
        """Gives back its number. An epic has one, so what is there already is updated to what is given now.

        Also with the same ID: after a fix in CI it comes again with the new commit."""
        ...

    def listen(self, after: int) -> list[News]:
        """What came after the news with this number, the oldest first."""
        ...

    def reply(self, id: str, epic: int, to: int, text: str) -> None:
        """Answers the comment with this number."""
        ...

    def merge(self, id: str, epic: int, commit: str, base: str) -> MergedAs | Blocked:
        """Main becomes `commit`, but only while it's still at `base`. What was merged with this ID stays merged."""
        ...

    def merged(self, id: str, epic: int, commit: str) -> None:
        """The swarm was killed during `merge`, and has found that main has this commit. For a service that doesn't see
        that itself."""
        ...
