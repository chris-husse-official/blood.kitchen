"""What plain code does in CI and Release: the whole suite on the machine, and the merge into main.

All of CI is in one worktree, so an epic and the tasks that ask for CI take turns there. An agent only starts when
something failed on an epic (roles/ci_agent.py). Only a pass that the swarm saw itself counts, on exactly what is
merged. What a project on GitHub has to pass there comes afterwards (project_ci.py).
"""

import hashlib
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from threading import Event
from typing import Any, Literal

from swarm_cafe.connectors.merge_requests import Blocked, MergedAs, SignInRefused, SomebodyPushed, Unreachable
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import CiResult, MergeResult, Problem
from swarm_cafe.core.runs import Work
from swarm_cafe.core.shown import Release, Sending
from swarm_cafe.repo.central import matches, shown
from swarm_cafe.repo.folder import InTheWay
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.runner.desk import Shop, output
from swarm_cafe.runner.epic_work import (
    EpicWork,
    GateBroke,
    WithGates,
    hand_in_merge,
    is_other_main,
    latest_main,
    merge_id,
    not_finished,
)
from swarm_cafe.runner.gates import BROKE, STOPPED, VERIFY, GateRun
from swarm_cafe.workflow.types import Level

RENEWED = "The epic was changed since it was approved, so it needs a new approval."

# ---- also for the CI agent ------------------------------------------------------------------------------------------


def open_id(epic: int, visit: int) -> str:
    """Of opening its merge request in this visit of CI. What is saved with it is where the swarm has the branch, also
    before the suite has passed and it's opened."""
    return f"epic-{epic}-visit-{visit}-open"


def save_place(shop: Shop, epic: int, commit: str, base: str) -> str:
    """Where the swarm has the epic's branch, for the start after a crash. Gives back the ID of its merge request."""

    def save(core: Core) -> str:
        id = open_id(epic, core.visit(epic))
        saved = core.saved(id)
        if saved is None or (saved["commit"], saved["base"]) != (commit, base):
            core.send(id, "open", epic, again=True, commit=commit, base=base)
        return id

    return shop.desk.ask(save)


def open_request(shop: Shop, epic: int, commit: str, base: str) -> str:
    """Opens the epic's merge request, or updates it to this commit, on which the suite has passed. Gives back its
    number.

    When somebody has changed the epic since it was there last, the approvals are withdrawn first. So none of them is
    ever heard as one of what is pushed now. A new version of main alone changes nothing about them."""
    id, seen = save_place(shop, epic, commit, base), f"epic-{epic}-seen"
    there = shop.desk.ask(lambda core: core.shown(epic))
    assert there is not None
    built = shop.desk.ask(lambda core: core.built_since(epic))
    now = {"built": built, "fixes": list(shop.worktrees.central.fixes(base, commit))}
    before = shop.desk.ask(lambda core: core.saved(seen))
    if before is not None and {name: before[name] for name in now} != now:
        shop.service.requests.renew_approvals(epic, RENEWED)
        shop.reached("approvals are withdrawn")
    waits = shop.desk.ask(lambda core: core.waits_for_colleagues(epic))
    given = (id, epic, there.title, there.text, commit, base)
    number = shop.service.requests.open(*given, waits_for_approval=waits)

    def save(core: Core) -> None:
        core.send(seen, "seen", epic, again=True, **now)
        core.sent(seen)
        core.sent(id)

    shop.desk.ask(save)
    shop.reached("epic is open")
    return number


def is_pushed(core: Core, epic: int, commit: str) -> bool:
    """Whether the epic is there as it is now, with the latest main. Then only the project's own CI is missing."""
    id = open_id(epic, core.visit(epic))
    saved = core.saved(id)
    if saved is None or (saved["commit"], saved["base"]) != (commit, core.main()):
        return False
    return all(one.id != id for one in core.sending("open"))


def unlisted_fixes(shop: Shop, epic: int, commit: str, base: str) -> tuple[str, ...]:
    """What CI fixed on the epic's branch, and no result says yet: a run can end between the two."""
    listed = Counter(shop.desk.ask(lambda core: core.listed_fixes(epic)))
    found: list[str] = []
    for fix in shop.worktrees.central.fixes(base, commit):
        if listed[fix] > 0:
            listed[fix] -= 1
        else:
            found.append(fix)
    return tuple(found)


def has_passed(shop: Shop, core: Core, tree: str) -> bool:
    """Whether the swarm has seen the whole suite pass on exactly this content."""
    command = shop.settings.gates[VERIFY].command
    return command is not None and core.passed(VERIFY, command, tree)


# ---- the suite ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Ran:
    ok: bool
    output: str | None = None  # None, like the time: it had passed before
    seconds: float | None = None
    left_out: bool = False  # it changed files, which only a task can pass with


