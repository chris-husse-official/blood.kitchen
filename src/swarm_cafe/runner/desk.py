"""What runs and merges share: the way to the core, and check."""

import queue
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from datetime import datetime
from threading import Event
from typing import Any

from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import GateEnded
from swarm_cafe.home import Home
from swarm_cafe.repo.worktrees import Checkout, Worktrees
from swarm_cafe.runner.containers import Containers
from swarm_cafe.runner.gates import BROKE, STOPPED, TAIL, GateRun, Gates
from swarm_cafe.settings import Settings

CHECK = "check"
WIDEST = 2000  # characters of a line of check's output that an agent gets


class Desk:
    """The loop's thread is the only one that uses the core. All others ask here, and wait."""

    def __init__(self, core: Core):
        self._core = core
        self._asked: queue.SimpleQueue[tuple[Callable[[Core], Any], Future[Any]]] = queue.SimpleQueue()

    def ask[T](self, call: Callable[[Core], T]) -> T:
        answer = Future[T]()
        self._asked.put((call, answer))
        return answer.result()

    def work_off(self, wait: float) -> None:
        """Everything that was asked. Only the loop's thread calls this. It waits so many seconds for the first one."""
        try:
            call, answer = self._asked.get(timeout=wait) if wait else self._asked.get_nowait()
            while True:
                try:
                    answer.set_result(call(self._core))
                except Exception as error:
                    answer.set_exception(error)
                call, answer = self._asked.get_nowait()
        except queue.Empty:
            pass


@dataclass(frozen=True)
class Shop:
    """All that a run or a merge works with."""

    desk: Desk
    settings: Settings
    home: Home
    worktrees: Worktrees
    containers: Containers
    gates: Gates
    clock: Callable[[], datetime]
    say: Callable[[str], None]  # for you
    reached: Callable[[str], None]  # tests stop the swarm at these points

    def check(
        self,
        ticket: int,
        tree: str,
        checkout: Callable[[], Checkout],
        now: Callable[[], str],
        *,
        run: int | None = None,
        on_line: Callable[[str], None] = lambda _: None,
        on_wait: Callable[[bool], None] = lambda _: None,
        stop: Event,
    ) -> GateRun | None:
        """None: it has passed on exactly this content before. Only one at a time for each ticket.

        `now` gives the tree of the files as they are. It's asked after a pass, which is only saved when they're still
        the same: otherwise nobody knows what it passed on.
        """
        command = self.settings.gates[CHECK].command
        if self.desk.ask(lambda core: core.passed(CHECK, command, tree)):
            return None
        number = self._number(ticket)

        def heard(line: str) -> None:
            on_line(line)
            self.reached("gate runs")

        result = self.gates.run(CHECK, checkout(), tree, number, on_line=heard, on_wait=on_wait, stop=stop)
        # a gate without a result says nothing about the content, and neither does a pass on files that changed
        if result.why not in (STOPPED, BROKE) and (not result.ok or now() == tree):
            ended = GateEnded(
                id=f"gate-{number}",
                ticket=ticket,
                gate=CHECK,
                command=command,
                tree=tree,
                ok=result.ok,
                waited=result.waited,
                seconds=result.seconds,
                file=str(result.file),
                run=run,
            )
            self.desk.ask(lambda core: core.hand_in(ended))
        return result

    def _number(self, ticket: int) -> str:
        """The first one without a log. A gate that was killed has one too."""
        n = 1
        while (self.home.gates / f"{ticket}-{n}.log").exists():
            n += 1
        return f"{ticket}-{n}"


def output(result: GateRun) -> str:
    """The end of what a gate printed, and how much came before."""
    lines = [line if len(line) <= WIDEST else f"{line[:WIDEST]} …" for line in result.tail]
    if result.lines > len(lines):
        lines.insert(0, f"(the last {TAIL} of {result.lines} lines, {result.lines - len(lines)} came before)")
    if result.why:
        lines.append(f"({result.why})")
    return "\n".join(lines)
