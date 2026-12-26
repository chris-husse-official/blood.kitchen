"""What every open ticket waits for, and what a model has to decide. It only reads, so it works beside the swarm."""

import json
import sqlite3
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from swarm_cafe.core import shown
from swarm_cafe.store import facts as stored
from swarm_cafe.workflow.choose import choose
from swarm_cafe.workflow.shared import has_to_act
from swarm_cafe.workflow.types import Level, Machine, State


@dataclass(frozen=True)
class LlmQuestion:
    """All transitions of a ticket that a model has to decide at this moment."""

    id: int
    ticket: int
    visit: int
    about: int  # the newest thing it's about. Once there is a newer one, the answer comes too late
    transitions: tuple[str, ...]
    given: Mapping[str, Any]  # what the model gets to read
    since: datetime


@dataclass(frozen=True)
class Waiting:
    ticket: int
    role: str | None  # who has to act; None: it waits for other tickets, or for a model
    reason: str
    since: datetime
    not_before: datetime | None = None  # after a failed try: when the next one may start


def questions(
    con: sqlite3.Connection, machines: Mapping[Level, Machine], refused: Collection[int]
) -> list[LlmQuestion]:
    """`refused`: tickets whose step the database refused, so nothing moves them."""
    rows = con.execute(
        """SELECT q.*, v.at FROM llm_question q JOIN event v ON v.id = q.id
          JOIN ticket t ON t.id = q.ticket AND t.visit = q.visit JOIN ticket e ON e.id = t.epic
          WHERE t.state NOT IN ('done', 'cancelled') AND NOT EXISTS (SELECT 1 FROM llm_answer WHERE question = q.id)
          ORDER BY e.priority, e.id, t.id, q.id"""
    ).fetchall()
    found: list[LlmQuestion] = []
    for row in rows:
        if row["ticket"] in refused:
            continue
        facts = stored.load(con, row["ticket"])
        transitions = tuple(json.loads(row["transitions"]))
        still_open = choose(machines[facts.ticket.level], facts).open
        if (row["about"], transitions) == (facts.about, still_open):
            there = (row["id"], row["ticket"], row["visit"], row["about"], transitions, json.loads(row["given"]))
            found.append(LlmQuestion(*there, datetime.fromisoformat(row["at"])))
    return found


def waiting(con: sqlite3.Connection, machines: Mapping[Level, Machine], refused: Collection[int]) -> list[Waiting]:
    """What each open ticket waits for that nobody is working on, in the order of the epics."""
    found: list[Waiting] = []
    asked = {question.ticket: question for question in questions(con, machines, refused)}
    in_the_way = shown.in_the_way(con)
    rows = con.execute(
        """SELECT t.id, t.waits_for, v.at, p.until FROM ticket t LEFT JOIN pause p ON p.ticket = t.id
          JOIN ticket e ON e.id = t.epic JOIN event v ON v.id = t.waits_since
          WHERE t.state NOT IN ('done', 'cancelled')
            AND NOT EXISTS (SELECT 1 FROM work WHERE ticket = t.id AND ended IS NULL)
          ORDER BY e.priority, e.id, t.id"""
    ).fetchall()
    for ticket, reason, at, until in rows:
        not_before = None if until is None else datetime.fromisoformat(until)
        if ticket in asked:
            names = " and ".join(asked[ticket].transitions)
            found.append(Waiting(ticket, None, f"a model to decide {names}", asked[ticket].since, not_before))
            continue
        facts = stored.load(con, ticket)
        role = None if ticket in refused else has_to_act(facts)
        if ticket not in refused:
            choice = choose(machines[facts.ticket.level], facts)
            if facts.ticket.state != State.BLOCKED:
                reason = choice.waits_for or reason
            elif ticket in facts.answered:
                reason = choice.asked["answered"].reason
            if in_the_way and (facts.ticket.level, facts.ticket.state) == (Level.EPIC, State.RELEASE):
                reason = str(in_the_way)
        found.append(Waiting(ticket, role, reason, datetime.fromisoformat(at), not_before))
    return found
