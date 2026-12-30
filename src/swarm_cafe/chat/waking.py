"""Who has to wake up, by which message, and when. No model is asked here, only what the call to one is about.

A thread and the comments on a ticket are both a place here. Its key is the number of the thread, or that of the
ticket below zero.
"""

import json
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from swarm_cafe.chat import reading
from swarm_cafe.chat.reading import Message, Place
from swarm_cafe.chat.team import HUMAN, INSTRUCTIONS, PRODUCT, Member, Team
from swarm_cafe.core import runs, told
from swarm_cafe.core.inputs import NotAllowed, RunEnded, RunFacts, need
from swarm_cafe.core.runs import ChatRun, NextTry
from swarm_cafe.core.steps import insert
from swarm_cafe.core.waiting import LlmQuestion
from swarm_cafe.workflow.shared import TRIES
from swarm_cafe.workflow.types import CODER, DEV_LEAD, PRODUCT_MANAGER, SWARM, Level

BETWEEN_CALLS = timedelta(minutes=1)  # for messages of employees. One of yours never waits


@dataclass(frozen=True)
class Call:
    """Asks a model who has to wake up for these messages."""

    messages: tuple[Message, ...]
    by_you: bool  # one of them is yours
    not_before: datetime | None  # None: at once


@dataclass(frozen=True)
class SessionWait:
    """An employee that has a reason to wake up."""

    employee: str
    by_you: bool  # a message of yours is a reason
    # all that is new for it, but for places that another session of it holds, where a model still decides what you
    # said, or that are at the limit
    messages: tuple[Message, ...]
    must: frozenset[int]  # those of them that it has to answer
    not_before: datetime | None  # None: at once


class Newer(NotAllowed):
    """Others wrote there meanwhile. Nothing was saved, and the same message is taken once they were read."""

    def __init__(self, messages: Sequence[Message]):
        numbers = ", ".join(str(message.id) for message in messages)
        super().__init__(f"there are messages that you haven't seen yet: {numbers}")
        self.messages = tuple(messages)


@dataclass
class Pauses:
    """When something may be tried again. Failures from before the start don't count."""

    since: int  # the last event before the start
    _put_back: dict[tuple[int, datetime], datetime] = field(default_factory=dict[tuple[int, datetime], datetime])

    def after(self, run: int, moment: datetime, pause: timedelta, now: datetime) -> datetime:
        """The end of a pause that began at this moment of a run.

        When that lies in the future, the clock was put back. The pause then begins when that is first noticed.
        """
        if moment > now:
            noticed = min(self._put_back.get((run, moment), now), now)
            self._put_back[run, moment] = moment = noticed
        return moment + pause

    def next_try(self, failures: Iterable[Sequence[tuple[int, datetime]]], now: datetime) -> NextTry:
        """`failures`: of each message that waits, the runs that failed on it, and when.

        The one with the fewest decides, so something new is a reason to try again what was given up.
        """
        fewest = min(failures, key=len)
        if not fewest:
            return NextTry()
        run, ended = fewest[-1]
        return NextTry(len(fewest) >= TRIES, self.after(run, ended, runs.pause(len(fewest)), now))


# ---- who follows what -----------------------------------------------------------------------------------------------


def followers(con: sqlite3.Connection, team: Team, place: Place) -> list[Member]:
    """In a new thread only the employees of the channel. Nobody follows `#instructions`."""
    if place.channel == INSTRUCTIONS:
        return []
    which, number = ("thread", place.thread) if place.ticket is None else ("ticket", place.ticket)
    there = {name for (name,) in con.execute(f"SELECT employee FROM chat_follows WHERE {which} = ?", (number,))}
    there |= set(team.channels.get(place.channel or "", ()))
    return [member for member in team.members if member.name in there]


def at_the_limit(con: sqlite3.Connection, team: Team, place: Place) -> bool:
    """Whether employees have written so much there since your last message that nobody is woken up any more."""
    which, number = ("thread", place.thread) if place.ticket is None else ("ticket", place.ticket)
    count = con.execute(
        f"""SELECT count(*) FROM chat_message
          WHERE {which} = :number AND author <> :you AND told IS NULL AND news IS NULL
          AND id > coalesce((SELECT max(id) FROM chat_message WHERE {which} = :number AND author = :you), 0)""",
        {"number": number, "you": HUMAN},
    ).fetchone()[0]
    return count >= team.limit


