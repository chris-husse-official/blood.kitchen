"""What plain code does in Release: it merges the epic, there where the project is.

An epic that changes only one repository is merged as a whole. Any other has a task for each repository (T07), and they
are merged one after the other. In between, a wait can look for something outside of the swarm, and whatever comes up is
changed and tested before the next merge.
"""

import hashlib
import re
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from threading import Event, Timer
from typing import Any

from swarm_cafe.chat.chat import Place
from swarm_cafe.connectors.merge_requests import (
    Blocked,
    MergedAs,
    NotYet,
    Refused,
    SignInRefused,
    Unreachable,
)
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import Ask, GateEnded, MergeResult, NotAllowed, RepositoryMerged, WaitOver
from swarm_cafe.core.runs import Work
from swarm_cafe.core.shown import PROJECT_CI, Release, Sending, Task
from swarm_cafe.core.told import Told
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.runner.containers import BuildFailed, ContainersFailed, Job, package_folders
from swarm_cafe.runner.desk import Shop
from swarm_cafe.runner.epic_work import (
    EpicWork,
    hand_in_merge,
    is_other_main,
    latest_main,
    merge_id,
    merged_in,
    not_finished,
    part_id,
    what_landed,
)
from swarm_cafe.runner.service import There
from swarm_cafe.settings import Repository, Wrong
from swarm_cafe.workflow.types import DEV_LEAD, ENGINEERING_MANAGER, OWNER

LOOK_AGAIN = timedelta(minutes=5)  # between two tries of what a wait looks for, and no try takes longer
# What a service says when only somebody with more rights there, or another setting, can change it. Everything else can
# be over by itself: a check that runs again, an approval that is missing, a conversation that is still open
_FOR_GOOD = re.compile(
    r"(merges|merge commits) are not allowed|must not contain merge commits|made through the merge queue"
    r"|not authorized|not accessible by|must have (push|write|admin)|permission|not permitted"
    r"|protected (branch|ref)|GH006|GH013|not allowed to|pre-receive hook declined|deny updating|read.?only|archived",
    re.IGNORECASE,
)
# What is over by itself once the swarm has caught up or a check is done, and what only stands around a reason
_PASSES = re.compile(
    r"(base|head) branch was modified|not mergeable|(not|isn't) up.to.date|(is|are) (in progress|pending|queued)"
    r"|cannot lock ref|stale info|fetch first|non-fast-forward|failed to push some refs"
    r"|Repository rule violations found",
    re.IGNORECASE,
)
# People choose the names of checks, branches and repositories. An apostrophe within a word begins none
_NAMES = re.compile(r""""[^"\n]*"|`[^`\n]*`|(?<!\w)'[^'\n]*'(?!\w)""")


def is_for_good(blocked: Blocked) -> bool:
    """Whether trying again changes nothing until somebody does something there."""
    return blocked.refused and _FOR_GOOD.search(_NAMES.sub("", blocked.why)) is not None


def says_a_requirement(why: str) -> bool:
    """Whether the project can require something there, and not only `main` has moved or a check still runs."""
    lines = [line.strip() for line in re.split(r"\n|; ", _NAMES.sub("", why))]
    return any(line and _PASSES.search(line) is None for line in lines)


def _short(why: str) -> str:
    """Tells this reason from others, in a key."""
    return hashlib.sha256(why.encode()).hexdigest()[:16]


@dataclass(frozen=True)
class _Part:
    """One repository of several, for which there is this task."""

    task: int
    repository: str


# ---- the merge ------------------------------------------------------------------------------------------------------


