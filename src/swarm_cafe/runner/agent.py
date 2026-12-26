"""One run of a coder: from the worktree being prepared until its container is gone and its work is saved."""

import shutil
import threading
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, cast

from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import Ask, Checked, CheckResult, Commit, FailedTry, Interrupted, RunEnded
from swarm_cafe.core.runs import Work
from swarm_cafe.core.shown import Shown, Task
from swarm_cafe.providers import Provider, Trouble
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.repo.worktrees import Checkout
from swarm_cafe.runner import request
from swarm_cafe.runner.containers import ContainersFailed, Job, Mount, Running, workplace
from swarm_cafe.runner.desk import Shop, output
from swarm_cafe.runner.gates import BROKE, STOPPED, GateRun
from swarm_cafe.runner.image import INSIDE, PYTHON, SOCKET
from swarm_cafe.runner.record import Record
from swarm_cafe.runner.tool import Reply, Request, Tool
from swarm_cafe.settings import Employee
from swarm_cafe.workflow.types import CODER, DEV_LEAD, OWNER, PRODUCT_MANAGER, QA_LEAD

LOOK = 0.1  # seconds between two looks at whether it has to stop
LAST_WORDS = 30.0  # seconds that an agent has to end its turn after it handed in; what it cost comes at the very end

ASKED = (DEV_LEAD, QA_LEAD, PRODUCT_MANAGER, OWNER)
COMMANDS = "ticket, check, hand-in and ask"
OF_OTHERS = frozenset(
    ("epic", "story", "order", "protect", "plan", "task", "review", "verify", "merge", "measurements", "unstick")
    + ("propose", "approve", "cancel")
)
LATER = frozenset({"message", "search", "thread", "react"})
OVER = Reply(False, "This run is over. Stop now.", ends=True)

type Reason = Literal["stopped", "crashed", "usage_limit", "sign_in", "moved_on"]


@dataclass(frozen=True)
class Ending:
    how: Literal["handed_in", "asked", "failed", "interrupted"]
    why: str
    reason: Reason | None = None  # only when it was interrupted
    until: datetime | None = None  # when the usage limit is over


MOVED_ON = Ending("interrupted", "the task has moved on", "moved_on")


