"""Runs of agents and of gates, and the providers that can't be used for a while."""

import sqlite3
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Literal

from swarm_cafe.core.inputs import (
    FailedTry,
    GateEnded,
    Interrupted,
    ProviderReady,
    RunEnded,
    RunFacts,
    RunStarted,
    need,
)
from swarm_cafe.core.steps import insert, time_of
from swarm_cafe.workflow.shared import TRIES
from swarm_cafe.workflow.types import SWARM

UNKNOWN_LIMIT = timedelta(minutes=15)  # how long a provider waits that doesn't say when its limit is over
type ChatRun = Literal["call", "session"]
PAUSES = (timedelta(minutes=1), timedelta(minutes=5))  # after the first failed try, and after each one that follows


@dataclass(frozen=True)
class Work:
    id: int
    ticket: int
    role: str
    employee: str


@dataclass(frozen=True)
class Run:
    """It's about exactly one: a piece of work, a question for a model, or the chat."""

    id: int
    work: int | None
    question: int | None
    chat: ChatRun | None
    ticket: int | None  # None: it's about the chat
    role: str
    employee: str
    provider: str
    file: str


@dataclass(frozen=True)
class ProviderWait:
    reason: Literal["usage_limit", "sign_in"]
    until: datetime | None  # None: until somebody signs in again


@dataclass(frozen=True)
class NextTry:
    """After runs that failed, for what isn't the work of a ticket."""

    given_up: bool = False  # until the next start, or until something new is said
    not_before: datetime | None = None


@dataclass(frozen=True)
class Failed:
    ended: datetime
    why: str


# ---- what comes in --------------------------------------------------------------------------------------------------


def start(con: sqlite3.Connection, event: int, given: RunStarted) -> None:
    one = (given.work is None) != (given.question is None)
    need(one, "a run is about exactly one of these: a piece of work, or a question for a model")
    who = _for_question(con, given) if given.work is None else _for_work(con, given)
    insert(
        con,
        "run",
        id=event,
        work=given.work,
        question=given.question,
        ticket=given.ticket,
        **who,
        provider=given.provider,
        model=given.model,
        effort=given.effort,
        file=given.file,
        started=time_of(con, event).isoformat(),
    )


def start_in_chat(
    con: sqlite3.Connection, event: int, chat: ChatRun, given: RunFacts, *, role: str = SWARM, employee: str = SWARM
) -> None:
    facts = {"provider": given.provider, "model": given.model, "effort": given.effort, "file": given.file}
    started = time_of(con, event).isoformat()
    insert(con, "run", id=event, chat=chat, role=role, employee=employee, **facts, started=started)


def _for_work(con: sqlite3.Connection, given: RunStarted) -> dict[str, str]:
    """Who does it. The same for the other one."""
    query = "SELECT role, employee, ended FROM work WHERE id = ? AND ticket = ?"
    work = con.execute(query, (given.work, given.ticket)).fetchone()
    need(work is not None, f"there is no work {given.work} on ticket {given.ticket}")
    need(work["ended"] is None, f"work {given.work} has ended")
    there = con.execute("SELECT id FROM run WHERE work = ? AND ended IS NULL", (given.work,)).fetchone()
    need(there is None, f"run {there and there[0]} of work {given.work} is still going on")
    return {"role": work["role"], "employee": work["employee"]}


def _for_question(con: sqlite3.Connection, given: RunStarted) -> dict[str, str]:
    """No employee does it, only a model."""
    query = "SELECT 1 FROM llm_question WHERE id = ? AND ticket = ?"
    asked = con.execute(query, (given.question, given.ticket)).fetchone()
    need(asked is not None, f"there is no question {given.question} for a model on ticket {given.ticket}")
    answered = con.execute("SELECT 1 FROM llm_answer WHERE question = ?", (given.question,)).fetchone()
    need(answered is None, f"question {given.question} was answered already")
    there = con.execute("SELECT id FROM run WHERE question = ? AND ended IS NULL", (given.question,)).fetchone()
    need(there is None, f"run {there and there[0]} about question {given.question} is still going on")
    return {"role": SWARM, "employee": SWARM}


