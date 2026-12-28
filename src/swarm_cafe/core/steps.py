"""Writes one step: the tickets that move, what else changes with them, and the history. All in one transaction."""

import json
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from swarm_cafe.workflow import chart
from swarm_cafe.workflow.choose import Choice
from swarm_cafe.workflow.shared import REVIEWERS, below, stuck
from swarm_cafe.workflow.types import (
    COLLEAGUES,
    DEV_LEAD,
    FINAL,
    OWNER,
    SWARM,
    Answer,
    Effect,
    Facts,
    Interference,
    Level,
    Machine,
    Result,
    State,
    Ticket,
)

FIRST = {Level.EPIC: State.BACKLOG, Level.STORY: State.BACKLOG, Level.TASK: State.READY}
# What a ticket waits for when it comes into a state. `Core.waiting` says it more precisely
WAITS = {
    State.BACKLOG: "to be agreed on",
    State.READY: "to be started",
    State.IN_PROGRESS: "to be built",
    State.PRODUCT_REVIEW: "the product manager's review",
    State.CODE_REVIEW: "the dev lead's review",
    State.QA_REVIEW: "the QA lead's review",
    State.CI: "CI",
    State.RELEASE: "the merge",
}


@dataclass(frozen=True)
class Move:
    ticket: int
    name: str
    source: str  # '' for a new ticket
    target: str


@dataclass(frozen=True)
class Step:
    id: int
    epic: int
    ticket: int
    name: str
    moves: tuple[Move, ...]


def insert(con: sqlite3.Connection, table: str, **values: Any) -> None:
    names = ", ".join(values)
    con.execute(f"INSERT INTO {table} ({names}) VALUES ({', '.join('?' * len(values))})", [*values.values()])


def new_event(con: sqlite3.Connection, at: str, source: str | None = None) -> int:
    return con.execute("INSERT INTO event (at, input) VALUES (?, ?) RETURNING id", (at, source)).fetchone()[0]


def known(con: sqlite3.Connection, source: str) -> int | None:
    """The event of an input that came before."""
    row = con.execute("SELECT id FROM event WHERE input = ?", (source,)).fetchone()
    return None if row is None else row[0]


def time_of(con: sqlite3.Connection, event: int) -> datetime:
    return datetime.fromisoformat(con.execute("SELECT at FROM event WHERE id = ?", (event,)).fetchone()[0])


def add_finding(con: sqlite3.Connection, event: int, ticket: int, what: str, place: str, fix: str, **more: Any) -> int:
    values = {"event": event, "ticket": ticket, "what": what, "place": place, "fix": fix} | more
    insert(con, "finding", **values)
    return con.execute("SELECT max(id) FROM finding").fetchone()[0]


