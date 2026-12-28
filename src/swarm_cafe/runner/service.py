"""Where a project is: in a folder on this machine, or on GitHub. The swarm works with both in the same way.

A service can be away for hours. That is noticed here, with everything that is asked. It says nothing about any epic.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal, override

from swarm_cafe.connectors.github import GitHub, pause
from swarm_cafe.connectors.github_api import ADDRESS, PAGE, Api
from swarm_cafe.connectors.github_token import Tokens, run_gh
from swarm_cafe.connectors.heard import Heard
from swarm_cafe.connectors.merge_requests import (
    MergeRequests,
    Refused,
    SignInRefused,
    SomebodyPushed,
    Unreachable,
)
from swarm_cafe.connectors.stand_in import StandIn
from swarm_cafe.home import Home
from swarm_cafe.repo.central import Access
from swarm_cafe.repo.folder import NoFolder, ProjectFolder
from swarm_cafe.repo.remote import Remote
from swarm_cafe.repo.worktrees import Worktrees
from swarm_cafe.settings import Settings

GIT = "https://github.com"
type Way = Literal["git", "api"]  # each can fail alone
type Kind = Literal["away", "sign-in"]


# ---- whether it answers ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Outage:
    kind: Kind
    text: str  # what the last try said
    since: datetime
    last: datetime  # when it was tried last


class Contact:
    """What was noticed with everything that a service was asked, by any thread."""

    def __init__(self, clock: Callable[[], datetime]):
        self._clock = clock
        self._lock = threading.Lock()
        self._outages: dict[Way, Outage] = {}
        self.answered = False  # since the start of the swarm

    def noted(self, way: Way, error: Exception | None) -> None:
        """None: it has answered, also when that was no."""
        with self._lock:
            before = self._outages.pop(way, None)
            if not isinstance(error, Unreachable | SignInRefused):
                self.answered = True
                return
            kind: Kind = "away" if isinstance(error, Unreachable) else "sign-in"
            now = self._clock()
            since = before.since if before is not None and before.kind == kind else now
            self._outages[way] = Outage(kind, str(error), since, now)

    def outage(self, kind: Kind) -> Outage | None:
        """The one that has gone on for longest."""
        with self._lock:
            there = [one for one in self._outages.values() if one.kind == kind]
        if not there:
            return None
        return replace(min(there, key=lambda one: one.since), last=max(one.last for one in there))


@dataclass(frozen=True)
class Pauses:
    """In seconds. Tests have shorter ones."""

    first: float = 5  # after the first failure. Each one is twice as long as the one before
    longest: float = 300
    looks: Callable[[int], float] = pause  # between two looks at the pull requests, after so many that failed
    writes: float = 1  # between two writes, as GitHub wants it
    news: float = 60  # as long as it can take until the news comes that somebody else has pushed


# ---- GitHub ---------------------------------------------------------------------------------------------------------


class _Asked(Api):
    """It notes whether GitHub answers."""

    contact: Contact

    @override
    def _call(
        self, verb: str, path: str, given: dict[str, Any] | None = None, tag: str | None = None
    ) -> tuple[dict[str, Any], Any]:
        try:
            answer = super()._call(verb, path, given, tag)
        except (Unreachable, SignInRefused, Refused) as error:
            self.contact.noted("api", error)
            raise
        self.contact.noted("api", None)
        return answer


class OnGitHub:
    """The way to one repository there. Git and the pull requests share the token, so a refused one is gone for both."""

    def __init__(
        self,
        home: Home,
        repository: str,
        clock: Callable[[], datetime],
        *,
        run: Callable[[list[str]], str] = run_gh,
        address: str = ADDRESS,
        page: int = PAGE,
        pauses: Pauses | None = None,
    ):
        """`address`: where GitHub is asked. A test's one has its repositories there too."""
        self.repository = repository
        self.pauses = pauses or Pauses()
        self.contact = Contact(clock)
        self.tokens = Tokens(home, repository, run, clock, address)
        self._address = address
        self._page = page
        self._sign_in = f"swarmcafe login github{home.option}"
        git = GIT if address == ADDRESS else address
        self.access = Access(
            url=f"{git}/{repository}.git",
            service=git,
            token=self.tokens.token,
            forget=self.tokens.forget,
            sign_in=self._sign_in,
            noted=lambda error: self.contact.noted("git", error),
        )

    def api(self) -> Api:
        given: dict[str, Any] = {"apart": self.pauses.writes, "page": self._page, "sign_in": self._sign_in}
        there = _Asked(self.repository, self.tokens.token, self._address, **given, forget=self.tokens.forget)
        there.contact = self.contact
        return there


# ---- what the swarm works with --------------------------------------------------------------------------------------


