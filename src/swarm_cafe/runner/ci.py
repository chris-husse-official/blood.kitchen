"""What plain code does in CI: the whole suite on the machine, and opening the merge requests.

All of CI is in one worktree, so an epic and the tasks that ask for CI take turns there. An agent only starts when
something failed on an epic (roles/ci_agent.py). Only a pass that the swarm saw itself counts, on exactly what is
merged. What a repository on GitHub has to pass there comes afterwards (project_ci.py), and then the merge (release.py).
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

from swarm_cafe.connectors.merge_requests import SignInRefused, SomebodyPushed, Unreachable
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import CiResult, Problem
from swarm_cafe.repo.central import matches, shown
from swarm_cafe.runner.commands import listed
from swarm_cafe.runner.desk import Shop, output
from swarm_cafe.runner.epic_work import GateBroke, WithGates, latest_main, not_finished
from swarm_cafe.runner.gates import BROKE, STOPPED, VERIFY, GateRun
from swarm_cafe.settings import Wrong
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


def goes_there(shop: Shop, commit: str, base: str) -> list[str]:
    """The repositories on GitHub that this version of an epic changes, so that a CI of their own can look at it."""
    moved = shop.worktrees.moved(base, commit)
    return [name for name in shop.service.on_github if name in moved or len(shop.worktrees.each) == 1]


def watched(shop: Shop, core: Core, epic: int, commit: str, base: str) -> list[str]:
    """The repositories whose own CI has to pass before anything else is merged. What needs another repository can
    only pass once that one is merged, so its CI is looked at then (release.py)."""
    there = goes_there(shop, commit, base)
    return there if len(shop.worktrees.each) == 1 else [n for n in there if n in core.merges(epic).on_their_own]


def run_again(shop: Shop, commit: str, names: Sequence[str]) -> None:
    """The failed jobs in the CI of each of these repositories."""
    for name in names:
        requests = shop.service.of(name).requests
        if len(names) == 1 or requests.checks(commit).state == "failed":
            requests.run_again(commit)


def open_request(shop: Shop, epic: int, commit: str, base: str) -> None:
    """Opens the epic's merge request in each repository that it changes, or updates it to this commit, on which the
    suite has passed. One in a repository that the epic doesn't change any more is closed.

    When somebody has changed the epic since it was there last, the approvals are withdrawn first. So none of them is
    ever heard as one of what is pushed now. A new version of main alone changes nothing about them."""
    worktrees, service = shop.worktrees, shop.service
    names = worktrees.moved(base, commit) or [service.repository]
    id, seen = save_place(shop, epic, commit, base), f"epic-{epic}-seen"
    there = shop.desk.ask(lambda core: core.shown(epic))
    assert there is not None
    built = shop.desk.ask(lambda core: core.built_since(epic))
    now = {"built": built, "fixes": all_fixes(worktrees.fixes(base, commit))}
    before = shop.desk.ask(lambda core: core.saved(seen))
    if before is not None and {name: before[name] for name in now} != now:
        for name in names:
            if len(names) == 1 or service.of(name).requests.pushed(epic) is not None:  # else it's new there
                service.of(name).requests.renew_approvals(epic, RENEWED)
        shop.reached("approvals are withdrawn")
    waits = shop.desk.ask(lambda core: core.waits_for_colleagues(epic))
    merges = shop.desk.ask(lambda core: core.merges(epic))
    said = dict[str, str]()

    def open_in(name: str) -> None:
        text = said[name] = _with_the_others(shop, epic, name, names, there.text)
        # with several, each says so when it needs no approval. Else nobody knew when all are there
        asks = waits or len(names) > 1
        given = (id, epic, there.title, text, commit, base)
        service.of(name).requests.open(*given, waits_for_approval=asks, anew=name in merges.again)
        if len(names) > 1:
            shop.reached("one is open")

    for name in names:
        open_in(name)
    for name in names:  # what was opened after it had no number before
        if _with_the_others(shop, epic, name, names, there.text) != said[name]:
            open_in(name)
    for name in service.on_github:
        requests = service.of(name).requests
        if name not in names and name in merges.left and requests.pushed(epic) is not None:
            requests.close(epic)

    def save(core: Core) -> None:
        core.send(seen, "seen", epic, again=True, **now, commit=commit)
        core.sent(seen)
        core.sent(id)

    shop.desk.ask(save)
    shop.reached("epic is open")


def _with_the_others(shop: Shop, epic: int, repository: str, names: Sequence[str], text: str) -> str:
    """The text of the epic, with where the rest of it is, for whoever looks at only one of them."""
    links = [link for name in names if name != repository and (link := shop.service.of(name).link(epic)) is not None]
    return f"{text}\n\nThis belongs together with {listed(links)}." if links else text


def is_pushed(core: Core, epic: int, commit: str) -> bool:
    """Whether the epic is there as it is now, with the latest main. Then only the project's own CI is missing."""
    id = open_id(epic, core.visit(epic))
    saved = core.saved(id)
    if saved is None or (saved["commit"], saved["base"]) != (commit, core.main()):
        return False
    return all(one.id != id for one in core.sending("open"))


def all_fixes(there: Mapping[str, Sequence[str]]) -> list[str]:
    """Those of all repositories. One that needed several of them is in each, and counts once."""
    found, counted = list[str](), Counter[str]()
    for fixes in there.values():
        here = Counter[str]()
        for fix in fixes:
            here[fix] += 1
            if here[fix] > counted[fix]:
                counted[fix] += 1
                found.append(fix)
    return found


