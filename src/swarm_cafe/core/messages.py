"""What you say to the product manager and what it says to you, until there is a chat. And what you have to know.

Only `Tell`, `Say` and the command `tickets` use the messages. The functions that read also work beside the swarm.
"""

import sqlite3
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from swarm_cafe.core import runs, shown
from swarm_cafe.core.inputs import Say, need
from swarm_cafe.core.steps import insert
from swarm_cafe.core.waiting import questions
from swarm_cafe.store import facts as stored
from swarm_cafe.workflow.epic import not_agreed, unwritten
from swarm_cafe.workflow.shared import TRIES
from swarm_cafe.workflow.types import OWNER, PRODUCT_MANAGER, SWARM, Facts, Level, Machine, State

type UsedAs = Literal["agreement", "approval", "answer"]
MERGED = 5  # so many epics are told as merged, the last ones
BUG = "swarm.cafe has a bug"  # how the reason begins of a ticket whose step the database refused


@dataclass(frozen=True)
class Message:
    id: int
    ticket: int | None
    sender: str
    text: str
    used_as: UsedAs | None  # what a ticket waited for
    used_for: int | None  # that ticket. It can be one below the epic that the message is about
    handled_by: int | None  # a run of the product manager. None: it's new
    at: datetime


@dataclass(frozen=True)
class Use:
    used_as: UsedAs
    ticket: int


@dataclass(frozen=True)
class Told:
    """Something you have to know, for as long as it holds. The key is another one when it happens again."""

    key: str
    text: str
    line: str | None = None  # what the outbox has for it, when it's only said once. It's sent when you were told
    said: bool = False  # which the outbox knows


# ---- what a message counts as ---------------------------------------------------------------------------------------


def use(con: sqlite3.Connection, ticket: int) -> Use | None:
    """What a message about this ticket settles now, once a model has looked at it. None: nothing."""
    facts = stored.load(con, ticket)
    own = _waits_for_you(facts)
    if own is not None:
        return Use(own, ticket)
    below = _asks_you_below(con, facts)
    return Use("answer", below[0][0]) if len(below) == 1 else None


def several(con: sqlite3.Connection, ticket: int) -> list[tuple[int, str]]:
    """The tickets below an epic that ask you something, when nobody can know which one a message to it is for."""
    facts = stored.load(con, ticket)
    below = _asks_you_below(con, facts)
    return below if _waits_for_you(facts) is None and len(below) > 1 else []


def _waits_for_you(facts: Facts) -> UsedAs | None:
    me = facts.ticket
    if me.state == State.BLOCKED:
        if me.blocked_by == "needs-approval":
            return "approval" if facts.epic.approval == "owner" else None
        asked = facts.question.asked if facts.question is not None else None
        return "answer" if asked == OWNER and me.id not in facts.answered else None
    # once it's Ready, a yes to what changed counts at once. So the product manager judges it, and not a model
    backlog = me.level == Level.EPIC and me.state == State.BACKLOG and not me.from_improvement
    return "agreement" if backlog and unwritten(facts) is None else None


def _asks_you_below(con: sqlite3.Connection, facts: Facts) -> list[tuple[int, str]]:
    if facts.ticket.level != Level.EPIC:
        return []
    found: list[tuple[int, str]] = []
    for one in facts.tickets.values():
        if one.id == facts.ticket.id or one.state != State.BLOCKED:
            continue
        there = stored.load(con, one.id)
        if _waits_for_you(there) == "answer":
            assert there.question is not None
            found.append((one.id, there.question.text or ""))
    return found


# ---- the messages ---------------------------------------------------------------------------------------------------


def say(con: sqlite3.Connection, event: int, given: Say) -> None:
    need(given.text.strip(), "the message is empty")
    if given.ticket is not None:
        need(shown.place(con, given.ticket) is not None, f"there is no ticket {given.ticket}")
    run = con.execute("SELECT messages, ended FROM run WHERE id = ?", (given.run,)).fetchone()
    need(run is not None, f"there is no run {given.run}")
    assert run is not None
    need(run["messages"] is not None, f"run {given.run} isn't about messages")
    need(run["ended"] is None, f"run {given.run} has ended")
    who = {"sender": PRODUCT_MANAGER, "handled_by": given.run}
    insert(con, "message", id=event, ticket=given.ticket, text=given.text, **who)


_MESSAGE = """
SELECT m.*, r.ticket AS used_for, v.at FROM message m JOIN event v ON v.id = m.id LEFT JOIN result r ON r.id = m.id
"""


def new(con: sqlite3.Connection) -> list[Message]:
    return _messages(con, "WHERE m.handled_by IS NULL ORDER BY m.id")


