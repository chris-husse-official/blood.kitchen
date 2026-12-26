"""Saves what comes in. It moves no ticket, except that new tickets and a new plan are steps of their own.

What isn't right is refused with a reason, and nothing of it is saved. What comes too late is saved for the visit it was
made in, and moves nothing.
"""

import json
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any

from swarm_cafe.core import inputs as i
from swarm_cafe.core import runs
from swarm_cafe.core.inputs import NotAllowed, need
from swarm_cafe.core.steps import Writer, add_finding, agree, insert, new_event, take, time_of
from swarm_cafe.store import facts as stored
from swarm_cafe.workflow.choose import choose
from swarm_cafe.workflow.epic import not_agreed, on_latest_main, unwritten
from swarm_cafe.workflow.shared import REVIEWERS, below, builds_on_done, unbuilt, worktree
from swarm_cafe.workflow.story import uncovered
from swarm_cafe.workflow.types import (
    CI_AGENT,
    CODER,
    DEV_LEAD,
    ENGINEERING_MANAGER,
    FINAL,
    OWNER,
    PRODUCT_MANAGER,
    QA_LEAD,
    SWARM,
    Answer,
    Facts,
    Level,
    Machine,
    State,
    Ticket,
)

L, S = Level, State
PAUSES = (timedelta(minutes=1), timedelta(minutes=5))  # after the first failed try, and after each one that follows
ON_MERGE_REQUEST = ("mr-findings", "mr-findings-while-waiting")
type WorkInput = (
    i.CheckedAgainstMain
    | i.Plan
    | i.Commit
    | i.CheckResult
    | i.Review
    | i.CiResult
    | i.MergeResult
    | i.MainBroughtIn
    | i.Ask
    | i.FailedTry
    | i.Interrupted
)

# Who works on a ticket in which state. The swarm itself merges tasks and brings main in, without an agent
WORKERS: dict[tuple[Level, State], frozenset[str]] = {
    (L.EPIC, S.BACKLOG): frozenset({PRODUCT_MANAGER}),
    (L.EPIC, S.READY): frozenset({PRODUCT_MANAGER}),
    (L.EPIC, S.IN_PROGRESS): frozenset({DEV_LEAD, SWARM}),
    (L.STORY, S.BACKLOG): frozenset({PRODUCT_MANAGER}),
    (L.STORY, S.READY): frozenset({PRODUCT_MANAGER}),
    (L.STORY, S.IN_PROGRESS): frozenset({DEV_LEAD}),
    (L.STORY, S.PRODUCT_REVIEW): frozenset({PRODUCT_MANAGER}),
    (L.TASK, S.READY): frozenset({CODER}),
    (L.TASK, S.IN_PROGRESS): frozenset({CODER}),
    **{(level, state): frozenset({role}) for level in (L.EPIC, L.TASK) for state, role in REVIEWERS.items()},
    (L.EPIC, S.CI): frozenset({CI_AGENT}),
    (L.EPIC, S.RELEASE): frozenset({CI_AGENT}),
    (L.TASK, S.CI): frozenset({CI_AGENT}),
    (L.TASK, S.RELEASE): frozenset({SWARM}),
}


def save(con: sqlite3.Connection, event: int, given: i.Input, machines: Mapping[Level, Machine]) -> None:
    match given:
        case i.WriteEpic():
            _write_epic(con, event, given)
        case i.MainMoved():
            insert(con, "main_version", id=event, sha=given.sha)
        case i.Reorder():
            _reorder(con, event, given)
        case i.ProviderReady():
            runs.provider_ready(con, given)
        case _:
            _for_a_ticket(con, event, given, machines)


def _for_a_ticket(con: sqlite3.Connection, event: int, given: i.Input, machines: Mapping[Level, Machine]) -> None:
    assert not isinstance(given, i.WriteEpic | i.MainMoved | i.Reorder | i.ProviderReady)
    facts = _load(con, given.ticket)
    match given:
        case i.Agree():
            _agree(con, event, facts, given)
        case i.RoomForEpic():
            _of_an_epic(facts, S.READY)
            _by(given.role, ENGINEERING_MANAGER)
            _result(con, event, facts, "room", role=given.role)
        case i.TakeWork():
            _take_work(con, event, facts, given)
        case i.Reply():
            _reply(con, event, facts, given)
        case i.Approval():
            _by(given.role, OWNER)
            waiting = facts.ticket.blocked_by == "needs-approval" and facts.epic.approval == "owner"
            need(waiting, "the epic doesn't wait for your approval")
            _result(con, event, facts, "reply", role=OWNER, text=given.text, question=facts.ticket.question)
        case i.MrComment():
            _of_an_epic(facts)
            insert(con, "change_request", id=event, epic=facts.ticket.id, author=given.author, text=given.text)
        case i.MrApprovals():
            _of_an_epic(facts)
            need(facts.epic.approval == "merge_request", "the epic isn't approved on its merge request")
            need(facts.epic.counts_as in (S.CI, S.RELEASE), "the epic has no merge request that can be approved")
            _result(con, event, facts, "approval", ok=int(given.ok), sha=given.sha, place="merge_request")
        case i.Cancel():
            _by(given.role, OWNER, PRODUCT_MANAGER)
            need(facts.ticket.level != L.TASK, "a task is only cancelled together with a new plan")
            _open(facts)
            _result(con, event, facts, "cancel", role=given.role, text=given.text)
        case i.LlmAnswer():
            _llm_answer(con, event, facts, given)
        case i.ReplaceTask():
            _replace_task(con, event, facts, given, machines[L.TASK])
        case i.RunStarted():
            runs.start(con, event, given)
        case i.RunEnded():
            then = runs.end(con, event, given)
            if then is not None:
                _work(con, event, facts, then)
        case i.GateEnded():
            runs.gate_ended(con, event, given)
        case _:
            _work(con, event, facts, given)


