"""What is saved about tickets, for those who work on them."""

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass

from swarm_cafe.workflow.types import CODER, Level, State


@dataclass(frozen=True)
class Task:
    id: int
    epic: int
    state: State
    title: str
    visit: int
    tries: int  # that failed in this visit
    passed: str | None  # the commit that may be merged now


@dataclass(frozen=True)
class Found:
    what: str
    place: str
    fix: str


@dataclass(frozen=True)
class Reviewed:
    role: str
    text: str | None
    findings: tuple[Found, ...]
    new: bool  # nothing was handed in since


@dataclass(frozen=True)
class Asked:
    by: str
    role: str  # who was asked
    text: str
    replies: tuple[tuple[str, str], ...]  # who answered, and what


@dataclass(frozen=True)
class Shown:
    """A ticket as an agent gets to see it."""

    id: int
    epic: int
    level: Level
    state: State
    title: str
    text: str
    rules: Mapping[int, str]  # its own, or those of its story that it covers
    below: tuple[tuple[int, str, State], ...]  # the tickets right below it, with their titles
    story: tuple[int, str, str] | None  # of a task that belongs to one: its number, title and text
    fixes: tuple[Found, ...]  # what a follow-up is for
    reviews: tuple[Reviewed, ...]
    questions: tuple[Asked, ...]
    failed: tuple[str, ...]  # since the last hand-in: what check, CI or the merge said when it failed
    last_run: str | None  # the file of the last coder's run


def task(con: sqlite3.Connection, ticket: int) -> Task | None:
    """None: it's no task."""
    row = con.execute(
        """SELECT t.epic, t.state, t.visit, v.title, m.sha, (
            SELECT count(*) FROM result r
            WHERE r.ticket = t.id AND r.visit = t.visit AND r.kind = 'failure' AND r.late = 0) AS tries
          FROM ticket t JOIN version v ON v.ticket = t.id LEFT JOIN mergeable m ON m.ticket = t.id
          WHERE t.id = ? AND t.level = 'task' ORDER BY v.number DESC LIMIT 1""",
        (ticket,),
    ).fetchone()
    if row is None:
        return None
    return Task(ticket, row["epic"], State(row["state"]), row["title"], row["visit"], row["tries"], row["sha"])


def is_final(con: sqlite3.Connection, ticket: int) -> bool:
    query = "SELECT 1 FROM ticket WHERE id = ? AND state IN ('done', 'cancelled')"
    return con.execute(query, (ticket,)).fetchone() is not None


def shown(con: sqlite3.Connection, ticket: int) -> Shown | None:
    """None: there is no such ticket."""
    me = con.execute("SELECT * FROM ticket WHERE id = ?", (ticket,)).fetchone()
    if me is None:
        return None
    title, text = _text(con, ticket)
    of_story, story = ticket, None
    if me["level"] == Level.TASK:
        of_story = me["parent"]
        if of_story != me["epic"]:
            story = (of_story, *_text(con, of_story))
    rules = {row[0]: row[1] for row in con.execute(_RULES, {"story": of_story, "task": ticket, "level": me["level"]})}
    handed_in = con.execute(
        "SELECT coalesce(max(id), 0) FROM result WHERE ticket = ? AND kind = 'commit' AND late = 0", (ticket,)
    ).fetchone()[0]
    below = con.execute("SELECT id, state FROM ticket WHERE parent = ? ORDER BY id", (ticket,)).fetchall()
    fixes = con.execute(
        "SELECT f.what, f.place, f.fix FROM current_fixes x JOIN finding f ON f.id = x.finding WHERE x.task = ? "
        "ORDER BY f.id",
        (ticket,),
    )
    failed = con.execute(
        """SELECT kind, coalesce(output, text, '') FROM result
          WHERE ticket = ? AND id > ? AND late = 0 AND ok = 0 AND kind IN ('check', 'ci', 'merge') ORDER BY id""",
        (ticket, handed_in),
    )
    # Of several that failed since, only the last one says how it is now
    latest = {kind: output for kind, output in failed}
    last_run = con.execute(
        "SELECT file FROM run WHERE ticket = ? AND role = ? ORDER BY id DESC LIMIT 1", (ticket, CODER)
    ).fetchone()
    return Shown(
        id=ticket,
        epic=me["epic"],
        level=Level(me["level"]),
        state=State(me["state"]),
        title=title,
        text=text,
        rules=rules,
        below=tuple((row["id"], _text(con, row["id"])[0], State(row["state"])) for row in below),
        story=story,
        fixes=tuple(Found(*row) for row in fixes),
        reviews=_reviews(con, ticket, handed_in),
        questions=_questions(con, ticket),
        failed=tuple(latest.values()),
        last_run=None if last_run is None else last_run[0],
    )


_RULES = """
SELECT r.number, r.text FROM rule r
WHERE r.story = :story AND r.version = (SELECT max(number) FROM version WHERE ticket = :story)
  AND (:level <> 'task' OR r.number IN (SELECT rule FROM current_covers WHERE task = :task))
ORDER BY r.number
"""


def _text(con: sqlite3.Connection, ticket: int) -> tuple[str, str]:
    query = "SELECT title, text FROM version WHERE ticket = ? ORDER BY number DESC LIMIT 1"
    row = con.execute(query, (ticket,)).fetchone()
    return row["title"], row["text"]


def _reviews(con: sqlite3.Connection, ticket: int, handed_in: int) -> tuple[Reviewed, ...]:
    rows = con.execute(
        "SELECT id, role, text FROM result WHERE ticket = ? AND kind = 'review' AND late = 0 ORDER BY id",
        (ticket,),
    ).fetchall()
    found: list[Reviewed] = []
    for row in rows:
        findings = con.execute("SELECT what, place, fix FROM finding WHERE event = ? ORDER BY id", (row["id"],))
        said = tuple(Found(*one) for one in findings)
        found.append(Reviewed(row["role"], row["text"], said, row["id"] > handed_in))
    return tuple(found)


def _questions(con: sqlite3.Connection, ticket: int) -> tuple[Asked, ...]:
    rows = con.execute(
        "SELECT id, role, asked, text FROM result WHERE ticket = ? AND kind = 'question' AND late = 0 ORDER BY id",
        (ticket,),
    ).fetchall()
    found: list[Asked] = []
    for row in rows:
        replies = con.execute("SELECT role, text FROM result WHERE question = ? ORDER BY id", (row["id"],))
        found.append(Asked(row["role"], row["asked"], row["text"], tuple((one[0], one[1]) for one in replies)))
    return tuple(found)