class Service:
    """A project in a folder of this machine. Nothing here is ever away."""

    name = "merge_requests"  # of the connector whose news is heard
    remote: Remote | None = None  # None: main is in the folder
    contact: Contact | None = None

    def __init__(self, folder: ProjectFolder | NoFolder, requests: MergeRequests, stop: Callable[[], None]):
        self.folder = folder
        self.requests = requests
        self._stop = stop
        self.pauses = Pauses()
        # while main is compared with what the swarm knows, nothing is merged there, and the other way round
        self.moving_main = threading.Lock()
        self.only_here: set[str] = set()  # commits whose suite runs on this machine, since the project's CI doesn't
        self._said: set[str] = set()  # what keeps something waiting, while it does
        self._put_off: dict[int, tuple[float, datetime]] = {}  # epics in CI: the last pause, and when it's over
        self._refused: dict[int, tuple[str, int, datetime]] = {}  # epics in Release: why, how often, and until when

    def start(self) -> None:
        """From now on news comes."""

    def stop(self) -> None:
        self._stop()

    def patiently[T](self, call: Callable[[], T], stopped: threading.Event) -> T | None:
        """Again and again while the service can't be reached, or doesn't let the swarm in. None: it was stopped."""
        wait = self.pauses.first
        while not stopped.is_set():
            try:
                return call()
            except Unreachable, SignInRefused:
                stopped.wait(wait)
                wait = min(wait * 2, self.pauses.longest)
        return None

    def put_off(self, epic: int, now: datetime) -> None:
        """Its work in CI has ended, since the service can't be reached or doesn't let the swarm in. That's instead of
        `patiently`, because whoever waits there keeps CI's only worktree from all others. The pauses are the same."""
        before = self._put_off.get(epic)
        wait = self.pauses.first if before is None else min(before[0] * 2, self.pauses.longest)
        self._put_off[epic] = wait, now + timedelta(seconds=wait)

    def went_through(self, epic: int) -> None:
        """The service did what its work in CI needed, so the next pause is a short one again."""
        self._put_off.pop(epic, None)

    def not_before(self, epic: int) -> datetime | None:
        """When its work in CI can be tried again. None: at once."""
        there = self._put_off.get(epic)
        return None if there is None else there[1]

    def refused(self, epic: int, why: str, now: datetime) -> int:
        """The service doesn't merge it. Gives back how often in a row that was the reason. The epic is back in Release
        in no time when nothing has changed, so the pauses before the next try grow."""
        before = self._refused.get(epic)
        times = before[1] + 1 if before is not None and before[0] == why else 1
        wait = min(self.pauses.first * 2 ** (times - 1), self.pauses.longest)
        self._refused[epic] = why, times, now + timedelta(seconds=wait)
        return times

    def merge_not_before(self, epic: int) -> datetime | None:
        """When its merge can be tried again. None: at once."""
        there = self._refused.get(epic)
        return None if there is None else there[2]

    def is_new(self, trouble: str) -> bool:
        """Whether nobody has said it yet. The same is tried again and again, and it's only said once."""
        if trouble in self._said:
            return False
        self._said.add(trouble)
        return True

    def is_over(self, trouble: str) -> None:
        self._said.discard(trouble)

    def leave(self, epic: int, *, merged: bool) -> bool:
        """Nothing of a finished epic stays there. Again, it changes nothing. False: its branch has commits of somebody
        else, so that stays."""
        return True

    def trouble(self) -> str | None:
        """Why no news comes, when it isn't an outage."""
        return None


class _GitHubService(Service):
    name = "github"

    def __init__(
        self, there: OnGitHub, home: Home, settings: Settings, worktrees: Worktrees, reached: Callable[[str], None],
        clock: Callable[[], datetime],
    ):  # fmt: skip
        self.remote = remote = Remote(worktrees.central)
        self.contact = there.contact
        self._heard = Heard(home.github)

        def push(commit: str, branch: str, expected: str | None) -> None:
            if not remote.push(commit, branch, expected):
                raise SomebodyPushed(f"{branch} in {there.repository} has commits of somebody else")
            reached("pushed")

        self._github = GitHub(
            there.api(), self._heard, there.repository, settings.merge, push, clock,
            main=settings.main_branch, prefix=settings.branch_prefix, reached=reached, looks=there.pauses.looks,
        )  # fmt: skip
        super().__init__(NoFolder(), self._github, self._github.stop)
        self.pauses = there.pauses

    @override
    def start(self) -> None:
        self._github.start()

    @override
    def leave(self, epic: int, *, merged: bool) -> bool:
        if not merged:
            self._github.close(epic)
        request = self._heard.request(epic)
        if request is None:
            return True  # it was never there
        assert self.remote is not None
        at = self.remote.at(request.branch)
        return at is None or at in request.ours and self.remote.delete(request.branch, at)

    @override
    def trouble(self) -> str | None:
        there = self._github.trouble
        if there is None or isinstance(there.error, Unreachable | SignInRefused):
            return None
        kind = "" if isinstance(there.error, Refused) else f"swarm.cafe has a bug: {type(there.error).__name__}: "
        return f"{kind}{there.error}"


def service_for(
    settings: Settings,
    home: Home,
    worktrees: Worktrees,
    github: OnGitHub | None,
    reached: Callable[[str], None],
    clock: Callable[[], datetime],
) -> Service:
    """`github`: for a project there. Its worktrees have to be made with the same one."""
    if github is not None:
        return _GitHubService(github, home, settings, worktrees, reached, clock)
    assert settings.project is not None  # nothing starts without one
    git = worktrees.central.git
    folder = ProjectFolder(Path(settings.project), settings.main_branch, git, home.folder_update)
    requests = StandIn(home.merge_requests, lambda new, old: folder.take(new, old))
    return Service(folder, requests, requests.stop)
