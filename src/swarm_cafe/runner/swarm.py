"""The loop: it starts what the scheduler says, such as agents, tests and merges, and stops what isn't wanted.

Its thread is the only one that uses the core. A run and a merge have a thread each, and ask it over the `Desk`.
"""

import os
import threading
import uuid
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

from swarm_cafe import letters
from swarm_cafe.chat.chat import Place, Post, React, RunFacts, Seen, SessionWait
from swarm_cafe.chat.team import GENERAL
from swarm_cafe.connectors.merge_requests import (
    Approvals,
    ChangesRequested,
    Comment,
    Interfered,
    Merged,
    News,
    Refused,
    SignInRefused,
    Unreachable,
    Withdrawn,
)
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import (
    ConflictSolved,
    FailedTry,
    FolderSeen,
    Input,
    LlmAnswer,
    MergeResult,
    MrApprovals,
    MrChangesRequested,
    MrComment,
    MrInterfered,
    MrMergedByHand,
    MrReviewWithdrawn,
    NotAllowed,
    ProviderReady,
    RoomForEpic,
    RunStarted,
    TakeWork,
)
from swarm_cafe.core.runs import ProviderWait, Run, Work
from swarm_cafe.core.shown import PROJECT_CI, InTheWay, Sending, Task
from swarm_cafe.core.steps import THEIRS, these_commits
from swarm_cafe.core.told import OUTAGES, OVER, Told
from swarm_cafe.core.waiting import LlmQuestion
from swarm_cafe.home import Home, remove_folder
from swarm_cafe.providers import Provider, Trouble
from swarm_cafe.repo.epics import Epics
from swarm_cafe.repo.folder import State as Other
from swarm_cafe.repo.git import GitFailed, LedAway
from swarm_cafe.repo.worktrees import Checkout, Worktrees
from swarm_cafe.runner import decide as decisions
from swarm_cafe.runner import record, wake
from swarm_cafe.runner.agent import (
    MOVED_ON,
    AgentRun,
    ChatRun,
    Ending,
    because_of,
    ended,
    ended_without_work,
)
from swarm_cafe.runner.ask_model import ask_model
from swarm_cafe.runner.ci import CiRun, ReleaseRun, RemoteRelease, TaskCiRun, has_passed, is_pushed, open_id
from swarm_cafe.runner.commands import listed
from swarm_cafe.runner.containers import Containers, ContainersFailed
from swarm_cafe.runner.crew import Crew
from swarm_cafe.runner.desk import Desk, Shop, output
from swarm_cafe.runner.epic_work import Begin, BringIn, EpicWork, hand_in_merge, not_finished
from swarm_cafe.runner.gates import BROKE, STOPPED, VERIFY, Gates
from swarm_cafe.runner.interference import deal_with
from swarm_cafe.runner.machine import environment, of_namespace
from swarm_cafe.runner.project_ci import EpicThere, TaskThere
from swarm_cafe.runner.roles import IN_CI, WITHOUT_WORKTREE, Kind, in_chat, kind_of, part
from swarm_cafe.runner.roles.coder import HANDED_IN, handed_in
from swarm_cafe.runner.roles.product_manager import SOLVED, found_again
from swarm_cafe.runner.roles.shared import keep_reviewed
from swarm_cafe.runner.service import Kind as OutageKind
from swarm_cafe.runner.service import OnGitHub, Outage, service_for
from swarm_cafe.scheduler.plan import Busy, Group, Person, Snapshot, Wait, decide, order
from swarm_cafe.settings import Settings
from swarm_cafe.workflow.types import CI_AGENT, CODER, ENGINEERING_MANAGER, PRODUCT_MANAGER, SWARM, Level, State

WAIT = 0.2  # seconds that the loop waits for something to happen while anything runs
IDLE = 1.0  # and while nothing does
LOOK_AGAIN = timedelta(seconds=30)  # at the project's folder, while something is in the way there
SWARM_STOPPED = Ending("interrupted", "the swarm was stopped", "stopped")
STOPPED_DECIDING = Ending("interrupted", "it was stopped, or something newer was said")
SHORT = 200  # characters of a model's answer that couldn't be read
CRASHED = Ending("interrupted", "the swarm ended unexpectedly", "crashed")
HELD_UP = "Until they are gone, no new epic starts and none is merged. The swarm looks again by itself."
UNUSABLE = (
    "Make sure that the folder is there, and that {} isn't checked out in another worktree of it. Until it works, no "
    "new epic starts and none is merged. The swarm looks again by itself."
)
CI = -1  # the worktree of CI, for the scheduler
AWAY = timedelta(minutes=10)  # so long, a service can be away before you're told
WAKE = "wake"  # the key of what waits when a model has to say who wakes up
NAMES: dict[Kind, str] = {
    "start": "epic",
    "ci": "epic in CI",
    "wake": "wake-up call",
    "session": "answer in the chat",
}  # of what waits, where the kind isn't a word for you
_OUTAGES: dict[OutageKind, str] = {"away": OUTAGES[0], "sign-in": OUTAGES[1]}  # how the key of what you're told begins
GROUPS: dict[Kind, Group] = {
    "decision": Group.MODEL,
    "wake": Group.MODEL,
    "session": Group.REVIEW,  # or the first one of all, when a message of yours started it
    "task": Group.NEW,  # or returned
    "review": Group.REVIEW,
    "question": Group.REVIEW,  # work that was begun waits for the answer
    "conflict": Group.RETURNED,
    "main": Group.CI,
    "suite": Group.CI,
    "project_ci": Group.CI,
    "draft": Group.CI,
    "ci": Group.CI,
    "release": Group.CI,
    "plan": Group.PLAN,
    "start": Group.START,
}


@dataclass
class _Active:
    """What is going on now."""

    wait: Wait  # what it was before it started
    thread: threading.Thread
    stop: threading.Event  # of what the swarm does itself
    run: AgentRun | ChatRun | None = None
    work: int | None = None
    question: int | None = None  # that a model decides
    base: str | None = None  # the main that an epic is tested with in the project's CI
    draft: bool = False  # a task is there as a draft, or will be


