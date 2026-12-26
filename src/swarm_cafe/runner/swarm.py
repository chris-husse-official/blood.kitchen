"""The loop: it starts coders and merges, up to what the settings allow, and stops what isn't wanted any more.

Its thread is the only one that uses the core. A run and a merge have a thread each, and ask it over the `Desk`.
"""

import shutil
import threading
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path

from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import FailedTry, Interrupted, MergeResult, ProviderReady, RunStarted, TakeWork
from swarm_cafe.core.runs import ProviderWait, Run, Work
from swarm_cafe.core.shown import Task
from swarm_cafe.home import Home
from swarm_cafe.providers import Provider
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.repo.worktrees import Checkout, Worktrees
from swarm_cafe.runner import record
from swarm_cafe.runner.agent import MOVED_ON, CoderRun, Ending, ended, handed_in
from swarm_cafe.runner.containers import Containers
from swarm_cafe.runner.desk import Desk, Shop, output
from swarm_cafe.runner.gates import BROKE, STOPPED, Gates
from swarm_cafe.settings import Employee, Settings
from swarm_cafe.workflow.types import CODER, SWARM, State

WAIT = 0.2  # seconds that the loop waits for something to happen while anything runs
IDLE = 1.0  # and while nothing does
SWARM_STOPPED = Ending("interrupted", "the swarm was stopped", "stopped")
CRASHED = Ending("interrupted", "the swarm ended unexpectedly", "crashed")