class ReleaseRun(EpicWork):
    """Merges the epic into main, or one repository of it.

    When the answer is lost, nobody knows whether it's merged. Until somebody does, this work stays open, also over a
    restart, and so nothing cancels the epic.
    """

    called = "the merge into main"

    def __init__(self, shop: Shop, work: Work, stop: Event, *, before: Sending | None = None, part: Task | None = None):
        """`before`: this merge had begun when the swarm ended, so the first question is what became of it. `part`: the
        task for the repository that is merged. Without one, it's all of the epic."""
        super().__init__(shop, work, stop)
        self._before = before
        self._part: _Part | None = None
        if part is not None:
            self._part = _Part(part.id, part.repository or shop.service.repository)
        elif before is not None and "task" in before.payload:
            self._part = _Part(before.payload["task"], before.payload["repository"])

    def _do(self) -> None:
        shop, epic = self._shop, self._epic
        there = None
        if self._before is None:
            begun = self._begun()
            if begun is None:
                return
            there, merge = begun
        else:
            merge = self._before
        asked, where = there is None, shop.service.of(merged_in(shop, merge))

        def ask() -> tuple[str | Blocked | None]:
            """To merge it, but only once: after a lost answer it's asked whether it was done."""
            nonlocal asked
            if asked:
                return (what_landed(shop, merge),)
            asked = True
            with shop.service.moving_main:
                try:
                    said = where.requests.merge(merge.id, epic, merge.payload["commit"], merge.payload["base"])
                    return (said.commit if isinstance(said, MergedAs) else said,)
                except Unreachable, SignInRefused:
                    raise
                except Exception as error:  # which says nothing about main: it can have the epic all the same
                    if where.remote is not None or (landed := what_landed(shop, merge)) is None:
                        raise
                    self._say(f"main has it, although there was an error. {error}")
                    return (landed,)

        answer = self._patiently(ask)
        if answer is None:
            return  # the next start goes on from here
        match answer[0]:
            case None:
                self._waits(f"{where.where} hasn't merged it")
            case Blocked() as blocked:
                assert there is not None  # only a merge says that
                self._blocked(there, merge, blocked)
            case str(landed):
                other = self._patiently(lambda: is_other_main(shop, merge, landed))
                if other is not None:
                    self._merged(landed, merge, other)

    def _repository(self, name: str) -> Repository | None:
        """None: it's the gates in the settings."""
        return next((one for one in self._shop.settings.repositories if one.name == name), None)

    def _main_of(self, name: str) -> str:
        """As people call it."""
        repository = self._repository(name)
        if repository is None:
            return "the settings"
        alone = len(self._shop.settings.repositories) == 1
        return repository.branch if alone else f"{repository.branch} of {name}"

    # ---- what is merged ---------------------------------------------------------------------------------------------

    def _begun(self) -> tuple[Release, Sending] | None:
        """What is merged, and as what, saved before anything else. None: it isn't, and this work has ended.

        What was saved in an earlier try counts."""
        shop, epic, part = self._shop, self._epic, self._part
        there = shop.desk.ask(lambda core: core.release(epic))
        if there is None:
            self._waits("it can't be merged any more")
            return None
        id = merge_id(epic, there.visit) if part is None else part_id(epic, part.task)
        begun = shop.desk.ask(lambda core: core.sending("merge"))
        saved = next((merge.payload for merge in begun if merge.id == id), None)
        if part is not None and saved is None and self._changes_nothing(there, part.repository):
            return None
        # afterwards it would be too late for that
        if wrong := shop.desk.ask(lambda core: core.refusals(self._would_be(core, there))):
            self._waits("; ".join(wrong))
            return None
        if saved is None:
            commit = self._to_land(there)
            what: dict[str, Any] = {"commit": commit, "base": there.base}
            if part is not None:
                what |= {"repository": part.repository, "task": part.task}

            def begin(core: Core) -> Mapping[str, Any] | None:
                if core.release(epic) != there:  # main has moved just now, so nobody would give this merge up later
                    return None
                return core.send(id, "merge", epic, again=True, **what)

            saved = shop.desk.ask(begin)
            if saved is None:
                self._waits("it can't be merged any more")
                return None
        shop.reached("merge begins")
        return there, Sending(id, epic, saved)

    def _would_be(self, core: Core, there: Release) -> MergeResult | RepositoryMerged:
        if self._part is None:
            return self._result("done", ok=True, sha=there.sha, base=there.base)
        where = self._part.repository
        sha = self._shop.worktrees.commit_in(there.sha, where)
        return RepositoryMerged(id=f"work-{self._work.id}-done", ticket=self._epic, repository=where, sha=sha)

    def _changes_nothing(self, there: Release, repository: str) -> bool:
        """Its tasks have taken back what they did there. Then it's merged as it is, and this work has ended."""
        worktrees = self._shop.worktrees
        commit = worktrees.commit_in(there.base, repository)
        if worktrees.commit_in(there.sha, repository) != commit:
            return False
        what: dict[str, Any] = {"ticket": self._epic, "repository": repository, "sha": commit}

        def save(core: Core) -> None:
            core.hand_in(RepositoryMerged(id=f"work-{self._work.id}-done", **what, main=core.main()))

        self._hand_in(save)
        self._say(f"nothing is left to merge in {repository}")
        return True

    def _to_land(self, it: Release) -> str:
        """A service such as GitHub makes the merge commit itself."""
        shop = self._shop
        moved = shop.worktrees.moved(it.base, it.sha)
        name = next(iter(moved), shop.service.repository) if self._part is None else self._part.repository
        if shop.service.of(name).remote is not None:
            return it.sha
        repository = self._repository(name)
        how = "rebase" if repository is None else repository.merge
        return shop.epics.to_land(self._epic, it.sha, it.base, it.title, how, name)

    # ---- what became of it ------------------------------------------------------------------------------------------

    def _blocked(self, there: Release, merge: Sending, blocked: Blocked) -> None:
        shop, epic, why = self._shop, self._epic, blocked.why
        half_way = shop.desk.ask(lambda core: core.merges(epic)).half_way
        if is_for_good(blocked):
            self._ask_you(merge, why)
            return
        if blocked.refused:
            self._is_refused(merge, why)
        if not half_way:
            given = self._result("blocked", ok=False, sha=there.sha, base=there.base, text=why)
            self._hand_in(lambda core: core.hand_in(given))
            self._say(f"not merged, {why}. It goes through CI again")
            return

        shop.desk.ask(lambda core: core.not_sent(merge.id))
        if not blocked.refused:  # what isn't merged yet is tested again with what is there now
            self._patiently(lambda: latest_main(shop))
        self._waits(why)
        self._say(f"not merged, {why}. It's tried again")

    def _is_refused(self, merge: Sending, why: str) -> None:
        """That can be over at once, such as when a check has just begun again. You're told when it isn't."""
        shop, epic, name = self._shop, self._epic, merged_in(self._shop, merge)
        main, reason = self._main_of(name), why.strip().rstrip(".")
        if shop.desk.ask(lambda _: shop.service.refused(epic, why, shop.clock())) < 2:
            return
        where = shop.service.of(name)
        look = "at what it requires" if where.remote is None else "at the pull request, and at what it requires"
        text = (
            f"{where.where} doesn't let this epic into {main}. It says: {reason}.\n\nUntil that is over, no "
            f"other epic is merged either. Look {look} for {main}. The swarm tries it again by itself."
        )
        shop.tell(epic, f"refused-{epic}-{_short(why)}", text)
        if says_a_requirement(why):
            self._let_it_be_learned(name, why)

    def _let_it_be_learned(self, name: str, why: str) -> None:
        """The dev lead hears of each reason once in each repository, whichever epic it was."""
        shop = self._shop
        text = (
            f"{shop.service.of(name).where} refused the merge of this epic into {self._main_of(name)}: "
            f"{why.strip().rstrip('.')}. When that is something that the project always requires and that isn't in its "
            "requirements yet, add it with `swarm require`."
        )
        key = f"refused in {name}: {_short(why)}"
        told = Told(key, text, place=Place(ticket=self._epic), author=ENGINEERING_MANAGER, wakes=DEV_LEAD)
        shop.desk.ask(lambda core: core.chat.tell(told))
        shop.reached("told the dev lead")

    def _ask_you(self, merge: Sending, why: str) -> None:
        """Nothing that the swarm does changes it. Others are merged meanwhile."""
        shop, name = self._shop, merged_in(self._shop, merge)
        where, main = shop.service.of(name), self._main_of(name)
        text = (
            f"{where.where} doesn't let the swarm merge this epic into {main}, and trying again changes nothing. "
            f"{why.strip().rstrip('.')}. Allow it there, and then say that it can go on."
        )
        asks = Ask(id=f"work-{self._work.id}-for-good", **self._who, asked=OWNER, text=text)

        def save(core: Core) -> None:
            core.not_sent(merge.id)
            core.hand_in(asks)

        self._let_it_be_learned(name, why)  # first, since nobody comes back to this once you're asked
        self._hand_in(save)
        self._say(f"not merged, {why}. You're asked about it")

    def _merged(self, landed: str, merge: Sending, other: bool) -> None:
        shop, name = self._shop, merged_in(self._shop, merge)
        shop.reached("main has it")

        def save(core: Core) -> str | None:
            try:
                hand_in_merge(shop, core, merge, landed, other_main=other)
            except NotAllowed as error:  # somebody else has merged it at the same moment, and that is known already
                core.sent(merge.id)
                core.hand_in(not_finished(self._work, "moved_on", str(error)))
                return str(error)
            return None

        said = shop.desk.ask(save)
        shop.reached("merge handed in")
        self._say(f"merged into {self._main_of(name)}" if said is None else f"{self.called} came too late. {said}")

    def _waits(self, why: str) -> None:
        """That's no failed try."""
        self._hand_in(lambda core: core.hand_in(not_finished(self._work, "moved_on", why)))

    def _result(self, what: str, **values: Any) -> MergeResult:
        return MergeResult(id=f"work-{self._work.id}-{what}", **self._who, **values)