class Swarm:
    def __init__(
        self,
        core: Core,
        settings: Settings,
        home: Home,
        worktrees: Worktrees,
        containers: Containers,
        providers: Mapping[str, Provider],
        clock: Callable[[], datetime],
        say: Callable[[str], None],
        *,
        only_coders: bool = False,
        github: OnGitHub | None = None,
    ):
        """`github`: for a project there, and its worktrees were made with it.

        `only_coders`: only tasks and their merges are started, and somebody else plays all others.

        Then the project's folder isn't looked at either, and the branches of epics stay.
        """
        self._core = core
        self._settings = settings
        self._home = home
        self._worktrees = worktrees
        self._containers = containers
        self._crew = Crew(containers, home, settings)
        self._providers = providers
        self._clock = clock
        self._say = say
        self._desk = Desk(core)
        self._epics = Epics(worktrees)
        self._service = service_for(settings, home, worktrees, github, lambda point: self.reached(point), clock)
        self._folder = self._service.folder
        self._looked: datetime | None = None  # when it did that last
        self._put_off = False  # the folder was busy, so the next turn has to look
        self._coming: tuple[str, str] | None = None  # what main would become from what, when something was in the way
        self._half_merged: Work | None = None  # that of a merge which has begun, and stopped half way in the folder
        self._heard = core.read_until(self._service.name)  # the number of the last news from there
        self._machine = of_namespace(home, environment(os.environ, providers))
        self._shop = Shop(
            desk=self._desk,
            settings=settings,
            home=home,
            worktrees=worktrees,
            epics=self._epics,
            crew=self._crew,
            machine=self._machine,
            gates=Gates(self._crew, self._machine, home, settings, clock),
            service=self._service,
            clock=clock,
            say=say,
            reached=lambda point: self.reached(point),
        )
        self._only_coders = only_coders
        self._active: dict[str, _Active] = {}  # by the key of what waited
        self._kinds: dict[str, Kind] = {}  # of what waits, by its key. A merge has none
        self._begun: set[int] = set()  # epics on the latest main, which the product manager can start now
        self._left: set[int] = set()  # tickets that can have branches
        self._said: dict[str, str] = {}  # the last line about each provider that can't be used
        self._waited: dict[str, ProviderWait] = {}  # what was told in the chat about each of them
        self._questions: dict[str, LlmQuestion] = {}  # that wait for a model, by their keys
        self._sessions: dict[str, SessionWait] = {}  # that could start, by their keys
        self._told: set[str] = set()  # what you were told since the start
        self._told_until = -1  # the last event that this was about
        self._outages: dict[OutageKind, str | None] = {}  # the key of each that you were told, unless it's over
        self._trouble: str | None = None  # the last line about why no news comes
        self._drafts_left: set[int] = set()  # tasks whose draft couldn't be ended. The next start tries it again
        self._theirs: set[int] = set()  # tickets for which somebody else's commits have to be dealt with first
        self._replies_left: set[str] = set()  # what couldn't be said on a merge request. So does it

    def reached(self, point: str) -> None:
        """Does nothing. Tests stop the swarm here."""

    # ---- the start --------------------------------------------------------------------------------------------------

    def recover(self) -> None:
        """Ends what a killed swarm left behind. Before anything else."""
        self._told = {one.key for one in self._core.told() if one.said}
        self._containers.clean()
        self._machine.clean()
        for left in (self._home.agents, self._home.sockets):
            try:
                if left.exists():
                    remove_folder(left)
            except OSError as error:  # the next containers have other folders, or empty ones
                self._say(f"what is left in {left} couldn't be removed. {error}")
        self._fetch_main()
        for provider, wait in self._core.providers_waiting().items():
            if wait.reason == "sign_in":
                self._core.hand_in(ProviderReady(id=f"ready-{uuid.uuid4()}", provider=provider))
        for run in self._core.open_runs():
            self._end_run_of_before(run)
        merges = {merge.ticket: merge for merge in self._core.sending("merge")} if self._service.remote else {}
        unknown = list[tuple[Work, Sending]]()
        for work in self._core.open_work():  # it has no run
            if work.ticket in merges:
                unknown.append((work, merges[work.ticket]))
            elif self._only_coders or not self._is_half_done(work):
                self._core.hand_in(not_finished(work, "crashed", CRASHED.why))
            else:
                self._half_merged = work
        if not self._only_coders:
            self._look(starting=True)  # which finishes an interrupted update of the folder, so main is what it became
            if self._service.remote is None:
                self._finish_merges()
        self._core.run_until_quiet()  # a merge can be handed in without its task being Done yet
        for ticket in self._worktrees.tasks():
            task = self._core.task(ticket)
            if task is not None and task.state == State.DONE:
                self._worktrees.drop_task(ticket)
            else:
                self._left.add(ticket)
        self._left |= set(self._epics.known())
        for work, merge in unknown:
            self._ask_what_became_of(work, merge)
        self._service.start()

    def _fetch_main(self) -> None:
        """While a service is away, the swarm starts with the one that it has."""
        try:
            self._worktrees.sync()
        except (Unreachable, SignInRefused) as error:
            if self._epics.last_main() is None:
                raise type(error)(f"the first start needs the project's service, to get the code. {error}") from None
            self._say(f"{error}. The swarm starts with the {self._settings.main_branch} that it has")

    def _ask_what_became_of(self, work: Work, merge: Sending) -> None:
        """A service can have merged it before the swarm ended. Until it says so, the work is open."""
        there = self._core.place(work.ticket)
        assert there is not None
        stop, wait = (
            threading.Event(),
            Wait(f"ticket-{work.ticket}", Group.CI, SWARM, 0, work.ticket, there.epic, None, None),
        )
        does = RemoteRelease(self._shop, work, stop, before=merge)
        thread = self._thread(wait, f"epic {work.ticket}", does.run)
        self._active[wait.key] = _Active(wait, thread, stop, work=work.id)
        thread.start()

    def _finish_merges(self, main: str | None = None) -> None:
        """Main in the folder can have an epic already, and nobody has handed that in. Before anything moves: if the
        epic is being cancelled, it would go back to CI otherwise, as if no merge had begun.

        `main`: when it was fetched just now.
        """
        merges = self._core.sending("merge")
        if not merges:
            return
        main = main or self._epics.main()
        for merge in merges:
            commit = merge.payload["commit"]
            if self._worktrees.central.has(main, commit):
                self._service.requests.merged(merge.id, merge.ticket, commit)
                hand_in_merge(self._core, merge)
                self._say(f"epic {merge.ticket}: merged into {self._settings.main_branch}")

    def _end_run_of_before(self, run: Run) -> None:
        """What it had finished is handed in. Only what a coder had begun is kept."""
        if run.chat == "call":
            self._write_the_end(Path(run.file), CRASHED)
            self._core.chat.end_call(run.id, ended_without_work(run.id, None, CRASHED), None)
            return
        if run.chat == "session":
            self._write_the_end(Path(run.file), CRASHED)
            self._core.chat.end_session(run.id, ended_without_work(run.id, None, CRASHED))
            return
        if run.work is None or run.ticket is None:
            self._write_the_end(Path(run.file), CRASHED)
            self._core.hand_in(ended_without_work(run.id, run.ticket, CRASHED))
            return
        place = self._core.place(run.ticket)
        assert place is not None
        work, file = Work(run.work, run.ticket, run.role, run.employee), Path(run.file)
        if run.role == CODER and place.level == Level.TASK:
            ending = self._end_coder(place.epic, work, file)
        else:
            ending = self._end_other(place.epic, work, file)
        self._write_the_end(file, ending)
        self._core.hand_in(ended(run.id, work, ending))

    def _write_the_end(self, file: Path, ending: Ending) -> None:
        there = record.Record(file)
        there.say("ended", self._clock(), how=ending.how, why=ending.why)
        there.close()

    def _end_coder(self, epic: int, work: Work, file: Path) -> Ending:
        """Also when it was only asked something: then there is nothing to save."""
        sha, said = self._worktrees.committed(work.ticket, work.id), record.last(file, "hand-in")
        if sha is not None and said is not None:
            self._core.hand_in(handed_in(work, sha, self._worktrees.branch(work.ticket), said))
            return HANDED_IN
        try:
            self._worktrees.save_unfinished(epic, work.ticket, work.id, work.employee, CRASHED.why)
        except LedAway as error:  # there is nothing of it to save, and the other epics go on
            self._say(f"epic {epic}: what was unfinished couldn't be saved. {error}")
        return CRASHED

    def _end_other(self, epic: int, work: Work, file: Path) -> Ending:
        ending = CRASHED
        if work.role == PRODUCT_MANAGER:
            found = found_again(self._worktrees, epic, work, file)
            if found is not None:
                try:
                    self._core.hand_in(found)
                except NotAllowed as error:
                    self._say(f"epic {epic}: what was changed in protected files came too late. {error}")
                else:
                    ending = SOLVED if isinstance(found, ConflictSolved) else CRASHED
        shown = self._core.shown(work.ticket)
        assert shown is not None
        keep_reviewed(self._worktrees, shown, work.role)
        if work.role != CI_AGENT:
            try:
                self._worktrees.put_back(epic)
            except LedAway as error:
                self._say(f"epic {epic}: its worktree couldn't be put in order. {error}")
        elif saved := self._core.saved(open_id(epic, self._core.visit(epic))):
            # what the swarm committed for it stays, and the next one begins there
            self._worktrees.put_branch_back(epic, saved["commit"], work.id)
        return ending

    # ---- the loop ---------------------------------------------------------------------------------------------------

    def run(self, stop: threading.Event) -> None:
        """Until `stop` is set. Then it stops everything, and returns when that is saved."""
        try:
            while not stop.is_set():
                if not self.tick():
                    stop.wait(IDLE)
        finally:
            self.stop()

    def tick(self) -> bool:
        """Starts what can start. False: nothing runs, and nothing can."""
        self._desk.work_off(WAIT if self._active else 0)
        self._take_in_letters()
        self._listen()  # before anything moves, since a change that somebody asks for comes before the merge
        self._core.run_until_quiet()
        self._stop_what_moved_on()
        self._clear_away_what_is_over()
        self._deal_with_theirs()
        self._start()
        self._end_drafts()
        self._reply_there()
        self._tell_you()
        self._tell_about_the_service()
        return bool(self._active)

    def stop(self) -> None:
        """Ends everything that runs, and returns when it's saved and no container is left."""
        for active in self._active.values():
            active.stop.set()
            if active.run is not None:
                active.run.stop(SWARM_STOPPED)
        threads = [active.thread for active in self._active.values()]
        while self._active:
            self._desk.work_off(WAIT)
        for thread in threads:
            thread.join()
        self._crew.stop()
        self._service.stop()

    def _stop_what_moved_on(self) -> None:
        for active in self._active.values():
            if active.base is not None and active.base != self._core.main():
                active.stop.set()
            if active.question is not None and active.question not in {one.id for one in self._core.questions()}:
                active.stop.set()  # something newer was said, for example
            if active.work is None or active.run is not None and active.run.decided:
                continue
            work = self._core.work(active.wait.ticket)
            if work is None or work.id != active.work:
                active.stop.set()
                if active.run is not None:
                    active.run.stop(MOVED_ON)

    def _clear_away_what_is_over(self) -> None:
        """The branches of what was cancelled, and what a finished epic leaves. A merged task does that itself."""
        used = {active.wait.worktree for active in self._active.values()}
        for ticket in sorted(self._left):
            if f"ticket-{ticket}" in self._active or ticket in used or not self._core.is_final(ticket):
                continue
            self._left.discard(ticket)
            there = self._core.place(ticket)
            assert there is not None
            try:
                if there.level == Level.TASK:
                    if there.state == State.CANCELLED:
                        self._worktrees.drop_task(ticket)
                elif self._only_coders:
                    self._worktrees.release(ticket)
                elif self._service.remote is not None:
                    self._leave(ticket, merged=there.state == State.DONE)
                else:
                    self._epics.end(ticket)
            except (GitFailed, OSError) as error:
                self._not_cleared_away(f"{there.level} {ticket}", error)

    def _not_cleared_away(self, what: str, error: Exception) -> None:
        why = "what it leaves in the repository couldn't be removed. The next start tries it again"
        self._say(f"{what}: it's over, but {why}. {error}")

    def _leave(self, epic: int, *, merged: bool) -> None:
        """Closes its merge request, and removes its branch there and then here. While the service is away, it waits."""
        stop, wait = threading.Event(), Wait(f"ticket-{epic}", Group.CI, SWARM, 0, epic, epic, None, None)

        def leave() -> None:
            try:
                ours = self._service.patiently(lambda: self._service.leave(epic, merged=merged), stop)
                if ours is None:
                    return  # it was stopped, and the next start does it
                if not ours:
                    self._say(f"epic {epic}: its branch has commits of somebody else, so it stays on the service")
                self._epics.end(epic)
            except (GitFailed, Refused, OSError) as error:
                self._not_cleared_away(f"epic {epic}", error)

        thread = self._thread(wait, f"epic {epic}", leave)
        self._active[wait.key] = _Active(wait, thread, stop)
        thread.start()

    def _end_drafts(self) -> None:
        """Once the project's CI isn't needed for a task any more, whatever has become of it, also before a crash."""
        if self._only_coders or self._service.remote is None:
            return
        for task in self._service.requests.drafts():
            key, now = f"draft-{task}", self._active.get(f"ticket-{task}")
            needed = self._kinds.get(f"ticket-{task}") == "draft" or now is not None and now.draft
            # what somebody else did to it is only settled with your answer
            needed = needed or task in self._theirs or self._core.blocked_by(task) == "interfered"
            if not needed and key not in self._active and task not in self._drafts_left:
                self._end_draft(key, task)

    def _end_draft(self, key: str, task: int) -> None:
        """While the service is away, it waits. The task can go on meanwhile."""
        stop, wait = threading.Event(), Wait(key, Group.CI, SWARM, 0, task, None, None, None, counts=False)

        def end() -> None:
            try:
                self._service.patiently(lambda: self._service.requests.end_draft(task), stop)
            except Refused as refused:
                self._drafts_left.add(task)
                self._say(f"task {task}: its draft couldn't be closed. The next start tries it again. {refused}")

        self._active[key] = _Active(wait, self._thread(wait, f"task {task}", end), stop)
        self._active[key].thread.start()

    def _deal_with_theirs(self) -> None:
        """Imports or drops the commits of somebody else, as you've said. Nothing else happens to the ticket before."""
        self._theirs = set()
        if self._only_coders:
            return
        for one in self._core.sending(THEIRS):
            self._theirs.add(one.ticket)
            key = f"theirs-{one.ticket}"
            if key in self._active:  # one after the other, in their order
                continue
            stop, wait = threading.Event(), Wait(key, Group.CI, SWARM, 0, one.ticket, None, None, None, counts=False)
            thread = self._thread(wait, f"ticket {one.ticket}", partial(deal_with, self._shop, one, stop))
            self._active[key] = _Active(wait, thread, stop)
            thread.start()

    def _reply_there(self) -> None:
        """Says on the merge requests what is meant for them. While the service is away, it waits."""
        if self._only_coders:
            return
        for one in self._core.sending("reply"):
            key = f"replies-{one.ticket}"
            if key not in self._active and one.id not in self._replies_left:  # one after the other, in their order
                self._reply(key, one)

    def _reply(self, key: str, one: Sending) -> None:
        stop, wait = threading.Event(), Wait(key, Group.CI, SWARM, 0, one.ticket, None, None, None, counts=False)
        requests, there = self._service.requests, one.payload

        def say() -> bool:
            requests.reply(one.id, one.ticket, there["to"], there["text"])
            return True

        def reply() -> None:
            try:
                if self._service.patiently(say, stop) is None:
                    return  # it was stopped, and the next start does it
            except Refused as refused:
                self._replies_left.add(one.id)
                what = "an answer couldn't be written on its merge request. The next start tries it again"
                self._say(f"epic {one.ticket}: {what}. {refused}")
                return
            self.reached("reply sent")
            self._desk.ask(lambda core: core.sent(one.id))

        self._active[key] = _Active(wait, self._thread(wait, f"epic {one.ticket}", reply), stop)
        self._active[key].thread.start()

    def _take_in_letters(self) -> None:
        """What you wrote with a command. One that is there twice after a crash is known already."""
        if self._only_coders:
            return
        for letter in letters.read(self._home.chat):
            given = letters.unpacked(letter)
            try:
                self._core.chat.hand_in(given)
            except NotAllowed as error:  # such as a channel that isn't in the settings since this start
                self._say(_not_taken(given, error))
            self.reached("letter saved")
            letter.file.unlink()

    def _listen(self) -> None:
        """What is new on the merge requests since the last news that was dealt with, also before a restart."""
        for news in self._service.requests.listen(self._heard):
            try:
                self._core.take_news(self._service.name, news.number, self._given(news))
            except NotAllowed as error:  # such as an approval of an epic that has gone back meanwhile
                there = self._core.place(news.epic)
                level = "ticket" if there is None else there.level
                self._say(f"{level} {news.epic}: what came from its merge request doesn't count now. {error}")
            self._tell_about_a_draft(news)
            self._heard = news.number
            self.reached("news saved")

    def _tell_about_a_draft(self, news: News) -> None:
        """What nobody asks you about, since the task isn't in CI any more or it can't be undone."""
        task, what = self._core.task(news.epic), news.what
        if task is None:
            return
        name = f"the draft pull request of task {task.id}"
        if isinstance(what, Merged) and what.by is not None:
            self._merged_draft(task)
            text = (
                f"{what.by} merged {name}, which was only there for its CI. So what it has is in main without an epic."
            )
        elif isinstance(what, Interfered) and what.what == "commits" and self._core.counts_as(task.id) != State.CI:
            branch = f"{self._settings.branch_prefix}ci-{task.id}"
            text = (
                f"{what.by} pushed {these_commits(f'to {name}', what.commits)} The task doesn't need that one any "
                f"more, so they aren't part of it. They stay on the branch {branch}, and nobody removes them."
            )
        else:
            return
        told = Told(f"draft-{news.number}", text, place=Place(ticket=task.id), author=ENGINEERING_MANAGER)
        self._core.chat.tell(told)
        if told.key not in self._told:
            self._told.add(told.key)
            self._say(f"for you: {text}")

    def _merged_draft(self, task: Task) -> None:
        """Nobody looks at its checks any more, so the suite runs on this machine if the task still needs it."""
        there, active = self._core.shown(task.id), self._active.get(f"ticket-{task.id}")
        if there is not None and there.commit is not None:
            self._service.only_here.add(there.commit)
        if active is not None and active.draft:
            active.stop.set()

    def _given(self, news: News) -> Input | None:
        """What the core gets of it."""
        there: dict[str, Any] = {"id": f"{self._service.name}-news-{news.number}", "ticket": news.epic}
        match news.what:
            case Comment(author, text, lines):
                return MrComment(**there, author=author, text=f"{lines}: {text}" if lines else text, news=news.number)
            case ChangesRequested(author, text):
                return MrChangesRequested(**there, author=author, text=text, news=news.number)
            case Withdrawn(author):
                return MrReviewWithdrawn(**there, author=author)
            case Approvals(commit, ok, needed):
                return MrApprovals(**there, sha=commit, ok=ok, needed=needed)
            case Interfered(what, by, commit, commits):
                return MrInterfered(**there, what=what, by=by, commit=commit, commits=commits)
            case Merged(commit, by, head):
                if by is None:
                    return None  # whoever merges it for the swarm hands that in
                passed = head is not None and self._core.passed_ci(news.epic, head)
                return MrMergedByHand(**there, by=by, commit=commit, passed_ci=passed)

    # ---- the project's folder ---------------------------------------------------------------------------------------

    def _look(self, *, starting: bool = False) -> bool:
        """Whether nothing is in the way there. When that changes, it's saved and said.

        While the swarm itself merges there, nobody can tell. Then the next turn looks, and nothing starts before that.
        """
        with self._folder.unless_busy() as free:
            self._put_off = not free
            return free and self._look_now(starting)

    def _look_now(self, starting: bool) -> bool:
        self._looked = self._clock()
        project = self._settings.project
        try:
            found = self._folder.look()
            self._end_half_merged()
            if not found and self._coming is not None:
                found = self._folder.overwritten(*self._coming)
            files = tuple(sorted({one for one in found if not isinstance(one, Other)}))
            others = [str(one) for one in found if isinstance(one, Other)]
            there = InTheWay(files, "; ".join(others) or None)
            what = f"There are uncommitted changes in {project}: {', '.join(files)}. {HELD_UP}"
            if others:
                what = f"In the way in {project}: {'; '.join([*others, *files])}. {HELD_UP}"
        except (GitFailed, OSError) as error:  # nobody knows what is there, so nothing may happen to it
            there = InTheWay(error=str(error) or type(error).__name__)
            what = f"In the way in {project}: {there.error}. {UNUSABLE.format(self._settings.main_branch)}"
        if not there:
            self._coming = None
        before = self._core.in_the_way()
        if there != before:
            self._core.hand_in(FolderSeen(id=f"folder-{uuid.uuid4()}", files=there.files, error=there.error))
        if there and (starting or there != before):
            self._say(f"engineering manager: {what}")
        elif before and not there:
            self._say(f"engineering manager: Nothing is in the way in {project} any more, so everything goes on.")
        return not there

    def _held_up(self, new: str, old: str) -> None:
        """A merge found something in the way. Ignored files are only there for a look that knows what is coming."""
        self._coming = new, old
        self._look()

    def _is_half_done(self, work: Work) -> bool:
        """Whether this is the work of a merge whose update of the folder has begun and isn't finished."""
        commit = self._folder.half_done()
        merges = self._core.sending("merge") if commit is not None else []
        return any((merge.ticket, merge.payload["commit"]) == (work.ticket, commit) for merge in merges)

    def _stopped_half_way(self, work: Work) -> None:
        """A merge couldn't go on. While its work is open, nothing cancels the epic or merges it again."""
        self._half_merged = work
        self._look()

    def _end_half_merged(self) -> None:
        """Once the folder's update is finished, or can't be any more since you have committed something."""
        work = self._half_merged
        if work is None or self._is_half_done(work):
            return
        main = self._epics.main()  # when that fails, the next look tries it again, and the work is still open
        self._half_merged = None
        there = self._core.work(work.ticket)
        if there is not None and there.id == work.id:  # else the epic has gone back to CI, since main has moved
            self._core.hand_in(not_finished(work, "moved_on", "the update of the project's folder is over"))
        self._finish_merges(main)

    def _look_again(self) -> None:
        """While something is in the way, every now and then. At once when the last look was put off."""
        if self._only_coders:
            return
        due = self._looked is None or self._clock() - self._looked >= LOOK_AGAIN
        if self._put_off or due and self._core.in_the_way():
            self._look()

    # ---- what starts ------------------------------------------------------------------------------------------------

    def _start(self) -> None:
        """Carries out what the scheduler says."""
        self._look_again()
        plan = decide(self._snapshot())
        for start in plan.starts:
            kind = self._kinds.get(start.wait.key)
            if kind == "session":
                assert start.employee is not None
                self._start_session(start.wait, start.employee)
            elif kind == "decision":
                self._start_decision(start.wait)
            elif kind == "wake":
                self._start_wake(start.wait)
            elif start.employee is None:
                if kind is None:
                    self._start_merge(start.wait)
                else:
                    self._start_epic_work(start.wait, kind)
            else:
                assert kind is not None
                self._start_agent(start.wait, kind, start.employee)
        if plan.room is not None and self._look():
            self._core.hand_in(RoomForEpic(id=f"room-{uuid.uuid4()}", ticket=plan.room))
        self._say_what_waits(plan.held_up)

    def _tell_you(self) -> None:
        """Each thing once, here and in the chat. A usage limit and the project's folder have their own lines here."""
        last = self._core.last_event()
        if self._only_coders or last == self._told_until:
            return
        self._told_until = last
        for one in self._core.told(self._home.option):
            if one.key in self._told or one.key.startswith("provider-"):  # which `_say_what_waits` tells
                continue
            if one.place is not None:
                self._core.chat.tell(one)
                self.reached("told")
            if not one.key.startswith("folder-"):
                self._say(f"for you: {one.text}")
            if one.line is not None:
                self._core.sent(one.line)
            self._told.add(one.key)

    def _tell_about_the_service(self) -> None:
        """An outage once it has lasted, and at once a sign-in that doesn't work. Each once, and once when it's over."""
        contact = self._service.contact
        if contact is None or self._only_coders:
            return
        now = {kind: contact.outage(kind) for kind in _OUTAGES}
        for kind, begins in _OUTAGES.items():
            if kind not in self._outages:
                self._outages[kind] = self._core.outage(begins)  # what you were told before this start
            before, there = self._outages[kind], now[kind]
            if there is not None and before is None and (kind == "sign-in" or there.last - there.since >= AWAY):
                key = f"{begins}{there.since.isoformat()}"
                self._tell_of_an_outage(key, self._about(there))
                self._outages[kind] = key
            elif before is not None and contact.answered and not any(now.values()):
                what = "GitHub can be reached again" if kind == "away" else "The sign-in for GitHub works again"
                self._tell_of_an_outage(f"{OVER}{before}", f"{what}, so everything goes on.")
                self._outages[kind] = None
        trouble = self._service.trouble()
        if trouble is not None and trouble != self._trouble:
            self._say(f"nothing is heard from the pull requests just now. {trouble}")
        self._trouble = trouble

    def _about(self, there: Outage) -> str:
        waits = "Until then no new epic starts, and none is merged. What has started is still built"
        if there.kind == "sign-in":
            return f"The sign-in for GitHub doesn't work: {there.text}. {waits}. Afterwards it goes on by itself."
        return f"GitHub can't be reached since {self._time(there.since)}. {waits}. The swarm tries it again by itself."

    def _tell_of_an_outage(self, key: str, text: str) -> None:
        self._core.chat.tell(Told(key, text, place=Place(GENERAL), author=ENGINEERING_MANAGER))
        self._told.add(key)
        self._say(f"for you: {text}")

    def _snapshot(self) -> Snapshot:
        epics = self._core.open_epics()
        places = {epic.id: epic.place for epic in epics}
        unusable = self._waits()
        people = tuple(
            Person(employee.name, employee.role, employee.model.provider not in unusable)
            for employee in self._settings.employees
        )
        can_start = any(person.usable and person.role == PRODUCT_MANAGER for person in people)
        waits: list[Wait] = []
        self._kinds = {}
        for one in self._core.waiting():
            there = self._core.place(one.ticket)
            assert there is not None
            if one.role is None or one.ticket in self._theirs:
                continue
            key, kind = f"ticket-{one.ticket}", kind_of(one.role, there.level, there.state)
            role, merges = one.role, (one.role, there.level, there.state) == (SWARM, Level.TASK, State.RELEASE)
            if not merges and (kind is None or self._only_coders and kind != "task"):
                continue
            if kind == "start" and can_start and one.ticket not in self._begun:
                role = SWARM  # which makes the branch first, or brings it up to date
            if kind == "suite":
                kind = self._epic_in_ci(one.ticket) if there.level == Level.EPIC else self._task_in_ci(one.ticket)
            if kind == "draft" and f"draft-{one.ticket}" in self._active:
                continue  # the one from before is being closed
            if kind in ("suite", "project_ci", "draft", "release"):
                role = SWARM
            if kind == "suite" and self._settings.gates[VERIFY].command is None:
                continue
            group = Group.CI if kind is None else GROUPS[kind]
            if kind == "task" and there.state == State.IN_PROGRESS:
                group = Group.RETURNED
            if kind is not None:
                self._kinds[key] = kind
            worktree = CI if kind in IN_CI else None if kind in WITHOUT_WORKTREE else there.epic
            place = places[there.epic]
            where = (place, one.ticket, there.epic, worktree)
            asked = kind == "question"
            who: dict[str, Any] = {"person": self._core.chat.asked(one.ticket) if asked else None, "counts": not asked}
            after = [one.not_before]
            if kind in IN_CI:
                after.append(self._service.not_before(one.ticket))
            elif kind == "release":
                after.append(self._service.merge_not_before(one.ticket))
            not_before = max((time for time in after if time is not None), default=None)
            waits.append(Wait(key, group, role, *where, not_before, into_main=kind == "release", **who))
        if not self._only_coders:
            waits += self._who_woke_up() + self._who_wakes_up() + self._to_decide(places)
        return Snapshot(
            now=self._clock(),
            waits=tuple(waits),
            busy=tuple(
                Busy(
                    key,
                    active.wait.role,
                    None if active.run is None else active.run.employee.name,
                    active.wait.worktree,
                    active.wait.counts,
                )
                for key, active in self._active.items()
            ),
            people=people,
            coders=self._settings.limits.coders,
            ready=() if self._only_coders else tuple(epic.id for epic in epics if epic.needs_room),
            starting=any(epic.starting for epic in epics),
            in_the_way=bool(self._core.in_the_way()),
            can_decide=self._settings.transitions.provider not in unusable,
        )

    def _who_wakes_up(self) -> list[Wait]:
        """One call for all messages that wait for that."""
        call = self._core.chat.call()
        if call is None:
            return []
        self._kinds[WAKE] = "wake"
        return [Wait(WAKE, GROUPS["wake"], SWARM, 0, 0, None, None, call.not_before)]

    def _who_woke_up(self) -> list[Wait]:
        """Each employee with something new in the chat, but for threads where another session of it is."""
        self._sessions = {}
        waits: list[Wait] = []
        for one in self._core.chat.sessions():
            member = self._core.chat.team.named(one.employee)
            assert member is not None  # only employees of the team wake up
            # it can have several, and no two are about the same message
            key = f"session-{one.employee}-{one.messages[0].id}"
            self._sessions[key], self._kinds[key] = one, "session"
            group = Group.ANSWER if one.by_you else GROUPS["session"]
            who: dict[str, Any] = {"person": one.employee, "counts": False}
            waits.append(Wait(key, group, member.role, 0, 0, None, None, one.not_before, **who))
        return waits

    def _to_decide(self, places: Mapping[int, int]) -> list[Wait]:
        """For a model, which is no employee."""
        self._questions = {}
        waits: list[Wait] = []
        for question in self._core.questions():
            after, there = self._core.next_try(question=question.id), self._core.place(question.ticket)
            assert there is not None
            if after.given_up:
                continue
            key = f"question-{question.id}"
            self._questions[key], self._kinds[key] = question, "decision"
            group, place = GROUPS["decision"], places.get(there.epic, 0)  # 0: it's over, and somebody asks about it
            waits.append(Wait(key, group, SWARM, place, question.ticket, there.epic, None, after.not_before))
        return waits

    def _epic_in_ci(self, epic: int) -> Kind:
        """How far it is. Only what happened to exactly what the epic is now counts."""
        commit = self._worktrees.tip(epic)
        tree = self._worktrees.central.tree(commit)
        failed = self._core.failed_suite(epic, tree)
        # somebody else can have had the failed jobs run again there
        if failed is not None and (
            failed.gate != PROJECT_CI or self._service.requests.checks(commit).state == "failed"
        ):
            return "ci"
        if self._service.remote is None or not is_pushed(self._core, epic, commit):
            return "suite"
        only_here = commit in self._service.only_here and not has_passed(self._shop, self._core, tree)
        return "suite" if only_here else "project_ci"

    def _task_in_ci(self, task: int) -> Kind:
        if self._service.remote is None or self._settings.gates[VERIFY].where != "project":
            return "suite"
        there = self._core.shown(task)
        return "suite" if there is None or there.commit in self._service.only_here else "draft"

    def _start_merge(self, wait: Wait) -> None:
        task = self._core.task(wait.ticket)
        assert task is not None
        stop = threading.Event()
        thread = self._thread(wait, f"task {task.id}", lambda: self._merge(task, order(wait), stop))
        self._active[wait.key] = _Active(wait, thread, stop)
        thread.start()

    def _start_epic_work(self, wait: Wait, kind: Kind) -> None:
        """What plain code does for an epic, or for a task in CI."""
        if kind == "release" and not self._look():
            return
        given = TakeWork(id=f"take-{uuid.uuid4()}", ticket=wait.ticket, role=SWARM, employee=SWARM)
        try:
            self._core.hand_in(given)
        except NotAllowed:  # it's being cancelled
            return
        self._core.run_until_quiet()
        work = self._core.work(wait.ticket)
        if work is None:
            return
        self.reached("epic work taken")
        self._left.add(wait.ticket)
        stop = threading.Event()
        there = (self._shop, work, stop)
        does: EpicWork
        base = self._core.main() if kind == "project_ci" else None
        if base is not None:
            does = EpicThere(*there, base)
        elif kind == "draft":
            does = TaskThere(*there)
        elif kind == "start":
            does = Begin(*there, self._begun.add)
        elif kind == "release" and self._service.remote is not None:
            does = RemoteRelease(*there)
        elif kind == "release":
            does = ReleaseRun(*there, self._held_up, self._folder.half_done, self._stopped_half_way)
        elif kind == "main":
            does = BringIn(*there, order(wait))
        else:
            does = (CiRun if wait.ticket == wait.epic else TaskCiRun)(*there, order(wait))
        thread = self._thread(wait, f"{does.level} {wait.ticket}", does.run)
        self._active[wait.key] = _Active(wait, thread, stop, work=work.id, base=base, draft=kind == "draft")
        thread.start()

    def _start_agent(self, wait: Wait, kind: Kind, name: str) -> None:
        employee = next(one for one in self._settings.employees if one.name == name)
        provider = self._providers[employee.model.provider]
        secret = self._home.sign_in(provider.name)
        assert secret is not None  # else nobody can use it
        given = TakeWork(id=f"take-{uuid.uuid4()}", ticket=wait.ticket, role=employee.role, employee=employee.name)
        try:
            self._core.hand_in(given)
        except NotAllowed:  # what was started before it has changed something, or it's being cancelled
            return
        self._core.run_until_quiet()
        work = self._core.work(wait.ticket)
        if work is None:  # it was cancelled at the same moment
            return
        self.reached("taken")
        if kind == "start":
            self._begun.discard(wait.ticket)  # main can move until it's started again
        elif kind == "task":
            assert wait.epic is not None
            self._left |= {wait.ticket, wait.epic}
        shown = self._core.shown(wait.ticket)
        assert shown is not None
        file = self._home.runs / f"{work.id}.ndjson"  # a piece of work has one run
        started = RunStarted(
            id=f"work-{work.id}-started",
            ticket=wait.ticket,
            work=work.id,
            provider=provider.name,
            model=employee.model.name,
            effort=employee.model.effort,
            file=str(file),
        )
        number = self._core.hand_in(started)
        last = shown.last_run if kind == "task" else None
        before = None if last is None else record.last(Path(last), "ended")
        note = None if before is None or before["how"] == "handed_in" else str(before["why"])
        given_to = (shown, work, number, employee, provider, secret, file, note, order(wait))
        run = AgentRun(self._shop, *given_to, lambda run: part(kind, run, self._shop))
        what = f"{shown.level} {shown.id}"
        thread = self._thread(wait, what, run.run)
        self._active[wait.key] = _Active(wait, thread, threading.Event(), run, work.id)
        self._say(f"{what}: {employee.name} starts, {file} has everything")
        thread.start()

    def _start_session(self, wait: Wait, name: str) -> None:
        """An employee goes through what is new for it in the chat."""
        there = self._sessions[wait.key]
        employee = next(one for one in self._settings.employees if one.name == name)
        provider = self._providers[employee.model.provider]
        secret = self._home.sign_in(provider.name)
        assert secret is not None  # else nobody can use it
        id, file = self._new_request("session")
        model = employee.model
        facts = RunFacts(provider=provider.name, model=model.name, effort=model.effort, file=str(file))
        number = self._core.chat.start_session(f"{id}-started", facts, name, [message.id for message in there.messages])
        self.reached("session taken")
        there_too = [active.run for active in self._active.values() if isinstance(active.run, AgentRun)]
        works = tuple(run for run in there_too if run.employee.name == name)
        given = (there.messages, number, employee, provider, secret, file, works)
        run = ChatRun(self._shop, *given, lambda run: in_chat(run, self._shop))
        thread = self._thread(wait, run.name, run.run)
        self._active[wait.key] = _Active(wait, thread, threading.Event(), run)
        self._say(f"{run.name}: reads {_count(len(there.messages), 'new message')}, {file} has everything")
        thread.start()

    def _start_decision(self, wait: Wait) -> None:
        question = self._questions[wait.key]
        about: dict[str, Any] = {"ticket": question.ticket, "question": question.id}
        name, file = self._new_request(wait.key)
        number = self._core.hand_in(RunStarted(id=f"{name}-started", **about, **self._facts(file)))
        self.reached("decision taken")
        there = self._core.place(question.ticket)
        assert there is not None

        def read(said: str) -> tuple[LlmAnswer, str] | None:
            answers = decisions.answers(said, decisions.names(question))
            if answers is None:
                return None
            words = listed([f"{name}: {'yes' if answer else 'no'}" for name, answer in answers.items()])
            asks = question.comment is not None and answers.pop(decisions.ASKS)
            return LlmAnswer(id=f"run-{number}-answer", answers=answers, asks=asks, **about), f"a model decided {words}"

        def save(core: Core, given: LlmAnswer | None, ending: Ending, cost: float | None) -> None:
            """The answer first: when it's saved and the end isn't, the next start ends the run."""
            if given is not None:
                core.hand_in(given)
                self.reached("decision saved")
            core.hand_in(ended_without_work(number, question.ticket, ending, cost))

        what, request = f"{there.level} {question.ticket}", decisions.request(question, decisions.definitions())
        self._ask_a_model(wait, what, request, name, file, STOPPED_DECIDING, read, save, question=question.id)

    def _start_wake(self, wait: Wait) -> None:
        """Asks who has to wake up for all that waits for that, unless nobody could."""
        chat = self._core.chat
        call = chat.call()
        assert call is not None  # nothing has changed since it was found
        asked = wake.gather(call.messages, chat.followers, chat.messages, chat.team)
        if not any(one.candidates for one in asked):
            chat.pass_over(f"nobody-{uuid.uuid4()}", [message.id for message in call.messages])
            return
        name, file = self._new_request(WAKE)
        number = chat.start_call(f"{name}-started", RunFacts(**self._facts(file)))
        self.reached("call taken")

        def read(said: str) -> tuple[Mapping[int, Sequence[str]], str] | None:
            chosen = wake.answers(said, asked)
            if chosen is None:
                return None
            names = list(dict.fromkeys(name for one in chosen.values() for name in one))
            who = f"{listed(names)} {'has' if len(names) == 1 else 'have'}" if names else "nobody has"
            return chosen, f"{who} to wake up for {_count(len(chosen), 'new message')}"

        def save(core: Core, chosen: Mapping[int, Sequence[str]] | None, ending: Ending, cost: float | None) -> None:
            core.chat.end_call(number, ended_without_work(number, None, ending, cost), chosen)
            self.reached("call saved")

        self._ask_a_model(wait, "chat", wake.request(asked), name, file, SWARM_STOPPED, read, save)

    def _new_request(self, key: str) -> tuple[str, Path]:
        """The name of a run without a ticket, and its file."""
        name = f"{key}-{uuid.uuid4().hex[:8]}"
        return name, self._home.runs / f"{name}.ndjson"

    def _facts(self, file: Path) -> dict[str, Any]:
        """What is saved about a short request to a model."""
        model = self._settings.transitions
        return {"provider": model.provider, "model": model.name, "effort": model.effort, "file": str(file)}

    def _ask_a_model[T](
        self,
        wait: Wait,
        what: str,
        request: str,
        name: str,
        file: Path,
        stopped: Ending,
        read: Callable[[str], tuple[T, str] | None],
        save: Callable[[Core, T | None, Ending, float | None], None],
        *,
        question: int | None = None,
    ) -> None:
        """In a thread of its own. Whatever happens, `save` ends the run.

        `read`: what an answer means, and that in words. None: it isn't what was asked for.
        """
        model, stop = self._settings.transitions, threading.Event()
        provider = self._providers[model.provider]
        secret = self._home.sign_in(provider.name)
        assert secret is not None  # else nobody can use it

        def ask() -> None:
            given: T | None = None
            ending = Ending("failed", "swarm.cafe has a bug")
            try:
                how = (self._home, self._settings.tools, self._crew.thinker(), file, self._clock, stop)
                said = ask_model(request, name, model, provider, secret, *how)
                if isinstance(said, Trouble):
                    ending = stopped if stop.is_set() else because_of(said)
                elif (found := read(said)) is None:
                    ending = Ending("failed", f"its answer isn't what was asked for: {_short(said)}")
                else:
                    given, words = found
                    ending = Ending("handed_in", words)
            except (ContainersFailed, OSError) as error:
                ending = Ending("failed", str(error))
            except Exception as error:
                ending = Ending("failed", f"swarm.cafe has a bug: {type(error).__name__}: {error}")
                raise
            finally:
                cost = record.cost(file) if file.exists() else None
                self._desk.ask(lambda core: save(core, given, ending, cost))
                self._say(f"{what}: {ending.why}")

        thread = self._thread(wait, what, ask)
        self._active[wait.key] = _Active(wait, thread, stop, question=question)
        thread.start()

    def _thread(self, wait: Wait, what: str, work: Callable[[], None]) -> threading.Thread:
        def all_of_it() -> None:
            try:
                work()
            except Exception as error:
                self._say(f"{what}: swarm.cafe has a bug: {type(error).__name__}: {error}")
            finally:
                self._desk.ask(lambda _: self._active.pop(wait.key))

        return threading.Thread(target=all_of_it, name=what, daemon=True)

    # ---- providers --------------------------------------------------------------------------------------------------

    def _waits(self) -> dict[str, ProviderWait]:
        there = self._core.providers_waiting()
        used = {employee.model.provider for employee in self._settings.employees}
        for provider in used if self._only_coders else used | {self._settings.transitions.provider}:
            if self._home.sign_in(provider) is None:
                there[provider] = ProviderWait("sign_in", None)
        return there

    def _say_what_waits(self, held_up: tuple[Wait, ...]) -> None:
        """Once, until it changes. In the chat only once until it's over, since how much waits changes all the time."""
        waits = self._waits() if held_up else {}
        said: dict[str, str] = {}
        for provider in sorted(waits):
            theirs = [one for one in self._settings.employees if one.model.provider == provider]
            roles, names = {one.role for one in theirs}, {one.name for one in theirs}
            decides = provider == self._settings.transitions.provider
            many = self._how_many(
                [
                    wait
                    for wait in held_up
                    if (wait.role in roles if wait.person is None else wait.person in names)
                    or decides
                    and self._kinds[wait.key] in ("decision", "wake")
                ]
            )
            if many is None:
                continue
            until = waits[provider].until
            if until is None:
                how = f"run `swarmcafe login {provider}{self._home.option}`, and then start the swarm again"
                said[provider] = f"{provider}: there is no sign-in that works, {many}. To go on, {how}"
                self._tell_what_waits(provider, waits[provider], f"{said[provider]}.")
            else:
                said[provider] = f"{provider}: the usage limit is reached, {many} until {self._time(until)}"
                how = "Then it goes on by itself. Employees whose model is from another provider don't have to wait"
                self._tell_what_waits(provider, waits[provider], f"{said[provider]}. {how}.")
        for provider, line in said.items():
            if self._said.get(provider) != line:
                self._say(line)
        self._said = said
        self._waited = {provider: wait for provider, wait in self._waited.items() if provider in said}

    def _tell_what_waits(self, provider: str, wait: ProviderWait, text: str) -> None:
        if self._only_coders or self._waited.get(provider) == wait:
            return
        key = f"provider-{self._core.trouble(provider, wait)}"
        self._core.chat.tell(Told(key, text, place=Place(GENERAL), author=ENGINEERING_MANAGER))
        self._waited[provider] = wait

    def _how_many(self, held_up: list[Wait]) -> str | None:
        """What waits, such as `1 task and 2 reviews wait`."""
        counts = Counter(NAMES.get(kind := self._kinds[wait.key], kind) for wait in held_up)
        if not counts:
            return None
        parts = [_count(count, what) for what, count in counts.items()]
        return f"{listed(parts)} {'waits' if counts.total() == 1 else 'wait'}"

    def _time(self, at: datetime) -> str:
        """As a clock here shows it, with its day when that isn't today."""
        here = at.astimezone()
        same = here.date() == self._clock().astimezone().date()
        return f"{here:%H:%M}" if same else f"{here:%Y-%m-%d %H:%M}"

    # ---- merging ----------------------------------------------------------------------------------------------------

    def _merge(self, task: Task, place: tuple[int, int, int], stop: threading.Event) -> None:
        """Every try begins again. What was already done is found in the repository."""
        try:
            merged = self._merge_it(task, place, stop)
        except (GitFailed, OSError) as error:
            self._merge_broke(task, str(error))
            return
        except Exception as error:
            self._merge_broke(task, f"swarm.cafe has a bug: {type(error).__name__}: {error}")
            raise
        if merged:
            self._clear_away(task)

    def _merge_it(self, task: Task, place: tuple[int, int, int], stop: threading.Event) -> bool:
        """Whether it's merged, and the core knows it."""
        shop, worktrees = self._shop, self._worktrees
        commit = worktrees.merged(task.epic, task.id)
        while commit is None:
            merge = worktrees.merge(task.epic, task.id, task.title)
            if merge.commit is None:
                files = ", ".join(merge.conflicts)
                self._merge_failed(task, f"The merge into the epic's branch has conflicts in {files}")
                return False
            assert merge.tree is not None
            checkout = partial(self._merged_code, task.epic, merge.commit)
            shop.reached("merge computed")
            now_there = partial(worktrees.tree, task.epic)
            result = shop.check(task.id, merge.tree, checkout, now_there, order=place, stop=stop)
            if stop.is_set() or result is not None and result.why == STOPPED:
                return False
            if result is not None and result.why == BROKE:
                self._merge_broke(task, f"check on the merged code couldn't run to its end. {output(result)}")
                return False
            if result is not None and not result.ok:
                self._merge_failed(task, f"Check failed on the merged code\n\n{output(result)}")
                return False
            now = merge.tree if result is None else worktrees.tree(task.epic)
            if now != merge.tree:
                files = ", ".join(worktrees.changed(merge.tree, now))
                why = f"These files changed while check ran on the merged code, so its pass doesn't count: {files}"
                self._merge_failed(task, why)
                return False
            shop.reached("merge checked")
            if worktrees.advance(task.epic, merge.onto, merge.commit):
                commit = merge.commit
        shop.reached("branch moved")
        given = MergeResult(id=_merge_id(task), ticket=task.id, role=SWARM, ok=True, sha=task.passed, merged=commit)
        self._desk.ask(lambda core: core.hand_in(given))
        shop.reached("result handed in")
        return True

    def _clear_away(self, task: Task) -> None:
        """What a merged task leaves behind. It stays merged, also when this fails."""
        try:
            self._worktrees.drop_task(task.id)
        except (GitFailed, OSError) as error:
            why = f"its branch couldn't be removed. The next start tries it again. {error}"
            self._say(f"task {task.id}: merged, but {why}")
        else:
            self._say(f"task {task.id}: merged")

    def _merged_code(self, epic: int, commit: str) -> Checkout:
        path = self._worktrees.check_out(epic, commit)
        return Checkout(path, ())

    def _merge_failed(self, task: Task, why: str) -> None:
        """It goes back to a coder."""
        given = MergeResult(id=_merge_id(task), ticket=task.id, role=SWARM, ok=False, text=why)
        self._desk.ask(lambda core: core.hand_in(given))
        self._say(f"task {task.id}: not merged. {why.splitlines()[0]}")

    def _merge_broke(self, task: Task, why: str) -> None:
        """It says nothing about the task, so it's tried again."""
        given = FailedTry(id=_merge_id(task), ticket=task.id, role=SWARM, text=why)
        self._desk.ask(lambda core: core.hand_in(given))
        self._say(f"task {task.id}: the merge failed, {why}")


def _not_taken(given: Post | React | Seen, why: NotAllowed) -> str:
    match given:
        case Post():
            return f"your message isn't taken, since {why}: {given.text}"
        case React():
            return f"your reaction {given.emoji} isn't taken, since {why}"
        case Seen():
            return f"what you have read isn't saved, since {why}"


def _count(number: int, what: str) -> str:
    return f"{number} {what if number == 1 else _several(what)}"


def _short(text: str) -> str:
    """Enough of it to know what it was."""
    one_line = " ".join(text.split())
    return one_line if len(one_line) <= SHORT else f"{one_line[:SHORT]} …"


def _several(what: str) -> str:
    first, *more = what.split(" ")
    return " ".join([f"{first}s", *more])


def _merge_id(task: Task) -> str:
    """A merge has no work of its own: a task that is being cancelled can't be taken, but it's merged first."""
    return f"visit-{task.visit}-merge-{task.tries + 1}"