# ---- small checks ---------------------------------------------------------------------------------------------------


def _load(con: sqlite3.Connection, ticket: int) -> Facts:
    try:
        return stored.load(con, ticket)
    except LookupError as error:
        raise NotAllowed(str(error)) from None


def _by(role: str, *allowed: str) -> None:
    need(role in allowed, f"this isn't for the {role} to hand in, but for the {' or the '.join(allowed)}")


def _open(facts: Facts) -> None:
    ticket = facts.ticket
    need(ticket.state not in FINAL, f"{ticket.level} {ticket.id} is {ticket.state}")


def _at(facts: Facts, *places: tuple[Level, State]) -> None:
    ticket = facts.ticket
    fits = (ticket.level, ticket.state) in places
    need(fits, f"{ticket.level} {ticket.id} is in {ticket.state}, and this doesn't belong there")


def _of_an_epic(facts: Facts, *states: State) -> None:
    need(facts.ticket.level == L.EPIC, f"ticket {facts.ticket.id} isn't an epic")
    if states:
        _at(facts, *((L.EPIC, state) for state in states))


def _result(con: sqlite3.Connection, event: int, facts: Facts, kind: str, **values: Any) -> None:
    there = {"ticket": facts.ticket.id, "visit": facts.ticket.visit, "version": facts.ticket.version or None}
    insert(con, "result", id=event, kind=kind, **there | values)
    if kind != "failure" and not values.get("late"):
        _end_pause(con, facts)


def _end_pause(con: sqlite3.Connection, facts: Facts) -> None:
    con.execute("DELETE FROM pause WHERE ticket = ?", (facts.ticket.id,))


# ---- what a model decided --------------------------------------------------------------------------------------------


def _llm_answer(con: sqlite3.Connection, event: int, facts: Facts, given: i.LlmAnswer) -> None:
    ticket, number, said = given.ticket, given.question, given.answers
    query = "SELECT visit, about, transitions FROM llm_question WHERE id = ? AND ticket = ?"
    asked = con.execute(query, (number, ticket)).fetchone()
    need(asked is not None, f"there is no question {number} about ticket {ticket} for a model")
    answered = con.execute("SELECT 1 FROM llm_answer WHERE question = ?", (number,)).fetchone()
    need(answered is None, f"question {number} was answered already")
    names = json.loads(asked["transitions"])
    need(set(said) == set(names), f"asked about {', '.join(names)}, but the answer is {dict(said)}")
    insert(con, "llm_answer", id=event, question=number, answers=json.dumps(dict(said)))
    fits = (facts.ticket.visit, facts.about) == (asked["visit"], asked["about"])
    if fits and any(said.get(name) is False for name in ON_MERGE_REQUEST):
        con.execute("UPDATE change_request SET state = 'no_change' WHERE epic = ? AND state = 'open'", (ticket,))


# ---- epics and stories ----------------------------------------------------------------------------------------------


