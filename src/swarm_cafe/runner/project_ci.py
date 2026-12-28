"""Waiting for the project's own CI, once an epic or a task is pushed.

It holds nothing on this machine: no slot, and no worktree. What it says is read from what the connector has heard.
"""

from collections.abc import Callable
from datetime import datetime, timedelta
from functools import partial
from threading import Event
from typing import Any, Literal

from swarm_cafe.connectors.merge_requests import MergeRequests, NotYet, Refused, SomebodyPushed
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import CiResult, GateEnded
from swarm_cafe.core.runs import Work
from swarm_cafe.core.shown import PROJECT_CI
from swarm_cafe.repo.central import message_for, shown
from swarm_cafe.runner.ci import has_passed, unlisted_fixes
from swarm_cafe.runner.desk import Shop
from swarm_cafe.runner.epic_work import EpicWork, GateBroke, latest_main, not_finished
from swarm_cafe.runner.gates import VERIFY
from swarm_cafe.workflow.types import Level

type Outcome = Literal["passed", "failed", "nothing_ran", "none_required", "stopped"]

NONE_COMES = timedelta(minutes=10)  # without any check, so there is no CI that would run
SETTLED = timedelta(minutes=1)  # so long no check is new or changes, and then those are all
LONG = timedelta(minutes=30)
_LONG = (
    "The project's CI hasn't finished after 30 minutes. The swarm goes on waiting for it. If that's unusual, look at "
    "the checks there: one that has to pass may never start."
)
NOTHING_RAN = (
    "No check has started in the project's CI within 10 minutes, so what counts is that the whole suite passes on your "
    "machine. If the project has a CI, look there why it doesn't run for this pull request."
)
LONGEST_PAUSE = 60  # seconds until the next try to run failed jobs again
LOOK = 0.2  # seconds between two looks at what was heard


# ---- waiting --------------------------------------------------------------------------------------------------------


def wait_for_ci(
    requests: MergeRequests,
    commit: str,
    stop: Event,
    clock: Callable[[], datetime],
    told: Callable[[str], None],
    *,
    merges: bool = True,
    only_there: bool = False,
) -> Outcome:
    """`told`: once, when it takes long. `merges`: whether this commit is to be merged, which takes the required checks.
    `only_there`: the suite hasn't passed on this machine. Once main requires no checks, nothing guarantees that it runs
    there either, so nobody waits any longer.

    What main requires can change meanwhile. What counts is what it required when the checks were looked at.

    How long nothing has happened is only counted until the service was last heard. While it's away, nobody knows.
    """
    began, long = clock(), False
    while not stop.is_set():
        there = requests.checks(commit)
        heard = there.looked or there.since
        quiet = heard - there.since
        if only_there and there.required == ():
            return "none_required"
        if there.state in ("passed", "failed") and (there.required or quiet >= SETTLED):
            return "passed" if there.state == "passed" else "failed"
        if there.state == "none" and quiet >= NONE_COMES and not (merges and there.required):
            return "nothing_ran"
        if not long and heard - began >= LONG:
            long = True
            told(_LONG)
        stop.wait(LOOK)
    return "stopped"


class _WaitsThere(EpicWork):
    called = "waiting for the project's CI"

    def _wait(self, commit: str, *, merges: bool = True, only_there: bool) -> Outcome:
        requests, clock = self._shop.service.requests, self._shop.clock
        slow = partial(self._shop.tell, self._work.ticket, f"slow-ci-{commit}")
        outcome = wait_for_ci(requests, commit, self._stop, clock, slow, merges=merges, only_there=only_there)
        self._shop.reached("the project's CI has ended")
        return outcome

    def _log(self, commit: str, first: str = "") -> str | None:
        """What the failed jobs said. None: it was stopped."""
        log = self._patiently(lambda: self._shop.service.requests.log(commit))
        return None if log is None else f"{first}{log}"

    def _ended(self, commit: str, ok: bool, began: datetime, log: str = "") -> GateEnded:
        """It's kept like a run of a gate here, with its log in a file."""
        file = self._shop.home.gates / f"{self._work.ticket}-project-{self._work.id}.log"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(f"{PROJECT_CI} on {commit}\n{log}", encoding="utf-8")
        return GateEnded(
            id=f"work-{self._work.id}-project-ci",
            ticket=self._work.ticket,
            gate=PROJECT_CI,
            command=PROJECT_CI,
            tree=self._shop.worktrees.central.tree(commit),
            ok=ok,
            waited=0,
            seconds=(self._shop.clock() - began).total_seconds(),
            file=str(file),
        )

    def _moves_on(self, why: str, also: Callable[[Core], object] = lambda _: None) -> None:
        """Somebody else goes on from here."""

        def save(core: Core) -> None:
            also(core)
            core.hand_in(not_finished(self._work, "moved_on", why))

        self._hand_in(save)

    def _has_passed_there(self, commit: str) -> None:
        if self._shop.service.requests.checks(commit).state != "passed":
            raise GateBroke("nobody has seen the project's CI pass on this commit")