def end(
    con: sqlite3.Connection, event: int, given: RunEnded, chat: ChatRun | None = None
) -> FailedTry | Interrupted | None:
    """Gives back what its work ends with, which still has to be handed in for that work.

    `chat`: what it has to be. Only `Chat` knows what else belongs to the end of a call or a session.
    """
    query = "SELECT work, chat, provider, ended FROM run WHERE id = ? AND ticket IS ?"
    run = con.execute(query, (given.run, given.ticket)).fetchone()
    where = "without a ticket" if given.ticket is None else f"on ticket {given.ticket}"
    need(run is not None, f"there is no run {given.run} {where}")
    is_one = f"run {given.run} isn't a {chat}" if run["chat"] is None else f"run {given.run} is a {run['chat']}"
    need(run["chat"] == chat, f"{is_one} of the chat, and is ended as such")
    need(run["ended"] is None, f"run {given.run} has ended already")
    until, then = given.provider_until, given.then
    need(until is None or until.tzinfo is not None, "the end of a usage limit needs a time zone")
    now = time_of(con, event)
    values = (now.isoformat(), given.how, given.why, given.cost, given.run)
    con.execute("UPDATE run SET ended = ?, how = ?, why = ?, cost = ? WHERE id = ?", values)
    waits = then.reason if isinstance(then, Interrupted) else given.provider_waits
    if waits == "sign_in":
        _wait(con, event, run["provider"], ProviderWait("sign_in", None))
    elif waits == "usage_limit":
        _wait(con, event, run["provider"], ProviderWait("usage_limit", until or now + UNKNOWN_LIMIT))
    if then is None:
        return None
    need(run["work"] is not None, f"run {given.run} has no work that could end")
    fits = given.how == ("failed" if isinstance(then, FailedTry) else "interrupted")
    need(fits, f"{type(then).__name__} doesn't fit a run that ended as {given.how}")
    need(then.ticket == given.ticket, "what the run ended with is about another ticket")
    need(then.work in (None, run["work"]), "what the run ended with is about another work")
    return replace(then, work=run["work"])


def _wait(con: sqlite3.Connection, event: int, provider: str, new: ProviderWait) -> None:
    """Of several runs that say it, the one that waits longest counts."""
    if _began(con, provider) is None:
        query = "INSERT INTO provider_trouble VALUES (?, ?) ON CONFLICT (provider) DO UPDATE SET began = excluded.began"
        con.execute(query, (provider, event))
    there = _waits(con).get(provider)
    if there is not None and new.until is not None and (there.until is None or there.until >= new.until):
        return
    query = """INSERT INTO provider_wait VALUES (?, ?, ?)
        ON CONFLICT (provider) DO UPDATE SET reason = excluded.reason, until = excluded.until"""
    con.execute(query, (provider, new.reason, None if new.until is None else new.until.isoformat()))


def gate_ended(con: sqlite3.Connection, event: int, given: GateEnded) -> None:
    if given.run is not None:
        there = con.execute("SELECT 1 FROM run WHERE id = ? AND ticket = ?", (given.run, given.ticket)).fetchone()
        need(there is not None, f"there is no run {given.run} on ticket {given.ticket}")
    insert(
        con,
        "gate_run",
        id=event,
        ticket=given.ticket,
        run=given.run,
        gate=given.gate,
        command=given.command,
        tree=given.tree,
        ok=int(given.ok),
        waited=given.waited,
        seconds=given.seconds,
        file=given.file,
    )


def provider_ready(con: sqlite3.Connection, given: ProviderReady) -> None:
    con.execute("DELETE FROM provider_wait WHERE provider = ?", (given.provider,))


