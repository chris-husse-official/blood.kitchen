"""The process is killed after everything that a conversation saves, and it ends with the same messages each time."""

import json
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from checks import stamp
from swarm_cafe.chat.chat import Newer, Place, Post, React, RunFacts, SessionWait
from swarm_cafe.chat.team import HUMAN, Team
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import RunEnded
from swarm_cafe.store.db import Store
from swarm_cafe.workflow.types import CODER, DEV_LEAD, QA_LEAD
from tests.crash.run_epic import Disk, dies_with_a_copy

pytestmark = pytest.mark.crash

LEAD, ADA, QUINN = "dev lead", "Ada", "Quinn"
TEAM = Team.of({LEAD: DEV_LEAD, ADA: CODER, QUINN: QA_LEAD}, {"dev": [LEAD, ADA, QUINN]})
FACTS = RunFacts(provider="claude", model="sonnet", effort="low", file="run.ndjson")
SHARES = 4  # of the crashes, so that they run side by side
RECOVERS = 4  # so many changes after a start it's killed again


@dataclass(frozen=True)
class Line:
    author: str
    where: str  # `#dev`, or the text of a message in the thread
    text: str
    replaces: str | None = None  # the text of that message
    at_once: bool = False  # it doesn't wait until all is quiet


ASKED = "@ada and @dev-lead, how far is the import?"
MEANWHILE = "@ada and is it tested?"  # while Ada prepares its answer
AFTERWARDS = "@ada and when is it done?"  # when it has answered, but is still there
TYPO = "The import has 2 tables"
CORRECTED = "The import has 3 tables"
SLOW = "The import takes an hour"
OLD = "The import reads the old table"
OVER = "@ada, @dev-lead and @quinn, that's all"
LAST = "Good night"  # which wakes nobody any more
LINES = [
    Line(HUMAN, "#dev", ASKED),
    Line(QUINN, "#dev", SLOW),
    Line(ADA, "#dev", OLD, at_once=True),
    Line(LEAD, ASKED, "Good to know", at_once=True),
    Line(HUMAN, "#dev", TYPO),
    Line(HUMAN, TYPO, CORRECTED, replaces=TYPO, at_once=True),
    Line(HUMAN, "#general", OVER),
]
WAKES = {SLOW: [LEAD], OLD: [LEAD, QUINN], TYPO: [QUINN], CORRECTED: [QUINN]}  # what a model says. Of others: nobody
SAYS = {  # what an employee writes about a message that is new for it
    (ADA, ASKED): "It reads all but one table",
    (LEAD, ASKED): "The plan is done",
    (ADA, MEANWHILE): "All of it is tested",
    (ADA, AFTERWARDS): "Today",
    (LEAD, SLOW): "Then it needs an index",
    (LEAD, OLD): "It goes with the next task",
    (QUINN, CORRECTED): "I test all 3",
    (QUINN, OVER): LAST,
}