def _write_epic(con: sqlite3.Connection, event: int, given: i.WriteEpic) -> None:
    _by(given.role, PRODUCT_MANAGER)
    for story in given.stories:
        need(story.title.strip(), "a story needs a title")
        complete = all(number > 0 and text.strip() for number, text in story.rules.items())
        need(complete, "a rule needs a number and a text")
    need(given.title.strip(), "an epic needs a title")
    write = Writer(con, event)
    if given.ticket is None:
        need(all(story.ticket is None for story in given.stories), "a new epic can't have the stories of another one")
        last = con.execute("SELECT coalesce(max(priority), 0) FROM ticket WHERE level = 'epic'").fetchone()[0]
        columns = {
            "priority": last + 1,
            "source": given.source,
            "from_improvement": int(given.from_improvement),
            "approval": given.approval,
        }
        epic = write.create(L.EPIC, None, None, **columns)
        _new_version(con, event, epic, given.title, given.text)
        created = [epic, *_new_stories(con, write, epic, given.stories)]
        if given.from_improvement:  # approving the improvement was your yes to what is written first
            for ticket in created:
                insert(con, "agreement", ticket=ticket, version=1, event=event)
        write.end(epic, epic, "created", {})
        return
    facts = _load(con, given.ticket)
    _of_an_epic(facts)
    before = facts.epic.counts_as in (S.BACKLOG, S.READY)
    in_review = facts.epic.state == S.PRODUCT_REVIEW and facts.latest("review") is None
    need(before or in_review, "an epic and its stories only change before it starts, or during the product review")
    new = [story for story in given.stories if story.ticket is None]
    need(before or not new, "a new story can only be added before the epic starts")
    if new:
        _new_stories(con, write, facts.epic.id, new)
    if _text(con, facts.epic) != (given.title, given.text, {}):
        _new_version(con, event, facts.epic.id, given.title, given.text)
    for story in given.stories:
        if story.ticket is None:
            continue
        there = facts.tickets.get(story.ticket)
        need(there is not None and there.level == L.STORY, f"ticket {story.ticket} is no story of this epic")
        assert there is not None
        if _text(con, there) == (story.title, story.text, dict(story.rules)):
            continue
        fits = there.counts_as in ((S.BACKLOG, S.READY) if before else (S.PRODUCT_REVIEW,))
        need(fits, f"story {there.id} is in {there.state} and can't change any more")
        _new_version(con, event, there.id, story.title, story.text, story.rules)
    if new:
        write.end(facts.epic.id, facts.epic.id, "created", {})


def _new_stories(con: sqlite3.Connection, write: Writer, epic: int, stories: Iterable[i.StoryText]) -> list[int]:
    created: list[int] = []
    for story in stories:
        created.append(write.create(L.STORY, epic, epic))
        _new_version(con, write.id, created[-1], story.title, story.text, story.rules)
    return created


def _new_version(
    con: sqlite3.Connection, event: int, ticket: int, title: str, text: str, rules: Mapping[int, str] | None = None
) -> int:
    query = "SELECT coalesce(max(number), 0) + 1 FROM version WHERE ticket = ?"
    number: int = con.execute(query, (ticket,)).fetchone()[0]
    insert(con, "version", ticket=ticket, number=number, event=event, title=title, text=text)
    for rule, words in (rules or {}).items():
        insert(con, "rule", story=ticket, version=number, number=rule, text=words)
    return number


def _text(con: sqlite3.Connection, ticket: Ticket) -> tuple[str, str, dict[int, str]]:
    here = (ticket.id, ticket.version)
    row = con.execute("SELECT title, text FROM version WHERE ticket = ? AND number = ?", here).fetchone()
    rules = con.execute("SELECT number, text FROM rule WHERE story = ? AND version = ?", here)
    return row["title"], row["text"], {number: text for number, text in rules}


def _agree(con: sqlite3.Connection, event: int, facts: Facts, given: i.Agree) -> None:
    _of_an_epic(facts)
    missing = unwritten(facts)
    need(missing is None, f"you can't agree to epic {facts.epic.id} yet: {missing}")
    if facts.epic.counts_as == S.BACKLOG and not facts.epic.from_improvement:
        _result(con, event, facts, "agreement", role=OWNER, text=given.text)  # whether it's a yes is still decided
        return
    changing = facts.epic.counts_as in (S.BACKLOG, S.READY, S.PRODUCT_REVIEW)
    need(changing, "there is nothing to agree to: the epic is being built")
    _result(con, event, facts, "agreement", role=OWNER, text=given.text)
    agree(con, event, facts)


def _reorder(con: sqlite3.Connection, event: int, given: i.Reorder) -> None:
    _by(given.role, OWNER, PRODUCT_MANAGER)
    need(len(set(given.epics)) == len(given.epics), "an epic is in the order twice")
    places: dict[int, int] = {}
    for epic in given.epics:
        row = con.execute("SELECT priority FROM ticket WHERE id = ? AND level = 'epic'", (epic,)).fetchone()
        need(row is not None, f"ticket {epic} isn't an epic")
        places[epic] = row[0]
    old, new = json.dumps(sorted(places, key=places.__getitem__)), json.dumps(given.epics)
    insert(con, "reorder", id=event, role=given.role, old_order=old, new_order=new)
    for epic, place in zip(given.epics, sorted(places.values()), strict=True):
        con.execute("UPDATE ticket SET priority = ? WHERE id = ?", (place, epic))


# ---- plans ----------------------------------------------------------------------------------------------------------