def unlisted_fixes(shop: Shop, epic: int, commit: str, base: str) -> dict[str, Any]:
    """What CI fixed on the epic's branch, and where. No result says so yet: a run can end between the two."""
    listed_ones = Counter(shop.desk.ask(lambda core: core.listed_fixes(epic)))

    def new(fixes: Sequence[str]) -> list[str]:
        left, found = listed_ones.copy(), list[str]()
        for fix in fixes:
            if left[fix] > 0:
                left[fix] -= 1
            else:
                found.append(fix)
        return found

    there = shop.worktrees.fixes(base, commit)
    return {
        "small_fixes": tuple(new(all_fixes(there))),
        "fixed_in": tuple(name for name, fixes in there.items() if new(fixes)),
    }


def has_passed(shop: Shop, core: Core, tree: str) -> bool:
    """Whether the swarm has seen the whole suite pass on exactly this content."""
    try:
        command = shop.gates_at(tree).verify
    except Wrong:
        return False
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
        tree = shop.worktrees.content(commit)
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

    def _passed(self, given: CiResult, ran: _Ran, tested: str | None = None) -> None:
        """`tested`: what it ran on, if that isn't the commit itself."""
        tree = self._shop.worktrees.content(tested or given.sha)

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
        there_too = goes_there(shop, commit, base)
        here = not there_too or self._suite_runs_here(commit)
        ran = self._check_of_all(commit)
        if ran is not None and ran.ok and here:
            ran = self._suite(commit)
        if ran is None:
            self._stopped()
        elif not ran.ok:
            self._goes_on("something failed, and the CI agent goes on")
            self._say("it failed on this machine, so a CI agent looks at it")
        elif self._open(commit, base):
            if there_too:
                self._goes_on("it's pushed, and the project's CI goes on")
                return
            fixes = unlisted_fixes(shop, self._epic, commit, base)
            self._passed(self._result(ok=True, sha=commit, base=base, **fixes, **_said(ran)), ran)

    def _suite_runs_here(self, commit: str) -> bool:
        """Also when the settings leave it to the project's CI, but main requires no check there. Then nothing would
        guarantee that it ran at all."""
        if self._shop.settings.gates[VERIFY].where != "project" or commit in self._shop.service.only_here:
            return True
        return not self._shop.service.requests.needs().checks

    def _check_of_all(self, commit: str) -> _Ran | None:
        """In the epic's own worktree. Mostly it has passed on the same content before, and doesn't run again."""
        tree = self._shop.worktrees.content(commit)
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
                protected = [shown(name) for name in there.conflicts if matches(name, shop.settings.protected)]
                found = self._conflicts(base, files, protected)
                fixes = unlisted_fixes(shop, epic, there.onto, base)
                given = self._result(ok=False, sha=there.onto, base=base, findings=found, **fixes)
                self._hand_in(lambda core, given=given: core.hand_in(given))
                self._say(f"main doesn't fit in {', '.join(files)}")
                return None
            title, tasks = shop.desk.ask(lambda core: core.contents(epic))
            one = shop.epics.as_one(epic, there.commit, base, title, tasks)
            if shop.worktrees.advance(epic, there.onto, one, replayed=True):
                return one, base
        self._stopped()
        return None

    def _conflicts(self, base: str, files: Sequence[str], protected: Sequence[str]) -> tuple[Problem, ...]:
        """One for each repository once a part of the epic is merged, since each becomes a task there."""
        worktrees = self._shop.worktrees
        half_way = self._shop.desk.ask(lambda core: core.merges(self._epic)).half_way
        where = {file: worktrees.repository_with(file) if half_way else None for file in files}
        return tuple(
            Problem(
                what=f"There is a conflict with main in {', '.join(there)}",
                place=f"main at {worktrees.called(base, there)}",
                fix="Bring main in and solve the conflict",
                conflicts=there,
                protected=tuple(file for file in there if file in protected),
                repository=name,
            )
            for name in dict.fromkeys(where.values())
            if (there := tuple(file for file in files if where[file] == name))
        )

    def _result(self, **values: Any) -> CiResult:
        return CiResult(id=f"work-{self._work.id}-ci", **self._who, **values)


class TaskCiRun(_Tests):
    """A task that asks for CI. A failure goes to its coder, with the output.

    What a suite that passed changed is left out: the epic's own suite decides before anything gets into main. When main
    has only got a suite since the epic began, the task is tested together with main, and stays as it is."""

    level = Level.TASK

    def _do(self) -> None:
        there = self._shop.desk.ask(lambda core: core.shown(self._work.ticket))
        assert there is not None and there.commit is not None  # it passed check, else it wouldn't be here
        tested, conflicts = self._to_test(there.commit)
        ran = _Ran(False, conflicts) if tested is None else self._suite(tested)
        if ran is None:
            self._stopped()
            return
        given = CiResult(id=f"work-{self._work.id}-ci", **self._who, ok=ran.ok, sha=there.commit, **_said(ran))
        if tested is not None and ran.ok:
            self._passed(given, ran, tested)
        else:
            self._hand_in(lambda core: core.hand_in(given))
            self._say("the whole suite failed, so it goes back to a coder")

    def _to_test(self, commit: str) -> tuple[str | None, str]:
        """What the suite runs on. None: main doesn't fit, and why."""
        shop, main = self._shop, self._shop.worktrees.main()
        if main is None or shop.has_suite(commit) or not shop.has_suite(main):
            return commit, ""
        there = shop.epics.bring_in(self._epic, main, commit)
        if there.commit is None:
            files = ", ".join(map(shown, there.conflicts))
            return None, f"Only main says what the whole suite is, and there is a conflict with main in {files}"
        shop.worktrees.keep(self._epic, there.commit)
        return there.commit, ""


def _said(ran: _Ran) -> dict[str, Any]:
    return {"output": ran.output, "seconds": ran.seconds}