def stopped(con: sqlite3.Connection, team: Team) -> list[Place]:
    """All at the limit where your next message lets them go on, the latest one first."""
    rows = con.execute(
        """SELECT channel, thread, ticket FROM chat_message WHERE author <> ? AND told IS NULL AND news IS NULL
          GROUP BY thread, ticket HAVING count(*) >= ? ORDER BY max(id) DESC""",
        (HUMAN, team.limit),
    )
    there = [Place(row["channel"], row["thread"], row["ticket"]) for row in rows]
    open_ = [place for place in there if place.channel is None or place.channel in team.channels]
    return [place for place in open_ if at_the_limit(con, team, place)]


def always_answers(con: sqlite3.Connection, team: Team, message: Message) -> Member | None:
    """Who answers a message without a tag in any case. None: a model says who wakes up."""
    if message.author != HUMAN:
        return None
    if team.of_help:
        return team.members[0]
    ticket = message.place.ticket
    if ticket is None:
        return with_fewest_runs(con, team, PRODUCT_MANAGER) if message.place.channel == PRODUCT else None
    (level,) = con.execute("SELECT level FROM ticket WHERE id = ?", (ticket,)).fetchone()
    if level != Level.TASK:
        return with_fewest_runs(con, team, PRODUCT_MANAGER)
    # The reply never waits for the work. So until a coder takes the task up again it's the dev lead, who then also
    # replies when one takes it right after
    query = "SELECT employee FROM work WHERE ticket = ? AND role = ? AND ended IS NULL"
    coder = con.execute(query, (ticket, CODER)).fetchone()
    return (coder and team.named(coder["employee"])) or with_fewest_runs(con, team, DEV_LEAD)


def with_fewest_runs(con: sqlite3.Connection, team: Team, role: str) -> Member | None:
    """That go on now. The first one in the team when several have as few."""
    runs = Counter(name for (name,) in con.execute("SELECT employee FROM run WHERE ended IS NULL"))
    return min((one for one in team.members if one.role == role), key=lambda one: runs[one.name], default=None)


class _Stopped:
    """The places at the limit. Each is looked up once."""

    def __init__(self, con: sqlite3.Connection, team: Team):
        self._con, self._team = con, team
        self._known: dict[int, bool] = {}

    def __contains__(self, place: Place) -> bool:
        key = _key(place)
        if key not in self._known:
            self._known[key] = at_the_limit(self._con, self._team, place)
        return self._known[key]


def _key(place: Place) -> int:
    number = place.thread if place.ticket is None else -place.ticket
    assert number is not None
    return number


# ---- a new message --------------------------------------------------------------------------------------------------


def wake(con: sqlite3.Connection, team: Team, message: int, tagged: Collection[str], woken: Collection[str]) -> None:
    """Runs in the transaction that saves the message. Without a tag it may wait for a call, which needs no row."""
    for name in woken:
        insert(con, "chat_wake", message=message, employee=name, why="tag")
    if woken or tagged and not team.of_help:
        return
    there = reading.by_number(con, [message])[message]
    if not _replied_later(there):
        _wake_who_answers(con, team, there)


def _wake_who_answers(con: sqlite3.Connection, team: Team, message: Message) -> None:
    member = always_answers(con, team, message)
    if member is not None:
        insert(con, "chat_wake", message=message.id, employee=member.name, why="always")


def _replied_later(message: Message) -> bool:
    """Whether the state of the ticket says who answers, once what the message settles is decided."""
    return message.used_as is not None and message.place.ticket is not None


# ---- what your messages settle --------------------------------------------------------------------------------------


def settled(con: sqlite3.Connection, message: int, questions: Collection[LlmQuestion], since: int = 0) -> bool:
    """Whether nothing about it is still being decided, or that was given up.

    `questions`: what a model has to decide now. `since`: tries that failed before this event don't count.
    """
    there = reading.by_number(con, [message]).get(message)
    if there is None or there.used_as is None:
        return True
    return _key(there.place) not in _undecided(con, questions, since).values()