def conversation(con: sqlite3.Connection, ticket: int | None, last: int) -> list[Message]:
    """Of an epic also what is about the tickets below it. None: only what is about no ticket."""
    about = "m.ticket IS NULL" if ticket is None else "m.ticket IN (SELECT id FROM ticket WHERE ? IN (id, epic))"
    values = (last,) if ticket is None else (ticket, last)
    return _messages(con, f"WHERE {about} ORDER BY m.id DESC LIMIT ?", *values)[::-1]


def _messages(con: sqlite3.Connection, which: str, *values: int) -> list[Message]:
    return [
        Message(
            id=row["id"],
            ticket=row["ticket"],
            sender=row["sender"],
            text=row["text"],
            used_as=row["used_as"],
            used_for=row["used_for"],
            handled_by=row["handled_by"],
            at=datetime.fromisoformat(row["at"]),
        )
        for row in con.execute(_MESSAGE + which, values)
    ]


# ---- what a run that broke off has done already ---------------------------------------------------------------------


def handed_in_by(run: int) -> str:
    """How the ID begins of all that a run about messages hands in."""
    return f"messages-{run}-"


def begun(con: sqlite3.Connection, messages: Collection[int]) -> list[str]:
    """What earlier runs about some of these messages did before they broke off. The messages stayed new after that."""
    rows = con.execute("SELECT id, messages FROM run WHERE messages IS NOT NULL AND how <> 'handed_in' ORDER BY id")
    broken = [row["id"] for row in rows if set(runs.numbers(row["messages"])) & set(messages)]
    found: list[str] = []
    for run in broken:
        events = con.execute("SELECT id FROM event WHERE input GLOB ? ORDER BY id", (f"{handed_in_by(run)}*",))
        for (event,) in events.fetchall():
            found += _done_with(con, event)
    return found


def _done_with(con: sqlite3.Connection, event: int) -> list[str]:
    """What was handed in there, in words."""
    query = """SELECT t.id, t.level, v.title, v.number FROM version v JOIN ticket t ON t.id = v.ticket
        WHERE v.event = ? ORDER BY t.id"""
    written = con.execute(query, (event,)).fetchall()
    if written and (written[0]["level"], written[0]["number"]) == (Level.EPIC, 1):
        return [f"wrote epic {written[0]['id']}: {written[0]['title']}"]
    done = [f"wrote a new version of {row['level']} {row['id']}: {row['title']}" for row in written]
    for table, what in (("result", "kind"), ("note", "'note'")):
        for ticket, kind, text in con.execute(f"SELECT ticket, {what}, text FROM {table} WHERE id = ?", (event,)):
            said = {"cancel": "cancelled ticket", "agreement": "handed in the owner's yes to epic"}
            done.append(f"{said.get(kind, 'left a note on ticket')} {ticket}: {text}")
    for (order,) in con.execute("SELECT new_order FROM reorder WHERE id = ?", (event,)):
        done.append(f"put these epics in this order: {', '.join(map(str, runs.numbers(order)))}")
    for ticket, text in con.execute("SELECT ticket, text FROM message WHERE id = ?", (event,)):
        done.append(f"said{'' if ticket is None else f' about ticket {ticket}'}: {text}")
    return done


# ---- what you're told -----------------------------------------------------------------------------------------------


def told(
    con: sqlite3.Connection, machines: Mapping[Level, Machine], refused: Collection[int], now: datetime, option: str
) -> list[Told]:
    """`option`: what a command needs to be about this namespace."""
    return [
        *_merged(con, option),
        *_asked(con, machines, refused, option),
        *_undecided(con, machines, refused, option),
        *_unanswered(con, option),
        *_providers(con, now),
        *_folder(con),
    ]


def _merged(con: sqlite3.Connection, option: str) -> list[Told]:
    query = """SELECT t.id, o.id, o.sent_at IS NOT NULL FROM ticket t
      LEFT JOIN outbox o ON o.id = 'moved-' || t.step || '-' || t.id
      WHERE t.level = 'epic' AND t.state = 'done' ORDER BY t.step DESC LIMIT ?"""
    epics = [tuple(row) for row in con.execute(query, (MERGED,))][::-1]
    how = f'What you want next is a new epic: `swarmcafe tell{option} "<what you want>"`.'
    return [
        Told(f"merged-{epic}", f"{_named(con, epic)} is merged into main. {how}", line, bool(said))
        for epic, line, said in epics
    ]