class Writer:
    """One step that is being written. Its row comes last, with `end`, and SQLite then checks the whole epic."""

    def __init__(self, con: sqlite3.Connection, event: int):
        self.con = con
        self.id = event
        self._moves: list[Move] = []

    def create(self, level: Level, parent: int | None, epic: int | None, **columns: Any) -> int:
        number: int = self.con.execute("SELECT coalesce(max(id), 0) + 1 FROM ticket").fetchone()[0]
        self._line(number, "created", "", FIRST[level])
        there = {"step": self.id, "visit": self.id, "waits_for": WAITS[FIRST[level]], "waits_since": self.id}
        place = {"id": number, "level": level, "parent": parent, "epic": number if epic is None else epic}
        insert(self.con, "ticket", **place, state=FIRST[level], **there, **columns)
        return number

    def move(self, ticket: Ticket, name: str, to: State, **columns: Any) -> None:
        self._line(ticket.id, name, ticket.state, to)
        values: dict[str, Any] = {"state": to, "came_from": None, "question": None, "step": self.id, "visit": self.id}
        values |= {"waits_for": WAITS.get(to), "waits_since": None if to in FINAL else self.id}
        if ticket.level == Level.EPIC:  # an epic keeps its turn only in CI and Release
            values["turn"] = int(ticket.turn and to in (State.CI, State.RELEASE))
            if ticket.approval != "merge_request" and to != State.DONE and self._approval_needed(ticket.id):
                approved_there(self.con, ticket.id)  # it came during a merge that didn't go through
        values |= columns
        names = ", ".join(f"{column} = ?" for column in values)
        self.con.execute(f"UPDATE ticket SET {names} WHERE id = ?", [*values.values(), ticket.id])
        self.con.execute("UPDATE work SET ended = ? WHERE ticket = ? AND ended IS NULL", (self.id, ticket.id))
        self.con.execute("DELETE FROM pause WHERE ticket = ?", (ticket.id,))
        if ticket.level == Level.EPIC and values["visit"] != ticket.visit and to != State.DONE:
            self._give_up_merge(ticket.id)

    def _approval_needed(self, epic: int) -> bool:
        return self.con.execute("SELECT 1 FROM approval_needed WHERE epic = ?", (epic,)).fetchone() is not None

    def _give_up_merge(self, epic: int) -> None:
        """A merge belongs to one visit of Release. The next one has a merge of its own."""
        self.con.execute(
            """UPDATE outbox SET given_up = ? WHERE kind = 'merge' AND sent_at IS NULL AND given_up IS NULL
              AND json_extract(payload, '$.ticket') = ?""",
            (self.id, epic),
        )

    def send(self, key: str, kind: str, **payload: Any) -> None:
        """Something to be sent after the commit. The key makes sure that it's never sent twice."""
        insert(self.con, "outbox", id=key, event=self.id, kind=kind, payload=json.dumps(payload))

    def end(self, epic: int, ticket: int, name: str, asked: Mapping[str, Answer]) -> Step:
        answers = {of: {"applies": answer.applies, "reason": answer.reason} for of, answer in asked.items()}
        insert(self.con, "step", id=self.id, epic=epic, ticket=ticket, name=name, asked=json.dumps(answers))
        return Step(self.id, epic, ticket, name, tuple(self._moves))

    def _line(self, ticket: int, name: str, source: str, target: str) -> None:
        insert(self.con, "move", step=self.id, ticket=ticket, name=name, from_state=source, to_state=target)
        self._moves.append(Move(ticket, name, str(source), str(target)))
        self.send(f"moved-{self.id}-{ticket}", "moved", ticket=ticket, name=name, source=source, target=target)


def take(
    con: sqlite3.Connection,
    event: int,
    machine: Machine,
    facts: Facts,
    choice: Choice,
    also: Callable[[Writer], None] = lambda _: None,
) -> Step:
    """Takes the transition that was chosen. `also` writes what else belongs to the step."""
    if choice.taken is None:
        raise ValueError("nothing was chosen")
    return _Taking(con, event, machine, facts, choice).run(also)