def _plan(con: sqlite3.Connection, event: int, facts: Facts, given: i.Plan) -> None:
    _at(facts, (L.STORY, S.IN_PROGRESS), (L.EPIC, S.IN_PROGRESS))
    parent = facts.ticket
    found = {finding.id for finding in facts.findings_of(parent.id)}
    first = parent.level == L.STORY and not facts.tasks_of(parent.id)
    need(first or found, f"there is nothing to plan for {parent.level} {parent.id}")
    # while the epic is blocked, you may still accept its findings
    need(first or facts.epic.state == S.IN_PROGRESS, f"epic {facts.epic.id} is {facts.epic.state}")
    need(given.tasks, "a plan needs at least one task")
    _check_plan(facts, parent, given.tasks, found)
    missing = uncovered(facts, parent.id) - {rule for task in given.tasks for rule in task.covers}
    need(not missing, f"no task covers rule {min(missing, default=0)}")
    left = found - {finding for task in given.tasks for finding in task.fixes}
    need(not left, f"no task fixes finding {min(left, default=0)}")
    write = Writer(con, event)
    _create_tasks(con, write, parent, given.tasks)
    write.end(facts.epic.id, parent.id, "created", {})


def _check_plan(
    facts: Facts,
    parent: Ticket,
    tasks: tuple[i.TaskPlan, ...],
    fixable: set[int],
    without: frozenset[int] = frozenset(),
) -> None:
    for place, task in enumerate(tasks):
        need(task.title.strip(), "a task needs a title")
        unknown = set(task.covers) - parent.rules
        need(not unknown, f"{parent.level} {parent.id} has no rule {min(unknown, default=0)}")
        need(set(task.fixes) <= fixable, f"{task.title} fixes a finding that isn't open on {parent.level} {parent.id}")
        need(all(0 <= on < len(tasks) for on in task.after), f"{task.title} comes after a task that isn't in the plan")
        for on in task.builds_on:
            there = facts.tickets.get(on)
            stands = there is not None and there.level == L.TASK and there.state != S.CANCELLED and on not in without
            need(stands, f"{task.title} builds on {on}, which is no task of this epic that will be merged")
        seen, following = set[int](), set(task.after)
        while following:
            need(place not in following, f"the plan has a circle: {task.title} builds on itself")
            seen |= following
            following = {on for other in following for on in tasks[other].after} - seen


def _create_tasks(con: sqlite3.Connection, write: Writer, parent: Ticket, tasks: tuple[i.TaskPlan, ...]) -> None:
    created = [write.create(L.TASK, parent.id, parent.epic, requires_ci=int(task.requires_ci)) for task in tasks]
    for ticket, task in zip(created, tasks, strict=True):
        builds_on = {*task.builds_on, *(created[place] for place in task.after)}
        _new_plan(con, write.id, ticket, task.title, task.text, builds_on, task.covers, task.fixes)


def _new_plan(
    con: sqlite3.Connection,
    event: int,
    task: int,
    title: str,
    text: str,
    builds_on: Iterable[int],
    covers: Iterable[int],
    fixes: Iterable[int],
) -> None:
    number = _new_version(con, event, task, title, text)
    for table, column, values in (
        ("builds_on", "other", builds_on),
        ("covers", "rule", covers),
        ("fixes", "finding", fixes),
    ):
        for value in sorted(set(values)):
            insert(con, table, task=task, version=number, **{column: value})


def _replace_task(con: sqlite3.Connection, event: int, facts: Facts, given: i.ReplaceTask, machine: Machine) -> None:
    _by(given.role, DEV_LEAD)
    me = facts.ticket
    need(me.level == L.TASK, f"ticket {me.id} isn't a task")
    _open(facts)
    assert me.parent is not None
    parent = facts.tickets[me.parent]
    going = {task.id for task in below(facts, me)}
    own = [task for task in facts.tasks_of(parent.id) if task.id in going]
    stay = [task for task in facts.tasks_of(parent.id) if task.id not in going and task.state != S.CANCELLED]
    freed = {finding for task in own for finding in task.fixes}
    open_ = {finding.id for finding in facts.findings_of(parent.id)}
    _check_plan(facts, parent, given.tasks, freed | open_, frozenset(going))
    done = facts.tasks if parent.level == L.EPIC else facts.tasks_of(parent.id)
    replaced = given.tasks or any(task.state == S.DONE for task in done)
    need(replaced, "another task has to take over, since none is finished yet")
    rules = {rule for task in own for rule in task.covers} & parent.rules
    rules -= {rule for task in (*stay, *given.tasks) for rule in task.covers}
    need(not rules, f"no other task covers rule {min(rules, default=0)}")
    for finding, task in given.settled.items():
        need(finding in freed, f"finding {finding} isn't one that the cancelled tasks were for")
        there = facts.tickets.get(task)
        fits = there is not None and there.level == L.TASK and there.state == S.DONE
        need(fits, f"ticket {task} is no finished task of this epic")
    left = freed - {finding for task in (*stay, *given.tasks) for finding in task.fixes} - set(given.settled)
    need(not left, f"no other task fixes finding {min(left, default=0)}")

    _result(con, event, facts, "cancel", role=given.role, text=given.text)
    facts = stored.load(con, me.id)
    choice = choose(machine, facts)
    if choice.taken is None or choice.taken.name != "cancel":
        raise NotAllowed(choice.asked.get("cancel", Answer(False, "it can't be cancelled")).reason)

    def also(write: Writer) -> None:
        if given.tasks:
            _create_tasks(con, write, parent, given.tasks)
        values = [(task, event, finding) for finding, task in given.settled.items()]
        con.executemany("UPDATE finding SET settled = 'covered', covered_by = ?, settled_by = ? WHERE id = ?", values)

    take(con, event, machine, facts, choice, also)