# ---- before a merge: what a repository's own CI says about it alone -------------------------------------------------


def again_there(merge: int, commit: str) -> str:
    """Of running the CI of a repository again, since it depends on what was merged before it."""
    return f"again-for-{merge}-{commit}"


def look_at_its_ci(shop: Shop, merge: Task, commit: str, stop: Event) -> None:
    """The CI of this repository has failed on the epic. That was no wonder as long as something that it needs wasn't
    merged. Now it runs again, once, or when a CI agent wants it. When it fails after that, the epic has failed it."""
    where = shop.service.of(merge.repository or shop.service.repository)
    id = again_there(merge.id, commit)

    def wanted(core: Core) -> list[str]:
        wishes = [one.id for one in core.sending("again") if one.payload["commit"] == commit]
        return wishes or ([] if core.saved(id) is not None else [id])

    if ids := shop.desk.ask(wanted):
        again = _run_again(shop, where, commit, stop)
        if again is None:
            return

        def save(core: Core) -> None:
            for one in ids:
                core.send(one, "again", merge.epic, commit=commit)
                core.sent(one)

        shop.desk.ask(save)
        if again:
            shop.reached("its CI runs again")
            shop.say(f"epic {merge.epic}: the CI of {where.name} runs again, now that what it needs is merged")
            return
    log = shop.service.patiently(lambda: where.requests.log(commit), stop)
    if log is None:
        return
    id = f"ci-of-{merge.id}-{uuid.uuid4().hex[:8]}"
    file = shop.home.gates / f"{merge.epic}-project-{id}.log"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(f"{PROJECT_CI} of {where.name} on {commit}\n{log}", encoding="utf-8")
    what: dict[str, Any] = {"gate": PROJECT_CI, "command": PROJECT_CI, "tree": shop.worktrees.content(commit)}
    ended = GateEnded(id=id, ticket=merge.epic, **what, ok=False, waited=0, seconds=0, file=str(file))
    shop.desk.ask(lambda core: core.hand_in(ended))
    shop.say(f"epic {merge.epic}: the CI of {where.name} fails, although all that it needs is merged")