def _asked(
    con: sqlite3.Connection, machines: Mapping[Level, Machine], refused: Collection[int], option: str
) -> list[Told]:
    """What waits for you, unless you've said something about it that is still being decided."""
    deciding = {question.ticket for question in questions(con, machines, refused)}
    rows = con.execute(
        """SELECT t.id, t.waits_for FROM ticket t JOIN ticket e ON e.id = t.epic
          WHERE t.state NOT IN ('done', 'cancelled') ORDER BY e.priority, e.id, t.id"""
    ).fetchall()
    found: list[Told] = []
    for ticket, reason in rows:
        if ticket in refused or (reason or "").startswith(BUG):
            how = "It stays as it is until swarm.cafe is started again, with a version that doesn't have this bug."
            found.append(Told(f"bug-{ticket}-{reason}", f"{_named(con, ticket)} can't go on: {reason}. {how}"))
        elif ticket not in deciding:
            found += _asks_you(con, stored.load(con, ticket), option)
    return found


def _asks_you(con: sqlite3.Connection, facts: Facts, option: str) -> list[Told]:
    me = facts.ticket
    name, how = _named(con, me.id), f'`swarmcafe tell{option} {me.id} "<your answer>"`'
    missing = not_agreed(facts) if me.level == Level.EPIC and unwritten(facts) is None else None
    if missing is not None and me.state in (State.BACKLOG, State.READY, State.PRODUCT_REVIEW):
        query = (
            "SELECT max(v.event) FROM version v JOIN ticket t ON t.id = v.ticket WHERE t.epic = ? AND level <> 'task'"
        )
        written = con.execute(query, (me.id,)).fetchone()[0]
        what = "is written" if me.state == State.BACKLOG else "was changed"
        read = f"Read it with `swarmcafe tickets{option} {me.id}`, and say yes or what should be different: {how}."
        return [Told(f"agree-{me.id}-{written}", f"{name} {what}, and it waits until you agree to it. {read}")]
    waits = _waits_for_you(facts)
    if waits not in ("approval", "answer"):
        return []
    assert facts.question is not None
    key = f"question-{facts.question.id}"
    if waits == "approval":
        what = "has passed everything, and waits for your approval before it's merged"
        return [Told(key, f"{name} {what}. Say yes or what should be different first: {how}.")]
    by = "the swarm" if facts.question.role == SWARM else f"the {(facts.question.role or '').replace('_', ' ')}"
    there = shown.passed_on(con, facts.question.id)
    why = f" The {there[-1].by.replace('_', ' ')} passed it on to you: {there[-1].why}." if there else ""
    if there and there[-1].by == SWARM:
        why = f" Whoever was asked first couldn't answer: {there[-1].why}."
    return [Told(key, f"{name} waits for your answer. It's {by} who asks: {facts.question.text}{why} Answer: {how}.")]


def _undecided(
    con: sqlite3.Connection, machines: Mapping[Level, Machine], refused: Collection[int], option: str
) -> list[Told]:
    found: list[Told] = []
    for question in questions(con, machines, refused):
        failed = runs.failed(con, question=question.id)
        if len(failed) >= TRIES:
            what = f"The model couldn't decide {TRIES} times what was said about it: {failed[-1].why}"
            how = f'say it in other words: `swarmcafe tell{option} {question.ticket} "<your answer>"`'
            text = f"{_named(con, question.ticket)} waits. {what}. To go on, {how}. Or start the swarm again"
            found.append(Told(f"undecided-{question.id}", f"{text}, which tries it again."))
    return found


def _unanswered(con: sqlite3.Connection, option: str) -> list[Told]:
    found: list[Told] = []
    for message in new(con):
        failed = runs.failed(con, message=message.id)
        if len(failed) >= TRIES:
            what = f"The product manager couldn't answer {TRIES} times: {failed[-1].why}"
            how = f'To try it again, start the swarm again, or say something new: `swarmcafe tell{option} "<anything>"`'
            text = f"{what}. Your message waits: {message.text}"
            found.append(Told(f"unanswered-{message.id}", f"{text}\n{how}."))
    return found


def _providers(con: sqlite3.Connection, now: datetime) -> list[Told]:
    found: list[Told] = []
    for provider, wait in runs.providers_waiting(con, now).items():
        if wait.until is None:
            text = "the sign-in was refused, and all its work waits. Sign in again, and then start the swarm again."
        else:
            text = f"the usage limit is reached. All its work waits until {wait.until.astimezone():%Y-%m-%d %H:%M}."
        found.append(Told(f"provider-{provider}-{wait.reason}-{wait.until}", f"{provider}: {text}"))
    return found


def _folder(con: sqlite3.Connection) -> list[Told]:
    there = shown.in_the_way(con)
    if not there:
        return []
    seen = con.execute("SELECT max(id) FROM project_folder").fetchone()[0]
    how = "Until that is gone, no new epic starts and none is merged. Commit your changes, or put them away."
    return [Told(f"folder-{seen}", f"Something is in the way: {there}. {how}")]


def _named(con: sqlite3.Connection, ticket: int) -> str:
    there = shown.place(con, ticket)
    assert there is not None
    return f"{there.level} {ticket}, {shown.title(con, ticket)},"