class _Taking:
    def __init__(self, con: sqlite3.Connection, event: int, machine: Machine, facts: Facts, choice: Choice):
        assert choice.taken is not None
        self.con = con
        self.write = Writer(con, event)
        self.machine = machine
        self.facts = facts
        self.choice = choice
        self.taken = choice.taken
        self.effects: dict[Effect, Callable[[], None]] = {
            Effect.AGREE: lambda: agree(con, event, facts),
            Effect.PASS: self._pass,
            Effect.LOSE_APPROVALS: lambda: self._lose("%"),
            Effect.LOSE_CI: lambda: self._lose("ci"),
            Effect.LOSE_APPROVAL_IF_FIXED: self._lose_approval_if_fixed,
            Effect.APPROVE: self._approve,
            Effect.FINDING_FROM_REPLY: self._finding_from_reply,
            Effect.FINDINGS_FROM_REQUESTS: self._findings_from_requests,
            Effect.ACCEPT_FINDINGS: self._accept_findings,
            Effect.DROP_REVIEW: self._drop_review,
            Effect.CANCEL_BELOW: self._cancel_below,
            Effect.CANCEL_OPEN: lambda: self._cancel_with_it(below(facts, facts.ticket)),
        }

    def run(self, also: Callable[[Writer], None]) -> Step:
        me, name = self.facts.ticket, self.taken.name
        target = chart.move(self.machine, me.state, name, me.came_from)
        columns: dict[str, Any] = {}
        if not self.taken.new_visit and (name != "answered" or me.blocked_by == "ask"):
            columns["visit"] = me.visit
        if Effect.QUESTION in self.taken.effects:
            columns |= self._question()
        if target == State.BLOCKED:  # findings that need a new plan lead back to In Progress
            columns["came_from"] = self._way_back()
        worker = self.con.execute(
            "SELECT role, employee FROM work WHERE ticket = ? AND ended IS NULL", (me.id,)
        ).fetchone()
        self.write.move(me, name, target, **columns)
        if Effect.START_WORK in self.taken.effects and worker is not None:
            who = {"role": worker["role"], "employee": worker["employee"]}
            insert(self.con, "work", id=self.write.id, ticket=me.id, visit=self.write.id, **who)
        for effect in self.taken.effects:
            if effect in self.effects:
                self.effects[effect]()
        self._deal_with_theirs()
        also(self.write)
        return self.write.end(me.epic, me.id, name, self.choice.asked)

    def _way_back(self) -> State:
        me = self.facts.ticket
        if self.taken.name == "qa-findings-to-lead":
            return State.IN_PROGRESS
        if self.taken.name == "interfered":  # nothing is merged after that without passing CI again
            return State.CI if me.counts_as == State.RELEASE else me.counts_as
        return me.state

    # ---- questions ----

    def _question(self) -> dict[str, Any]:
        """The question the ticket waits for: the one that the work left, or a new one."""
        facts, name = self.facts, self.taken.name
        there = facts.open_question if name == "ask" else None
        if there is not None:
            number, asked, text = there.id, there.asked or DEV_LEAD, there.text or ""
        else:
            number = self.write.id
            asked, text = self._what_to_ask()
            values = {"role": SWARM, "asked": asked, "text": text}
            insert(
                self.con,
                "result",
                id=number,
                ticket=facts.ticket.id,
                visit=facts.ticket.visit,
                version=facts.ticket.version or None,
                kind="question",
                **values,
            )
        if name == "interfered":  # what you were asked about before, and haven't settled, is part of it again
            query = "UPDATE interference SET question = ? WHERE ticket = ? AND (question IS NULL OR question = ?)"
            self.con.execute(query, (number, facts.ticket.id, facts.ticket.question))
        self.write.send(f"question-{number}", "question", ticket=facts.ticket.id, asked=asked, text=text)
        return {"question": number, "waits_for": f"an answer from the {asked}: {text}"}

    def _what_to_ask(self) -> tuple[str, str]:
        if self.taken.name == "clash":
            return DEV_LEAD, f"{' and '.join(self.choice.clash)} apply at the same time. How does it go on?"
        if self.taken.name == "needs-approval":
            return OWNER if self.facts.epic.approval == "owner" else COLLEAGUES, "May it be merged?"
        if self.taken.name == "needs-explanation":
            who = " and ".join(dict.fromkeys(review.author for review in self.facts.unexplained))
            return COLLEAGUES, f"{who} requested changes on the merge request without saying which. What should change?"
        if self.taken.name == "interfered":
            return OWNER, what_they_did(self.facts.interference, self.facts.ticket.level)
        if self.taken.name == "qa-findings-to-lead":
            return DEV_LEAD, "The QA lead has findings that need a new plan."
        why = stuck(self.facts)
        assert why is not None
        return why[0], f"It's stuck: {why[1]}. How does it go on?"

    def _deal_with_theirs(self) -> None:
        """You've said what should happen to somebody else's commits: the last one that you were asked about, and all
        before it. The swarm does that before anything else happens to the ticket."""
        me, what = self.facts.ticket, {"import-wanted": "import", "drop-wanted": "drop"}.get(self.taken.name)
        if what is None:
            return
        query = """SELECT sha, who FROM interference WHERE ticket = ? AND question = ? AND what = 'commits'
          ORDER BY id DESC LIMIT 1"""
        sha, who = self.con.execute(query, (me.id, me.question)).fetchone()
        self.write.send(f"theirs-{self.write.id}", THEIRS, ticket=me.id, what=what, commit=sha, by=who)

    # ---- approvals ----

    def _pass(self) -> None:
        role = REVIEWERS.get(self.facts.ticket.state)
        result = self.facts.latest("ci") if role is None else self.facts.latest("review", role=role)
        assert result is not None
        self._passed(role or "ci", result.id)

    def _passed(self, who: str, result: int) -> None:
        insert(self.con, "passed", ticket=self.facts.ticket.id, who=who, result=result)

    def _lose(self, who: str) -> None:
        self.con.execute("DELETE FROM passed WHERE ticket = ? AND who LIKE ?", (self.facts.ticket.id, who))

    def _lose_approval_if_fixed(self) -> None:
        """Any run since the approval counts, also one that has to be repeated, or that was before a clash.

        Even a late one counts, the only exception to "a late result counts for nothing": its fixes are on the branch,
        and nobody has approved them. But when the approval is about the very commit that has the fixes, they were seen.
        """
        self.con.execute(
            """DELETE FROM passed WHERE ticket = ? AND who = 'approval' AND EXISTS (
              SELECT 1 FROM result r WHERE r.ticket = passed.ticket AND r.id > passed.result
                AND r.kind = 'ci' AND r.ok = 1 AND json_array_length(r.small_fixes) > 0
                AND r.sha IS NOT (SELECT sha FROM result WHERE id = passed.result))""",
            (self.facts.ticket.id,),
        )

    def _approve(self) -> None:
        there: Result | None = self.facts.on_merge_request
        if self.taken.name == "approved":
            me, tested = self.facts.ticket, self.facts.passed["ci"]
            values: dict[str, Any] = {
                "role": OWNER,
                "ok": 1,
                "sha": tested.sha,
                "place": "chat",
                "text": self.facts.replies[-1].text,
            }
            values |= {"ticket": me.id, "visit": me.visit, "version": me.version or None}
            insert(self.con, "result", id=self.write.id, kind="approval", **values)
            self._passed("approval", self.write.id)
        elif there is not None:
            self._passed("approval", there.id)

    # ---- findings ----

    def _finding_from_reply(self) -> None:
        said = self.facts.replies[-1].text or ""
        add_finding(self.con, self.write.id, self.facts.ticket.id, said or "A change", "the epic", "What you asked for")

    def _findings_from_requests(self) -> None:
        """From the comments only when a model said so. A review that requests changes needs no model."""
        names = ("mr-findings", "mr-findings-while-waiting")
        asks = any(name in self.choice.asked and self.choice.asked[name].applies for name in names)
        found = [(request, text, "What the comment asks for") for request, text in self.facts.requests if asks]
        says = [review for review in self.facts.reviews if review.text]
        found += [(review.id, f"{review.author}: {review.text}", "What the review asks for") for review in says]
        by: dict[str, int] = {}
        finding = 0
        for request, text, fix in sorted(found):
            finding = add_finding(self.con, self.write.id, self.facts.ticket.id, text, "the merge request", fix)
            self._became(request, finding)
            query = "SELECT author FROM change_request WHERE id = ?"
            by[self.con.execute(query, (request,)).fetchone()[0]] = finding
        # a review that said nothing is explained by its author, or by whoever answered when that was asked
        explained = self.taken.name == "mr-findings-while-waiting" and self.facts.ticket.blocked_by != "needs-approval"
        for review in self.facts.reviews:
            if not review.text and (explained or review.author in by):
                self._became(review.id, by.get(review.author, finding))

    def _became(self, request: int, finding: int) -> None:
        query = "UPDATE change_request SET state = 'finding', finding = ? WHERE id = ?"
        self.con.execute(query, (finding, request))

    def _settle(self, findings: list[int], how: str) -> None:
        values = [(how, self.write.id, finding) for finding in findings]
        self.con.executemany("UPDATE finding SET settled = ?, settled_by = ? WHERE id = ?", values)

    def _accept_findings(self) -> None:
        self._settle([finding.id for finding in self.facts.findings], "accepted")

    def _drop_review(self) -> None:
        found = self.con.execute(
            """SELECT f.id FROM finding f JOIN result r ON r.id = f.event
              WHERE r.ticket = ? AND r.visit = ? AND r.kind IN ('review', 'ci') AND f.settled IS NULL""",
            (self.facts.ticket.id, self.facts.ticket.visit),
        )
        self._settle([row[0] for row in found.fetchall()], "dropped")

    # ---- cancelling ----

    def _cancel_below(self) -> None:
        me = self.facts.ticket
        going = below(self.facts, me)
        self._cancel_with_it(going)
        # A task of another story, or of the epic, went along: what it was for has to be planned again there
        stay = {ticket.id for ticket in going}
        if me.level == Level.TASK and me.parent is not None:  # its own story gets a new plan in the same step
            stay.add(me.parent)
        lost: dict[int, list[int]] = {}
        for task in going:
            if task.level == Level.TASK and task.parent is not None and task.parent not in stay:
                lost.setdefault(task.parent, []).append(task.id)
        for parent, tasks in lost.items():
            what = f"Task {', '.join(map(str, tasks))} was cancelled together with ticket {me.id}"
            add_finding(self.con, self.write.id, parent, what, "the plan", "Plan again what it was for")

    def _cancel_with_it(self, going: list[Ticket]) -> None:
        for ticket in going:
            if ticket.id != self.facts.ticket.id:
                self.write.move(ticket, "cancel", State.CANCELLED)