# ---- work -----------------------------------------------------------------------------------------------------------


def _take_work(con: sqlite3.Connection, event: int, facts: Facts, given: i.TakeWork) -> None:
    me = facts.ticket
    _open(facts)
    if me.state == S.BLOCKED:
        asked = facts.question.asked if facts.question is not None else None
        _by(given.role, asked or DEV_LEAD)
    else:
        _by(given.role, *sorted(WORKERS[me.level, me.state]))
    need(facts.worker is None, f"somebody is working on {me.level} {me.id} already")
    above = {me.id, me.parent, me.epic} & facts.cancelling
    need(not above, f"{me.level} {me.id} is being cancelled")
    if (me.level, me.state) == (L.EPIC, S.CI):
        need(me.turn, f"it's not the turn of epic {me.id}")
    if (me.level, me.state) == (L.TASK, S.READY):
        need(builds_on_done(facts), f"task {me.id} builds on one that isn't merged yet")
        taken = worktree(facts)
        need(taken is None, taken or "")
        query = """SELECT t.id FROM work w JOIN ticket t ON t.id = w.ticket
            WHERE t.epic = ? AND t.level = 'task' AND t.state = 'ready' AND w.ended IS NULL"""
        need(con.execute(query, (me.epic,)).fetchone() is None, "another task of the epic was taken just now")
    who = {"role": given.role, "employee": given.employee}
    insert(con, "work", id=event, ticket=me.id, visit=me.visit, **who)


def _work(con: sqlite3.Connection, event: int, facts: Facts, given: WorkInput) -> None:
    me = facts.ticket
    if isinstance(given, i.CheckResult):
        need(given.sha or given.tree, "a check says what it ran on: a commit, or the content")
        need(given.sha or not given.ok, "check only passes on a commit")
    late = _late(con, facts, given)
    if late is not None:
        _too_late(con, event, facts, given, late)
        return
    _open(facts)
    _is_theirs(con, facts, given)
    may_have_both = isinstance(given, i.CheckResult | i.FailedTry | i.Interrupted)
    need(may_have_both or facts.open_question is None, "there is an open question, and work never has both")
    match given:
        case i.Plan():
            _plan(con, event, facts, given)
        case i.Commit():
            _commit(con, facts, given)
        case i.Review():
            _review(con, facts, given)
            given = _with_changes(con, facts, given)
        case i.CiResult():
            _ci(con, facts, given)
        case i.CheckResult():
            _at(facts, (L.TASK, S.IN_PROGRESS))
            commit = facts.latest("commit")
            fits = given.sha is None or commit is not None and commit.sha == given.sha
            need(fits, f"{given.sha} isn't the last commit of task {me.id}")
        case i.MergeResult():
            _merge(con, facts, given)
        case i.MainBroughtIn():
            _of_an_epic(facts, S.IN_PROGRESS)
            missing = unbuilt(facts)
            need(missing is None, f"main comes in once everything is built: {missing}")
        case i.CheckedAgainstMain():
            _of_an_epic(facts, S.READY)
        case i.Ask():
            need((me.level, me.state) in WORKERS and me.state != S.RELEASE, f"nothing can be asked in {me.state}")
            need(not _is_decided(facts), "the result is handed in already, and work never has both")
        case i.FailedTry():
            # in Blocked it's the answer that failed, and the result is why somebody was asked
            need(me.state == S.BLOCKED or not _is_decided(facts), "the result is handed in already, so no try can fail")
        case i.Interrupted():
            need(facts.worker is not None, f"nobody works on {me.level} {me.id}")
    if isinstance(given, i.Plan):
        _end_pause(con, facts)
    elif not isinstance(given, i.Interrupted):
        _result(con, event, facts, **_columns(given))
    _left_behind(con, event, facts, given)
    if not isinstance(given, i.CheckResult):  # check runs after the coder's work
        con.execute("UPDATE work SET ended = ? WHERE ticket = ? AND ended IS NULL", (event, me.id))


def _is_theirs(con: sqlite3.Connection, facts: Facts, given: WorkInput) -> None:
    """Whether this role works on the ticket in its state, and nobody else is doing it."""
    me = facts.ticket
    if me.state == S.BLOCKED:
        need(
            isinstance(given, i.FailedTry | i.Interrupted),
            f"{me.level} {me.id} is blocked until its question is answered",
        )
        allowed = {facts.question.asked if facts.question is not None and facts.question.asked else DEV_LEAD}
    else:
        allowed = set(WORKERS[me.level, me.state])
        if isinstance(given, i.CheckResult):
            allowed.add(SWARM)
        elif isinstance(given, i.MainBroughtIn) and SWARM in allowed:
            allowed = {SWARM}  # the dev lead only plans there
    _by(given.role, *sorted(allowed))
    worker = con.execute("SELECT employee FROM work WHERE ticket = ? AND ended IS NULL", (me.id,)).fetchone()
    mine = worker is None or given.employee in (None, worker["employee"])
    need(mine, f"somebody else is working on {me.level} {me.id}")


