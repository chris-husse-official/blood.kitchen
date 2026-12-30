"""What plain code does for an epic, each in a thread of its own like a merge: making its branch, and bringing in main.

What it does in CI and Release is in ci.py. Every try begins again. What was already done is found in the repository.
"""

import uuid
from collections.abc import Callable
from functools import partial
from threading import Event
from typing import Any, Literal

from swarm_cafe.connectors.merge_requests import Refused, Unreachable
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import (
    FailedTry,
    Interrupted,
    MainBroughtIn,
    MainMoved,
    MergeResult,
    NotAllowed,
    RepositoryMerged,
)
from swarm_cafe.core.runs import Work
from swarm_cafe.core.shown import Sending
from swarm_cafe.repo.central import matches, shown
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.runner.desk import Shop, output
from swarm_cafe.runner.gates import BROKE, STOPPED
from swarm_cafe.workflow.types import SWARM, Level


class GateBroke(Exception):
    """A gate has no result, which says nothing about the epic."""


def not_finished(work: Work, reason: Literal["stopped", "crashed", "moved_on"], text: str) -> Interrupted:
    """The end of work without a result. It's no try."""
    who: dict[str, Any] = {"ticket": work.ticket, "role": work.role, "employee": work.employee, "work": work.id}
    return Interrupted(id=f"work-{work.id}-{reason}", **who, reason=reason, text=text)


def merge_id(epic: int, visit: int) -> str:
    """Of the merge itself, which is the same one however often it's tried in a visit of Release."""
    return f"epic-{epic}-visit-{visit}-merge"


def part_id(epic: int, task: int) -> str:
    """Of the merge of one repository, for which there is this task. It can be tried in several visits of Release."""
    return f"epic-{epic}-merge-task-{task}"


def merged_in(shop: Shop, merge: Sending) -> str:
    """The repository that it's merged into, which is the only one that it changes."""
    if (repository := merge.payload.get("repository")) is not None:
        return repository
    moved = shop.worktrees.moved(merge.payload["base"], merge.payload["commit"])
    return next(iter(moved), shop.service.repository)


def hand_in_merge(shop: Shop, core: Core, merge: Sending, landed: str, *, other_main: bool = False) -> None:
    """Main has it. The epic may have moved on since it was saved, and may know it already.

    `landed`: what main became in its repository. `other_main`: with something else in it that wasn't tested.
    """
    where, id = merged_in(shop, merge), f"{merge.id}-done"
    if merge.payload.get("repository") is not None:
        if not core.is_known(id):
            # what else has moved in main is only known once that is handed in
            main = shop.worktrees.main_with(where, landed, core.main())
            it: dict[str, Any] = {"repository": where, "sha": landed, "main": main, "other_main": other_main}
            core.hand_in(RepositoryMerged(id=id, ticket=merge.ticket, **it))
        core.sent(merge.id)
        return
    release = core.release(merge.ticket)
    if release is not None and merge.id == merge_id(merge.ticket, release.visit):
        who: dict[str, Any] = {"id": id, "ticket": merge.ticket, "role": SWARM}
        main = shop.worktrees.main_with(where, landed, merge.payload["base"])
        given = MergeResult(**who, ok=True, sha=release.sha, base=release.base, main=main, other_main=other_main)
        core.hand_in(given)
    core.sent(merge.id)


def what_landed(shop: Shop, merge: Sending, main: str | None = None) -> str | None:
    """What main became in the repository of this merge, for the time after a crash or a lost answer. None: the remote
    doesn't have it.

    `main`: when it was fetched just now."""
    service, commit, where = shop.service, merge.payload["commit"], merged_in(shop, merge)
    requests = service.of(where).requests
    if service.of(where).remote is not None:
        there = requests.landed(merge.ticket)
        return None if there is None else there.commit
    try:
        there = shop.worktrees.has_landed(main or shop.epics.main(), commit, where)
    except GitFailed as failed:  # nobody can tell yet
        raise _not_known(
            shop, merge, "whether it's merged isn't known yet", f"main can't be fetched: {failed}"
        ) from None
    service.is_over(merge.id)
    if not there:
        return None
    try:
        requests.merged(merge.id, merge.ticket, commit)
    except Exception as error:  # main counts, whatever its merge request says
        shop.say(f"epic {merge.ticket}: its merge request doesn't say that it's merged. {error}")
    return shop.worktrees.commit_in(commit, where)


