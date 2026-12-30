"""One run of an agent: from its workplace being prepared until nothing of it is left and what it did is saved.

What a role does in it is a `Part`: roles/ has one for each kind of work.
"""

import threading
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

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
from swarm_cafe.runner import halting, request
from swarm_cafe.runner.commands import Refused, answer_reminder, listed, reminder
from swarm_cafe.runner.containers import Container, ContainersFailed, Running, package_folders
from swarm_cafe.runner.desk import Shop, output
from swarm_cafe.runner.gates import BROKE, CHECK, STOPPED, GateRun, Held
from swarm_cafe.runner.image import SOCKET
from swarm_cafe.runner.talk import OVER, Account, Command, Ending, Talk
from swarm_cafe.runner.tool import Reply, Tool
from swarm_cafe.settings import Employee
from swarm_cafe.workflow.types import CODER, DEV_LEAD

LOOK = 0.1  # seconds between two looks at whether it has to stop
LAST_WORDS = 30.0  # seconds that an agent has to end its turn after it handed in; what it cost comes at the very end

KEPT = Commit | Review | Ask | CheckedAgainstMain | CheckResult | CiResult  # also when it comes too late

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

    # while it's halted, its workplace stays as it is

    def pause(self) -> Mapping[str, Any]:
        """What it has to know to go on, as JSON can have it."""
        ...

    def go_on(self, kept: Mapping[str, Any], checkout: Checkout) -> None:
        """Instead of `workplace` and `request`, with what `pause` gave. Raises `Lost`."""
        ...