class CoderRun:
    def __init__(
        self,
        shop: Shop,
        task: Task,
        shown: Shown,
        work: Work,
        run: int,
        employee: Employee,
        provider: Provider,
        secret: str,
        file: Path,
        before: str | None,
    ):
        """`before`: how the last run for this task ended, if nothing was handed in."""
        self._shop = shop
        self._task = task
        self._shown = shown
        self._work = work
        self._run = run
        self._employee = employee
        self._provider = provider
        self._secret = secret
        self._before = before
        self._record = Record(file, secret)
        self._started = shop.clock()
        self._waited = 0.0  # seconds, for a slot
        self._waiting: datetime | None = None
        self._slots: list[str] = []  # who held them while the agent's command waited
        self._wish: Ending | None = None
        self._deciding = threading.RLock()  # it ends in one way only
        self._ending: Ending | None = None
        self._decided_at = self._started
        self._over = threading.Event()  # nothing in it may go on, also no gate
        self._busy = threading.Lock()  # an agent can start several commands at once, but there is only one worktree
        self._checkout: Checkout | None = None
        self._request = ""
        self._reminded = False
        self._worked = False
        self._trouble: Trouble | None = None
        self._cost: float | None = None

    # ---- for the loop -----------------------------------------------------------------------------------------------

    @property
    def employee(self) -> str:
        return self._employee.name

    @property
    def decided(self) -> bool:
        return self._ending is not None

    def stop(self, ending: Ending) -> None:
        """Doesn't wait for it."""
        self._wish = self._wish or ending

    def run(self) -> None:
        """Returns when it's over and everything is saved."""
        try:
            self._work_on_it()
        except (ContainersFailed, GitFailed, OSError) as error:
            self._decide(Ending("failed", str(error)))
        except Exception as error:
            self._decide(Ending("failed", f"swarm.cafe has a bug: {type(error).__name__}: {error}"))
            raise
        finally:
            self._finish()

    # ---- its course -------------------------------------------------------------------------------------------------

    def _work_on_it(self) -> None:
        shop, task = self._shop, self._task
        self._checkout = checkout = shop.worktrees.prepare(task.epic, task.id)
        self._request = request.coder(self._employee.name, self._shown, checkout.conflicts, self._before)
        mounts, variables = workplace(checkout, shop.home, shop.settings.tools)
        socket = shop.home.sockets / str(self._work.id) / Path(SOCKET).name
        model = self._employee.model
        job = Job(
            name=f"run-{self._run}",
            command=(PYTHON, f"{INSIDE}/agent.py", model.effort or "", *self._provider.agent(model)),
            folder=checkout.path,
            mounts=(*mounts, Mount(socket.parent, target=Path(SOCKET).parent)),
            variables={**variables, "SWARM_SOCKET": SOCKET},
            secrets={self._provider.secret_variable: self._secret},
        )
        tool = Tool(socket, self._handle)
        try:
            if self._wish is None:
                running = shop.containers.start(job, self._heard)
                try:
                    shop.reached("container started")
                    self._watch(running)
                finally:
                    running.kill()
            else:
                self._decide(self._wish)
        finally:
            self._over.set()
            tool.close()
            shutil.rmtree(socket.parent, ignore_errors=True)

    def _watch(self, running: Running) -> None:
        """Returns when its container has to go, or is gone."""
        while (code := running.wait(LOOK)) is None:
            if self._ending is not None:
                since = (self._shop.clock() - self._decided_at).total_seconds()
                if self._wish is not None or self._over.is_set() or since > LAST_WORDS:
                    return
            elif self._wish is not None:
                self._decide(self._wish)
            elif self._time_is_up():
                minutes = round(self._shop.settings.limits.coder.total_seconds() / 60)
                self._decide(Ending("failed", f"the time was up after {minutes} minutes"))
        self._decide(Ending("failed", f"its container broke, with exit code {code}"))

    def _finish(self) -> None:
        shop, ending = self._shop, self._ending
        assert ending is not None
        if ending.how != "handed_in":
            try:
                shop.worktrees.save_unfinished(
                    self._task.epic, self._task.id, self._work.id, self._work.employee, ending.why
                )
            except (GitFailed, OSError) as error:
                shop.say(f"task {self._task.id}: the unfinished work couldn't be saved. {error}")
        try:
            self._record.say("ended", shop.clock(), how=ending.how, why=ending.why)
            self._record.close()
        except OSError as error:
            shop.say(f"task {self._task.id}: the end of its run couldn't be written. {error}")
        given = ended(self._task.id, self._run, self._work, ending, self._cost)
        shop.desk.ask(lambda core: core.hand_in(given))
        shop.say(f"task {self._task.id}: {_said(ending)}")

    def _decide(self, ending: Ending) -> None:
        """The first one counts."""
        with self._deciding:
            if self._ending is None:
                self._end_with(ending)
                if ending.how in ("failed", "interrupted"):
                    self._over.set()

    def _end_with(self, ending: Ending) -> None:
        why = self._record.clean(ending.why)
        self._decided_at = self._shop.clock()  # before the ending, as `_watch` reads them without the lock
        self._ending = Ending(ending.how, why, ending.reason, ending.until)

    def _time_is_up(self) -> bool:
        """Waiting for a slot doesn't count."""
        now, waiting = self._shop.clock(), self._waiting
        waited = self._waited + (0.0 if waiting is None else (now - waiting).total_seconds())
        return (now - self._started).total_seconds() - waited > self._shop.settings.limits.coder.total_seconds()

    # ---- what comes from its container ------------------------------------------------------------------------------

    def _heard(self, line: str) -> None:
        message = self._record.heard(line)
        self._trouble = self._provider.trouble(message) or self._trouble
        self._cost = _cost(message) or self._cost
        if message.get("method") == "session/update" and not self._worked:
            self._worked = True
            self._shop.reached("agent works")

    def _handle(self, given: Request) -> Reply:
        try:
            match given.verb:
                case "line":
                    self._heard(str(given.arguments.get("text", "")))
                    return Reply(True, "")
                case "request":
                    return Reply(True, self._request)
                case "turn-ended":
                    return self._turn_ended(given.arguments.get("code"))
                case verb:
                    words = given.arguments.get("words")
                    there = cast(list[object], words) if isinstance(words, list) else []
                    return self._command(verb, [self._record.clean(str(word)) for word in there])
        except Exception as error:
            self._decide(Ending("failed", f"{type(error).__name__}: {error}"))
            return Reply(False, f"The swarm couldn't do that, so this run is over: {error}", ends=True)

    def _turn_ended(self, code: object) -> Reply:
        """It has stopped by itself. Whether it goes on is the answer."""
        with self._deciding:
            if self._ending is not None:
                return OVER
            if code != 0:
                self._decide(_failed(self._trouble, code))
                return OVER
            if self._reminded:
                self._decide(Ending("failed", "it stopped without handing in or asking, also after a reminder"))
                return OVER
            self._reminded = True
        self._trouble = None
        self._record.say("reminded", self._shop.clock())
        return Reply(True, request.REMINDER)

    # ---- its commands -----------------------------------------------------------------------------------------------

    def _command(self, verb: str, words: list[str]) -> Reply:
        if verb in OF_OTHERS:
            return Reply(False, f"Your role can't do that: {verb}. A coder has the commands {COMMANDS}.")
        if verb in LATER:
            return Reply(False, f"This comes later: {verb}. For now there are the commands {COMMANDS}.")
        there = {"ticket": self._ticket, "check": self._check, "hand-in": self._hand_in, "ask": self._ask}
        if verb == "help":
            return Reply(True, f"The commands are {COMMANDS}. Your instructions have an example of each.")
        if verb not in there:
            return Reply(False, f"There is no command {verb!r}, only {COMMANDS}.")
        with self._busy:
            if self._ending is not None:
                return OVER
            self._slots = []
            try:
                reply = there[verb](words)
            except GitFailed as error:
                reply = Reply(False, f"The files can't be read as they are. {error}")
            return replace(reply, text="\n".join([*self._slots, "", reply.text])) if self._slots else reply

    def _ticket(self, words: list[str]) -> Reply:
        if len(words) > 1 or words and not words[0].isdecimal():
            return Reply(False, "Use `swarm ticket`, or `swarm ticket <number>` for another one of your epic.")
        number = int(words[0]) if words else self._task.id
        there = self._shop.desk.ask(lambda core: core.shown(number))
        if there is None or there.epic != self._task.epic:
            return Reply(False, f"There is no ticket {number} in your epic.")
        return Reply(True, request.ticket(there))

    def _check(self, words: list[str]) -> Reply:
        if words:
            return Reply(False, "`swarm check` takes nothing else. It always runs on all files as they are.")
        tree = self._shop.worktrees.tree(self._task.epic)
        result, now = self._run_check(tree)
        if result is None:
            return Reply(True, "Check has passed on exactly these files before.")
        if result.why in (STOPPED, BROKE):
            return _no_result(result)
        if not result.ok:
            return Reply(False, f"Check failed.\n\n{output(result)}{self._also_changed(tree, now)}")
        if now != tree:
            return self._files_changed("Check passed, but that doesn't count", tree, now, "run it again")
        return Reply(True, f"Check passed.\n\n{output(result)}".rstrip())

    def _hand_in(self, words: list[str]) -> Reply:
        shop, task = self._shop, self._task
        try:
            message, tests = _what_is_handed_in(words)
        except ValueError as error:
            return Reply(False, f"{error}\n{_HAND_IN}")
        tree = shop.worktrees.tree(task.epic)  # from here on, it's about this one and not about the files
        wrong = shop.worktrees.refusals(task.epic, task.id, tree, shop.settings.protected)
        missing = shop.desk.ask(lambda core: core.wrong_tests(task.id, tests))
        if missing is not None:
            wrong.append(f"{missing}. Name it with --test <rule>=<test>")
        if wrong:
            return Reply(False, "Nothing is handed in yet:\n" + "\n".join(f"- {one}" for one in wrong))
        result, now = self._run_check(tree)
        if result is not None and result.why in (STOPPED, BROKE):
            return _no_result(result)
        if result is not None and not result.ok:
            return self._refused(tree, now, result)
        if now != tree:
            return self._files_changed("Nothing is handed in yet", tree, now, "hand in again")
        shop.reached("tree checked")
        # A commit alone doesn't say this. After a crash, it's read from here
        said: dict[str, Any] = {
            "message": message,
            "tests": {str(rule): list(names) for rule, names in tests.items()},
            "tree": tree,
            "output": None if result is None else output(result),
            "seconds": None if result is None else result.seconds,
        }
        with self._deciding:
            if self._ending is not None:
                return OVER
            self._record.say("hand-in", shop.clock(), **said)
            sha = shop.worktrees.commit(task.epic, task.id, self._work.id, self._work.employee, message, tree)
            shop.reached("committed")
            given = handed_in(self._work, sha, shop.worktrees.branch(task.id), said)
            return shop.desk.ask(lambda core: self._save(core, given, Ending("handed_in", "it handed in its work")))

    def _files_changed(self, said: str, before: str, now: str, todo: str) -> Reply:
        return Reply(False, f"{said}. These files changed while check ran, so {todo}:\n{self._changed(before, now)}")

    def _also_changed(self, before: str, now: str) -> str:
        """What comes after the output of a check that failed."""
        if now == before:
            return ""
        return f"\n\nThese files changed while check ran:\n{self._changed(before, now)}"

    def _changed(self, before: str, now: str) -> str:
        return "\n".join(f"- {file}" for file in self._shop.worktrees.changed(before, now))

    def _refused(self, tree: str, now: str, result: GateRun) -> Reply:
        """A hand-in that check refused. Too many of them and the task is stuck."""
        shown = output(result)
        given = CheckResult(
            id=f"work-{self._work.id}-refused-{result.file.stem}",
            ticket=self._task.id,
            role=CODER,
            employee=self._work.employee,
            work=self._work.id,
            ok=False,
            tree=tree,
            output=shown,
            seconds=result.seconds,
        )

        def save(core: Core) -> bool:
            core.hand_in(given)
            core.run_until_quiet()
            if not self._is_mine(core):
                self._end_with(MOVED_ON)
                self._over.set()
            return self._ending is None

        with self._deciding:
            if self._ending is not None:
                return OVER
            goes_on = self._shop.desk.ask(save)
        said = f"Nothing is handed in, because check failed.\n\n{shown}{self._also_changed(tree, now)}"
        if goes_on:
            return Reply(False, said)
        return Reply(
            False, f"{said}\n\nIt failed too often, so somebody else decides how it goes on. {OVER.text}", ends=True
        )

    def _ask(self, words: list[str]) -> Reply:
        role = words[0].replace("-", "_") if words else ""
        text = " ".join(words[1:]).strip()
        if role not in ASKED or not text:
            return Reply(False, f'Use `swarm ask <role> "<question>"`. You can ask the {", ".join(ASKED)}.')
        task, work = self._task, self._work
        given = Ask(
            id=f"work-{work.id}-ask",
            ticket=task.id,
            role=CODER,
            employee=work.employee,
            work=work.id,
            asked=role,
            text=text,
        )
        with self._deciding:
            if self._ending is not None:
                return OVER
            ending = Ending("asked", f"it asked the {role}: {text}")
            reply = self._shop.desk.ask(lambda core: self._save(core, given, ending))
            self._shop.reached("asked")
            return reply

    def _save(self, core: Core, given: Commit | Ask, ending: Ending) -> Reply:
        """In the loop's thread, so that the loop never sees the one without the other."""
        mine = self._is_mine(core)
        core.hand_in(given)
        self._end_with(ending if mine else MOVED_ON)
        if not mine:
            self._over.set()
            return OVER
        said = "It's handed in" if isinstance(given, Commit) else "The question is asked"
        return Reply(True, f"{said}. You're finished, so stop now.", ends=True)

    def _is_mine(self, core: Core) -> bool:
        work = core.work(self._task.id)
        return work is not None and work.id == self._work.id

    def _run_check(self, tree: str) -> tuple[GateRun | None, str]:
        """With the tree of the files afterwards, unless check has no result: then it's the one given."""
        after = tree

        def now() -> str:
            nonlocal after
            after = self._shop.worktrees.tree(self._task.epic)
            return after

        def on_wait(begins: bool) -> None:
            now = self._shop.clock()
            if begins:
                self._waiting = now
            elif self._waiting is not None:
                self._waited += (now - self._waiting).total_seconds()
                self._waiting = None

        def on_line(line: str) -> None:
            if self._waiting is not None:  # who has the slot. What check prints is in its own file
                self._record.say("waiting", self._shop.clock(), text=line)
                self._slots.append(line)

        def checkout() -> Checkout:
            assert self._checkout is not None
            return self._checkout

        result = self._shop.check(
            self._task.id, tree, checkout, now, run=self._run, on_line=on_line, on_wait=on_wait, stop=self._over
        )
        if result is None:
            now()
        else:
            if not result.ok and result.why not in (STOPPED, BROKE):
                try:
                    now()
                except GitFailed:
                    pass  # that it failed counts more than what changed
            ran = {"ok": result.ok, "why": result.why, "waited": result.waited, "seconds": result.seconds}
            self._record.say("check", self._shop.clock(), tree=tree, after=after, file=str(result.file), **ran)
        return result, after


