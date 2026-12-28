"""One run of an agent: from its workplace being prepared until nothing of it is left and what it did is saved.

What a role does in it is a `Part`: roles/ has one for each kind of work.
"""

import threading
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Protocol, cast

from swarm_cafe.chat import reading
from swarm_cafe.chat.chat import Place, Post, React
from swarm_cafe.chat.waking import handed_in_by
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import (
    Ask,
    CheckedAgainstMain,
    CheckResult,
    CiResult,
    Commit,
    FailedTry,
    Input,
    Interrupted,
    NotAllowed,
    Review,
    RunEnded,
)
from swarm_cafe.core.runs import Work
from swarm_cafe.core.shown import Shown
from swarm_cafe.providers import Provider, Trouble
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.repo.worktrees import Checkout
from swarm_cafe.runner import request
from swarm_cafe.runner.commands import Misused, Refused, answer_reminder, listed, refusal, reminder
from swarm_cafe.runner.containers import Container, ContainersFailed, Job, Running, package_folders
from swarm_cafe.runner.desk import Shop
from swarm_cafe.runner.gates import BROKE, CHECK, STOPPED, GateRun
from swarm_cafe.runner.image import INSIDE, PYTHON, SOCKET
from swarm_cafe.runner.record import Record, cost_of
from swarm_cafe.runner.tool import Reply, Request, Tool
from swarm_cafe.settings import Employee

LOOK = 0.1  # seconds between two looks at whether it has to stop
LAST_WORDS = 30.0  # seconds that an agent has to end its turn after it handed in; what it cost comes at the very end

OVER = Reply(False, "This run is over. Stop now.", ends=True)
KEPT = Commit | Review | Ask | CheckedAgainstMain | CheckResult | CiResult  # also when it comes too late

type Command = Callable[[list[str]], Reply]  # with the words after it
type Reason = Literal["stopped", "crashed", "usage_limit", "sign_in", "moved_on"]


@dataclass(frozen=True)
class Ending:
    how: Literal["handed_in", "asked", "failed", "interrupted"]
    why: str
    reason: Reason | None = None  # only when it was interrupted
    until: datetime | None = None  # when the usage limit is over


MOVED_ON = Ending("interrupted", "the ticket has moved on", "moved_on")
WENT_THROUGH = Ending("handed_in", "went through what is new")


class Part(Protocol):
    """What a role adds to a run, for one kind of work."""

    @property
    def limit(self) -> timedelta: ...

    @property
    def commands(self) -> Mapping[str, Command]: ...

    @property
    def in_ci(self) -> bool:
        """Whether it gets CI's worktree and package folders, and not those that all others share."""
        ...

    def workplace(self) -> Checkout: ...

    def request(self) -> str: ...

    def over(self, ending: Ending) -> None:
        """What is saved or thrown away in its workplace."""
        ...