class Session(Talk):
    """An agent at work in its container, whatever it's for. What that is, its subclasses say."""

    name: str  # what it's for, as you read it
    key: str  # begins the ID of all that it hands in

    starts_over = "the work"
    _part: Part

    def __init__(
        self,
        shop: Shop,
        number: int,
        employee: Employee,
        provider: Provider,
        secret: str,
        file: Path,
        before: halting.Paused | None = None,
    ):
        """`before`: a session that was halted, and goes on in this run."""
        super().__init__(file, Account(provider, employee.model, secret), shop.clock, before)
        self.employee = employee
        self.number = number
        self._shop = shop
        self._started = self._decided_at
        self._waited = 0.0  # seconds, for a slot
        self._waiting: datetime | None = None
        self._slots: list[str] = []  # who held them while the agent's command waited, as it may see that
        self._wish: Ending | None = None
        self._over = threading.Event()  # nothing in it may go on, also no gate
        self._checkout: Checkout | None = None
        self._container: Container | None = None  # as long as it has one
        self._request = ""
        self._names = 0
        self._late: list[str] = []  # what came of a gate that ran on after it was halted
        self.kept = None if before is None else before.folder  # where its session is, when it's halted

    # ---- what only one kind of them knows ---------------------------------------------------------------------------

    def _is_mine(self, core: Core) -> bool:
        """Whether what it does still counts."""
        raise NotImplementedError

    def _ended(self, ending: Ending) -> RunEnded:
        """What the core gets at the end."""
        raise NotImplementedError

    def _save_end(self, core: Core, given: RunEnded) -> None:
        core.hand_in(given)

    def _pause(self) -> dict[str, Any]:
        """What it has to know to go on, as JSON can have it."""
        raise NotImplementedError

    def _go_on(self, kept: Mapping[str, Any]) -> None:
        raise NotImplementedError

    # ---- for the loop -----------------------------------------------------------------------------------------------

    @property
    def checkout(self) -> Checkout | None:
        """Where it works. None: that isn't ready yet."""
        return self._checkout

    def stop(self, ending: Ending) -> None:
        """Doesn't wait for it. When it's halted, a gate that runs for it goes on, but not after any other end."""
        self._wish = self._wish or ending
        if self.halts and ending.reason != "halted":
            self._over.set()

    def run(self) -> None:
        """Returns when it's over and everything is saved."""
        try:
            self._work_on_it()
        except halting.Lost as lost:
            self._is_lost(str(lost))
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
        if self._before is not None:
            checkout = self._continued(self._before)
        else:
            checkout = self._begun()
        if self._wish is not None:
            self._decide(self._wish)
            return
        with shop.crew.agent(self.employee.name, shop.image_at(checkout.folder), ci=self._part.in_ci) as container:
            self._container = container
            try:
                if self._before is not None:
                    halting.put_back(container, self._before.folder)
                self._work_in(container, checkout)
            finally:
                self._container = None

    def _begun(self) -> Checkout:
        shop = self._shop
        self._checkout = checkout = self._part.workplace()
        wanted = shop.desk.ask(lambda core: core.chat.instructions())
        said = self._part.request()
        if self.employee.role in (DEV_LEAD, CODER):
            said = request.with_requirements(said, _requirements(shop.home.requirements))
        self._request = request.with_instructions(said, wanted)
        return checkout

    def _continued(self, before: halting.Paused) -> Checkout:
        """Its workplace is as it was. Raises `Lost`."""
        there = before.state
        try:
            its = there["checkout"]
            folders = {name: Path(folder) for name, folder in its["repositories"].items()}
            checkout = Checkout(Path(its["path"]), Path(its["folder"]), folders, tuple(its["conflicts"]))
            self._checkout = checkout
            if not self._shop.worktrees.is_still_there(checkout.folder):
                raise halting.Lost("its worktree is gone")
            self._part.go_on(there["part"], checkout)
            self._go_on(there["own"])
            self._names = there["names"]
            self._started -= timedelta(seconds=there["used"])
            again = halting.goes_on(there["why"], "\n\n".join(there["late"]))
            self._request = there["request"] or again
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise halting.Lost(f"what was kept of it can't be read: {error}") from None
        except (GitFailed, OSError) as error:
            raise halting.Lost(f"its workplace couldn't be checked: {error}") from None
        self.record.say("goes on", self._shop.clock(), run=self.number)
        return checkout

    def _work_in(self, container: Container, checkout: Checkout) -> None:
        """Returns when it has ended, with everything that it started here."""
        shop = self._shop
        _, variables = package_folders(
            shop.home.ci_caches if self._part.in_ci else shop.home.caches, container.image.tools
        )
        job = self._job(f"run-{self.number}", checkout.path, variables)
        tool = Tool(container.folder / Path(SOCKET).name, self._handle)
        try:
            running = container.run(job, self._heard)
            try:
                shop.reached("container started")
                self._watch(running)
            finally:
                running.kill()
        finally:
            if not self.halts:
                self._over.set()
            tool.close()  # it waits for a gate that goes on
        if self.halts and self._asked:
            self._keep(container)

    def _keep(self, container: Container) -> None:
        """Before the container is emptied."""
        shop, ending, checkout = self._shop, self._ending, self._checkout
        assert ending is not None and checkout is not None
        folder = shop.home.halted / str(self.number)
        self.kept = None
        halting.keep_session(container, folder, halting.without(self._account.secret))
        its = {"path": str(checkout.path), "folder": str(checkout.folder), "conflicts": checkout.conflicts}
        state = {
            "why": ending.why,
            "used": self._used(self._decided_at),
            "names": self._names,
            "late": self._late,
            "request": None if self._worked else self._request,  # it may not know it yet
            "checkout": its | {"repositories": {name: str(one) for name, one in checkout.repositories.items()}},
            "part": self._part.pause(),
            "own": self._pause(),
        }
        halting.keep_state(folder, state)
        self.kept = folder
        shop.reached("session kept")

    def _is_lost(self, why: str) -> None:
        """What is in the worktree stays."""
        with self._deciding:
            self.kept = None
            super()._is_lost(why)
            self._over.set()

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
        if self.halts and self.kept is None:  # its agent hadn't begun, so there is nothing to go on with
            ending = replace(ending, reason="stopped")
        halted = ending.reason == "halted"
        try:
            if not halted:
                self._part.over(ending)
        except (GitFailed, OSError) as error:
            shop.say(f"{self.name}: what it left in its worktree couldn't be put away. {error}")
        try:
            self.record.say("ended", shop.clock(), how=ending.how, why=ending.why)
            self.record.close()
        except OSError as error:
            shop.say(f"{self.name}: the end of its run couldn't be written. {error}")
        given = self._halted(ending) if halted else self._ended(ending)
        shop.desk.ask(lambda core: self._save_end(core, given))
        if halted:
            shop.reached("halted")
        if self._before is not None and self._before.folder != (self.kept if halted else None):
            try:
                halting.forget(self._before.folder)
            except OSError as error:  # the next start tries it again
                shop.say(f"{self.name}: what was kept of its session couldn't be removed. {error}")
        shop.say(f"{self.name}: {_said(ending)}")

    def _halted(self, ending: Ending) -> RunEnded:
        """What the core gets when it's halted. Whatever its work is, that isn't over."""
        assert self.kept is not None
        return RunEnded(
            id=f"run-{self.number}-halted",
            ticket=self._ticket_id,
            run=self.number,
            how=ending.how,
            cost=self.cost,
            why=ending.why,
            halted=str(self.kept),
        )

    @property
    def _ticket_id(self) -> int | None:
        return None

    def _decide(self, ending: Ending) -> None:
        """The first one counts."""
        with self._deciding:
            if self._ending is None:
                self._end_with(ending)
                # a gate that only waits for its turn doesn't go on for one that is halted
                if ending.how in ("failed", "interrupted") and (ending.reason != "halted" or self._waiting is not None):
                    self._over.set()

    def _time_is_up(self) -> bool:
        return self._used(self._shop.clock()) > self._part.limit.total_seconds()

    def _used(self, now: datetime) -> float:
        """How many seconds it has worked. Waiting for a slot doesn't count, and neither does a pause."""
        waiting = self._waiting
        waited = self._waited + (0.0 if waiting is None else (now - waiting).total_seconds())
        return (now - self._started).total_seconds() - waited

    # ---- what comes from its container ------------------------------------------------------------------------------

    @property
    def _role(self) -> str:
        return self.employee.role

    @property
    def _commands(self) -> Mapping[str, Command]:
        return self._part.commands

    def _first_request(self) -> str:
        return self._request

    def _begins_to_work(self) -> None:
        self._shop.reached("agent works")

    def _turn_ended(self, code: object) -> Reply:
        with self._deciding:
            return super()._turn_ended(code)

    def _account_refused(self, trouble: Trouble, ending: Ending) -> None:
        self._shop.refused(trouble, self.employee.model, self._account.secret)
        self._decide(ending)

    def _carry_out(self, verb: str, command: Callable[[], Reply]) -> Reply:
        self._slots = []
        try:
            reply = command()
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
        return self._over.is_set() or self.halts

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
                if how is MOVED_ON:  # else it has ended by itself, and still ends its turn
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
        paused: halting.Paused | None = None,
        kind: str = "",
    ):
        """`before`: how the last run for this ticket ended, if nothing was handed in. `order`: of its gates.
        `kind`: of its work, for whoever goes on with it."""
        super().__init__(shop, number, employee, provider, secret, file, paused)
        self.name = f"{ticket.level} {ticket.id}"
        self.key = f"work-{work.id}"
        self.ticket = ticket
        self.work = work
        self.before = before
        self._order = order
        self._kind = kind
        self._reminded = False
        self._read_until = number  # what was written on its ticket up to this event
        self._part = part(self)

    def _is_mine(self, core: Core) -> bool:
        work = core.work(self.ticket.id)
        return work is not None and work.id == self.work.id

    def _ended(self, ending: Ending) -> RunEnded:
        return ended(self.number, self.work, ending, self.cost)

    @property
    def _ticket_id(self) -> int | None:
        return self.ticket.id

    def _pause(self) -> dict[str, Any]:
        return {"reminded": self._reminded, "read_until": self._read_until, "kind": self._kind}

    def _go_on(self, kept: Mapping[str, Any]) -> None:
        self._reminded, self._read_until = kept["reminded"], kept["read_until"]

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
        if self.halts:  # no other one begins
            self._over.set()

        def now() -> str:
            nonlocal after
            after = files()
            return after

        def on_wait(begins: bool) -> None:
            now = self._shop.clock()
            if begins:
                self._waiting = now
                if self.halts:
                    self._over.set()
            elif self._waiting is not None:
                self._waited += (now - self._waiting).total_seconds()
                self._waiting = None

        def on_held(held: Held) -> None:
            self.record.say("waiting", self._shop.clock(), text=str(held))
            if (seen := held.for_agent()) not in self._slots[-1:]:
                self._slots.append(seen)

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
            on_wait=on_wait,
            on_held=on_held,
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
            if self.halts and result.why not in (STOPPED, BROKE):
                said = f"`{name}` {'passed' if result.ok else 'failed'} on the files as they were when it began."
                self._late.append(f"{said}\n\n{output(result)}".rstrip())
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
        paused: halting.Paused | None = None,
    ):
        """`messages`: what is new for it. `works`: what the employee is working on at the same time."""
        super().__init__(shop, number, employee, provider, secret, file, paused)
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
        return ended_without_work(self.number, None, ending, self.cost)

    def _pause(self) -> dict[str, Any]:
        return {"reminded": self._reminded, "messages": [message.id for message in self.messages]}

    def _go_on(self, kept: Mapping[str, Any]) -> None:
        self._reminded = kept["reminded"]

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


def _requirements(file: Path) -> str:
    """As they're saved now. Empty: none are."""
    try:
        return file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def ended(run: int, work: Work, ending: Ending, cost: float | None = None) -> RunEnded:
    then: FailedTry | Interrupted | None = None
    who: dict[str, Any] = {"id": "", "ticket": work.ticket, "role": work.role, "employee": work.employee}
    if ending.how == "failed":
        then = FailedTry(**who, text=ending.why)
    elif ending.reason is not None and ending.reason != "halted":
        then = Interrupted(**who, reason=ending.reason, text=ending.why)
    return RunEnded(
        id=f"work-{work.id}-ended",
        ticket=work.ticket,
        run=run,
        how=ending.how,
        cost=cost,
        then=then,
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
    )


# ---- small things ---------------------------------------------------------------------------------------------------


def _said(ending: Ending) -> str:
    """For you."""
    match ending.how:
        case "handed_in" | "asked":
            return ending.why
        case "failed":
            return f"failed, {ending.why}"
        case "interrupted":
            return f"{'halted' if ending.reason == 'halted' else 'interrupted'}, {ending.why}"
