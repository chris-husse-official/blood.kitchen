"""What an agent in its container and the swarm say to each other, whatever it works on.

The program beside the agent (inside/agent.py) sends each of its lines, asks for its request, and says when its turn has
ended. Everything else is a command of the agent.
"""

import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, cast

from swarm_cafe.providers import Provider, Trouble
from swarm_cafe.runner import halting
from swarm_cafe.runner.commands import Misused, Refused, listed, refusal
from swarm_cafe.runner.containers import Job
from swarm_cafe.runner.image import INSIDE, PYTHON, SOCKET
from swarm_cafe.runner.record import Record, cost_of
from swarm_cafe.runner.tool import Reply, Request
from swarm_cafe.settings import Model

OVER = Reply(False, "This run is over. Stop now.", ends=True)

type Command = Callable[[list[str]], Reply]  # with the words after it
type Reason = Literal["stopped", "crashed", "halted", "moved_on"]  # "halted": its session can go on


@dataclass(frozen=True)
class Ending:
    how: Literal["handed_in", "asked", "failed", "interrupted"]
    why: str
    reason: Reason | None = None  # only when it was interrupted


HALTED = Ending("interrupted", "its account is used up", "halted")  # no failed try, and no result
SIGN_IN_REFUSED = Ending("interrupted", "its sign-in was refused", "halted")


def because_of(trouble: Trouble) -> Ending:
    """How a run ends when that is why the model didn't answer."""
    if trouble.kind == "passing":
        return Ending("failed", trouble.text)
    return HALTED if trouble.kind == "usage_limit" else SIGN_IN_REFUSED


@dataclass(frozen=True)
class Account:
    """What an agent works with."""

    provider: Provider
    model: Model
    secret: str


class Talk:
    """One agent's. What it's about, and what else happens when it ends, its subclasses say."""

    starts_over: str  # what does when its session is lost, as people read it

    def __init__(self, file: Path, account: Account, clock: Callable[[], datetime], before: halting.Paused | None):
        """`file`: what is said in it. `before`: a session that was halted, and goes on."""
        self.record = Record(file, account.secret)
        self.cost: float | None = None
        self._account = account
        self._clock = clock
        self._before = before
        self._deciding = threading.RLock()  # it ends in one way only
        self._ending: Ending | None = None
        self._decided_at = clock()
        self._busy = threading.Lock()  # an agent can start several commands at once, but they work on the same files
        self._files: Mapping[str, str] = {}  # what the words of the current command name
        self._trouble: Trouble | None = None
        self._asked = False  # the agent has its request
        self._worked = False  # it has said something about its work

    # ---- what only its subclasses know. All of it is called in threads of the agent's commands ----------------------

    @property
    def _role(self) -> str:
        """By which it's called in what a refusal says."""
        raise NotImplementedError

    @property
    def _commands(self) -> Mapping[str, Command]:
        raise NotImplementedError

    def _first_request(self) -> str:
        raise NotImplementedError

    def _stopped_by_itself(self) -> Reply:
        """Its turn has ended, and it hasn't said that it's finished."""
        raise NotImplementedError

    def _account_refused(self, trouble: Trouble, ending: Ending) -> None:
        """Has to end it like that, and to tell all others that have the same account."""
        raise NotImplementedError

    def _begins_to_work(self) -> None:
        """It has said the first thing about its work."""

    def _carry_out(self, verb: str, command: Callable[[], Reply]) -> Reply:
        """One command at a time."""
        return command()

    # ---- how it ends ------------------------------------------------------------------------------------------------

    @property
    def decided(self) -> bool:
        return self._ending is not None

    @property
    def halts(self) -> bool:
        """It's being halted, or is."""
        return self._ending is not None and self._ending.reason == "halted"

    def _decide(self, ending: Ending) -> None:
        """The first one counts."""
        with self._deciding:
            if self._ending is None:
                self._end_with(ending)

    def _end_with(self, ending: Ending) -> None:
        why = self.record.clean(ending.why)
        self._decided_at = self._clock()  # before the ending, as others read them without the lock
        self._ending = Ending(ending.how, why, ending.reason)

    def _is_lost(self, why: str) -> None:
        """Its work starts over, as after a crash, however it has ended."""
        text = f"its session couldn't be continued, so {self.starts_over} starts over: {why}"
        with self._deciding:
            self._end_with(Ending("interrupted", text, "crashed"))

    # ---- what comes from its container ------------------------------------------------------------------------------

    def _job(self, name: str, folder: Path, variables: Mapping[str, str]) -> Job:
        provider, model = self._account.provider, self._account.model
        goes_on = {} if self._before is None else {halting.GOES_ON: "1"}
        return Job(
            name=name,
            command=(PYTHON, f"{INSIDE}/agent.py", model.effort or "", *provider.agent(model)),
            folder=folder,
            variables={**variables, "SWARM_SOCKET": SOCKET, **goes_on},
            secrets={provider.secret_variable: self._account.secret},
        )

    def _heard(self, line: str) -> None:
        message = self.record.heard(line)
        self._trouble = self._account.provider.trouble(message) or self._trouble
        self.cost = cost_of(message) or self.cost
        if self._before is not None and message.get("method") == "session/new":
            self._is_lost("the agent began a new one")
        if message.get("method") == "session/update" and not self._worked:
            self._worked = True
            self._begins_to_work()

    def _handle(self, given: Request) -> Reply:
        try:
            match given.verb:
                case "line":
                    self._heard(str(given.arguments.get("text", "")))
                    return Reply(True, "")
                case "request":
                    self._asked = True
                    return Reply(True, self._first_request())
                case "turn-ended":
                    return self._turn_ended(given.arguments.get("code"))
                case verb:
                    return self._command(verb, given.arguments)
        except Exception as error:
            self._decide(Ending("failed", f"{type(error).__name__}: {error}"))
            return Reply(False, f"The swarm couldn't do that, so this run is over: {error}", ends=True)

    def _turn_ended(self, code: object) -> Reply:
        """It has stopped by itself. Whether it goes on is the answer."""
        if self._ending is not None:
            return OVER
        if code == 0:
            return self._stopped_by_itself()
        if self._trouble is not None:
            ending = because_of(self._trouble)
            if ending.reason == "halted":
                self._account_refused(self._trouble, ending)
            else:
                self._decide(ending)
        elif self._before is not None and not self._worked:
            self._is_lost(f"the agent couldn't load it, with exit code {code}")
        else:
            self._decide(Ending("failed", f"the agent broke, with exit code {code}. The end of its file says more"))
        return OVER

    def _command(self, verb: str, given: Mapping[str, Any]) -> Reply:
        there, clean = self._commands, self.record.clean
        if verb == "help":
            return Reply(True, f"The commands are {listed(there)}. Your instructions have an example of each.")
        if (refused := refusal(self._role, verb, there)) is not None:
            return Reply(False, refused)
        words, files = given.get("words"), given.get("files")
        said = cast(list[object], words) if isinstance(words, list) else []
        texts = cast(dict[str, object], files) if isinstance(files, dict) else {}

        def command() -> Reply:
            try:
                return there[verb]([clean(str(word)) for word in said])
            except (Refused, Misused) as error:
                return Reply(False, str(error))

        with self._busy:
            if self._ending is not None:
                return OVER
            self._files = {clean(name): clean(str(text)) for name, text in texts.items()}
            return self._carry_out(verb, command)

    def file(self, name: str) -> str:
        """What is in a file that the current command names. It can be anywhere in the container."""
        if name not in self._files:
            raise Refused(f"there is no file {name}, or it's larger than 1 MB")
        return self._files[name]
