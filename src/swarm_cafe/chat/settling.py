"""What a message of yours settles for a ticket, and what whoever answers it is told about that.

It's saved as your agreement, approval or answer together with the message. Whether it is one, a model decides later.
"""

import json
import sqlite3

from swarm_cafe.chat.reading import Message, Place, linked_epics
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.core import handin, runs, shown, waiting
from swarm_cafe.core.waiting import Use
from swarm_cafe.store import facts as stored
from swarm_cafe.workflow.shared import TRIES
from swarm_cafe.workflow.types import FINAL

COUNTS_AS = {"agreement": "an agreement to", "approval": "an approval of", "answer": "an answer to the question of"}
# decided together with your approval, but not about your message
BY_SOMEBODY_ELSE = frozenset({"mr-findings-while-waiting", "mr-findings-half-way"})
CHANGES_WANTED = frozenset({"changes-wanted", "changes-wanted-half-way"})


def settle(con: sqlite3.Connection, event: int, place: Place, text: str, id: str) -> Use | None:
    """What it counts as. In a thread it can only be for an epic that comes from there."""
    ticket = about(con, place)
    return None if ticket is None else handin.settle(con, event, ticket, text, id)


def about(con: sqlite3.Connection, place: Place) -> int | None:
    """The ticket that your message there is about: the one it's on, or the only epic from this thread that waits."""
    if place.ticket is not None:
        return place.ticket
    waits = _epics_that_wait(con, place)
    return waits[0] if len(waits) == 1 else None


def _epics_that_wait(con: sqlite3.Connection, place: Place) -> list[int]:
    return [epic for epic in linked_epics(con, place) if waiting.waits_for_you(stored.load(con, epic)) is not None]


def outcome(con: sqlite3.Connection, message: Message) -> str | None:
    """In words, for whoever answers it. None: there is nothing to say about it."""
    if message.news is not None:
        return (
            f'This was asked on the pull request. Answer it with `swarm message {message.id} "<text>"`, which puts '
            "your answer there too. So everybody who sees the pull request can read it, and none "
            "of them knows this chat."
        )
    if message.author != HUMAN:
        return None
    if message.used_as is None or message.used_for is None:
        return _for_none(con, message.place)
    there = shown.place(con, message.used_for)
    assert there is not None
    now = f"Its state is now: {there.state.replace('_', ' ')}."
    ticket = f"{there.level} {message.used_for}"
    counts = f"This counts as {COUNTS_AS[message.used_as]} {ticket}."
    # the newest question for a model that has this message in it
    question = con.execute(
        """SELECT q.id, a.answers, p.to_role FROM result r
            JOIN llm_question q ON q.ticket = r.ticket AND q.visit = r.visit AND q.about >= r.id
              AND q.transitions <> '[]'
            LEFT JOIN llm_answer a ON a.question = q.id LEFT JOIN passed_on p ON p.id = a.id
          WHERE r.id = ? ORDER BY q.id DESC LIMIT 1""",
        (message.id,),
    ).fetchone()
    if question is not None and question["answers"] is not None:
        true = {name for name, yes in json.loads(question["answers"]).items() if yes}
        to = question["to_role"]
        goes_on = "" if to is None else f" So the question was passed on to the {to.replace('_', ' ')}, who is tagged."
        return f"{_decided(true, counts, ticket)}{goes_on} {now}"
    why = None
    if _moved_on(con, message.id):
        why = f"the {there.level} has moved on before a model decided whether it settles that"
    elif message.used_as == "approval" and stored.load(con, message.used_for).epic.approval != "owner":
        why = "it needs approvals on its merge request now, and only those count"
    if why is not None:
        return f"This was taken as {COUNTS_AS[message.used_as]} {ticket}, but it no longer counts: {why}. {now}"
    if question is not None and len(runs.failed(con, question["id"])) >= TRIES:
        how = "Say so, and ask the owner to say it in other words."
        return f"{counts} But a model couldn't decide {TRIES} times whether it settles that, so it still waits. {how}"
    return f"{counts} Whether it settles that isn't decided yet. {now}"


def _moved_on(con: sqlite3.Connection, message: int) -> bool:
    """Whether the ticket isn't waiting any more for what this message was about."""
    query = "SELECT t.visit <> r.visit, t.state FROM result r JOIN ticket t ON t.id = r.ticket WHERE r.id = ?"
    moved, state = con.execute(query, (message,)).fetchone()
    return bool(moved) or state in FINAL


def _decided(true: set[str], counts: str, ticket: str) -> str:
    """`true`: the transitions that a model said yes to. One of them can be about what somebody else wrote."""
    if CHANGES_WANTED & true:  # it comes before an approval
        said = f"This is no approval of {ticket}: a model decided that it asks for a change before the merge."
    elif true - BY_SOMEBODY_ELSE:
        said = f"{counts} A model decided that it settles that."
    else:
        said = f"{counts} A model decided that it doesn't settle that."
    if BY_SOMEBODY_ELSE & true:
        said += " Somebody else asks for a change on the merge request, so it isn't merged yet."
    return said


def _for_none(con: sqlite3.Connection, place: Place) -> str | None:
    """Several could be meant, and nobody guesses."""
    if place.ticket is not None:
        asks = waiting.several(con, place.ticket)
        what = f"Several tickets below epic {place.ticket} ask the owner something"
    else:
        epics = _epics_that_wait(con, place)
        asks = [(epic, shown.title(con, epic)) for epic in epics] if len(epics) > 1 else []
        what = "Several epics from this thread wait for the owner"
    if not asks:
        return None
    lines = "\n".join(f"- {_level(con, ticket)} {ticket}: {' '.join(text.split())}" for ticket, text in asks)
    how = "If it was meant for one of them, ask the owner which one, and name them with their numbers."
    return f"{what}, so this counts for none of them:\n\n{lines}\n\n{how}"


def _level(con: sqlite3.Connection, ticket: int) -> str:
    there = shown.place(con, ticket)
    assert there is not None
    return there.level