class _Tests(WithGates):
    called = "running the whole suite"

    def _suite(self, commit: str) -> _Ran | None:
        """On this commit, in CI's worktree. None: it was stopped."""
        shop, place = self._shop, self._shop.home.ci_worktree
        tree = shop.worktrees.central.tree(commit)
        checkout, now = partial(shop.worktrees.ci, place, commit), partial(shop.worktrees.tree_of, place)
        result: GateRun | None = shop.gate(
            VERIFY, self._work.ticket, tree, checkout, now, order=self._order, stop=self._stop
        )
        if self._stop.is_set() or result is not None and result.why == STOPPED:
            return None
        if result is None:
            return _Ran(True)
        if result.why == BROKE:
            raise GateBroke(f"the whole suite couldn't run to its end. {output(result)}")
        return _Ran(result.ok, output(result), result.seconds, result.left_out)

    def _passed(self, given: CiResult, ran: _Ran) -> None:
        tree = self._shop.worktrees.central.tree(given.sha)

        def save(core: Core) -> None:
            if not ran.left_out and not has_passed(self._shop, core, tree):
                raise GateBroke("nobody has seen the suite pass on this commit")
            core.hand_in(given)

        self._shop.reached("suite passed")
        self._hand_in(save)
        self._say("the whole suite passes")


class CiRun(_Tests):
    """An epic: it becomes one commit on the latest main, check and the suite run, and then the merge request is opened.
    On a service, it then waits for the project's CI, and this work ends.

    While the service is away, it ends and is tried again later, so that others get CI's worktree meanwhile. The suite
    doesn't run again then, unless main has moved.
    """

    def _do(self) -> None:
        service = self._shop.service
        try:
            self._test()
        except (Unreachable, SignInRefused) as away:
            over = not_finished(self._work, "moved_on", str(away))

            def save(core: Core) -> None:
                service.put_off(self._epic, self._shop.clock())
                core.hand_in(over)

            self._hand_in(save)
        else:
            service.went_through(self._epic)

    def _test(self) -> None:
        there = self._on_main()
        if there is None:
            return
        commit, base = there
        shop = self._shop
        save_place(shop, self._epic, commit, base)
        here = shop.service.remote is None or self._suite_runs_here(commit)
        ran = self._check_of_all(commit)
        if ran is not None and ran.ok and here:
            ran = self._suite(commit)
        if ran is None:
            self._stopped()
        elif not ran.ok:
            self._goes_on("something failed, and the CI agent goes on")
            self._say("it failed on this machine, so a CI agent looks at it")
        elif self._open(commit, base):
            if shop.service.remote is not None:
                self._goes_on("it's pushed, and the project's CI goes on")
                return
            fixes = unlisted_fixes(shop, self._epic, commit, base)
            self._passed(self._result(ok=True, sha=commit, base=base, small_fixes=fixes, **_said(ran)), ran)

    def _suite_runs_here(self, commit: str) -> bool:
        """Also when the settings leave it to the project's CI, but main requires no check there. Then nothing would
        guarantee that it ran at all."""
        if self._shop.settings.gates[VERIFY].where != "project" or commit in self._shop.service.only_here:
            return True
        return not self._shop.service.requests.needs().checks

    def _check_of_all(self, commit: str) -> _Ran | None:
        """In the epic's own worktree. Mostly it has passed on the same content before, and doesn't run again."""
        tree = self._shop.worktrees.central.tree(commit)
        said = self._check(commit, tree)
        if self._stop.is_set():
            return None
        if said is not None and self._shop.desk.ask(lambda core: core.failed_suite(self._epic, tree)) is None:
            raise GateBroke(said)  # its pass doesn't count, which isn't the epic's fault
        return _Ran(said is None, said)

    def _goes_on(self, why: str) -> None:
        """Somebody else goes on from here."""
        self._hand_in(lambda core: core.hand_in(not_finished(self._work, "moved_on", why)))

    def _open(self, commit: str, base: str) -> bool:
        """Whether the merge request is there. If not, this work has ended."""
        try:
            if not self._stop.is_set():
                open_request(self._shop, self._epic, commit, base)
                return True
        except SomebodyPushed as pushed:  # the news about it blocks the epic, and that stops this
            if not self._stop.wait(self._shop.service.pauses.news):
                over = not_finished(self._work, "moved_on", str(pushed))
                self._hand_in(lambda core: core.hand_in(over))
                return False
        self._stopped()
        return False

    def _on_main(self) -> tuple[str, str] | None:
        """The epic as one commit on the latest main, and that main. None: it doesn't fit, or it was stopped."""
        shop, epic = self._shop, self._epic
        while not self._stop.is_set():
            base = latest_main(shop)
            there = shop.epics.bring_in(epic, base)
            if there.commit is None:
                files = tuple(map(shown, there.conflicts))
                problem = Problem(
                    what=f"There is a conflict with main in {', '.join(files)}",
                    place=f"main at {base}",
                    fix="Bring main in and solve the conflict",
                    conflicts=files,
                    protected=tuple(shown(name) for name in there.conflicts if matches(name, shop.settings.protected)),
                )
                fixes = unlisted_fixes(shop, epic, there.onto, base)
                given = self._result(ok=False, sha=there.onto, base=base, findings=(problem,), small_fixes=fixes)
                self._hand_in(lambda core, given=given: core.hand_in(given))
                self._say(f"main doesn't fit in {', '.join(files)}")
                return None
            title, tasks = shop.desk.ask(lambda core: core.contents(epic))
            one = shop.epics.as_one(epic, there.commit, base, title, tasks)
            if shop.worktrees.advance(epic, there.onto, one, replayed=True):
                return one, base
        self._stopped()
        return None

    def _result(self, **values: Any) -> CiResult:
        return CiResult(id=f"work-{self._work.id}-ci", **self._who, **values)