# ---- an epic --------------------------------------------------------------------------------------------------------


class EpicThere(_WaitsThere):
    """An epic that is pushed. When something fails, a CI agent looks at it, and may want the failed jobs to run again.

    When main moves meanwhile, the loop stops it: what is tested there can't be merged any more.
    """

    def __init__(self, shop: Shop, work: Work, stop: Event, base: str):
        super().__init__(shop, work, stop)
        self._base = base

    def _do(self) -> None:
        shop, began = self._shop, self._shop.clock()
        commit = shop.worktrees.tip(self._epic)
        refused = self._run_again(commit)
        if refused is None:
            self._no_end()
            return
        outcome = "failed" if refused else self._wait(commit, only_there=not self._passed_here(commit))
        if outcome == "stopped":
            self._no_end()
        elif outcome == "none_required":  # main has stopped requiring them since it was pushed
            self._runs_here(commit)
        elif outcome == "failed":
            log = self._log(commit, refused)
            if log is None:
                self._no_end()
                return
            ended = self._ended(commit, False, began, log)
            why = "the project's CI failed, and the CI agent goes on"
            self._moves_on(why, lambda core: core.hand_in(ended))
            self._say("the project's CI failed, so a CI agent looks at it")
        else:
            self._passes(commit, began, ran=outcome == "passed")

    def _passes(self, commit: str, began: datetime, *, ran: bool) -> None:
        """`ran`: in the project's CI too."""
        shop, only_there = self._shop, self._shop.settings.gates[VERIFY].where == "project"
        passed_here = self._passed_here(commit)
        if not ran:
            shop.tell(self._work.ticket, f"no-ci-{commit}", NOTHING_RAN)
            if not passed_here:
                raise GateBroke("no check ran for this commit, and nobody has seen the suite pass on this machine")
        elif not (passed_here or only_there):
            raise GateBroke("nobody has seen the suite pass on this commit")
        else:
            self._has_passed_there(commit)
        there = CiResult(
            id=f"work-{self._work.id}-ci",
            **self._who,
            ok=True,
            sha=commit,
            base=self._base,
            where="machine" if passed_here else "project",
            small_fixes=unlisted_fixes(shop, self._epic, commit, self._base),
        )
        ended = self._ended(commit, True, began) if ran else None

        def save(core: Core) -> None:
            if ended is not None:
                core.hand_in(ended)
            core.hand_in(there)

        self._hand_in(save)
        self._say("the project's CI passes" if ran else "no check ran in the project's CI, and the suite passes here")

    def _passed_here(self, commit: str) -> bool:
        tree = self._shop.worktrees.central.tree(commit)
        return self._shop.desk.ask(lambda core: has_passed(self._shop, core, tree))

    def _runs_here(self, commit: str) -> None:
        """Then nothing would guarantee that the suite ran at all."""
        self._moves_on("the whole suite runs on this machine", lambda _: self._shop.service.only_here.add(commit))

    def _run_again(self, commit: str) -> str | None:
        """What the CI agent wanted, if it couldn't be done at once. Empty when nothing is in the way of waiting, else
        why it's refused. None: it was stopped."""
        shop = self._shop
        wishes = [one for one in shop.desk.ask(lambda core: core.sending("again")) if one.ticket == self._epic]
        for wish in wishes:
            refused = self._until_it_runs(commit) if wish.payload["commit"] == commit else ""
            if refused is None:
                return None
            shop.desk.ask(lambda core, wish=wish: core.sent(wish.id))
            if refused:
                return f"The failed jobs can't run again: {refused}\n\n"
        return ""

    def _until_it_runs(self, commit: str) -> str | None:
        requests, wait = self._shop.service.requests, self._shop.service.pauses.first

        def ask() -> str:
            try:
                requests.run_again(commit)
            except NotYet:
                raise
            except Refused as refused:
                return str(refused)
            return ""

        while not self._stop.is_set():
            try:
                return self._patiently(ask)
            except NotYet:  # another job of the same run goes on
                self._stop.wait(wait)
                wait = min(wait * 2, LONGEST_PAUSE)
        return None

    def _no_end(self) -> None:
        if self._shop.desk.ask(lambda core: core.main()) == self._base:
            self._stopped()
        else:
            self._moves_on("main has moved, so it's tested again with that")