@dataclass
class _Active:
    """What has the worktree of an epic now."""

    ticket: int
    thread: threading.Thread
    stop: threading.Event  # of a merge
    run: CoderRun | None = None
    work: int | None = None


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
    ):
        self._core = core
        self._settings = settings
        self._home = home
        self._worktrees = worktrees
        self._containers = containers
        self._providers = providers
        self._clock = clock
        self._say = say
        self._desk = Desk(core)
        self._shop = Shop(
            desk=self._desk,
            settings=settings,
            home=home,
            worktrees=worktrees,
            containers=containers,
            gates=Gates(containers, home, settings, clock),
            clock=clock,
            say=say,
            reached=lambda point: self.reached(point),
        )
        self._active: dict[int, _Active] = {}  # by epic
        self._said: dict[str, str] = {}  # the last line about each provider that can't be used

    def reached(self, point: str) -> None:
        """Does nothing. Tests stop the swarm here."""

    # ---- the start --------------------------------------------------------------------------------------------------

    def recover(self) -> None:
        """Ends what a killed swarm left behind. Before anything else."""
        self._containers.clean()
        shutil.rmtree(self._home.sockets, ignore_errors=True)
        self._worktrees.sync()
        for provider, wait in self._core.providers_waiting().items():
            if wait.reason == "sign_in":
                self._core.hand_in(ProviderReady(id=f"ready-{uuid.uuid4()}", provider=provider))
        for run in self._core.open_runs():
            self._end_run_of_before(run)
        for work in self._core.open_work():
            if work.role == CODER:  # its run was never started
                self._core.hand_in(_interrupted(work))
        self._core.run_until_quiet()  # a merge can be handed in without its task being Done yet
        for ticket in self._worktrees.tasks():
            task = self._core.task(ticket)
            if task is not None and task.state == State.DONE:
                self._worktrees.drop_task(ticket)

    def _end_run_of_before(self, run: Run) -> None:
        task = self._core.task(run.ticket)
        assert task is not None  # only coders have runs
        work, file = Work(run.work, run.ticket, CODER, run.employee), Path(run.file)
        ending = CRASHED
        sha, said = self._worktrees.committed(task.id, work.id), record.last(file, "hand-in")
        if sha is not None and said is not None:
            self._core.hand_in(handed_in(work, sha, self._worktrees.branch(task.id), said))
            ending = Ending("handed_in", "it handed in its work")
        else:
            self._worktrees.save_unfinished(task.epic, task.id, work.id, work.employee, ending.why)
        there = record.Record(file)
        there.say("ended", self._clock(), how=ending.how, why=ending.why)
        there.close()
        self._core.hand_in(ended(task.id, run.id, work, ending))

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
        self._core.run_until_quiet()
        self._stop_what_moved_on()
        self._free_worktrees()
        self._start()
        return bool(self._active)

    def stop(self) -> None:
        """Ends everything that runs, and returns when it's saved."""
        for active in self._active.values():
            active.stop.set()
            if active.run is not None:
                active.run.stop(SWARM_STOPPED)
        threads = [active.thread for active in self._active.values()]
        while self._active:
            self._desk.work_off(WAIT)
        for thread in threads:
            thread.join()

    def _stop_what_moved_on(self) -> None:
        for active in self._active.values():
            if active.run is None or active.run.decided:
                continue
            work = self._core.work(active.ticket)
            if work is None or work.id != active.work:
                active.run.stop(MOVED_ON)

    def _free_worktrees(self) -> None:
        for epic in self._worktrees.epics():
            if epic not in self._active and self._core.is_final(epic):
                self._worktrees.release(epic)

    # ---- what starts ------------------------------------------------------------------------------------------------

    def _start(self) -> None:
        """Tasks in the order of their numbers. An epic has one worktree, so only one of its tasks at a time."""
        now = self._clock()
        there = [
            one
            for one in sorted(self._core.waiting(), key=lambda one: one.ticket)
            if one.role in (CODER, SWARM) and (one.not_before is None or one.not_before <= now)
        ]
        held_up: list[int] = []
        for one in there:
            task = self._core.task(one.ticket)
            if task is None or task.epic in self._active:
                continue
            if one.role == SWARM and task.state == State.RELEASE:
                self._start_merge(task)
            elif one.role == CODER and task.state in (State.READY, State.IN_PROGRESS):
                if not self._start_coder(task):
                    held_up.append(task.id)
        self._say_what_waits(held_up)

    def _start_merge(self, task: Task) -> None:
        stop = threading.Event()
        thread = self._thread(task, lambda: self._merge(task, stop))
        self._active[task.epic] = _Active(task.id, thread, stop)
        thread.start()

    def _start_coder(self, task: Task) -> bool:
        """False: there is room, but no provider that can be used."""
        coders = [active.run for active in self._active.values() if active.run is not None]
        if len(coders) >= self._settings.limits.coders:
            return True
        employee = self._free_coder()
        if employee is None:
            return False
        provider = self._providers[employee.model.provider]
        secret = self._home.sign_in(provider.name)
        assert secret is not None  # else nobody can use it
        given = TakeWork(id=f"take-{uuid.uuid4()}", ticket=task.id, role=CODER, employee=employee.name)
        self._core.hand_in(given)
        self._core.run_until_quiet()
        work = self._core.work(task.id)
        if work is None:  # it was cancelled at the same moment
            return True
        self.reached("taken")
        shown = self._core.shown(task.id)
        assert shown is not None
        file = self._home.runs / f"{work.id}.ndjson"  # a piece of work has one run
        started = RunStarted(
            id=f"work-{work.id}-started",
            ticket=task.id,
            work=work.id,
            provider=provider.name,
            model=employee.model.name,
            effort=employee.model.effort,
            file=str(file),
        )
        number = self._core.hand_in(started)
        before = None if shown.last_run is None else record.last(Path(shown.last_run), "ended")
        note = None if before is None or before["how"] == "handed_in" else str(before["why"])
        run = CoderRun(self._shop, task, shown, work, number, employee, provider, secret, file, note)
        thread = self._thread(task, run.run)
        self._active[task.epic] = _Active(task.id, thread, threading.Event(), run, work.id)
        self._say(f"task {task.id}: {employee.name} starts, {file} has everything")
        thread.start()
        return True

    def _thread(self, task: Task, work: Callable[[], None]) -> threading.Thread:
        def all_of_it() -> None:
            try:
                work()
            except Exception as error:
                self._say(f"task {task.id}: swarm.cafe has a bug: {type(error).__name__}: {error}")
            finally:
                self._desk.ask(lambda _: self._active.pop(task.epic))

        return threading.Thread(target=all_of_it, name=f"task {task.id}", daemon=True)

    # ---- providers --------------------------------------------------------------------------------------------------

    def _coders(self) -> list[Employee]:
        return [employee for employee in self._settings.employees if employee.role == CODER]

    def _free_coder(self) -> Employee | None:
        """The one with the fewest runs, of those whose provider can be used."""
        waits = self._waits()
        busy = [active.run.employee for active in self._active.values() if active.run is not None]
        free = [employee for employee in self._coders() if employee.model.provider not in waits]
        return min(free, key=lambda employee: busy.count(employee.name), default=None)

    def _waits(self) -> dict[str, ProviderWait]:
        there = self._core.providers_waiting()
        for provider in {employee.model.provider for employee in self._coders()}:
            if self._home.sign_in(provider) is None:
                there[provider] = ProviderWait("sign_in", None)
        return there

    def _say_what_waits(self, tasks: list[int]) -> None:
        """Once, until it changes."""
        waits = self._waits() if tasks else {}
        said: dict[str, str] = {}
        many = "1 task waits" if len(tasks) == 1 else f"{len(tasks)} tasks wait"
        for provider in sorted({employee.model.provider for employee in self._coders()} & waits.keys()):
            until = waits[provider].until
            if until is None:
                how = f"run `swarmcafe auth {provider}{self._home.option}`, and then start the swarm again"
                said[provider] = f"{provider}: there is no sign-in that works, {many}. To go on, {how}"
            else:
                said[provider] = f"{provider}: the usage limit is reached, {many} until {self._time(until)}"
        for provider, line in said.items():
            if self._said.get(provider) != line:
                self._say(line)
        self._said = said

    def _time(self, at: datetime) -> str:
        """As a clock here shows it, with its day when that isn't today."""
        here = at.astimezone()
        same = here.date() == self._clock().astimezone().date()
        return f"{here:%H:%M}" if same else f"{here:%Y-%m-%d %H:%M}"

    # ---- merging ----------------------------------------------------------------------------------------------------

    def _merge(self, task: Task, stop: threading.Event) -> None:
        """Every try begins again. What was already done is found in the repository."""
        try:
            merged = self._merge_it(task, stop)
        except (GitFailed, OSError) as error:
            self._merge_broke(task, str(error))
            return
        except Exception as error:
            self._merge_broke(task, f"swarm.cafe has a bug: {type(error).__name__}: {error}")
            raise
        if merged:
            self._clear_away(task)

    def _merge_it(self, task: Task, stop: threading.Event) -> bool:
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
            result = shop.check(task.id, merge.tree, checkout, partial(worktrees.tree, task.epic), stop=stop)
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
        return Checkout(path, path / ".git", ())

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


def _merge_id(task: Task) -> str:
    """A merge has no work of its own: a task that is being cancelled can't be taken, but it's merged first."""
    return f"visit-{task.visit}-merge-{task.tries + 1}"


def _interrupted(work: Work) -> Interrupted:
    return Interrupted(
        id=f"work-{work.id}-crashed",
        ticket=work.ticket,
        role=work.role,
        employee=work.employee,
        work=work.id,
        reason="crashed",
        text=CRASHED.why,
    )