class Conversation:
    """What was open when it was killed is ended first, as the swarm does. Then it goes on from what is saved."""

    def __init__(self, path: Path, on_commit: Callable[[], None] = lambda: None, *, forgets: bool = False):
        """`forgets`: an employee isn't told what it has done in a session that broke off."""
        self._forgets = forgets
        self.store = Store.open(path, on_commit=on_commit)
        ((last,),) = self.all("SELECT max(at) FROM event")
        self._now = datetime.fromisoformat(last) if last else datetime(2026, 1, 1, tzinfo=UTC)
        self.core = Core(self.store, lambda: self._now, team=TEAM)
        self.chat = self.core.chat
        for run in self.core.open_runs():
            ending = RunEnded(id=f"run-{run.id}-ended", run=run.id, how="interrupted", why="It was killed")
            if run.chat == "call":
                self.chat.end_call(run.id, ending, None)
            else:
                self.chat.end_session(run.id, ending)

    def all(self, query: str, *values: Any) -> list[tuple[Any, ...]]:
        with self.store.transaction() as con:
            return [tuple(row) for row in con.execute(query, values)]

    def play(self) -> None:
        """All that is said. What was said before a crash is known already."""
        for line in LINES:
            if not line.at_once:
                self._until_quiet()
            self._say(line)
        self.chat.hand_in(React("reaction", HUMAN, self._number(SAYS[ADA, ASKED]), "👍"))
        self._until_quiet()

    def _say(self, line: Line) -> None:
        replaces = None if line.replaces is None else self._number(line.replaces)
        self.chat.hand_in(Post(f"line: {line.text}", line.author, self._place(line.where), line.text, replaces))

    def _number(self, text: str) -> int:
        return self.all("SELECT min(id) FROM chat_message WHERE text = ?", text)[0][0]

    def _place(self, where: str) -> Place:
        if where.startswith("#"):
            return Place(where.removeprefix("#"))
        place = self.chat.place_of(self._number(where))
        assert place is not None
        return place

    def _until_quiet(self) -> None:
        while True:
            call, sessions = self.chat.call(), self.chat.sessions()
            times = [one.not_before for one in (call, *sessions) if one is not None]
            if not times:
                return
            if None not in times:
                self._now = max(self._now, min(time for time in times if time is not None))
            if call is not None and (call.not_before is None or call.not_before <= self._now):
                self._call([message.id for message in call.messages])
            due = [one for one in sessions if one.not_before is None or one.not_before <= self._now]
            started = [(self._start(one), one) for one in due]  # all of them are there at once
            for run, one in started:
                self._answer(run, one)

    def _call(self, messages: list[int]) -> None:
        run = self.chat.start_call(f"call-{messages[0]}-{self.core.last_event()}", FACTS)
        chosen = {number: WAKES.get(self._text(number), []) for number in messages}
        self.chat.end_call(run, RunEnded(id=f"run-{run}-ended", run=run, how="handed_in"), chosen)

    def _text(self, number: int) -> str:
        return self.all("SELECT text FROM chat_message WHERE id = ?", number)[0][0]

    def _start(self, one: SessionWait) -> int:
        id = f"session-{one.employee}-{self.core.last_event()}"
        return self.chat.start_session(id, FACTS, one.employee, [message.id for message in one.messages])

    def _answer(self, run: int, wait: SessionWait) -> None:
        """It goes through what is new, also through what comes meanwhile, and says what it has to say once."""
        me, new = wait.employee, list(wait.messages)
        done = [] if self._forgets else self.chat.begun(run)
        for message in new:
            text = SAYS.get((me, message.text))
            if text is None:
                continue
            if message.text == ASKED and me == ADA:
                self._say(Line(HUMAN, ASKED, MEANWHILE))
            sent = any(one.endswith(f": {text}") for one in done)
            while not sent:
                try:
                    self.chat.hand_in(Post(f"chat-{run}-{text}", me, message.place, text, run=run))
                    sent = True
                except Newer as error:
                    new += error.messages
            self.chat.hand_in(React(f"chat-{run}-seen-{message.id}", me, message.id, "👀"))
            if message.text == ASKED and me == ADA:
                self._say(Line(HUMAN, ASKED, AFTERWARDS))
        self.chat.end_session(run, RunEnded(id=f"run-{run}-ended", run=run, how="handed_in"))


# the numbers of messages and runs depend on what broke off, and their texts don't
SAVED = {
    "messages": """SELECT m.author, m.channel, t.text, m.text, r.text FROM chat_message m
      JOIN chat_message t ON t.id = m.thread LEFT JOIN chat_message r ON r.id = m.replaces""",
    "tags": "SELECT m.text, x.employee, x.wakes FROM chat_tag x JOIN chat_message m ON m.id = x.message",
    "reactions": "SELECT m.text, x.author, x.emoji FROM chat_reaction x JOIN chat_message m ON m.id = x.message",
    "wake-ups": """SELECT m.text, x.employee, x.why, x.dropped FROM chat_wake x
      JOIN chat_message m ON m.id = x.message""",
    "called": "SELECT m.text FROM chat_called x JOIN chat_message m ON m.id = x.message",
    "handled": """SELECT m.text, x.employee, r.how FROM chat_handled x JOIN chat_message m ON m.id = x.message
      JOIN run r ON r.id = x.run""",
    "held": "SELECT employee, place FROM chat_holds",
    "open": "SELECT id FROM run WHERE ended IS NULL",
}
type Saved = dict[str, list[tuple[Any, ...]]]


def saved(con: sqlite3.Connection) -> Saved:
    return {name: sorted((tuple(row) for row in con.execute(query)), key=repr) for name, query in SAVED.items()}


def end(path: Path, on_commit: Callable[[], None] = lambda: None, *, forgets: bool = False) -> Saved:
    """Starts it with what is there, and plays on to the end."""
    there = Conversation(path, on_commit, forgets=forgets)
    try:
        there.play()
        with there.store.transaction() as con:
            return saved(con)
    finally:
        there.store.close()


# ---- the crashes ----------------------------------------------------------------------------------------------------


