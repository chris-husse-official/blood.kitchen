"""Loads what is saved about a ticket: everything its transitions look at."""

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import replace

from swarm_cafe.workflow import epic as epics
from swarm_cafe.workflow.types import (
    CHANGE,
    CHANGES,
    MERGE,
    ON_MERGE_REQUEST,
    PRODUCT_MANAGER,
    ChangeReview,
    Counts,
    Facts,
    Finding,
    Interference,
    Judgement,
    Level,
    Result,
    State,
    Ticket,
    WantedChange,
)

_TICKETS = """
SELECT t.*,
  (SELECT coalesce(max(number), 0) FROM version WHERE ticket = t.id) AS version,
  EXISTS (SELECT 1 FROM agreement a
    WHERE a.ticket = t.id AND a.version = (SELECT max(number) FROM version WHERE ticket = t.id)) AS agreed,
  (SELECT max(step) FROM move WHERE ticket = t.id AND to_state <> 'blocked'
    AND name NOT IN ('answered', 'drop-wanted', 'reopen-wanted')) AS entered,
  coalesce((SELECT kind FROM current_place WHERE task = t.id), 'work') AS kind,
  coalesce((SELECT repository FROM current_place WHERE task = t.id), '') AS repository,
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
  f.protected <> '[]' AND f.solution IS NULL AS unsolved, f.repository
FROM open_finding f JOIN ticket t ON t.id = f.ticket
WHERE t.epic = ? AND t.level <> 'task' AND t.state <> 'cancelled' ORDER BY f.id
"""
# An approval there doesn't count any more once the epic was In Progress again, or the CI agent had to fix something.
# But the fix can be there and approved before CI has passed with it. Then the approval is about the same commit.
# Half way, neither does one from before the last change.
# A late CI run counts for that too, unlike any other late result: its fixes are on the branch, and nobody approved them
_ON_MERGE_REQUEST = """
WHERE r.id = (
  SELECT max(id) FROM result WHERE ticket = :epic AND kind = 'approval' AND place = 'merge_request'
    AND id > (SELECT coalesce(max(step), 0) FROM move WHERE ticket = :epic AND to_state = 'in_progress')
    AND id > (SELECT coalesce(max(m.step), 0) FROM move m JOIN release_task k ON k.id = m.ticket
      WHERE k.epic = :epic AND k.kind = 'change' AND m.name IN ('created', 'merged'))
    AND NOT EXISTS (SELECT 1 FROM result f
      WHERE f.ticket = :epic AND f.kind = 'ci' AND f.ok = 1 AND json_array_length(f.small_fixes) > 0
        AND f.id > result.id AND f.sha IS NOT result.sha))
"""
# Tasks whose reply was judged to settle the question, and that wait for the worktree
_ANSWERED = """
SELECT t.id FROM ticket t
  JOIN llm_question q ON q.ticket = t.id AND q.visit = t.visit JOIN llm_answer a ON a.question = q.id
WHERE t.epic = ? AND t.level = 'task' AND t.state = 'blocked' AND t.came_from <> 'ready'
  AND q.about = (SELECT max(id) FROM result WHERE question = t.question) AND EXISTS (SELECT 1 FROM json_each(a.answers)
    WHERE key IN ('answered', 'import-wanted', 'drop-wanted', 'reopen-wanted') AND value = 1)
"""
# Tasks that are blocked by a question that you have to answer, also when it was passed on to you
_ASKS_YOU = """
SELECT t.id FROM ticket t JOIN result q ON q.id = t.question
WHERE t.epic = ? AND t.level = 'task' AND t.state = 'blocked' AND 'owner' = coalesce(
  (SELECT to_role FROM passed_on WHERE question = q.id ORDER BY id DESC LIMIT 1), q.asked)
"""
# In how many earlier visits of In Progress follow-ups were created, since somebody last decided how it goes on.
# Planning again what was lost with a cancelled ticket is no round: nobody found anything
_FOLLOW_UPS = """
SELECT count(DISTINCT (
  SELECT max(step) FROM move
  WHERE ticket = :epic AND to_state = 'in_progress' AND step < c.step
    AND name NOT IN ('answered', 'drop-wanted', 'reopen-wanted')))
FROM move c JOIN ticket t ON t.id = c.ticket
WHERE t.epic = :epic AND t.level = 'task' AND c.name = 'created' AND c.step < :entered
  AND EXISTS (SELECT 1 FROM fixes x JOIN finding f ON f.id = x.finding
    WHERE x.task = t.id AND NOT EXISTS (SELECT 1 FROM step WHERE id = f.event AND name = 'cancel'))
  AND c.step > (SELECT coalesce(max(step), 0) FROM move
    WHERE ticket = :epic AND name IN ('answered', 'findings-accepted'))
"""