class TaskCiRun(_Tests):
    """A task that asks for CI. A failure goes to its coder, with the output.

    What a suite that passed changed is left out: the epic's own suite decides before anything gets into main."""

    level = Level.TASK

    def _do(self) -> None:
        there = self._shop.desk.ask(lambda core: core.shown(self._work.ticket))
        assert there is not None and there.commit is not None  # it passed check, else it wouldn't be here
        ran = self._suite(there.commit)
        if ran is None:
            self._stopped()
            return
        given = CiResult(id=f"work-{self._work.id}-ci", **self._who, ok=ran.ok, sha=there.commit, **_said(ran))
        if ran.ok:
            self._passed(given, ran)
        else:
            self._hand_in(lambda core: core.hand_in(given))
            self._say("the whole suite failed, so it goes back to a coder")


def _said(ran: _Ran) -> dict[str, Any]:
    return {"output": ran.output, "seconds": ran.seconds}


# ---- the merge ------------------------------------------------------------------------------------------------------


class _Release(EpicWork):
    called = "the merge into main"

    def _begun(self, land: Callable[[Release], str]) -> tuple[Release, Sending] | None:
        """What is merged, and as what, saved before anything else. None: it isn't, and this work has ended.

        `land`: the commit that main is to get. What was saved in an earlier try counts."""
        shop, epic = self._shop, self._epic
        there = shop.desk.ask(lambda core: core.release(epic))
        if there is None:
            self._waits("it can't be merged any more")
            return None
        id = merge_id(epic, there.visit)
        would_be = self._result("done", ok=True, sha=there.sha, base=there.base)
        if wrong := shop.desk.ask(lambda core: core.refusals(would_be)):  # afterwards it would be too late for that
            self._waits("; ".join(wrong))
            return None
        begun = shop.desk.ask(lambda core: core.sending("merge"))
        saved = next((merge.payload for merge in begun if merge.id == id), None)
        if saved is None:
            commit = land(there)

            def begin(core: Core) -> Mapping[str, Any] | None:
                if core.release(epic) != there:  # main has moved just now, so nobody would give this merge up later
                    return None
                return core.send(id, "merge", epic, commit=commit, base=there.base)

            saved = shop.desk.ask(begin)
            if saved is None:
                self._waits("it can't be merged any more")
                return None
        shop.reached("merge begins")
        return there, Sending(id, epic, saved)

    def _blocked(self, there: Release, why: str) -> None:
        blocked = self._result("blocked", ok=False, sha=there.sha, base=there.base, text=why)
        self._hand_in(lambda core: core.hand_in(blocked))
        self._say(f"not merged, {why}. It goes through CI again")

    def _merged(self, save: Callable[[Core], None]) -> None:
        self._shop.reached("main has it")
        self._hand_in(save)
        self._shop.reached("merge handed in")
        self._say(f"merged into {self._shop.settings.main_branch}")

    def _waits(self, why: str, also: Callable[[], None] = lambda: None) -> None:
        """That's no failed try."""

        def save(core: Core) -> None:
            core.hand_in(not_finished(self._work, "moved_on", why))
            also()

        self._hand_in(save)

    def _result(self, what: str, **values: Any) -> MergeResult:
        return MergeResult(id=f"work-{self._work.id}-{what}", **self._who, **values)