# ---- what is there --------------------------------------------------------------------------------------------------


def open_work(con: sqlite3.Connection, ticket: int) -> Work | None:
    query = "SELECT id, ticket, role, employee FROM work WHERE ticket = ? AND ended IS NULL"
    row = con.execute(query, (ticket,)).fetchone()
    return None if row is None else Work(*row)


def all_open_work(con: sqlite3.Connection) -> list[Work]:
    return [
        Work(*row) for row in con.execute("SELECT id, ticket, role, employee FROM work WHERE ended IS NULL ORDER BY id")
    ]


def open_runs(con: sqlite3.Connection) -> list[Run]:
    query = """SELECT id, work, question, chat, ticket, role, employee, provider, file FROM run
        WHERE ended IS NULL ORDER BY id"""
    return [Run(*row) for row in con.execute(query)]


def failed(con: sqlite3.Connection, question: int, since: int = 0) -> list[Failed]:
    """The runs about this question for a model that failed. `since`: only those that began after this event."""
    query = "SELECT ended, why FROM run WHERE question = ? AND how = 'failed' AND id > ? ORDER BY id"
    rows = con.execute(query, (question, since))
    return [Failed(datetime.fromisoformat(row["ended"]), row["why"] or "") for row in rows]


def next_try(failed: list[Failed]) -> NextTry:
    if not failed:
        return NextTry()
    return NextTry(len(failed) >= TRIES, failed[-1].ended + pause(len(failed)))


def pause(tries: int) -> timedelta:
    """After so many that failed."""
    return PAUSES[min(tries, len(PAUSES)) - 1]


def passed(con: sqlite3.Connection, gate: str, command: str, tree: str) -> bool:
    query = "SELECT 1 FROM gate_run WHERE gate = ? AND command = ? AND tree = ? AND ok = 1"
    return con.execute(query, (gate, command, tree)).fetchone() is not None


def providers_waiting(con: sqlite3.Connection, now: datetime) -> dict[str, ProviderWait]:
    return {provider: wait for provider, wait in _waits(con).items() if wait.until is None or wait.until > now}


def trouble(con: sqlite3.Connection, provider: str, wait: ProviderWait) -> str:
    """A name for it. It stays the same until this provider has worked again, so it's told once, also after a restart.

    When the limit ends is a part of it, if the provider says so. Else that is only a guess, and another one each time.
    """
    began = _began(con, provider)
    if began is None:  # no run had it: there is no sign-in at all
        began = _last_success(con, provider)
    parts = [provider, wait.reason, str(began)]
    if wait.until is not None:
        ended = (wait.until - UNKNOWN_LIMIT).isoformat()
        guess = con.execute("SELECT 1 FROM run WHERE provider = ? AND ended = ?", (provider, ended)).fetchone()
        parts += [] if guess else [wait.until.isoformat()]
    return "-".join(parts)


def _began(con: sqlite3.Connection, provider: str) -> int | None:
    """None: it had no problem yet, or has worked since. A run that was going on already when it began doesn't count."""
    row = con.execute("SELECT began FROM provider_trouble WHERE provider = ?", (provider,)).fetchone()
    return None if row is None or _last_success(con, provider) > row["began"] else row["began"]


def _last_success(con: sqlite3.Connection, provider: str) -> int:
    """The last run that was started of those that succeeded. 0: none did."""
    query = "SELECT coalesce(max(id), 0) FROM run WHERE provider = ? AND how IN ('handed_in', 'asked')"
    return con.execute(query, (provider,)).fetchone()[0]


def _waits(con: sqlite3.Connection) -> dict[str, ProviderWait]:
    return {
        row["provider"]: ProviderWait(
            row["reason"], None if row["until"] is None else datetime.fromisoformat(row["until"])
        )
        for row in con.execute("SELECT provider, reason, until FROM provider_wait ORDER BY provider")
    }