def _undecided(con: sqlite3.Connection, questions: Collection[LlmQuestion], since: int) -> dict[int, int]:
    """The messages of yours of which a model still has to decide what they settle, each with its place."""
    found: dict[int, int] = {}
    for question in questions:
        if not question.transitions or len(runs.failed(con, question.id, since)) >= TRIES:
            continue
        rows = con.execute(
            """SELECT m.id, m.channel, m.thread, m.ticket FROM result r JOIN chat_message m ON m.id = r.id
              WHERE r.ticket = ? AND r.visit = ? AND m.used_as IS NOT NULL""",
            (question.ticket, question.visit),
        )
        found |= {number: _key(Place(*where)) for number, *where in rows}
    return found


def wake_who_answers(con: sqlite3.Connection, team: Team, questions: Collection[LlmQuestion], pauses: Pauses) -> None:
    """For your messages on tickets that have settled something, or were found not to."""
    rows = con.execute(
        """SELECT id FROM chat_message m WHERE used_as IS NOT NULL AND ticket IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM chat_tag WHERE message = m.id)
          AND NOT EXISTS (SELECT 1 FROM chat_called WHERE message = m.id)
          AND NOT EXISTS (SELECT 1 FROM chat_wake WHERE message = m.id)"""
    )
    done = [number for (number,) in rows if settled(con, number, questions, pauses.since)]
    for message in reading.by_number(con, done).values():
        _wake_who_answers(con, team, message)


# ---- calls ----------------------------------------------------------------------------------------------------------


def next_call(con: sqlite3.Connection, team: Team, pauses: Pauses, now: datetime) -> Call | None:
    """None: nothing waits, one is going on, or it was given up until something new is written."""
    if _open_call(con) is not None:
        return None
    waiting = _waiting(con, team)
    if not waiting:
        return None
    failed = _failures(con, "call", SWARM, pauses.since, [message.id for message in waiting])
    by_you = any(message.author == HUMAN for message in waiting)
    if any(message.author == HUMAN and not failed[message.id] for message in waiting):
        return Call(waiting, by_you, None)
    after = pauses.next_try([failed[message.id] for message in waiting], now)
    if after.given_up:
        return None
    pause = [] if after.not_before is None else [after.not_before]
    last = con.execute("SELECT id, started FROM run WHERE chat = 'call' ORDER BY id DESC LIMIT 1").fetchone()
    if last is not None:
        pause.append(pauses.after(last["id"], datetime.fromisoformat(last["started"]), BETWEEN_CALLS, now))
    return Call(waiting, by_you, max(pause, default=None))


def start_call(con: sqlite3.Connection, event: int, team: Team, given: RunFacts) -> None:
    """About everything that waits now."""
    there = _open_call(con)
    need(there is None, f"call {there} is still going on")
    waiting = _waiting(con, team)
    need(waiting, "no message waits for a call")
    runs.start_in_chat(con, event, "call", given)
    _show(con, event, [message.id for message in waiting])


def end_call(
    con: sqlite3.Connection, event: int, team: Team, given: RunEnded, chosen: Mapping[int, Sequence[str]] | None
) -> None:
    """`chosen`: the names for each message of the call. None: it failed or broke off, and the messages still wait."""
    runs.end(con, event, given, "call")
    need((chosen is not None) == (given.how == "handed_in"), "a call that succeeded says whom it chose, and no other")
    if chosen is None:
        return
    query = "SELECT s.message, m.author FROM chat_shown s JOIN chat_message m ON m.id = s.message WHERE s.run = ?"
    authors = {message: author for message, author in con.execute(query, (given.run,))}
    need(chosen.keys() == authors.keys(), "a call says for every message it's about who wakes up, and for no other")
    for message, names in chosen.items():
        insert(con, "chat_called", message=message, run=given.run)
        for name in dict.fromkeys(names):
            need(team.named(name), f"there is no employee {name}")
            need(name != authors[message], f"nobody is woken up by its own message, as {name} by {message}")
            insert(con, "chat_wake", message=message, employee=name, why="model", call=given.run)