@dataclass
class Crashes:
    changes: int = 0  # so many commits left something new on the disk
    played: int = 0  # so often it was started again after one of those
    again: int = 0  # and so often after a crash during the recovery
    different: list[str] = field(default_factory=list[str])  # the crashes after which it didn't end the same way


def crashes(folder: Path, share: int, of: int, *, forgets: bool) -> Crashes:
    """Kills it after every commit that changed something, and then again after each of the first ones of the recovery.

    `share` picks one in `of` of the first crashes.
    """
    expected = end(folder / "expected.db")
    seen = Crashes()

    def goes_on(path: Path, name: str, on_commit: Callable[[], None] = lambda: None) -> None:
        try:
            now = end(path, on_commit, forgets=forgets)
            wrong = [what for what in expected if now[what] != expected[what]]
            if wrong:
                seen.different.append(f"after {name} it ends with other {', '.join(wrong)}")
        except Exception as error:  # the other crashes are still tried
            seen.different.append(f"after {name} it doesn't go on: {type(error).__name__}: {error}")

    def copied(disk: Disk, name: str) -> Path:
        crashed = folder / name
        crashed.mkdir()
        return dies_with_a_copy(disk, crashed)

    def recovers(first: Path, name: str) -> None:
        disk, changes = Disk(first), 0
        disk.changed()  # what is there already is no change

        def crash_again() -> None:
            nonlocal changes
            if changes == RECOVERS or not disk.changed():
                return
            changes += 1
            second = copied(disk, "second")
            seen.again += 1
            goes_on(second, f"{name} and change {changes} of the recovery")
            shutil.rmtree(second.parent)

        goes_on(first, name, crash_again)

    disk = Disk(folder / "swarm.db")

    def crash() -> None:
        if not disk.changed():
            return
        seen.changes += 1
        if seen.changes % of == share:
            first = copied(disk, "first")
            seen.played += 1
            recovers(first, f"change {seen.changes}")
            shutil.rmtree(first.parent)

    end(disk.path, crash, forgets=forgets)
    return seen


def in_a_process(folder: str, share: int, of: int, forgets: bool) -> None:
    print(json.dumps(asdict(crashes(Path(folder), share, of, forgets=forgets))))


def crash_in_a_process(folder: Path, share: int, of: int, *, forgets: bool = False) -> Crashes:
    """In a process of its own, since pytest-xdist has threads, and a fork doesn't go with those."""
    call = f"in_a_process({str(folder)!r}, {share}, {of}, {forgets})"
    command = [sys.executable, "-c", f"from tests.chat.test_crashes import in_a_process; {call}"]
    done = subprocess.run(command, cwd=stamp.ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return Crashes(**json.loads(done.stdout))


def test_the_conversation_without_a_crash(in_memory: Path):
    """It has all that a crash could break."""
    there = end(in_memory / "swarm.db")
    texts = [text for _, _, _, text, _ in there["messages"]]
    assert sorted(texts) == sorted([*(line.text for line in LINES), MEANWHILE, AFTERWARDS, *SAYS.values()])
    assert (HUMAN, "dev", TYPO, CORRECTED, TYPO) in there["messages"]
    assert (SAYS[ADA, ASKED], HUMAN, "👍") in there["reactions"]
    assert {(why, name) for _, name, why, _ in there["wake-ups"]} >= {("tag", ADA), ("tag", LEAD), ("model", QUINN)}
    everyone = {(text, name) for text in texts if text != LAST for name in (ADA, LEAD, QUINN)}
    own = {(text, author) for author, _, _, text, _ in there["messages"]}
    assert {(text, name) for text, name, _ in there["handled"]} == everyone - own
    assert {how for *_, how in there["handled"]} == {"handed_in"} and there["held"] == there["open"] == []


@pytest.mark.parametrize("share", range(SHARES))
@pytest.mark.rule("R11.1-1", "R11.1-2", "R11.1-3")
def test_it_ends_the_same_after_a_crash_at_any_commit(in_memory: Path, share: int):
    seen = crash_in_a_process(in_memory, share, SHARES)
    assert seen.different == []
    assert seen.changes > 40 and seen.played == len(range(share or SHARES, seen.changes + 1, SHARES))
    assert seen.again > seen.played


def test_an_employee_that_says_it_twice_is_found(in_memory: Path):
    seen = crash_in_a_process(in_memory, 0, SHARES, forgets=True)
    assert seen.different and all("messages" in one for one in seen.different)
    assert len(seen.different) < seen.played + seen.again