# The repositories that are in `main` as the epic is now
_IN_MAIN = """
SELECT r.repository, max(NOT EXISTS (SELECT 1 FROM interference WHERE id = r.id)
  AND NOT EXISTS (SELECT 1 FROM merged_by_hand WHERE id = r.id)) AS in_order
FROM repository_merged r WHERE r.epic = :epic AND r.id > (
  SELECT coalesce(max(m.step), 0) FROM move m
    JOIN ticket t ON t.id = m.ticket LEFT JOIN current_place p ON p.task = t.id
  WHERE t.epic = :epic AND t.level = 'task' AND m.to_state = 'done'
    AND coalesce(p.kind, 'work') IN ('work', 'change') AND coalesce(p.repository, :first) = r.repository)
GROUP BY r.repository
"""
# The swarm adds its own merges with a step of the epic
_PLANNED_MERGES = """
SELECT k.id FROM release_task k JOIN move m ON m.ticket = k.id AND m.name = 'created' JOIN step s ON s.id = m.step
WHERE k.epic = ? AND k.kind = 'merge' AND k.state NOT IN ('done', 'cancelled') AND s.name = 'created'
"""
_EVER_MERGED = "SELECT DISTINCT repository FROM repository_merged WHERE epic = ?"
# Every version of main, the newest first, and whether only a merge of this epic led to it
_MAINS = """
SELECT v.sha, EXISTS (SELECT 1 FROM repository_merged o WHERE o.id = v.id AND o.epic = ? AND o.other_main = 0
  AND NOT EXISTS (SELECT 1 FROM interference WHERE id = o.id)) AS own
FROM main_version v ORDER BY v.id DESC
"""
_BASES = """
SELECT DISTINCT base FROM result WHERE ticket = ? AND base IS NOT NULL AND base NOT IN (SELECT sha FROM main_version)
"""
_IMPORT_FIRST = """
SELECT min(e.id) FROM approved_by_import a JOIN ticket e ON e.id = a.epic
WHERE a.holds_up = 1 AND e.state NOT IN ('done', 'cancelled')
"""