# ---- what the core gets, also after a crash -------------------------------------------------------------------------


def handed_in(work: Work, sha: str, branch: str, said: Mapping[str, Any]) -> Commit:
    """`said`: the line `hand-in` in the file of its run."""
    return Commit(
        id=f"work-{work.id}-commit",
        ticket=work.ticket,
        employee=work.employee,
        work=work.id,
        sha=sha,
        branch=branch,
        text=said["message"],
        tests={int(rule): tuple(names) for rule, names in said["tests"].items()},
        check=Checked(tree=said["tree"], output=said["output"], seconds=said["seconds"]),
    )


def ended(ticket: int, run: int, work: Work, ending: Ending, cost: float | None = None) -> RunEnded:
    then: FailedTry | Interrupted | None = None
    who: dict[str, Any] = {"id": "", "ticket": ticket, "role": CODER, "employee": work.employee}
    if ending.how == "failed":
        then = FailedTry(**who, text=ending.why)
    elif ending.reason is not None:
        then = Interrupted(**who, reason=ending.reason, text=ending.why)
    return RunEnded(
        id=f"work-{work.id}-ended",
        ticket=ticket,
        run=run,
        how=ending.how,
        cost=cost,
        then=then,
        provider_until=ending.until,
    )


# ---- small things ---------------------------------------------------------------------------------------------------