class Session:
    """An agent at work in its container, whatever it's for. What that is, its subclasses say."""

    name: str  # what it's for, as you read it
    key: str  # begins the ID of all that it hands in

    _part: Part

    def __init__(self, shop: Shop, number: int, employee: Employee, provider: Provider, secret: str, file: Path):
        self.employee = employee
        self.number = number
        self.record = Record(file, secret)
        self._shop = shop
        self._provider = provider
        self._secret = secret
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
        self._container: Container | None = None  # as long as it has one
        self._request = ""
        self._files: Mapping[str, str] = {}  # what the words of the current command name
        self._names = 0
        self._worked = False
        self._trouble: Trouble | None = None
        self._cost: float | None = None

    # ---- what only one kind of them knows ---------------------------------------------------------------------------

    def _is_mine(self, core: Core) -> bool:
        """Whether what it does still counts."""
        raise NotImplementedError

    def _ended(self, ending: Ending) -> RunEnded:
        """What the core gets at the end."""
        raise NotImplementedError

    def _save_end(self, core: Core, given: RunEnded) -> None:
        core.hand_in(given)

    def _stopped_by_itself(self) -> Reply:
        """Its turn has ended, and it hasn't said that it's finished."""
        raise NotImplementedError

    # ---- for the loop -----------------------------------------------------------------------------------------------

    @property
    def decided(self) -> bool:
        return self._ending is not None

    @property
    def checkout(self) -> Checkout | None:
        """Where it works. None: that isn't ready yet."""
        return self._checkout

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
        shop = self._shop
        self._checkout = checkout = self._part.workplace()
        wanted = shop.desk.ask(lambda core: core.chat.instructions())
        self._request = request.with_instructions(self._part.request(), wanted)
        if self._wish is not None:
            self._decide(self._wish)
            return
        with shop.crew.agent(self.employee.name, ci=self._part.in_ci) as container:
            self._container = container
            try:
                self._work_in(container, checkout)
            finally:
                self._container = None

    def _work_in(self, container: Container, checkout: Checkout) -> None:
        """Returns when it has ended, with everything that it started here."""
        shop, model = self._shop, self.employee.model
        _, variables = package_folders(
            shop.home.ci_caches if self._part.in_ci else shop.home.caches, shop.settings.tools
        )
        job = Job(
            name=f"run-{self.number}",
            command=(PYTHON, f"{INSIDE}/agent.py", model.effort or "", *self._provider.agent(model)),
            folder=checkout.path,
            variables={**variables, "SWARM_SOCKET": SOCKET},
            secrets={self._provider.secret_variable: self._secret},
        )
        tool = Tool(container.folder / Path(SOCKET).name, self._handle)
        try:
            running = container.run(job, self._heard)
            try:
                shop.reached("container started")
                self._watch(running)
            finally:
                running.kill()
        finally:
            self._over.set()
            tool.close()

    def _watch(self, running: Running) -> None:
        """Returns when it has to end, or has ended."""
        while (code := running.wait(LOOK)) is None:
            if self._ending is not None:
                since = (self._shop.clock() - self._decided_at).total_seconds()
                if self._wish is not None or self._over.is_set() or since > LAST_WORDS:
                    return
            elif self._wish is not None:
                self._decide(self._wish)
            elif self._time_is_up():
                minutes = round(self._part.limit.total_seconds() / 60)
                self._decide(Ending("failed", f"the time was up after {minutes} minutes"))
        self._decide(Ending("failed", f"its container broke, with exit code {code}"))

    def _finish(self) -> None:
        shop, ending = self._shop, self._ending
        assert ending is not None
        try:
            self._part.over(ending)
        except (GitFailed, OSError) as error:
            shop.say(f"{self.name}: what it left in its worktree couldn't be put away. {error}")
        try:
            self.record.say("ended", shop.clock(), how=ending.how, why=ending.why)
            self.record.close()
        except OSError as error:
            shop.say(f"{self.name}: the end of its run couldn't be written. {error}")
        given = self._ended(ending)
        shop.desk.ask(lambda core: self._save_end(core, given))
        shop.say(f"{self.name}: {_said(ending)}")

    def _decide(self, ending: Ending) -> None:
        """The first one counts."""
        with self._deciding:
            if self._ending is None:
                self._end_with(ending)
                if ending.how in ("failed", "interrupted"):
                    self._over.set()

    def _end_with(self, ending: Ending) -> None:
        why = self.record.clean(ending.why)
        self._decided_at = self._shop.clock()  # before the ending, as `_watch` reads them without the lock
        self._ending = Ending(ending.how, why, ending.reason, ending.until)

    def _time_is_up(self) -> bool:
        """Waiting for a slot doesn't count."""
        now, waiting = self._shop.clock(), self._waiting
        waited = self._waited + (0.0 if waiting is None else (now - waiting).total_seconds())
        return (now - self._started).total_seconds() - waited > self._part.limit.total_seconds()

    # ---- what comes from its container ------------------------------------------------------------------------------

    def _heard(self, line: str) -> None:
        message = self.record.heard(line)
        self._trouble = self._provider.trouble(message) or self._trouble
        self._cost = cost_of(message) or self._cost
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
                    words, files = given.arguments.get("words"), given.arguments.get("files")
                    there = cast(list[object], words) if isinstance(words, list) else []
                    texts = cast(dict[str, object], files) if isinstance(files, dict) else {}
                    clean = self.record.clean
                    return self._command(
                        verb,
                        [clean(str(word)) for word in there],
                        {clean(name): clean(str(text)) for name, text in texts.items()},
                    )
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
            return self._stopped_by_itself()

    # ---- its commands -----------------------------------------------------------------------------------------------

    def _command(self, verb: str, words: list[str], files: Mapping[str, str]) -> Reply:
        there = self._part.commands
        if verb == "help":
            return Reply(True, f"The commands are {listed(there)}. Your instructions have an example of each.")
        refused = refusal(self.employee.role, verb, there)
        if refused is not None:
            return Reply(False, refused)
        with self._busy:
            if self._ending is not None:
                return OVER
            self._slots, self._files = [], files
            try:
                reply = there[verb](words)
            except (Refused, Misused) as error:
                reply = Reply(False, str(error))
            except GitFailed as error:
                reply = Reply(False, f"The files can't be read as they are. {error}")
            if self._slots:
                reply = replace(reply, text="\n".join([*self._slots, "", reply.text]))
            return reply if reply.ends or self._ending is not None else self._with_news(reply)

    def _with_news(self, reply: Reply) -> Reply:
        """What it has to know beside what the command says."""
        return reply

    # ---- for its part -----------------------------------------------------------------------------------------------

    @property
    def is_over(self) -> bool:
        """Nothing in it may go on, also nothing that it started on the machine."""
        return self._over.is_set()

    def leave_the_rest(self, why: str) -> Reply:
        """Ends it without a result, which is no failed try: somebody else goes on from what is saved."""
        with self.undecided() as goes_on:
            if goes_on:
                self._end_with(Ending("interrupted", why, "moved_on"))
        return OVER

    @contextmanager
    def undecided(self) -> Generator[bool]:
        """Whether it still goes on. Nothing else can end it meanwhile."""
        with self._deciding:
            yield self._ending is None

    def file(self, name: str) -> str:
        """What is in a file that the current command names. It can be anywhere in the container."""
        if name not in self._files:
            raise Refused(f"there is no file {name}, or it's larger than 1 MB")
        return self._files[name]

    def id(self, what: str) -> str:
        """For something that can be handed in several times in a run."""
        self._names += 1
        return f"{self.key}-{what}-{self._names}"

    def hand_in(self, given: Input, ending: Ending, said: str) -> Reply:
        """The last thing it does. What comes too late is kept with the ticket, if it says something about it."""

        def save(core: Core) -> Reply:
            """In the loop's thread, so that the loop never sees the one without the other."""
            mine = self._is_mine(core)
            if mine or isinstance(given, KEPT):
                core.hand_in(given)
            self._end_with(ending if mine else MOVED_ON)
            if not mine:
                self._over.set()
                return OVER
            return Reply(True, f"{said}. You're finished, so stop now.", ends=True)

        with self.undecided() as goes_on:
            return self._ask(given, save) if goes_on else OVER

    def hand_on(self, given: Input, ending: Ending = MOVED_ON) -> tuple[int | None, bool]:
        """Something that doesn't end it, unless the ticket moves on because of it: then it ends like that.

        Gives back its number, if it was still handed in, and whether the run goes on.
        """

        def save(core: Core) -> tuple[int | None, bool]:
            event: int | None = None
            how = MOVED_ON
            if self._is_mine(core) or isinstance(given, KEPT):
                event, how = core.hand_in(given), ending
                core.run_until_quiet()
            if not self._is_mine(core):
                self._end_with(how)
                self._over.set()
            return event, self._ending is None

        with self.undecided() as goes_on:
            return self._ask(given, save) if goes_on else (None, False)

    def write(self, given: Post | React) -> int | None:
        """In the chat. Gives back its number, or None when the run is over. `NotAllowed` says why it isn't taken."""

        def save(core: Core) -> int | None:
            return core.chat.hand_in(given) if self._is_mine(core) else None

        with self.undecided() as goes_on:
            return self._shop.desk.ask(save) if goes_on else None

    def read(self, place: Place) -> list[reading.Message]:
        """All that was written there."""
        return self._shop.desk.ask(lambda core: core.chat.messages(place))

    def _ask[T](self, given: Input, save: Callable[[Core], T]) -> T:
        try:
            return self._shop.desk.ask(save)
        except NotAllowed as error:
            if isinstance(given, Commit):  # it's on the branch already, so this can't be put right in the session
                raise
            raise Refused(*error.problems) from None

    def refusals(self, given: Input) -> tuple[str, ...]:
        """What the core wouldn't take this for, to say it together with everything else. Nothing is handed in."""
        return self._shop.desk.ask(lambda core: core.refusals(given) if self._is_mine(core) else ())


