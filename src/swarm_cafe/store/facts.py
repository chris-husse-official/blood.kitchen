"""Loads what is saved about a ticket: everything its transitions look at."""

import sqlite3
from dataclasses import replace

from swarm_cafe.workflow.types import (
    PRODUCT_MANAGER,
    Counts,
    Facts,
    Finding,
    Judgement,
    Level,
    Result,
    State,
    Ticket,
)

_TICKETS = """
SELECT t.*,
  (SELECT coalesce(max(number), 0) FROM version WHERE ticket = t.id) AS version,
  EXISTS (SELECT 1 FROM agreement a
    WHERE a.ticket = t.id AND a.version = (SELECT max(number) FROM version WHERE ticket = t.id)) AS agreed,
  (SELECT max(step) FROM move WHERE ticket = t.id AND name <> 'answered' AND to_state <> 'blocked') AS entered,
  (SELECT name FROM move WHERE ticket = t.id AND step = t.step AND to_state = 'blocked') AS blocked_by
FROM ticket t WHERE t.epic = ? ORDER BY t.id
"""
_RESULT = """
SELECT r.id, r.kind, r.version, r.role, r.ok, r.sha, r.base, r.text, r.asked, r.question, r.place,
  EXISTS (SELECT 1 FROM finding WHERE event = r.id AND needs_plan = 1) AS needs_plan
FROM result r
"""
_FINDINGS = """
SELECT f.id, f.ticket, f.what || ' (' || f.place || '): ' || f.fix AS text,
  EXISTS (SELECT 1 FROM step WHERE id = f.event AND name = 'cancel') AS lost,
  f.protected <> '[]' AND f.solution IS NULL AS unsolved
FROM open_finding f JOIN ticket t ON t.id = f.ticket
WHERE t.epic = ? AND t.level <> 'task' AND t.state <> 'cancelled' ORDER BY f.id
"""
# An approval there doesn't count any more once the epic was In Progress again, or the CI agent had to fix something.
# A late CI run counts for that too, unlike any other late result: its fixes are on the branch, and nobody approved them
_ON_MERGE_REQUEST = """
WHERE r.id = (
  SELECT max(id) FROM result WHERE ticket = :epic AND kind = 'approval' AND place = 'merge_request'
    AND id > (SELECT coalesce(max(step), 0) FROM move WHERE ticket = :epic AND to_state = 'in_progress')
    AND id > (SELECT coalesce(max(id), 0) FROM result
      WHERE ticket = :epic AND kind = 'ci' AND ok = 1 AND json_array_length(small_fixes) > 0))
"""
# Tasks whose reply was judged to settle the question, and that wait for the worktree
_ANSWERED = """
SELECT t.id FROM ticket t
  JOIN llm_question q ON q.ticket = t.id AND q.visit = t.visit JOIN llm_answer a ON a.question = q.id
WHERE t.epic = ? AND t.level = 'task' AND t.state = 'blocked' AND t.came_from <> 'ready'
  AND q.about = (SELECT max(id) FROM result WHERE question = t.question) AND json_extract(a.answers, '$.answered') = 1
"""
# In how many earlier visits of In Progress follow-ups were created, since somebody last decided how it goes on.
# Planning again what was lost with a cancelled ticket is no round: nobody found anything
_FOLLOW_UPS = """
SELECT count(DISTINCT (
  SELECT max(step) FROM move
  WHERE ticket = :epic AND to_state = 'in_progress' AND name <> 'answered' AND step < c.step))
FROM move c JOIN ticket t ON t.id = c.ticket
WHERE t.epic = :epic AND t.level = 'task' AND c.name = 'created' AND c.step < :visit
  AND EXISTS (SELECT 1 FROM fixes x JOIN finding f ON f.id = x.finding
    WHERE x.task = t.id AND NOT EXISTS (SELECT 1 FROM step WHERE id = f.event AND name = 'cancel'))
  AND c.step > (SELECT coalesce(max(step), 0) FROM move
    WHERE ticket = :epic AND name IN ('answered', 'findings-accepted'))
"""