class ReleaseRun(_Release):
    """Merges the epic into main in the project's folder. Once that has begun, nothing interrupts it.

    What it can do twice after a crash is found again: what main becomes is saved before anything else. The loop removes
    what the epic leaves, once it's done.
    """

    def __init__(
        self,
        shop: Shop,
        work: Work,
        stop: Event,
        held_up: Callable[[str, str], None],
        half_done: Callable[[], str | None],
        stopped_half_way: Callable[[Work], None],
    ):
        """`half_done`: what main becomes once an interrupted update is finished. It waits for another epic's merge, so
        it's called in this thread. The others are called in the loop's.

        `held_up`: something is in the way of main becoming the first commit, coming from the second one.
        `stopped_half_way`: the merge has begun, and can't go on, or nobody can tell whether it's done. The loop ends
        the work, once the rest is done.
        """
        super().__init__(shop, work, stop)
        self._held_up = held_up
        self._half_done = half_done
        self._stopped_half_way = stopped_half_way

    def _do(self) -> None:
        shop, epic = self._shop, self._epic
        begun = self._begun(lambda it: shop.epics.to_land(epic, it.sha, it.base, it.title, shop.settings.merge))
        if begun is None:
            return
        there, merge = begun
        id, commit, base = merge.id, merge.payload["commit"], there.base
        try:
            answer = shop.service.requests.merge(id, epic, commit, base)
        except Exception as error:
            try:
                answer = self._as_it_is(id, commit, error)
            except GitFailed, OSError:  # nobody can tell yet. Until somebody can, nothing cancels the epic
                answer = None
            if answer is None:
                shop.desk.ask(lambda _: self._stopped_half_way(self._work))
                return
            if answer is False:
                if not isinstance(error, InTheWay):
                    raise
                self._waits(str(error), lambda: self._held_up(commit, base))
                return
        if isinstance(answer, Blocked):
            self._blocked(there, answer.why)
            return
        landed = answer.commit
        self._merged(lambda core: hand_in_merge(core, merge, landed))

    def _as_it_is(self, id: str, commit: str, error: Exception) -> MergedAs | Literal[False] | None:
        """After an error, which says nothing about main: it can have the epic all the same. False: it hasn't.

        None: its update has begun, and isn't finished.
        """
        if self._half_done() == commit:
            return None
        if not self._shop.worktrees.central.has(self._shop.epics.main(), commit):
            return False
        self._say(f"main has it, although there was an error. {error}")
        try:
            self._shop.service.requests.merged(id, self._epic, commit)
        except Exception as again:  # main counts, whatever its merge request says
            self._say(f"its merge request doesn't say that it's merged. {again}")
        return MergedAs(commit)


class RemoteRelease(_Release):
    """Has a service such as GitHub merge the epic. Main gets another commit there, with the same content.

    When the answer is lost, nobody knows whether it's merged. Until somebody does, this work stays open, also over a
    restart, and so nothing cancels the epic.
    """

    def __init__(self, shop: Shop, work: Work, stop: Event, *, before: Sending | None = None):
        """`before`: this merge had begun when the swarm ended, so the first question is what became of it."""
        super().__init__(shop, work, stop)
        self._before = before

    def _do(self) -> None:
        shop, epic, requests = self._shop, self._epic, self._shop.service.requests
        there = None
        if self._before is None:
            begun = self._begun(lambda it: it.sha)
            if begun is None:
                return
            there, merge = begun
        else:
            merge = self._before
        asked = there is None

        def ask() -> tuple[MergedAs | Blocked | None]:
            """To merge it, but only once: after a lost answer it's asked whether it was done."""
            nonlocal asked
            if asked:
                return (requests.landed(epic),)
            asked = True
            with shop.service.moving_main:
                return (requests.merge(merge.id, epic, merge.payload["commit"], merge.payload["base"]),)

        answer = self._patiently(ask)
        if answer is None:
            return  # the next start goes on from here
        match answer[0]:
            case None:
                self._waits("the service hasn't merged it")
            case Blocked(why, refused):
                assert there is not None  # only a merge says that
                if refused:
                    self._is_refused(why)
                self._blocked(there, why)
            case MergedAs(landed):
                other = self._patiently(lambda: is_other_main(shop, merge, landed))
                if other is not None:
                    self._merged(lambda core: hand_in_merge(core, merge, landed, other_main=other))

    def _is_refused(self, why: str) -> None:
        """That can be over at once, such as when a check has just begun again. You're told when it isn't."""
        shop, epic = self._shop, self._epic
        main, reason = shop.settings.main_branch, why.strip().rstrip(".")
        if shop.desk.ask(lambda _: shop.service.refused(epic, why, shop.clock())) < 2:
            return
        text = (
            f"The service can't merge this epic into {main}. It says: {reason}.\n\nUntil that is over, no other epic "
            f"is merged either. Look at the pull request, and at what the project requires for {main}. The swarm tries "
            "it again by itself."
        )
        shop.tell(epic, f"refused-{epic}-{hashlib.sha256(why.encode()).hexdigest()[:16]}", text)