def _run_again(shop: Shop, where: There, commit: str, stop: Event) -> bool | None:
    """Whether it does. None: it was stopped."""
    wait = shop.service.pauses.first

    def again() -> bool:
        where.requests.run_again(commit)
        return True

    while not stop.is_set():
        try:
            return shop.service.patiently(again, stop)
        except NotYet:  # another job of the same run goes on
            stop.wait(wait)
            wait = min(wait * 2, shop.service.pauses.longest)
        except Refused:
            return False
    return None


# ---- between two merges: a wait -------------------------------------------------------------------------------------


def look_whether_its_there(shop: Shop, wait: Task, stop: Event) -> None:
    """Runs the command of a task that waits, in the container of an idle coder. It gets no sign-in, and needs no slot:
    it does nothing but look."""
    assert wait.command is not None
    try:
        version = shop.worktrees.tip(wait.epic)
        gates = shop.gates_at(version)
        checkout = shop.worktrees.reading(version)
        try:
            folder = checkout.folder if gates.beside else checkout.path
            _, variables = package_folders(shop.home.caches, gates.tools)
            job = Job(f"wait-{wait.id}", ("sh", "-c", wait.command), folder, variables, {})
            with shop.crew.for_check(shop.crew.image(gates.tools)) as there:
                code = _in(there.run, job, stop)
        finally:
            shop.worktrees.give_back(checkout)
    except (BuildFailed, ContainersFailed, GitFailed, Wrong, OSError) as error:
        shop.say(f"task {wait.id}: nobody could look whether it's over. {error}")
        return
    shop.reached("it was looked for")
    if code == 0:
        over = WaitOver(id=f"wait-{wait.id}-over", ticket=wait.id)
        try:
            shop.desk.ask(lambda core: core.hand_in(over))
        except NotAllowed as error:  # you have said so just before
            shop.say(f"task {wait.id}: that it's over came too late. {error}")
        else:
            shop.say(f"task {wait.id}: what it waits for is there")


def _in(run: Callable[..., Any], job: Job, stop: Event) -> int | None:
    """Its exit code. None: it was stopped, or it took too long."""
    late = Event()
    timer = Timer(LOOK_AGAIN.total_seconds(), late.set)
    timer.daemon = True
    timer.start()
    running = run(job, partial(_nothing))
    try:
        while (code := running.wait(0.1)) is None and not stop.is_set() and not late.is_set():
            pass
        return code
    finally:
        timer.cancel()
        running.kill()


def _nothing(line: str) -> None:
    pass