def load(con: sqlite3.Connection, ticket: int) -> Facts:
    row = con.execute("SELECT epic FROM ticket WHERE id = ?", (ticket,)).fetchone()
    if row is None:
        raise LookupError(f"there is no ticket {ticket}")
    epic: int = row[0]
    tickets = _tickets(con, epic)
    me = tickets[ticket]
    results = _results(con, "WHERE r.ticket = ? AND r.visit = ? AND r.late = 0 ORDER BY r.id", (ticket, me.visit))
    question = _results(con, "WHERE r.id = ?", (me.question,)) if me.question else ()
    replies = _results(con, "WHERE r.question = ? ORDER BY r.id", (me.question,)) if me.question else ()
    passed_on = _passed_on(con, me.question)
    findings = tuple(
        Finding(row["id"], row["ticket"], row["text"], bool(row["lost"]), bool(row["unsolved"]))
        for row in con.execute(_FINDINGS, (epic,))
    )
    worker = con.execute(
        "SELECT role FROM work WHERE ticket = ? AND visit = ? AND ended IS NULL", (ticket, me.visit)
    ).fetchone()
    main = con.execute("SELECT sha FROM main_version ORDER BY id DESC LIMIT 1").fetchone()
    is_epic = me.level == Level.EPIC
    about = _about(con, me, results, replies)
    on_merge_request = _results(con, _ON_MERGE_REQUEST, {"epic": epic}) if is_epic else ()
    return Facts(
        ticket=me,
        tickets=tickets,
        results=results,
        question=replace(question[0], asked=passed_on or question[0].asked) if question else None,
        passed_on=passed_on is not None,
        replies=replies,
        requests=_requests(con, epic) if is_epic else (),
        findings=findings,
        judgement=_judgement(con, me) if me.counts_as == State.PRODUCT_REVIEW and not is_epic else None,
        passed=_passed(con, ticket),
        on_merge_request=on_merge_request[0] if on_merge_request else None,
        cancelling=_cancelling(con, epic),
        answered=frozenset(r[0] for r in con.execute(_ANSWERED, (epic,))) if me.level == Level.TASK else frozenset(),
        worker=worker[0] if worker else None,
        main=main[0] if main else None,
        about=about,
        written=_written(con, epic) if me.state == State.BACKLOG and is_epic else 0,
        answers=_answers(con, me, about) if about else {},
        counts=_counts(con, me, results, bool(findings)),
    )


def _passed_on(con: sqlite3.Connection, question: int | None) -> str | None:
    """Who has the question now, if somebody passed it on."""
    query = "SELECT to_role FROM passed_on WHERE question = ? ORDER BY id DESC LIMIT 1"
    row = con.execute(query, (question,)).fetchone()
    return None if row is None else row[0]


def _tickets(con: sqlite3.Connection, epic: int) -> dict[int, Ticket]:
    rules = _sets(con, "SELECT story, number FROM current_rule JOIN ticket t ON t.id = story WHERE t.epic = ?", epic)
    builds_on = _sets(
        con, "SELECT task, other FROM current_builds_on JOIN ticket t ON t.id = task WHERE t.epic = ?", epic
    )
    covers = _sets(con, "SELECT task, rule FROM current_covers JOIN ticket t ON t.id = task WHERE t.epic = ?", epic)
    fixes = _sets(con, "SELECT task, finding FROM current_fixes JOIN ticket t ON t.id = task WHERE t.epic = ?", epic)
    nothing: frozenset[int] = frozenset()
    return {
        row["id"]: Ticket(
            id=row["id"],
            level=Level(row["level"]),
            parent=row["parent"],
            epic=row["epic"],
            state=State(row["state"]),
            came_from=State(row["came_from"]) if row["came_from"] else None,
            blocked_by=row["blocked_by"],
            question=row["question"],
            visit=row["visit"],
            step=row["step"],
            entered=row["entered"] or 0,
            priority=row["priority"] or 0,
            from_improvement=bool(row["from_improvement"]),
            approval=row["approval"],
            turn=bool(row["turn"]),
            requires_ci=bool(row["requires_ci"]),
            version=row["version"],
            agreed=bool(row["agreed"]),
            rules=rules.get(row["id"], nothing),
            builds_on=builds_on.get(row["id"], nothing),
            covers=covers.get(row["id"], nothing),
            fixes=fixes.get(row["id"], nothing),
        )
        for row in con.execute(_TICKETS, (epic,))
    }


def _sets(con: sqlite3.Connection, query: str, epic: int) -> dict[int, frozenset[int]]:
    found: dict[int, set[int]] = {}
    for ticket, value in con.execute(query, (epic,)):
        found.setdefault(ticket, set()).add(value)
    return {ticket: frozenset(values) for ticket, values in found.items()}


def _results(
    con: sqlite3.Connection, where: str, values: tuple[int | None, ...] | dict[str, int]
) -> tuple[Result, ...]:
    return tuple(
        Result(
            id=row["id"],
            kind=row["kind"],
            version=row["version"],
            role=row["role"],
            ok=None if row["ok"] is None else bool(row["ok"]),
            sha=row["sha"],
            base=row["base"],
            text=row["text"],
            asked=row["asked"],
            question=row["question"],
            place=row["place"],
            needs_plan=bool(row["needs_plan"]),
        )
        for row in con.execute(_RESULT + where, values)
    )


def _requests(con: sqlite3.Connection, epic: int) -> tuple[tuple[int, str], ...]:
    query = "SELECT id, author || ': ' || text FROM change_request WHERE epic = ? AND state = 'open' ORDER BY id"
    return tuple((row[0], row[1]) for row in con.execute(query, (epic,)))


