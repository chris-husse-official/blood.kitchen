"""What runs and merges share: the way to the core, and the gates."""

import queue
from collections.abc import Callable, Sequence
from concurrent.futures import Future
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from threading import Event
from typing import Any

from swarm_cafe.chat.chat import Place
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import GateEnded
from swarm_cafe.core.told import Told
from swarm_cafe.home import Home
from swarm_cafe.repo.epics import Epics
from swarm_cafe.repo.worktrees import Checkout, Worktrees
from swarm_cafe.runner.containers import Container
from swarm_cafe.runner.crew import Crew
from swarm_cafe.runner.gates import BROKE, CHECK, STOPPED, TAIL, VERIFY, GateRun, Gates
from swarm_cafe.runner.machine import Machine
from swarm_cafe.runner.service import Service
from swarm_cafe.settings import Settings
from swarm_cafe.workflow.types import ENGINEERING_MANAGER, Level

WIDEST = 2000  # characters of a line of a gate's output that an agent gets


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
    epics: Epics
    crew: Crew
    machine: Machine
    gates: Gates
    service: Service  # where main and the merge requests are
    clock: Callable[[], datetime]
    say: Callable[[str], None]  # for you
    reached: Callable[[str], None]  # tests stop the swarm at these points

    def tell(self, ticket: int, key: str, text: str) -> None:
        """What you have to know about a ticket: once on it, and once in the terminal, with its number."""
        told = Told(key, text, place=Place(ticket=ticket), author=ENGINEERING_MANAGER)
        self.desk.ask(lambda core: core.chat.tell(told))
        if self.service.is_new(key):
            self.say(f"for you: #{ticket}: {text}")

    def check(
        self,
        ticket: int,
        tree: str,
        checkout: Callable[[], Checkout],
        now: Callable[[], str],
        *,
        order: tuple[int, int, int],
        run: int | None = None,
        container: Container | None = None,
        on_line: Callable[[str], None] = lambda _: None,
        on_wait: Callable[[bool], None] = lambda _: None,
        stop: Event,
    ) -> GateRun | None:
        """The gate `check`. When it passes on files that change meanwhile, whoever asked for it says so."""
        given = (ticket, tree, checkout, now)
        return self.gate(
            CHECK, *given, order=order, run=run, container=container, on_line=on_line, on_wait=on_wait, stop=stop
        )

    def gate(
        self,
        name: str,
        ticket: int,
        tree: str,
        checkout: Callable[[], Checkout],
        now: Callable[[], str],
        *,
        order: tuple[int, int, int],
        run: int | None = None,
        container: Container | None = None,
        on_line: Callable[[str], None] = lambda _: None,
        on_wait: Callable[[bool], None] = lambda _: None,
        stop: Event,
    ) -> GateRun | None:
        """None: it has passed on exactly this content before. Only one at a time for each ticket.

        `now` gives the tree of the files as they are. It's asked after a pass, which is only saved when they're still
        the same: otherwise nobody knows what it passed on. For the whole suite of an epic that is a failure, and it
        names the files. That of a task has passed without them, but nothing is saved, so that the epic's own suite
        still runs on the same content. `order` says who gets a slot first. `container`: that of the agent that runs
        it, if one does.
        """
        command = self.settings.gates[name].command
        assert command is not None  # nothing starts before it's set
        if self.desk.ask(lambda core: core.passed(name, command, tree)):
            return None
        number = self._number(ticket)
        place = self.desk.ask(lambda core: core.place(ticket))
        assert place is not None
        what = f"{place.level} {ticket}"

        def heard(line: str) -> None:
            on_line(line)
            self.reached("gate runs")

        given = (name, checkout(), tree, number)
        result = self.gates.run(
            *given, container=container, what=what, order=order, on_line=heard, on_wait=on_wait, stop=stop
        )
        if result.why in (STOPPED, BROKE):
            return result  # which says nothing about the content
        after = now() if result.ok else tree
        if after != tree and name == VERIFY:
            files = ", ".join(self.worktrees.changed(tree, after))
            if place.level == Level.TASK:
                why = f"These files changed while {VERIFY} ran, and that is left out: {files}"
                result = replace(self._ends_with(result, why), left_out=True)
            else:  # nobody knows on what it passed
                why = f"These files changed while {VERIFY} ran, so its pass doesn't count: {files}"
                result = replace(self._ends_with(result, why), ok=False)
        if not result.ok or after == tree:
            ended = GateEnded(
                id=f"gate-{number}",
                ticket=ticket,
                gate=name,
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

    def _ends_with(self, result: GateRun, line: str) -> GateRun:
        """The same with one more line at the end of its output."""
        with result.file.open("a", encoding="utf-8") as log:
            log.write(line + "\n")
        return replace(result, lines=result.lines + 1, tail=(*result.tail, line)[-TAIL:])

    def _number(self, ticket: int) -> str:
        """The first one without a log. A gate that was killed has one too."""
        n = 1
        while (self.home.gates / f"{ticket}-{n}.log").exists():
            n += 1
        return f"{ticket}-{n}"


def output(result: GateRun) -> str:
    """The end of what a gate printed, and how much came before."""
    end = the_end(result.tail, result.lines)
    return "\n".join(part for part in (end, f"({result.why})" if result.why else "") if part)


def logged(file: Path, *, all_of_it: bool = False) -> str:
    """The same from its file, for whoever goes on after a restart. `all_of_it`: each of its parts is an end already."""
    _, *lines = file.read_text(encoding="utf-8", errors="replace").splitlines()  # the first one says what it ran on
    return the_end(lines if all_of_it else lines[-TAIL:], len(lines))


def the_end(tail: Sequence[str], count: int) -> str:
    """The last ones of so many lines, none of them endless."""
    lines = [line if len(line) <= WIDEST else f"{line[:WIDEST]} …" for line in tail]
    if count > len(lines):
        lines.insert(0, f"(the last {TAIL} of {count} lines, {count - len(lines)} came before)")
    return "\n".join(lines)