@dataclass(frozen=True)
class _Late:
    """The work that something was handed in for too late."""

    visit: int
    version: int | None  # of the ticket, when it was done
    roles: frozenset[str]  # who can have done it


def _late(con: sqlite3.Connection, facts: Facts, given: WorkInput) -> _Late | None:
    """None: what is handed in belongs to the current visit, and to work that hasn't ended."""
    me = facts.ticket
    if given.work is not None:
        query = "SELECT visit, role, ended FROM work WHERE id = ? AND ticket = ?"
        work = con.execute(query, (given.work, me.id)).fetchone()
        need(work is not None, f"there is no work {given.work} on {me.level} {me.id}")
        if work["ended"] is None:  # a ticket that moves on ends it
            return None
        query = "SELECT max(number) FROM version WHERE ticket = ? AND event < ?"
        version = con.execute(query, (me.id, work["ended"])).fetchone()[0]
        return _Late(work["visit"], version, frozenset({work["role"], SWARM}))
    if given.visit is None or given.visit == me.visit:
        return None
    was_there = con.execute("SELECT 1 FROM move WHERE ticket = ? AND step = ?", (me.id, given.visit)).fetchone()
    need(was_there is not None and given.visit < me.visit, f"{me.level} {me.id} has no visit {given.visit}")
    roles = {role for (level, _), there in WORKERS.items() if level == me.level for role in there}
    # Blocked after a question belongs to the visit, also when the answer changed the plan
    query = """SELECT max(number) FROM version WHERE ticket = :ticket AND event < (
        SELECT min(step) FROM move WHERE ticket = :ticket AND step > :visit AND name NOT IN ('ask', 'answered'))"""
    version = con.execute(query, {"ticket": me.id, "visit": given.visit}).fetchone()[0]
    return _Late(given.visit, version, frozenset(roles | {SWARM}))


def _too_late(con: sqlite3.Connection, event: int, facts: Facts, given: WorkInput, late: _Late) -> None:
    """The ticket has moved on, or somebody else has. What was done is kept for its old visit and moves nothing."""
    me = facts.ticket
    need(not isinstance(given, i.Plan), f"{me.level} {me.id} has moved on since this was planned")
    _by(given.role, *sorted(late.roles))
    if isinstance(given, i.Interrupted):
        return
    if isinstance(given, i.MergeResult):
        _says_what_it_became(me, given)
    there: dict[str, Any] = {"visit": late.visit, "version": late.version, "late": 1}
    _result(con, event, facts, **_columns(given) | there)
    if isinstance(given, i.Commit):
        _checked(con, event, facts, given, **there)
    if isinstance(given, i.Review | i.CiResult):
        for problem in given.findings:
            _complete(problem)
            _problem(con, event, me, problem, settled="dropped", settled_by=event)


def _columns(given: WorkInput) -> dict[str, Any]:
    """What is saved of a result, and its kind."""
    who: dict[str, Any] = {"role": given.role, "employee": given.employee}
    match given:
        case i.CheckedAgainstMain():
            return who | {"kind": "main_checked", "ok": int(given.ok), "text": given.text}
        case i.Commit():
            return who | {"kind": "commit", "sha": given.sha, "branch": given.branch, "text": given.text}
        case i.CheckResult():
            ran = {"output": given.output, "seconds": given.seconds}
            return who | ran | {"kind": "check", "ok": int(given.ok), "sha": given.sha, "tree": given.tree}
        case i.Review():
            tests = json.dumps(given.changed_tests)
            values = {"kind": "review", "ok": int(not given.findings), "sha": given.sha, "text": given.text}
            return who | values | {"changed_tests": tests}
        case i.CiResult():
            ran = {"output": given.output, "seconds": given.seconds, "small_fixes": json.dumps(given.small_fixes)}
            return who | ran | {"kind": "ci", "ok": int(given.ok), "sha": given.sha, "base": given.base}
        case i.MergeResult():
            values = {"kind": "merge", "ok": int(given.ok), "sha": given.sha, "base": given.base}
            return who | values | {"text": given.text, "merged": given.merged}
        case i.MainBroughtIn():
            return who | {"kind": "main_in", "ok": int(given.ok), "base": given.base, "text": given.text}
        case i.Ask():
            return who | {"kind": "question", "asked": given.asked, "text": given.text}
        case i.FailedTry():
            return who | {"kind": "failure", "text": given.text}
        case i.Plan() | i.Interrupted():
            raise TypeError(f"{type(given).__name__} is no result")


