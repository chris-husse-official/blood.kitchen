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
    RunStarted,
    need,
)
from swarm_cafe.core.steps import insert, time_of

UNKNOWN_LIMIT = timedelta(minutes=15)  # how long a provider waits that doesn't say when its limit is over


@dataclass(frozen=True)
class Work:
    id: int
    ticket: int
    role: str
    employee: str


@dataclass(frozen=True)
class Run:
    id: int
    work: int
    ticket: int
    employee: str
    provider: str
    file: str


@dataclass(frozen=True)
class ProviderWait:
    reason: Literal["usage_limit", "sign_in"]
    until: datetime | None  # None: until somebody signs in again


# ---- what comes in --------------------------------------------------------------------------------------------------


def start(con: sqlite3.Connection, event: int, given: RunStarted) -> None:
    query = "SELECT role, employee, ended FROM work WHERE id = ? AND ticket = ?"
    work = con.execute(query, (given.work, given.ticket)).fetchone()
    need(work is not None, f"there is no work {given.work} on ticket {given.ticket}")
    need(work["ended"] is None, f"work {given.work} has ended")
    there = con.execute("SELECT id FROM run WHERE work = ? AND ended IS NULL", (given.work,)).fetchone()
    need(there is None, f"run {there and there[0]} of work {given.work} is still going on")
    insert(
        con,
        "run",
        id=event,
        work=given.work,
        ticket=given.ticket,
        employee=work["employee"],
        role=work["role"],
        provider=given.provider,
        model=given.model,
        effort=given.effort,
        file=given.file,
        started=time_of(con, event).isoformat(),
    )


def end(con: sqlite3.Connection, event: int, given: RunEnded) -> FailedTry | Interrupted | None:
    """Gives back what its work ends with, which still has to be handed in for that work."""
    query = "SELECT work, provider, ended FROM run WHERE id = ? AND ticket = ?"
    run = con.execute(query, (given.run, given.ticket)).fetchone()
    need(run is not None, f"there is no run {given.run} on ticket {given.ticket}")
    need(run["ended"] is None, f"run {given.run} has ended already")
    until, then = given.provider_until, given.then
    need(until is None or until.tzinfo is not None, "the end of a usage limit needs a time zone")
    now = time_of(con, event)
    values = (now.isoformat(), given.how, given.cost, given.run)
    con.execute("UPDATE run SET ended = ?, how = ?, cost = ? WHERE id = ?", values)
    if then is None:
        return None
    fits = given.how == ("failed" if isinstance(then, FailedTry) else "interrupted")
    need(fits, f"{type(then).__name__} doesn't fit a run that ended as {given.how}")
    need(then.ticket == given.ticket, "what the run ended with is about another ticket")
    need(then.work in (None, run["work"]), "what the run ended with is about another work")
    if isinstance(then, Interrupted) and then.reason == "sign_in":
        _wait(con, run["provider"], ProviderWait("sign_in", None))
    elif isinstance(then, Interrupted) and then.reason == "usage_limit":
        _wait(con, run["provider"], ProviderWait("usage_limit", until or now + UNKNOWN_LIMIT))
    return replace(then, work=run["work"])


def _wait(con: sqlite3.Connection, provider: str, new: ProviderWait) -> None:
    """Of several runs that say it, the one that waits longest counts."""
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
    query = "SELECT id, work, ticket, employee, provider, file FROM run WHERE ended IS NULL ORDER BY id"
    return [Run(*row) for row in con.execute(query)]


def passed(con: sqlite3.Connection, gate: str, command: str, tree: str) -> bool:
    query = "SELECT 1 FROM gate_run WHERE gate = ? AND command = ? AND tree = ? AND ok = 1"
    return con.execute(query, (gate, command, tree)).fetchone() is not None


def providers_waiting(con: sqlite3.Connection, now: datetime) -> dict[str, ProviderWait]:
    return {provider: wait for provider, wait in _waits(con).items() if wait.until is None or wait.until > now}


def _waits(con: sqlite3.Connection) -> dict[str, ProviderWait]:
    return {
        row["provider"]: ProviderWait(
            row["reason"], None if row["until"] is None else datetime.fromisoformat(row["until"])
        )
        for row in con.execute("SELECT provider, reason, until FROM provider_wait ORDER BY provider")
    }