def is_other_main(shop: Shop, merge: Sending, landed: str) -> bool:
    """Whether main has something else in it than what was tested, now that this repository is merged."""
    service, where = shop.service, merged_in(shop, merge)
    remote, central = service.of(where).remote, shop.worktrees.each[where].central
    if remote is None:  # it's the commit that was pushed
        return False
    try:
        remote.fetch(landed)
        other = central.tree(landed) != central.tree(shop.worktrees.commit_in(merge.payload["commit"], where))
    except GitFailed as failed:  # it's merged all the same, so this can only wait
        why = f"what was merged can't be fetched: {failed}"
        raise _not_known(shop, merge, "it's merged, but it isn't done yet", why) from None
    service.is_over(merge.id)
    return other


def _not_known(shop: Shop, merge: Sending, what: str, why: str) -> Unreachable:
    """It's said once, however often it's tried again."""
    if shop.service.is_new(merge.id):
        shop.say(f"epic {merge.ticket}: {what}, since {why}. It's tried again")
    return Unreachable(why)


def _hand_in_what_is_merged(shop: Shop, main: str) -> None:
    """`main`: as it was fetched just now."""
    for merge in shop.desk.ask(lambda core: core.sending("merge")):
        if (landed := what_landed(shop, merge, main)) is not None:
            hand_in = partial(hand_in_merge, shop, merge=merge, landed=landed)
            other = is_other_main(shop, merge, landed)
            shop.desk.ask(lambda core, hand_in=hand_in, other=other: hand_in(core, other_main=other))


def latest_main(shop: Shop) -> str:
    """Fetches it, and tells the core when it has moved, also by a commit of yours.

    A merge that was killed right after it was done is told first. Otherwise its epic would be tested again on itself.
    """
    with shop.service.moving_main:
        return _latest_main(shop)


def _latest_main(shop: Shop) -> str:
    while True:
        known = shop.desk.ask(lambda core: core.main())
        now = shop.epics.main()
        _hand_in_what_is_merged(shop, now)

        def still_right(core: Core, known: str | None = known, now: str = now) -> bool:
            if core.main() != known:  # an epic was merged meanwhile, so what was fetched can be older
                return False
            if now != known:
                core.hand_in(MainMoved(id=f"main-{uuid.uuid4()}", sha=now))
            return True

        if shop.desk.ask(still_right):
            return now


class EpicWork:
    """`work` was taken for the swarm. It ends with a result, a failed try, or nothing when it was stopped."""

    called: str  # for you
    level = Level.EPIC

    def __init__(self, shop: Shop, work: Work, stop: Event):
        self._shop = shop
        self._work = work
        self._epic = work.ticket
        self._stop = stop
        self._who: dict[str, Any] = {"ticket": work.ticket, "role": SWARM, "employee": work.employee, "work": work.id}

    def run(self) -> None:
        try:
            self._do()
        except (GitFailed, GateBroke, Refused, OSError) as error:
            self._failed(str(error))
        except Exception as error:
            self._failed(f"swarm.cafe has a bug: {type(error).__name__}: {error}")
            raise

    def _do(self) -> None:
        raise NotImplementedError

    def _patiently[T](self, call: Callable[[], T]) -> T | None:
        """Repeats it while the service can't be reached, which is no failed try. None: it was stopped."""
        return self._shop.service.patiently(call, self._stop)

    def _stopped(self) -> None:
        self._hand_in(lambda core: core.hand_in(not_finished(self._work, "stopped", "the swarm was stopped")))

    def _failed(self, why: str) -> None:
        """It says nothing about the epic, so it's tried again."""
        given = FailedTry(id=f"work-{self._work.id}-failed", **self._who, text=why)
        self._hand_in(lambda core: core.hand_in(given))
        self._say(f"{self.called} failed, {why}")

    def _hand_in(self, save: Callable[[Core], object]) -> None:
        try:
            self._shop.desk.ask(save)
        except NotAllowed as error:  # it was cancelled at the same moment
            self._say(f"{self.called} came too late. {error}")

    def _say(self, what: str) -> None:
        self._shop.say(f"{self.level} {self._work.ticket}: {what}")