def pass_over(con: sqlite3.Connection, team: Team, messages: Sequence[int]) -> None:
    """Nobody can wake up for these, so no model is asked."""
    waiting = {message.id for message in _waiting(con, team)}
    need(_open_call(con) is None, "a call is still going on")
    for message in messages:
        need(message in waiting, f"message {message} waits for no call")
        insert(con, "chat_called", message=message)


def _open_call(con: sqlite3.Connection) -> int | None:
    row = con.execute("SELECT id FROM run WHERE chat = 'call' AND ended IS NULL").fetchone()
    return None if row is None else row[0]


def _waiting(con: sqlite3.Connection, team: Team) -> tuple[Message, ...]:
    """What no tag and nobody who always answers has settled, and no call yet."""
    rows = con.execute(
        """SELECT id FROM chat_message m WHERE told IS NULL AND channel IS NOT ?
          AND NOT EXISTS (SELECT 1 FROM chat_called WHERE message = m.id)
          AND NOT EXISTS (SELECT 1 FROM chat_tag WHERE message = m.id)
          AND NOT EXISTS (SELECT 1 FROM chat_wake WHERE message = m.id)""",
        (INSTRUCTIONS,),
    )
    there = reading.by_number(con, [number for (number,) in rows])
    stopped = _Stopped(con, team)
    return tuple(
        message
        for message in there.values()
        if message.place not in stopped and not (_replied_later(message) and always_answers(con, team, message))
    )


# ---- sessions -------------------------------------------------------------------------------------------------------


def sessions(
    con: sqlite3.Connection, team: Team, questions: Collection[LlmQuestion], pauses: Pauses, now: datetime
) -> list[SessionWait]:
    """In the order of the team. Who isn't in it any more is never woken up."""
    stopped, undecided = _Stopped(con, team), {*_undecided(con, questions, pauses.since).values()}
    found = [_session(con, team, member, stopped, undecided, pauses, now) for member in team.members]
    return [one for one in found if one is not None]


def _session(
    con: sqlite3.Connection,
    team: Team,
    member: Member,
    stopped: _Stopped,
    undecided: Collection[int],
    pauses: Pauses,
    now: datetime,
) -> SessionWait | None:
    """`undecided`: the places where nobody starts before a model has decided what you said there."""
    rows = con.execute(
        """SELECT message, why FROM chat_wake w WHERE employee = ? AND dropped IS NULL AND NOT EXISTS (
            SELECT 1 FROM chat_handled WHERE employee = w.employee AND message = w.message)""",
        (member.name,),
    )
    reasons = {message: why for message, why in rows}
    if not reasons:
        return None
    held = {place for (place,) in con.execute("SELECT place FROM chat_holds WHERE employee = ?", (member.name,))}
    held |= {*undecided} | _halted_in(con, member.name)
    there = reading.by_number(con, sorted({*reasons, *_new(con, team, member)}))
    free = [one for one in there.values() if _key(one.place) not in held and one.place not in stopped]
    woken = [message for message in free if message.id in reasons]
    if not woken:
        return None
    failed = _failures(con, "session", member.name, pauses.since, [message.id for message in woken])
    after = pauses.next_try(failed.values(), now)
    if after.given_up:
        return None
    return SessionWait(
        employee=member.name,
        by_you=any(message.author == HUMAN for message in woken),
        messages=tuple(free),
        must=frozenset(message.id for message in woken if reasons[message.id] != "model"),
        not_before=after.not_before,
    )


def _halted_in(con: sqlite3.Connection, employee: str) -> set[int]:
    """The places of its halted sessions, which go on there."""
    rows = con.execute(
        """SELECT s.message FROM halted h JOIN run r ON r.id = h.run JOIN chat_shown s ON s.run = r.id
          WHERE h.ended IS NULL AND r.employee = ? AND r.chat = 'session'""",
        (employee,),
    )
    return {_key(message.place) for message in reading.by_number(con, [number for (number,) in rows]).values()}


