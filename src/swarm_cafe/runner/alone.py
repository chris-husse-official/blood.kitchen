"""An agent that is in no team of a project: the assistant in `#help`, and the one that imports a project.

It has a container of its own, and works on one request until it's finished or its time is up. What that request is
about, and what its commands do, its role says.
"""

import threading
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from swarm_cafe.providers import Trouble
from swarm_cafe.runner import halting
from swarm_cafe.runner.agent import LAST_WORDS, LOOK
from swarm_cafe.runner.containers import Container, ContainersFailed, package_folders
from swarm_cafe.runner.crew import Thinker
from swarm_cafe.runner.image import SOCKET
from swarm_cafe.runner.talk import OVER, Account, Command, Ending, Talk
from swarm_cafe.runner.tool import Reply, Tool
from swarm_cafe.settings import Model


class Halts(Protocol):
    """The accounts, as far as an agent has to know them."""

    def refuses(self, provider: str, secret: str) -> Ending | None: ...

    def refused(
        self, provider: str, trouble: Trouble, *, model: Model | None = None, secret: str | None = None
    ) -> None: ...


class Role(Protocol):
    """What only one of them knows. All of it is called in threads of the agent's commands."""

    name: str  # by which it's called in what a refusal says

    @property
    def commands(self) -> Mapping[str, Command]: ...

    def request(self) -> str: ...

    def again(self) -> str:
        """What else it's told when it was halted and goes on."""
        ...

    def stopped(self) -> Reply | Ending:
        """Its turn has ended. What it's told so that it goes on, or how it ended."""
        ...


class Alone(Talk):
    starts_over = "it"

    def __init__(
        self,
        lives: Thinker,
        folder: Path,
        account: Account,
        file: Path,
        limit: timedelta,
        clock: Callable[[], datetime],
        stop: threading.Event,
        accounts: Halts,
        kept: Path,
    ):
        """`lives`: its container. `folder`: where it begins. `file`: what is said in it. `stop`: nobody needs it.
        `kept`: where its session is while it's halted. When there is one, this goes on with it."""
        super().__init__(file, account, clock, halting.paused(kept))
        self._lives = lives
        self._folder = folder
        self._limit = limit
        self._stop = stop
        self._its: Role | None = None
        self._paused = timedelta()  # what doesn't count as its time
        self._accounts = accounts
        self._kept = kept
        self._begun_at = self._decided_at
        self._late = ""  # what came of a command that ran on after it was halted

    def work(self, role: Role) -> Ending:
        """Returns when it's over and nothing of it is left."""
        self._its = role
        try:
            with self._lives.lent() as container:
                self._work_in(container)
        except (ContainersFailed, OSError) as error:
            self.end(Ending("failed", str(error)))
        except halting.Lost as lost:
            self._is_lost(str(lost))
        ending = self._ending
        assert ending is not None
        if ending.reason == "halted" and halting.paused(self._kept) is None:
            ending = self._ending = replace(ending, reason="stopped")  # it hadn't begun, so it starts over
        try:
            if ending.reason != "halted":
                halting.forget(self._kept)
            self.record.say("ended", self._clock(), how=ending.how, why=ending.why)
        finally:
            self.record.close()
        return ending

    def end(self, ending: Ending) -> None:
        """The first one counts."""
        self._decide(ending)

    def not_its_time(self, waited: timedelta) -> None:
        """Such as what the swarm needs to try something for it."""
        self._paused += waited

    # ---- its course -------------------------------------------------------------------------------------------------

    def _work_in(self, container: Container) -> None:
        if self._before is not None and not _is_whole(self._before.state):
            raise halting.Lost("what was kept of it can't be read")
        provider = self._account.provider
        _, variables = package_folders(self._lives.caches, container.image.tools)
        job = self._job(container.name, self._folder, variables)
        started = self._begun_at = self._clock()
        if self._before is not None:
            halting.put_back(container, self._before.folder)
            started = self._begun_at = started - timedelta(seconds=self._before.state["used"])
            self.record.say("goes on", self._clock())
        tool = Tool(container.folder / Path(SOCKET).name, self._handle)
        try:
            running = container.run(job, self._heard)
            try:
                while (code := running.wait(LOOK)) is None:
                    now = self._clock()
                    if self._ending is not None:
                        if self._stop.is_set() or (now - self._decided_at).total_seconds() > LAST_WORDS:
                            return
                    elif self._stop.is_set():
                        self.end(Ending("interrupted", "the swarm was stopped", "stopped"))
                    elif (halted := self._accounts.refuses(provider.name, self._account.secret)) is not None:
                        self.end(halted)
                        break
                    elif not self._busy.locked() and now - started - self._paused > self._limit:
                        minutes = round(self._limit.total_seconds() / 60)
                        self.end(Ending("failed", f"the time was up after {minutes} minutes"))
                self.end(Ending("failed", f"its container broke, with exit code {code}"))
            finally:
                running.kill()
        finally:
            tool.close()  # it waits for a command that goes on
        if self.halts and self._asked:
            self._keep(container)

    def _keep(self, container: Container) -> None:
        assert self._ending is not None
        halting.keep_session(container, self._kept, halting.without(self._account.secret))
        used = (self._decided_at - self._begun_at - self._paused).total_seconds()
        halting.keep_state(
            self._kept, {"why": self._ending.why, "used": max(used, 0.0), "late": self._late, "worked": self._worked}
        )

    # ---- what comes from its container ------------------------------------------------------------------------------

    @property
    def _about(self) -> Role:
        assert self._its is not None
        return self._its

    @property
    def _role(self) -> str:
        return self._about.name

    @property
    def _commands(self) -> Mapping[str, Command]:
        return self._about.commands

    def _first_request(self) -> str:
        if self._before is None or not self._before.state["worked"]:
            return self._about.request()
        said = halting.goes_on(self._before.state["why"], self._before.state["late"])
        return f"{said}\n{self._about.again()}".rstrip() + "\n"

    def _stopped_by_itself(self) -> Reply:
        said = self._about.stopped()
        if isinstance(said, Ending):
            self._decide(said)
            return OVER
        self._trouble = None
        return said

    def _account_refused(self, trouble: Trouble, ending: Ending) -> None:
        self._decide(ending)
        its = self._account
        self._accounts.refused(its.provider.name, trouble, model=its.model, secret=its.secret)

    def _carry_out(self, verb: str, command: Callable[[], Reply]) -> Reply:
        reply = command()
        if self.halts:
            self._late = f"`swarm {verb}` said:\n\n{reply.text}"
        return reply


def _is_whole(state: Mapping[str, Any]) -> bool:
    """It has everything that `_keep` writes."""
    kinds = {"why": str, "used": (int, float), "late": str, "worked": bool}
    return all(isinstance(state.get(name), kind) for name, kind in kinds.items())