def _left_behind(con: sqlite3.Connection, event: int, facts: Facts, given: WorkInput) -> None:
    """What is saved beside the result itself."""
    me = facts.ticket
    match given:
        case i.Commit():
            for rule, tests in given.tests.items():
                for test in tests:
                    insert(con, "rule_test", result=event, story=me.parent, rule=rule, test=test)
            if given.requires_ci:
                con.execute("UPDATE ticket SET requires_ci = 1 WHERE id = ?", (me.id,))
            _checked(con, event, facts, given)
        case i.Review() | i.CiResult():
            for problem in given.findings:
                _problem(con, event, me, problem)
        case i.MergeResult() if given.ok and me.level == L.EPIC:
            insert(con, "main_version", id=event, sha=given.main or given.sha)
        case i.MainBroughtIn() if not given.ok:
            what = given.text or "There is a conflict with main"
            add_finding(con, event, me.id, what, f"main at {given.base}", "Bring main in and solve the conflict")
        case i.FailedTry():
            pause = PAUSES[min(facts.counts.tries, len(PAUSES) - 1)]
            query = "INSERT INTO pause VALUES (?, ?) ON CONFLICT (ticket) DO UPDATE SET until = excluded.until"
            con.execute(query, (me.id, (time_of(con, event) + pause).isoformat()))
        case _:
            pass


def _checked(con: sqlite3.Connection, event: int, facts: Facts, given: i.Commit, **there: Any) -> None:
    """The check that came together with a commit is a result of its own, right after it."""
    if given.check is None:
        return
    who: dict[str, Any] = {"id": given.id, "ticket": given.ticket, "role": given.role, "employee": given.employee}
    ran: dict[str, Any] = {"tree": given.check.tree, "output": given.check.output, "seconds": given.check.seconds}
    columns = _columns(i.CheckResult(**who, **ran, ok=True, sha=given.sha))
    _result(con, new_event(con, time_of(con, event).isoformat()), facts, **columns | there)


def _problem(con: sqlite3.Connection, event: int, me: Ticket, problem: i.Problem, **more: Any) -> None:
    values = {"needs_plan": int(problem.needs_plan)} | more
    add_finding(con, event, problem.ticket or me.id, problem.what, problem.place, problem.fix, **values)


def _commit(con: sqlite3.Connection, facts: Facts, given: i.Commit) -> None:
    _at(facts, (L.TASK, S.IN_PROGRESS))
    wrong = wrong_tests(con, facts, given.tests)
    need(wrong is None, wrong or "")


def wrong_tests(con: sqlite3.Connection, facts: Facts, tests: Mapping[int, tuple[str, ...]]) -> str | None:
    """Every rule that a task covers needs a test, named now or with an earlier commit."""
    me = facts.ticket
    assert me.parent is not None
    unknown = set(tests) - facts.tickets[me.parent].rules
    if unknown:
        return f"the story of task {me.id} has no rule {min(unknown)}"
    query = "SELECT rule FROM rule_test x JOIN result r ON r.id = x.result WHERE r.ticket = ? AND r.late = 0"
    tested = {row[0] for row in con.execute(query, (me.id,))} | {rule for rule, named in tests.items() if named}
    missing = me.covers - tested
    return f"no test is named for rule {min(missing)}" if missing else None


def _review(con: sqlite3.Connection, facts: Facts, given: i.Review) -> None:
    me = facts.ticket
    _at(facts, *((level, state) for level in (L.EPIC, L.TASK) for state in REVIEWERS))
    need(facts.latest("review") is None, f"{me.level} {me.id} is reviewed already")
    _is_what_was_built(con, facts, given.sha)
    for problem in given.findings:
        _complete(problem)
        to_plan = me.level == L.TASK and given.role == QA_LEAD
        need(to_plan or not problem.needs_plan, "only the QA lead sends a task's finding back to the dev lead")
        if problem.ticket in (None, me.id):
            continue
        there = facts.tickets.get(problem.ticket)
        fits = there is not None and there.level == L.STORY and there.counts_as == S.PRODUCT_REVIEW
        need(fits, f"a finding can't be on ticket {problem.ticket}, only on the {me.level} or a story in its review")
    if me.state == S.PRODUCT_REVIEW:
        missing = not_agreed(facts)
        need(missing is None, missing or "")


def _with_changes(con: sqlite3.Connection, facts: Facts, given: i.Review) -> i.Review:
    """What the product manager changed in the review is a finding too, on the story or on the epic itself."""
    if facts.ticket.state != S.PRODUCT_REVIEW:
        return given
    query = """SELECT DISTINCT t.id FROM ticket t JOIN version v ON v.ticket = t.id
        WHERE t.epic = ? AND t.level <> 'task' AND t.state <> 'cancelled' AND v.event > ? ORDER BY t.id"""
    changed = [row[0] for row in con.execute(query, (facts.epic.id, facts.epic.entered))]
    named = {problem.ticket or facts.epic.id for problem in given.findings}
    what, place, fix = "It was changed in the review", "its text", "Build it as it says now"
    more = [i.Problem(what, place, fix, ticket) for ticket in changed if ticket not in named]
    return replace(given, findings=(*given.findings, *more))