_HAND_IN = 'Use `swarm hand-in --message "<what you changed>" --test <rule>=<test>`, with a --test for each rule.'


def _what_is_handed_in(words: list[str]) -> tuple[str, dict[int, tuple[str, ...]]]:
    message = ""
    tests: dict[int, tuple[str, ...]] = {}
    left = words
    while left:
        option, *left = left
        if option.startswith(("--message=", "--test=")):
            option, _, value = option.partition("=")
            left = [value, *left]
        if option not in ("--message", "--test"):
            raise ValueError(f"{option!r} isn't known here.")
        if not left:
            raise ValueError(f"{option} has nothing after it.")
        value, *left = left
        if option == "--message":
            message = value.strip()
            continue
        rule, _, test = value.partition("=")
        if not rule.strip().isdecimal() or not test.strip():
            raise ValueError(f"{value!r} isn't a rule's number and its test, such as 1=tests/test_cart.py::test_empty.")
        tests[int(rule)] = (*tests.get(int(rule), ()), test.strip())
    if not message:
        raise ValueError("The message is missing.")
    return message, tests


def _no_result(result: GateRun) -> Reply:
    if result.why == STOPPED:
        return OVER
    return Reply(False, f"Check couldn't run to its end, so there is no result. Try again.\n\n{output(result)}")


def _failed(trouble: Trouble | None, code: object) -> Ending:
    if trouble is None:
        return Ending("failed", f"the agent broke, with exit code {code}. The end of its file says more")
    if trouble.kind == "passing":
        return Ending("failed", trouble.text)
    return Ending("interrupted", trouble.text, trouble.kind, trouble.until)


def _said(ending: Ending) -> str:
    """For you."""
    match ending.how:
        case "handed_in":
            return "handed in"
        case "asked":
            return ending.why
        case "failed":
            return f"failed, {ending.why}"
        case "interrupted":
            return f"interrupted, {ending.why}"


def _cost(message: Mapping[str, Any]) -> float | None:
    """What the session has cost until now, in US dollars."""
    try:
        cost = message["params"]["update"]["cost"]
        return float(cost["amount"]) if cost["currency"] == "USD" else None
    except KeyError, TypeError, ValueError:
        return None