class WithGates(EpicWork):
    def __init__(self, shop: Shop, work: Work, stop: Event, order: tuple[int, int, int]):
        """`order`: of its gates, for a slot."""
        super().__init__(shop, work, stop)
        self._order = order

    def _check(self, commit: str, tree: str) -> str | None:
        """What it said when it failed, or why its pass doesn't count."""
        shop, epic = self._shop, self._epic

        checkout = partial(shop.worktrees.check_out, epic, commit)
        now_there = partial(shop.worktrees.tree, epic)
        result = shop.check(epic, tree, checkout, now_there, order=self._order, stop=self._stop)
        if result is None or result.why == STOPPED:
            return None
        if result.why == BROKE:
            raise GateBroke(f"check couldn't run to its end. {output(result)}")
        if not result.ok:
            return output(result)
        now = now_there()
        if now == tree:
            return None
        files = ", ".join(shop.worktrees.changed(tree, now))
        return f"These files changed while check ran, so its pass doesn't count: {files}"


class Begin(EpicWork):
    """The epic's branch on the latest main, and a worktree. The product manager starts the epic there afterwards."""

    called = "making its branch"

    def __init__(self, shop: Shop, work: Work, stop: Event, begun: Callable[[int], None]):
        super().__init__(shop, work, stop)
        self._begun = begun

    def _do(self) -> None:
        if self._patiently(lambda: self._shop.epics.begin(self._epic)) is None:
            self._stopped()
            return
        self._shop.reached("epic begun")

        def over(core: Core) -> None:
            core.hand_in(not_finished(self._work, "moved_on", "the branch is there, and the product manager goes on"))
            self._begun(self._epic)

        self._hand_in(over)


class BringIn(WithGates):
    """The latest main in the finished epic. The branch also moves when check fails, so that a coder has that."""

    called = "bringing in main"

    def _do(self) -> None:
        shop, epic = self._shop, self._epic
        while not self._stop.is_set():
            base = self._patiently(lambda: latest_main(shop))
            if base is None:
                break
            there = shop.epics.bring_in(epic, base)
            if there.commit is None:
                files = ", ".join(map(shown, there.conflicts))
                self._main_in(
                    ok=False,
                    base=base,
                    conflicts=tuple(map(shown, there.conflicts)),
                    protected=tuple(shown(name) for name in there.conflicts if matches(name, shop.settings.protected)),
                    text=f"There is a conflict with main in {files}",
                )
                self._say(f"main doesn't fit in {files}")
                return
            assert there.tree is not None
            shop.reached("main computed")
            failed = self._check(there.commit, there.tree)
            if self._stop.is_set():
                break
            shop.reached("main checked")
            if not shop.worktrees.advance(epic, there.onto, there.commit, replayed=there.replayed):
                continue
            shop.reached("main is in")
            self._main_in(ok=True, base=base, sha=there.commit, check_failed=failed)
            self._say(f"main is in{'' if failed is None else ', but check fails with it'}")
            return
        self._stopped()

    def _main_in(self, **values: Any) -> None:
        given = MainBroughtIn(id=f"work-{self._work.id}-main", **self._who, **values)
        self._hand_in(lambda core: core.hand_in(given))