def load(con: sqlite3.Connection, ticket: int, repositories: Sequence[str] = ()) -> Facts:
    """`repositories`: those of the project. A task that doesn't say where it works does so in the first one."""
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
        Finding(row["id"], row["ticket"], row["text"], bool(row["lost"]), bool(row["unsolved"]), row["repository"])
        for row in con.execute(_FINDINGS, (epic,))
    )
    worker = con.execute(
        "SELECT role FROM work WHERE ticket = ? AND visit = ? AND ended IS NULL", (ticket, me.visit)
    ).fetchone()
    main, tested_too = _mains(con, epic)
    first = repositories[0] if repositories else ""
    there = {"epic": epic, "first": first}
    in_main = {name: bool(ready) for name, ready in con.execute(_IN_MAIN, there)}
    built = [task for task in tickets.values() if task.level == Level.TASK and task.state == State.DONE]
    changes = {task.repository or first for task in built if task.kind in CHANGES}
    is_epic = me.level == Level.EPIC
    if is_epic:  # what the suite said before the last change of a release was about something else
        last = max((task.step for task in built if task.kind == CHANGE), default=0)
        results = tuple(result for result in results if result.kind != "ci" or result.id > last)
    about = _about(con, me, results, replies)
    requests = _requests(con, epic) if is_epic else ()
    small = frozenset(id for id, _, size in requests if size is not None)
    answers = _answers(con, me, about) if about else {}
    if requests and len(small) == len(requests):  # a model has said it about each of them, maybe in an earlier visit
        answers |= dict.fromkeys(ON_MERGE_REQUEST, True)
    on_merge_request = _results(con, _ON_MERGE_REQUEST, {"epic": epic}) if is_epic else ()
    facts = Facts(
        ticket=me,
        tickets=tickets,
        results=results,
        question=replace(question[0], asked=passed_on or question[0].asked) if question else None,
        passed_on=passed_on is not None,
        replies=replies,
        requests=tuple((id, text) for id, text, _ in requests),
        small=small,
        reviews=_reviews(con, epic) if is_epic else (),
        wanted=_wanted(con, me) if is_epic else (),
        interference=_interference(con, me) if me.level != Level.STORY else (),
        merged_by_hand=_merged_by_hand(con, epic),
        merge_begun=is_epic and me.state == State.RELEASE and (worker is not None or _merging(con, epic)),
        merging=_merging(con, epic),
        findings=findings,
        judgement=_judgement(con, me) if me.counts_as == State.PRODUCT_REVIEW and not is_epic else None,
        passed=_passed(con, ticket),
        on_merge_request=on_merge_request[0] if on_merge_request else None,
        cancelling=_cancelling(con, epic),
        answered=frozenset(r[0] for r in con.execute(_ANSWERED, (epic,))) if me.level == Level.TASK else frozenset(),
        asks_you=frozenset(r[0] for r in con.execute(_ASKS_YOU, (epic,))) if is_epic else frozenset(),
        worker=worker[0] if worker else None,
        main=main,
        tested_too=tested_too,
        planned_merges=frozenset(id for (id,) in con.execute(_PLANNED_MERGES, (epic,))),
        in_main=frozenset(in_main),
        in_order=frozenset(name for name, ready in in_main.items() if ready),
        unmerged=frozenset(changes - set(in_main)),
        at_once=con.execute("SELECT 1 FROM approved_by_import WHERE epic = ?", (epic,)).fetchone() is not None,
        ever_merged=frozenset(name for (name,) in con.execute(_EVER_MERGED, (epic,))),
        import_first=_import_first(con, epic) if is_epic else None,
        missing=epics.missing(load(con, epic, repositories)) if me.kind == MERGE else None,
        about=about,
        written=_written(con, epic) if me.state == State.BACKLOG and is_epic else 0,
        answers=answers,
        counts=_counts(con, me, results, bool(findings)),
    )
    if facts.merge_begun and facts.half_way and not _merging(con, epic) and epics.untested(facts):
        return replace(facts, merge_begun=False)  # whoever works on it runs the suite again first
    return facts


def _mains(con: sqlite3.Connection, epic: int) -> tuple[str | None, frozenset[str]]:
    """The latest version of main, and those before it from which only this epic's own merges led on."""
    latest: str | None = None
    before: set[str] = set()
    for sha, own in con.execute(_MAINS, (epic,)):
        if latest is None:
            latest = sha
        before.add(sha)
        if not own:
            break
    else:  # nobody else has moved it since the swarm knows about it, so what was there before counts too
        before |= {base for (base,) in con.execute(_BASES, (epic,))}
    return latest, frozenset(before - {latest})


def import_first(con: sqlite3.Connection) -> int | None:
    """The epic that fixes the tests of an import. No other one starts before it's done or cancelled."""
    return con.execute(_IMPORT_FIRST).fetchone()[0]


def _import_first(con: sqlite3.Connection, epic: int) -> int | None:
    """The epic that this one waits for. Of several from an import, the first one doesn't wait for the others."""
    first = import_first(con)
    return None if first == epic else first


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
            kind=row["kind"],
            repository=row["repository"],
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


def _requests(con: sqlite3.Connection, epic: int) -> tuple[tuple[int, str, str | None], ...]:
    query = """SELECT id, author || ': ' || text, size FROM change_request
      WHERE epic = ? AND kind = 'comment' AND state = 'open' AND coalesce(size, 'small') = 'small' ORDER BY id"""
    return tuple((row[0], row[1], row[2]) for row in con.execute(query, (epic,)))


def _reviews(con: sqlite3.Connection, epic: int) -> tuple[ChangeReview, ...]:
    query = """SELECT id, author, text, size FROM change_request
      WHERE epic = ? AND kind = 'review' AND state = 'open' ORDER BY id"""
    return tuple(ChangeReview(*row) for row in con.execute(query, (epic,)))