def _passed(con: sqlite3.Connection, ticket: int) -> dict[str, Result]:
    who = {
        row["result"]: row["who"] for row in con.execute("SELECT who, result FROM passed WHERE ticket = ?", (ticket,))
    }
    where = "WHERE r.id IN (SELECT result FROM passed WHERE ticket = ?) ORDER BY r.id"
    return {who[result.id]: result for result in _results(con, where, (ticket,))}


def _cancelling(con: sqlite3.Connection, epic: int) -> frozenset[int]:
    query = """
        SELECT DISTINCT t.id FROM ticket t JOIN result r ON r.ticket = t.id AND r.kind = 'cancel'
        WHERE t.epic = ? AND t.state NOT IN ('done', 'cancelled')"""
    return frozenset(row[0] for row in con.execute(query, (epic,)))


def _written(con: sqlite3.Connection, epic: int) -> int:
    query = "SELECT max(v.event) FROM version v JOIN ticket t ON t.id = v.ticket WHERE t.epic = ? AND t.level <> 'task'"
    return con.execute(query, (epic,)).fetchone()[0] or 0


def _judgement(con: sqlite3.Connection, story: Ticket) -> Judgement | None:
    """The review of the epic since the story was built, unless its visit ended in a clash or it came too late."""
    query = """
        SELECT r.id FROM result r WHERE r.ticket = :epic AND r.kind = 'review' AND r.role = :role AND r.late = 0
          AND r.id > :entered
          AND NOT EXISTS (SELECT 1 FROM move m WHERE m.ticket = :epic AND m.name NOT IN ('ask', 'answered')
            AND m.step > r.visit AND m.step < r.id)
          AND 'clash' IS NOT (SELECT name FROM move WHERE ticket = :epic AND step > r.id ORDER BY step LIMIT 1)
        ORDER BY r.id DESC LIMIT 1"""
    row = con.execute(query, {"epic": story.epic, "role": PRODUCT_MANAGER, "entered": story.entered}).fetchone()
    if row is None:
        return None
    found = con.execute("SELECT ticket FROM finding WHERE event = ?", (row[0],))
    return Judgement(row[0], frozenset(ticket for (ticket,) in found))


def _about(con: sqlite3.Connection, me: Ticket, results: tuple[Result, ...], replies: tuple[Result, ...]) -> int:
    said = [result.id for result in (*results, *replies) if result.kind in ("agreement", "reply")]
    if me.level == Level.EPIC:
        said.append(con.execute("SELECT max(id) FROM change_request WHERE epic = ?", (me.id,)).fetchone()[0] or 0)
    return max(said, default=0)


def _answers(con: sqlite3.Connection, me: Ticket, about: int) -> dict[str, bool]:
    query = """
        SELECT e.key, e.value FROM llm_question q JOIN llm_answer a ON a.question = q.id, json_each(a.answers) e
        WHERE q.ticket = ? AND q.visit = ? AND q.about = ? ORDER BY q.id"""
    return {name: bool(answer) for name, answer in con.execute(query, (me.id, me.visit, about))}


def _counts(con: sqlite3.Connection, me: Ticket, results: tuple[Result, ...], findings: bool) -> Counts:
    # An answer starts the count again, and so does somebody new who is asked
    query = "SELECT coalesce(max(id), 0) FROM passed_on WHERE question = ?"
    start = max(me.step, con.execute(query, (me.question,)).fetchone()[0])
    since = [result for result in results if result.id > start]
    tries = checks = 0
    for result in since:
        if result.kind == "failure":
            tries += 1
        elif result.kind == "review":
            tries = 0
        elif result.kind == "check":
            checks = 0 if result.ok else checks + 1
    if me.state != State.IN_PROGRESS or me.level == Level.STORY:
        return Counts(tries=tries)
    if me.level == Level.EPIC:
        values = {"epic": me.id, "visit": me.visit}
        return Counts(tries=tries, follow_ups=con.execute(_FOLLOW_UPS, values).fetchone()[0] if findings else 0)
    reviews = con.execute(
        """SELECT count(*) FROM move WHERE ticket = :task AND name IN ('code-findings', 'qa-findings')
          AND step > (SELECT coalesce(max(step), 0) FROM move WHERE ticket = :task AND name = 'answered')""",
        {"task": me.id},
    ).fetchone()[0]
    merges = 0
    if me.step == me.visit:  # it has just come back, and nobody was asked since
        merges = con.execute(
            """SELECT count(*) FROM result r JOIN move m ON m.ticket = r.ticket AND m.step = :visit
              WHERE r.ticket = :task AND r.kind = 'failure' AND r.late = 0 AND m.name = 'merge-failed'
                AND r.visit = (SELECT max(step) FROM move WHERE ticket = :task AND step < :visit)""",
            {"task": me.id, "visit": me.visit},
        ).fetchone()[0]
    return Counts(tries=tries, merges=merges, checks=checks, reviews=reviews)