THEIRS = "theirs"  # the kind of what is saved about commits of somebody else that are imported or dropped
COMMITS = 10  # so many titles are shown of what somebody pushed


def what_they_did(all_of_it: Sequence[Interference], level: Level) -> str:
    """What somebody else did to a branch or a merge request, and what you're asked about it."""
    said: list[str] = []
    for one in all_of_it:
        if one.what == "commits":
            said.append(f"{one.by} pushed {these_commits('to its branch', one.commits)}")
        else:
            said.append(f"{one.by} {'closed its merge request' if one.what == 'closed' else 'deleted its branch'}.")
    if any(one.what == "commits" for one in all_of_it):
        said.append(f"Should that become part of the {level}, or be thrown away?")
    else:
        said.append(f"Should it be opened again, so that the {level} goes on?")
    if level == Level.EPIC:
        said.append("If you don't want the epic any more, tell the product manager to cancel it.")
    return " ".join(said)


def these_commits(where: str, titles: Sequence[str]) -> str:
    """How many somebody pushed `where`, and their titles, as the end of a sentence."""
    count = f"{len(titles)} commits" if len(titles) > 1 else "a commit"
    more = [f"and {len(titles) - COMMITS} more"] if len(titles) > COMMITS else []
    said = "; ".join([*titles[:COMMITS], *more])
    return f"{count} {where}" + (f": {said}." if said else ".")


def approved_there(con: sqlite3.Connection, epic: int) -> None:
    """From now on, only approvals on its merge request count for it. One of yours doesn't any more."""
    con.execute("UPDATE ticket SET approval = 'merge_request' WHERE id = ?", (epic,))
    con.execute("DELETE FROM passed WHERE ticket = ? AND who = 'approval'", (epic,))


def agree(con: sqlite3.Connection, event: int, facts: Facts) -> None:
    """Your yes to the epic and its stories as they are now."""
    for ticket in [facts.epic, *facts.stories]:
        if ticket.state != State.CANCELLED and not ticket.agreed:
            insert(con, "agreement", ticket=ticket.id, version=ticket.version, event=event)
