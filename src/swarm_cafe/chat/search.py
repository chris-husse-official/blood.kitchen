"""Finds messages and tickets by their words, with SQLite's full-text search."""

import sqlite3
from dataclasses import dataclass

from swarm_cafe.chat import reading
from swarm_cafe.chat.reading import Message
from swarm_cafe.workflow.types import Level

LONG = 30  # words that are shown of a ticket


@dataclass(frozen=True)
class FoundTicket:
    id: int
    level: Level
    title: str
    text: str  # the part of its text, its rules or its plan where the words are


type Found = Message | FoundTicket


def find(con: sqlite3.Connection, words: str, last: int = 50) -> list[Found]:
    """What has all the words, the newest first. A ticket is as new as its latest version."""
    query = " ".join('"{}"'.format(word.replace('"', '""')) for word in words.replace("\0", " ").split())
    if not query:
        return []
    rows = con.execute(
        """SELECT s.rowid AS number, s.title, snippet(chat_search, 1, '', '', '…', ?) AS part,
            iif(s.rowid > 0, s.rowid, (SELECT max(event) FROM version WHERE ticket = -s.rowid)) AS event
          FROM chat_search s WHERE chat_search MATCH ? ORDER BY event DESC, s.rowid DESC LIMIT ?""",
        (LONG, query, last),
    ).fetchall()
    messages = reading.by_number(con, [row["number"] for row in rows if row["number"] > 0])
    return [messages[row["number"]] if row["number"] > 0 else _ticket(con, row) for row in rows]


def index_message(con: sqlite3.Connection, message: int, text: str) -> None:
    con.execute("INSERT INTO chat_search (rowid, title, text) VALUES (?, '', ?)", (message, text))


def index_ticket(con: sqlite3.Connection, ticket: int) -> None:
    """The latest version, in place of the one before. Runs in the transaction that saves it."""
    title, text, number = con.execute(
        "SELECT title, text, number FROM version WHERE ticket = ? ORDER BY number DESC LIMIT 1", (ticket,)
    ).fetchone()
    rules = con.execute("SELECT text FROM rule WHERE story = ? AND version = ? ORDER BY number", (ticket, number))
    whole = "\n".join([text, *(rule for (rule,) in rules)])
    con.execute("DELETE FROM chat_search WHERE rowid = ?", (-ticket,))
    con.execute("INSERT INTO chat_search (rowid, title, text) VALUES (?, ?, ?)", (-ticket, title, whole))


def refill(con: sqlite3.Connection) -> None:
    """Writes all of it anew from the messages and tickets. Runs in the transaction of a migration."""
    refill_messages(con)
    for (ticket,) in con.execute("SELECT DISTINCT ticket FROM version").fetchall():
        index_ticket(con, ticket)


def refill_messages(con: sqlite3.Connection) -> None:
    """The same for a chat without tickets."""
    con.execute("DELETE FROM chat_search")
    con.execute("INSERT INTO chat_search (rowid, title, text) SELECT id, '', text FROM chat_message")


def _ticket(con: sqlite3.Connection, row: sqlite3.Row) -> FoundTicket:
    number = -row["number"]
    level = con.execute("SELECT level FROM ticket WHERE id = ?", (number,)).fetchone()[0]
    return FoundTicket(number, Level(level), row["title"], row["part"])