def _complete(problem: i.Problem) -> None:
    said = problem.what.strip() and problem.place.strip() and problem.fix.strip()
    need(said, "a finding says what is wrong, where, and what would fix it")


def _is_what_was_built(con: sqlite3.Connection, facts: Facts, sha: str) -> None:
    """A task is reviewed and tested on the commit that passed check."""
    if facts.ticket.level != L.TASK:
        return
    query = """SELECT sha FROM result WHERE ticket = ? AND kind = 'check' AND ok = 1 AND late = 0 AND id < ?
        ORDER BY id DESC LIMIT 1"""
    row = con.execute(query, (facts.ticket.id, facts.ticket.visit)).fetchone()
    need(row is None or row[0] == sha, f"{sha} isn't the commit that passed check")


def _is_decided(facts: Facts) -> bool:
    """Whether the work of this visit has its result. CI that passed on an older main has to run again."""
    ci = facts.latest("ci")
    passed = ci is not None and (facts.ticket.level == L.TASK or on_latest_main(facts, ci.base))
    return facts.latest("review") is not None or passed or _ci_has_failed(facts)


def _ci_has_failed(facts: Facts) -> bool:
    ci = facts.latest("ci")
    return ci is not None and not ci.ok


def _ci(con: sqlite3.Connection, facts: Facts, given: i.CiResult) -> None:
    me = facts.ticket
    _at(facts, (L.EPIC, S.CI), (L.TASK, S.CI))
    need(not _ci_has_failed(facts), f"CI failed already for {me.level} {me.id}")
    _is_what_was_built(con, facts, given.sha)
    need(not (given.ok and given.findings), "CI can't pass with real problems")
    if me.level == L.TASK:
        need(not given.findings and not given.small_fixes, "a task goes back to its coder with the results")
        return
    need(me.turn, f"it's not the turn of epic {me.id}")
    need(given.base, "it has to say which version of main the epic was tested on")
    need(given.ok or given.findings, "the real problems have to be listed")
    for problem in given.findings:
        _complete(problem)
        need(problem.ticket in (None, me.id), "what CI finds belongs to the epic")


def _merge(con: sqlite3.Connection, facts: Facts, given: i.MergeResult) -> None:
    me = facts.ticket
    _at(facts, (L.EPIC, S.RELEASE), (L.TASK, S.RELEASE))
    if not given.ok:
        return
    passed = con.execute("SELECT sha, base FROM mergeable WHERE ticket = ?", (me.id,)).fetchone()
    if passed is None or passed["sha"] != given.sha:
        raise NotAllowed(f"{given.sha} isn't the commit that passed")
    _says_what_it_became(me, given)
    if me.level == L.EPIC:
        need(passed["base"] == given.base, f"the epic passed CI on {passed['base']}, not on {given.base}")
        need(me.approval == "none" or "approval" in facts.passed, "the merge isn't approved yet")


def _says_what_it_became(me: Ticket, given: i.MergeResult) -> None:
    need(me.level == L.EPIC or given.merged or not given.ok, f"the merge of task {me.id} has to say what it became")


def _reply(con: sqlite3.Connection, event: int, facts: Facts, given: i.Reply) -> None:
    me = facts.ticket
    need(me.state == S.BLOCKED and facts.question is not None, f"{me.level} {me.id} doesn't wait for an answer")
    assert facts.question is not None
    asked = facts.question.asked or DEV_LEAD
    _by(given.role, *dict.fromkeys((asked, OWNER)))
    _result(con, event, facts, "reply", role=given.role, text=given.text, question=facts.question.id)
    con.execute("UPDATE work SET ended = ? WHERE ticket = ? AND ended IS NULL", (event, me.id))
    if given.plan is None:
        return
    _by(given.role, DEV_LEAD)
    changes = me.level == L.TASK and me.came_from == S.IN_PROGRESS and asked == DEV_LEAD
    need(changes, "a plan only changes while its task is blocked in In Progress, after a question to the dev lead")
    assert me.parent is not None
    parent, plan = facts.tickets[me.parent], given.plan
    need(not plan.after, "a changed plan has no other tasks beside it")
    need(not set(plan.fixes) - me.fixes, "a changed plan can't take over other findings")
    _check_plan(facts, parent, (plan,), set(me.fixes), frozenset({me.id}))
    for on in plan.builds_on:
        need(facts.tickets[on].state == S.DONE, f"task {me.id} has started, and {on} isn't merged yet")
    others = [t for t in facts.tasks_of(parent.id) if t.id != me.id and t.state != S.CANCELLED]
    missing = (me.covers & parent.rules) - {rule for t in others for rule in t.covers} - set(plan.covers)
    need(not missing, f"no task covers rule {min(missing, default=0)} any more")
    _new_plan(con, event, me.id, plan.title, plan.text, plan.builds_on, plan.covers, me.fixes)