def _wanted(con: sqlite3.Connection, epic: Ticket) -> tuple[WantedChange, ...]:
    query = """SELECT id, author, text, size, question IS NOT NULL AND question IS ? AS asked, answered, repository
      FROM change_request WHERE epic = ? AND state = 'open' AND size IN ('unclear', 'large') ORDER BY id"""
    return tuple(
        WantedChange(
            row["id"],
            row["author"],
            row["text"],
            row["size"],
            bool(row["asked"]),
            row["answered"],
            row["repository"],
        )
        for row in con.execute(query, (epic.question, epic.id))
    )


def _interference(con: sqlite3.Connection, me: Ticket) -> tuple[Interference, ...]:
    query = """SELECT id, what, who, commits, question, repository FROM interference
      WHERE ticket = ? AND (question IS NULL OR question = ?) ORDER BY id"""
    return tuple(
        Interference(
            row["id"],
            row["what"],
            row["who"],
            tuple(json.loads(row["commits"])),
            row["question"] is not None,
            row["repository"],
        )
        for row in con.execute(query, (me.id, me.question))
    )


def _merged_by_hand(con: sqlite3.Connection, epic: int) -> str | None:
    row = con.execute("SELECT who FROM merged_by_hand WHERE epic = ?", (epic,)).fetchone()
    return None if row is None else row[0]


def _merging(con: sqlite3.Connection, epic: int) -> bool:
    """Whether a merge was sent, and nobody knows yet how it ended."""
    query = """SELECT 1 FROM outbox WHERE kind = 'merge' AND sent_at IS NULL AND given_up IS NULL
      AND json_extract(payload, '$.ticket') = ?"""
    return con.execute(query, (epic,)).fetchone() is not None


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
    """The review of the epic since the story was built, unless it came too late or its visit ended without it.

    That's after a clash, and after somebody else changed the epic's branch or its merge request.
    """
    query = """
        SELECT r.id FROM result r WHERE r.ticket = :epic AND r.kind = 'review' AND r.role = :role AND r.late = 0
          AND r.id > :entered
          AND NOT EXISTS (SELECT 1 FROM move m WHERE m.ticket = :epic AND m.name NOT IN ('ask', 'answered')
            AND m.step > r.visit AND m.step < r.id)
          AND coalesce((SELECT name FROM move WHERE ticket = :epic AND step > r.id ORDER BY step LIMIT 1), '')
            NOT IN ('clash', 'interfered')
        ORDER BY r.id DESC LIMIT 1"""
    row = con.execute(query, {"epic": story.epic, "role": PRODUCT_MANAGER, "entered": story.entered}).fetchone()
    if row is None:
        return None
    found = con.execute("SELECT ticket FROM finding WHERE event = ?", (row[0],))
    return Judgement(row[0], frozenset(ticket for (ticket,) in found))


def _about(con: sqlite3.Connection, me: Ticket, results: tuple[Result, ...], replies: tuple[Result, ...]) -> int:
    said = [result.id for result in (*results, *replies) if result.kind in ("agreement", "reply")]
    if me.level == Level.EPIC:
        query = "SELECT max(id) FROM change_request WHERE epic = ? AND kind = 'comment'"  # no model reads the reviews
        said.append(con.execute(query, (me.id,)).fetchone()[0] or 0)
    return max(said, default=0)


def _answers(con: sqlite3.Connection, me: Ticket, about: int) -> dict[str, bool]:
    query = """
        SELECT e.key, e.value FROM llm_question q JOIN llm_answer a ON a.question = q.id, json_each(a.answers) e
        WHERE q.ticket = ? AND q.visit = ? AND q.about = ? ORDER BY q.id"""
    return {name: bool(answer) for name, answer in con.execute(query, (me.id, me.visit, about))}


def _counts(con: sqlite3.Connection, me: Ticket, results: tuple[Result, ...], findings: bool) -> Counts:
    # An answer starts the count again, and so does somebody new who is asked, or a repository that was merged
    query = """SELECT max(coalesce((SELECT max(id) FROM passed_on WHERE question = ?), 0),
      coalesce((SELECT max(id) FROM repository_merged WHERE epic = ?), 0))"""
    start = max(me.step, con.execute(query, (me.question, me.id)).fetchone()[0])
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
        values = {"epic": me.id, "entered": me.entered}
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