# ---- a task ---------------------------------------------------------------------------------------------------------


class TaskThere(_WaitsThere):
    """A task that asks for CI, where the whole suite only runs in the project's. It's there as a draft, together with
    the latest main, and only for that. The loop ends the draft, whatever becomes of the task.

    What can't run there runs on this machine.
    """

    level = Level.TASK

    def _do(self) -> None:
        shop, began, task = self._shop, self._shop.clock(), self._work.ticket
        there = shop.desk.ask(lambda core: core.shown(task))
        assert there is not None and there.commit is not None  # it passed check, else it wouldn't be here
        sha, requests = there.commit, shop.service.requests
        needs = self._patiently(requests.needs)
        base = None if needs is None else self._patiently(lambda: latest_main(shop))
        if needs is None or base is None:
            self._stopped()
            return
        none_required = (
            f"{shop.settings.main_branch} requires no checks, so nothing guarantees that it runs in the project's CI"
        )
        if not needs.checks:
            self._runs_here(sha, none_required)
            return
        id = f"task-{task}-visit-{shop.desk.ask(lambda core: core.visit(task))}-draft"
        commit, conflicts = self._with_main(id, sha, base)
        if commit is None:
            self._runs_here(sha, f"the task has a conflict with {shop.settings.main_branch} in {', '.join(conflicts)}")
            return
        title = f"Not for merging: {there.title}"
        try:
            number = self._patiently(lambda: requests.draft(id, task, title, commit))
        except SomebodyPushed as pushed:  # the news about it blocks the task, and that stops this
            if self._stop.wait(shop.service.pauses.news):
                self._stopped()
            else:
                self._moves_on(str(pushed))
            return
        if number is None:
            self._stopped()
            return
        shop.desk.ask(lambda core: core.sent(id))
        shop.reached("draft is open")
        outcome = self._wait(commit, merges=False, only_there=True)
        if outcome == "stopped":
            self._stopped()
        elif outcome == "none_required":
            self._runs_here(sha, none_required)
        elif outcome == "nothing_ran":
            self._runs_here(sha, "no check has started in the project's CI within 10 minutes")
        else:
            self._ends(sha, commit, began, ok=outcome == "passed")

    def _ends(self, sha: str, commit: str, began: datetime, *, ok: bool) -> None:
        log = "" if ok else self._log(commit)
        if log is None:
            self._stopped()
            return
        if ok:
            self._has_passed_there(commit)
        ended = self._ended(commit, ok, began, log)
        who: dict[str, Any] = {"id": f"work-{self._work.id}-ci", **self._who, "where": "project"}
        given = CiResult(**who, ok=ok, sha=sha, output=log or None, seconds=ended.seconds)

        def save(core: Core) -> None:
            core.hand_in(ended)
            core.hand_in(given)

        self._hand_in(save)
        self._say("the project's CI passes" if ok else "the project's CI failed, so it goes back to a coder")

    def _with_main(self, id: str, sha: str, base: str) -> tuple[str | None, tuple[str, ...]]:
        """The commit for the draft, which is the same one after a crash, or the files with conflicts."""
        shop, central, task = self._shop, self._shop.worktrees.central, self._work.ticket
        saved = shop.desk.ask(lambda core: core.saved(id))
        if saved is not None:
            return saved["commit"], ()
        commit = sha
        if not central.contains(sha, base):
            tree, conflicts = central.merge_trees(sha, base)
            if conflicts:
                return None, tuple(map(shown, conflicts))
            commit = central.commit_tree(tree, (sha, base), message_for("Bring in main for CI", task))
        place = shop.desk.ask(lambda core: core.place(task))
        assert place is not None
        central.keep(place.epic, commit)
        shop.desk.ask(lambda core: core.send(id, "draft", task, commit=commit))
        return commit, ()

    def _runs_here(self, sha: str, why: str) -> None:
        text = f"The whole suite runs on your machine for this task, since {why}."
        self._shop.tell(self._work.ticket, f"suite-here-{sha}", text)
        self._moves_on("the whole suite runs on this machine", lambda _: self._shop.service.only_here.add(sha))