def _new(con: sqlite3.Connection, team: Team, member: Member) -> list[int]:
    """What others wrote in all that it follows, and it hasn't handled."""
    own = [channel for channel, names in team.channels.items() if member.name in names]
    rows = con.execute(
        """SELECT id FROM chat_message m WHERE author <> :name AND channel IS NOT :instructions
          AND (channel IN (SELECT value FROM json_each(:own))
            OR thread IN (SELECT thread FROM chat_follows WHERE employee = :name)
            OR ticket IN (SELECT ticket FROM chat_follows WHERE employee = :name))
          AND NOT EXISTS (SELECT 1 FROM chat_handled WHERE employee = :name AND message = m.id)""",
        {"name": member.name, "own": json.dumps(own), "instructions": INSTRUCTIONS},
    )
    return [number for (number,) in rows]


def start_session(
    con: sqlite3.Connection,
    event: int,
    team: Team,
    given: RunFacts,
    employee: str,
    messages: Sequence[int],
    continues: int | None = None,
) -> None:
    """It holds the places of these messages until it ends. The database refuses a second one there. `continues`: the
    halted session that goes on in this one, so it knows what that one was shown."""
    member = team.named(employee)
    need(member, f"there is no employee {employee}")
    assert member is not None
    need(messages, "a session is about messages")
    there = reading.by_number(con, [*messages])
    for number in messages:
        need(number in there, f"there is no message {number}")
    runs.start_in_chat(con, event, "session", given, role=member.role, employee=employee)
    seen = con.execute("SELECT message FROM chat_shown WHERE run = ?", (continues,))
    _show(con, event, dict.fromkeys([*there, *(message for (message,) in seen)]))
    if continues is not None:
        query = "SELECT 1 FROM run WHERE id = ? AND chat = 'session' AND employee = ?"
        need(con.execute(query, (continues, employee)).fetchone(), f"run {continues} is no session of {employee}")
        runs.goes_on(con, event, continues)
    for place in dict.fromkeys(_key(message.place) for message in there.values()):
        insert(con, "chat_holds", employee=employee, place=place, run=event)


def newer(
    con: sqlite3.Connection, run: int, place: Place, questions: Collection[LlmQuestion], since: int
) -> list[Message]:
    """What others wrote there that this session hasn't been shown, and its employee hasn't handled. Now it's shown.

    But not what is left for the next session.
    """
    there, later = _unseen(con, run, place, questions, since)
    now = [message for message in there if message.id not in later]
    _show(con, run, [message.id for message in now])
    return now


def _unseen(
    con: sqlite3.Connection, run: int, place: Place, questions: Collection[LlmQuestion], since: int
) -> tuple[list[Message], set[int]]:
    """All that is new for this session there, and what of it is left for the next one.

    That is what a model still has to decide, because whoever answers it is told what it settled. When the session wrote
    there meanwhile, it stays like that, or what it wrote would count as the answer.
    """
    session = con.execute("SELECT employee FROM run WHERE id = ? AND chat = 'session' AND ended IS NULL", (run,))
    row = session.fetchone()
    need(row is not None, f"there is no session {run} that is still going on")
    if place.thread is None and place.ticket is None:
        return [], set()  # a new thread
    which, number = ("thread", place.thread) if place.ticket is None else ("ticket", place.ticket)
    rows = con.execute(
        f"""SELECT id FROM chat_message m WHERE {which} = :number AND author <> :name
          AND NOT EXISTS (SELECT 1 FROM chat_shown WHERE run = :run AND message = m.id)
          AND NOT EXISTS (SELECT 1 FROM chat_handled WHERE employee = :name AND message = m.id)""",
        {"number": number, "name": row["employee"], "run": run},
    )
    there = [*reading.by_number(con, [number for (number,) in rows]).values()]
    query = f"SELECT coalesce(max(id), 0) FROM chat_message WHERE {which} = ? AND run = ?"
    wrote = con.execute(query, (number, run)).fetchone()[0]
    undecided = _undecided(con, questions, since)
    settles = [message.id for message in there if message.used_as is not None]
    return there, {number for number in settles if number in undecided or number < wrote}


def read(
    con: sqlite3.Connection, run: int, place: Place, questions: Collection[LlmQuestion], since: int
) -> list[Message]:
    """All of it but what is left for the next session. What this one didn't know yet counts as shown from now on.

    But not where another session of its employee is: what is new there is for that one.
    """
    _, later = _unseen(con, run, place, questions, since)
    query = """SELECT 1 FROM chat_holds h JOIN run r ON r.employee = h.employee
      WHERE r.id = ? AND h.place = ? AND h.run <> r.id"""
    if con.execute(query, (run, _key(place))).fetchone() is None:
        newer(con, run, place, questions, since)
    return [message for message in reading.messages(con, place) if message.id not in later]