class AgentRun(Session):
    """For the work on a ticket."""

    def __init__(
        self,
        shop: Shop,
        ticket: Shown,
        work: Work,
        number: int,
        employee: Employee,
        provider: Provider,
        secret: str,
        file: Path,
        before: str | None,
        order: tuple[int, int, int],
        part: Callable[[AgentRun], Part],
    ):
        """`before`: how the last run for this ticket ended, if nothing was handed in. `order`: of its gates."""
        super().__init__(shop, number, employee, provider, secret, file)
        self.name = f"{ticket.level} {ticket.id}"
        self.key = f"work-{work.id}"
        self.ticket = ticket
        self.work = work
        self.before = before
        self._order = order
        self._reminded = False
        self._read_until = number  # what was written on its ticket up to this event
        self._part = part(self)

    def _is_mine(self, core: Core) -> bool:
        work = core.work(self.ticket.id)
        return work is not None and work.id == self.work.id

    def _ended(self, ending: Ending) -> RunEnded:
        return ended(self.number, self.work, ending, self._cost)

    def _stopped_by_itself(self) -> Reply:
        if self._reminded:
            self._decide(Ending("failed", "it stopped without handing in or asking, also after a reminder"))
            return OVER
        self._reminded = True
        self._trouble = None
        self.record.say("reminded", self._shop.clock())
        return Reply(True, reminder(self._part.commands))

    def _with_news(self, reply: Reply) -> Reply:
        """What others have written on the ticket meanwhile. Another session answers that."""
        new = self._shop.desk.ask(self._take_new)
        if not new:
            return reply
        said = request.meanwhile(self.ticket, new, self.employee.name, self._shop.settings.team)
        return replace(reply, text=f"{reply.text}\n\n{said}".lstrip())

    def _take_new(self, core: Core) -> list[reading.Message]:
        """Each message is taken once."""
        new = core.chat.written_on(self.ticket.id, self._read_until, self.employee.name)
        self._read_until = max((message.id for message in new), default=self._read_until)
        return new

    def check(self, tree: str) -> tuple[GateRun | None, str]:
        return self.gate(CHECK, tree, lambda: self._shop.worktrees.tree(self.ticket.epic))

    def gate(self, name: str, tree: str, files: Callable[[], str]) -> tuple[GateRun | None, str]:
        """With the tree of the files afterwards, unless the gate has no result: then it's the one given.

        `files`: gives the tree of the files as they are now.
        """
        after = tree

        def now() -> str:
            nonlocal after
            after = files()
            return after

        def on_wait(begins: bool) -> None:
            now = self._shop.clock()
            if begins:
                self._waiting = now
            elif self._waiting is not None:
                self._waited += (now - self._waiting).total_seconds()
                self._waiting = None

        def on_line(line: str) -> None:
            if self._waiting is not None:  # who has the slot. What a gate prints is in its own file
                self.record.say("waiting", self._shop.clock(), text=line)
                self._slots.append(line)

        def checkout() -> Checkout:
            assert self._checkout is not None
            return self._checkout

        result = self._shop.gate(
            name,
            self.ticket.id,
            tree,
            checkout,
            now,
            order=self._order,
            run=self.number,
            container=self._container,
            on_line=on_line,
            on_wait=on_wait,
            stop=self._over,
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
            self.record.say(name, self._shop.clock(), tree=tree, after=after, file=str(result.file), **ran)
        return result, after


class ChatRun(Session):
    """For an employee that was woken up in the chat. It ends when nothing is left to do or to say."""

    def __init__(
        self,
        shop: Shop,
        messages: tuple[reading.Message, ...],
        number: int,
        employee: Employee,
        provider: Provider,
        secret: str,
        file: Path,
        works: tuple[AgentRun, ...],
        part: Callable[[ChatRun], Part],
    ):
        """`messages`: what is new for it. `works`: what the employee is working on at the same time."""
        super().__init__(shop, number, employee, provider, secret, file)
        self.name = f"{employee.name} in the chat"
        self.key = handed_in_by(number).removesuffix("-")
        self.messages = messages
        self.works = works
        self._reminded = False
        self._part = part(self)

    def read(self, place: Place) -> list[reading.Message]:
        """It has seen it then, and has to answer what is for it there."""
        return self._shop.desk.ask(lambda core: core.chat.read(self.number, place))

    def _is_mine(self, core: Core) -> bool:
        return True  # nothing that happens to a ticket ends it

    def _ended(self, ending: Ending) -> RunEnded:
        return ended_without_work(self.number, None, ending, self._cost)

    def _save_end(self, core: Core, given: RunEnded) -> None:
        core.chat.end_session(self.number, given)
        self._shop.reached("session saved")

    def _stopped_by_itself(self) -> Reply:
        left = [message.id for message in self._shop.desk.ask(lambda core: core.chat.unanswered(self.number))]
        if not left:
            self._decide(WENT_THROUGH)
            return OVER
        if self._reminded:
            which = listed([str(number) for number in left])
            self._decide(Ending("failed", f"it stopped without an answer to message {which}, also after a reminder"))
            return OVER
        self._reminded = True
        self._trouble = None
        self.record.say("reminded", self._shop.clock())
        return Reply(True, answer_reminder(left))


# ---- what the core gets, also after a crash -------------------------------------------------------------------------


def ended(run: int, work: Work, ending: Ending, cost: float | None = None) -> RunEnded:
    then: FailedTry | Interrupted | None = None
    who: dict[str, Any] = {"id": "", "ticket": work.ticket, "role": work.role, "employee": work.employee}
    if ending.how == "failed":
        then = FailedTry(**who, text=ending.why)
    elif ending.reason is not None:
        then = Interrupted(**who, reason=ending.reason, text=ending.why)
    return RunEnded(
        id=f"work-{work.id}-ended",
        ticket=work.ticket,
        run=run,
        how=ending.how,
        cost=cost,
        then=then,
        provider_until=ending.until,
    )


def ended_without_work(run: int, ticket: int | None, ending: Ending, cost: float | None = None) -> RunEnded:
    """Of a run in the chat, or of a model that had to decide something about a ticket."""
    return RunEnded(
        id=f"run-{run}-ended",
        ticket=ticket,
        run=run,
        how=ending.how,
        cost=cost,
        why=None if ending.how == "handed_in" else ending.why,
        provider_waits=ending.reason if ending.reason in ("usage_limit", "sign_in") else None,
        provider_until=ending.until,
    )


def because_of(trouble: Trouble) -> Ending:
    """How a run ends when that is why the model didn't answer."""
    if trouble.kind == "passing":
        return Ending("failed", trouble.text)
    return Ending("interrupted", trouble.text, trouble.kind, trouble.until)


# ---- small things ---------------------------------------------------------------------------------------------------


def _failed(trouble: Trouble | None, code: object) -> Ending:
    if trouble is None:
        return Ending("failed", f"the agent broke, with exit code {code}. The end of its file says more")
    return because_of(trouble)


def _said(ending: Ending) -> str:
    """For you."""
    match ending.how:
        case "handed_in" | "asked":
            return ending.why
        case "failed":
            return f"failed, {ending.why}"
        case "interrupted":
            return f"interrupted, {ending.why}"
