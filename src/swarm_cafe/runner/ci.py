"""What plain code does in CI and Release: the whole suite on the machine, and the merge into main.

All of CI is in one worktree, so an epic and the tasks that ask for CI take turns there. An agent only starts when the
suite failed on an epic (roles/ci_agent.py). Only a pass that the swarm saw itself counts, on exactly what is merged.
"""

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from threading import Event
from typing import Any, Literal

from swarm_cafe.connectors.merge_requests import Blocked, MergedAs
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import CiResult, MergeResult, Problem
from swarm_cafe.core.runs import Work
from swarm_cafe.core.shown import Sending
from swarm_cafe.repo.central import shown
from swarm_cafe.repo.folder import InTheWay
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.repo.worktrees import matches
from swarm_cafe.runner.desk import Shop, output
from swarm_cafe.runner.epic_work import EpicWork, GateBroke, hand_in_merge, latest_main, merge_id, not_finished
from swarm_cafe.runner.gates import BROKE, STOPPED, VERIFY, GateRun
from swarm_cafe.workflow.types import Level

# ---- also for the CI agent ------------------------------------------------------------------------------------------


def open_id(epic: int, visit: int) -> str:
    """Of opening its merge request in this visit of CI. What is saved with it is where the swarm has the branch."""
    return f"epic-{epic}-visit-{visit}-open"


def open_request(shop: Shop, epic: int, commit: str, base: str) -> None:
    """Opens the epic's merge request, or updates it to this commit."""
    visit, there = shop.desk.ask(lambda core: (core.visit(epic), core.shown(epic)))
    assert there is not None
    id = open_id(epic, visit)
    shop.desk.ask(lambda core: core.send(id, "open", epic, again=True, commit=commit, base=base))
    shop.requests.open(id, epic, there.title, there.text, commit, base)
    shop.desk.ask(lambda core: core.sent(id))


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


class _Tests(EpicWork):
    called = "running the whole suite"

    def __init__(self, shop: Shop, work: Work, stop: Event, order: tuple[int, int, int]):
        super().__init__(shop, work, stop)
        self._order = order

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
        return _Ran(result.ok, output(result), result.seconds)

    def _passed(self, given: CiResult) -> None:
        tree = self._shop.worktrees.central.tree(given.sha)

        def save(core: Core) -> None:
            if not has_passed(self._shop, core, tree):
                raise GateBroke("nobody has seen the suite pass on this commit")
            core.hand_in(given)

        self._shop.reached("suite passed")
        self._hand_in(save)
        self._say("the whole suite passes")

    def _stopped(self) -> None:
        self._hand_in(lambda core: core.hand_in(not_finished(self._work, "stopped", "the swarm was stopped")))


class CiRun(_Tests):
    """An epic: main comes in if it has to, the merge request is opened, and the suite runs."""

    def _do(self) -> None:
        there = self._on_main()
        if there is None:
            return
        commit, base = there
        open_request(self._shop, self._epic, commit, base)
        self._shop.reached("epic is open")
        ran = self._suite(commit)
        if ran is None:
            self._stopped()
        elif ran.ok:
            fixes = unlisted_fixes(self._shop, self._epic, commit, base)
            self._passed(self._result(ok=True, sha=commit, base=base, small_fixes=fixes, **_said(ran)))
        else:
            over = not_finished(self._work, "moved_on", "the whole suite failed, and the CI agent goes on")
            self._hand_in(lambda core: core.hand_in(over))
            self._say("the whole suite failed, so a CI agent looks at it")

    def _on_main(self) -> tuple[str, str] | None:
        """The epic's commit with the latest main, and that main. None: it doesn't fit, or it was stopped."""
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
            if shop.worktrees.advance(epic, there.onto, there.commit, replayed=there.replayed):
                return there.commit, base
        self._stopped()
        return None

    def _result(self, **values: Any) -> CiResult:
        return CiResult(id=f"work-{self._work.id}-ci", **self._who, **values)


class TaskCiRun(_Tests):
    """A task that asks for CI. A failure goes to its coder, with the output."""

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
            self._passed(given)
        else:
            self._hand_in(lambda core: core.hand_in(given))
            self._say("the whole suite failed, so it goes back to a coder")


def _said(ran: _Ran) -> dict[str, Any]:
    return {"output": ran.output, "seconds": ran.seconds}


# ---- the merge ------------------------------------------------------------------------------------------------------


class ReleaseRun(EpicWork):
    """Merges the epic into main in the project's folder. Once that has begun, nothing interrupts it.

    What it can do twice after a crash is found again: the merge commit is saved before anything else. The loop removes
    what the epic leaves, once it's done.
    """

    called = "the merge into main"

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
        there = shop.desk.ask(lambda core: core.release(epic))
        if there is None:
            self._waits("it can't be merged any more")
            return
        id, base = merge_id(epic, there.visit), there.base
        would_be = self._result("done", ok=True, sha=there.sha, base=base)
        if wrong := shop.desk.ask(lambda core: core.refusals(would_be)):  # afterwards it would be too late for that
            self._waits("; ".join(wrong))
            return
        begun = shop.desk.ask(lambda core: core.sending("merge"))
        saved = next((merge.payload for merge in begun if merge.id == id), None)
        if saved is None:
            commit = shop.epics.merge_commit(epic, there.sha, base, there.title)

            def begin(core: Core) -> Mapping[str, Any] | None:
                if core.release(epic) != there:  # main has moved just now, so nobody would give this merge up later
                    return None
                return core.send(id, "merge", epic, commit=commit, base=base)

            saved = shop.desk.ask(begin)
            if saved is None:
                self._waits("it can't be merged any more")
                return
        commit = saved["commit"]
        shop.reached("merge begins")
        try:
            answer = shop.requests.merge(id, epic, commit, base)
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
            blocked = self._result("blocked", ok=False, sha=there.sha, base=base, text=answer.why)
            self._hand_in(lambda core: core.hand_in(blocked))
            self._say(f"not merged, {answer.why}. It goes through CI again")
            return
        shop.reached("main has it")
        merge = Sending(id, epic, {**saved, "commit": answer.commit})
        self._hand_in(lambda core: hand_in_merge(core, merge))
        shop.reached("merge handed in")
        self._say(f"merged into {shop.settings.main_branch}")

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
            self._shop.requests.merged(id, self._epic, commit)
        except Exception as again:  # main counts, whatever its merge request says
            self._say(f"its merge request doesn't say that it's merged. {again}")
        return MergedAs(commit)

    def _waits(self, why: str, also: Callable[[], None] = lambda: None) -> None:
        """That's no failed try."""

        def save(core: Core) -> None:
            core.hand_in(not_finished(self._work, "moved_on", why))
            also()

        self._hand_in(save)

    def _result(self, what: str, **values: Any) -> MergeResult:
        return MergeResult(id=f"work-{self._work.id}-{what}", **self._who, **values)