def unanswered(con: sqlite3.Connection, run: int) -> list[Message]:
    """What this session was shown and has to answer, and no session of its employee that knew it has answered there.

    What was asked on a merge request needs an answer there, each its own.
    """
    rows = con.execute(
        """SELECT m.id FROM run r JOIN chat_shown s ON s.run = r.id JOIN chat_message m ON m.id = s.message
            JOIN chat_wake w ON w.message = m.id AND w.employee = r.employee
          WHERE r.id = ? AND w.why <> 'model' AND w.dropped IS NULL
            AND NOT EXISTS (SELECT 1 FROM chat_handled WHERE employee = r.employee AND message = m.id)
            AND NOT EXISTS (SELECT 1 FROM outbox WHERE id = 'answer-' || m.news)
            AND NOT EXISTS (SELECT 1 FROM chat_message a JOIN run o ON o.id = a.run
                JOIN chat_shown k ON k.run = o.id AND k.message = m.id
              WHERE m.news IS NULL AND o.chat = 'session' AND a.author = r.employee AND a.id > m.id
                AND a.thread IS m.thread AND a.ticket IS m.ticket)""",
        (run,),
    )
    return [*reading.by_number(con, [number for (number,) in rows]).values()]


def answer_id(news: int) -> str:
    """Of the answer to this news on the merge request. There is never a second one."""
    return f"answer-{news}"


def handed_in_by(run: int) -> str:
    """How the ID begins of all that a session hands in."""
    return f"chat-{run}-"


def begun(con: sqlite3.Connection, run: int) -> list[str]:
    """What earlier sessions of the same employee did about these messages before they failed or broke off."""
    rows = con.execute(
        """SELECT DISTINCT o.id FROM run r JOIN chat_shown s ON s.run = r.id
            JOIN chat_shown t ON t.message = s.message JOIN run o ON o.id = t.run
          WHERE r.id = ? AND o.id < r.id AND o.chat = 'session' AND o.employee = r.employee AND o.how <> 'handed_in'
          ORDER BY o.id""",
        (run,),
    ).fetchall()
    return [one for (other,) in rows for one in told.done_by(con, handed_in_by(other))]


def is_session(con: sqlite3.Connection, run: int) -> bool:
    return con.execute("SELECT 1 FROM run WHERE id = ? AND chat = 'session'", (run,)).fetchone() is not None


def end_session(con: sqlite3.Connection, event: int, given: RunEnded) -> None:
    """All that it was shown is handled, unless it failed or broke off. The places it held are free again."""
    runs.end(con, event, given, "session")
    if given.how == "handed_in":  # another session of the same employee can have handled some of it
        con.execute(
            """INSERT INTO chat_handled SELECT r.employee, s.message, r.id FROM run r JOIN chat_shown s ON s.run = r.id
              WHERE r.id = ? ON CONFLICT DO NOTHING""",
            (given.run,),
        )


def _show(con: sqlite3.Connection, run: int, messages: Iterable[int]) -> None:
    con.executemany("INSERT INTO chat_shown VALUES (?, ?)", [(run, message) for message in messages])


def _failures(
    con: sqlite3.Connection, chat: ChatRun, employee: str, since: int, messages: Sequence[int]
) -> dict[int, list[tuple[int, datetime]]]:
    """For each of these messages the runs that failed on it, and when, the first one first."""
    rows = con.execute(
        """SELECT s.message, r.id, r.ended FROM chat_shown s JOIN run r ON r.id = s.run
          WHERE s.message IN (SELECT value FROM json_each(?))
            AND r.chat = ? AND r.employee = ? AND r.how = 'failed' AND r.id > ? ORDER BY r.id""",
        (json.dumps(messages), chat, employee, since),
    )
    found: defaultdict[int, list[tuple[int, datetime]]] = defaultdict(list)
    for message, run, ended in rows:
        found[message].append((run, datetime.fromisoformat(ended)))
    return {message: found[message] for message in messages}
