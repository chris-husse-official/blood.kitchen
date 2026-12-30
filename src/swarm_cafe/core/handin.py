"""Saves what comes in. It moves no ticket, except that new tickets and a new plan are steps of their own.

What isn't right is refused with a reason, and nothing of it is saved. What comes too late is saved for the visit it was
made in, and moves nothing.
"""

import json
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from swarm_cafe.core import inputs as i
from swarm_cafe.core import releasing, runs, shown, waiting
from swarm_cafe.core.inputs import NotAllowed, need
from swarm_cafe.core.steps import (
    NONE,
    TURNED_DOWN,
    Placed,
    Writer,
    add_finding,
    agree,
    approved_there,
    became,
    changed,
    closed,
    insert,
    named,
    new_event,
    new_plan,
    new_version,
    take,
    tell,
    time_of,
)
from swarm_cafe.core.waiting import Use
from swarm_cafe.store import facts as stored
from swarm_cafe.workflow.choose import choose
from swarm_cafe.workflow.epic import missing as missing_for_a_merge
from swarm_cafe.workflow.epic import not_agreed, on_latest_main, untested, unwritten
from swarm_cafe.workflow.order import Repositories
from swarm_cafe.workflow.shared import (
    REVIEWERS,
    TRIES,
    below,
    builds_on_done,
    protected_conflict,
    too_early,
    unbuilt,
    worktree,
)
from swarm_cafe.workflow.story import uncovered
from swarm_cafe.workflow.types import (
    CHANGE,
    CI_AGENT,
    CODER,
    COLLEAGUES,
    DEV_LEAD,
    ENGINEERING_MANAGER,
    FINAL,
    MERGE,
    ON_MERGE_REQUEST,
    OWN_WAYS_OUT,
    OWNER,
    PRODUCT_MANAGER,
    QA_LEAD,
    SWARM,
    WAIT,
    WORK,
    Answer,
    Facts,
    Level,
    Machine,
    State,
    Ticket,
)

L, S = Level, State
type WorkInput = (
    i.CheckedAgainstMain
    | i.Plan
    | i.Commit
    | i.CheckResult
    | i.Review
    | i.CiResult
    | i.MergeResult
    | i.MainBroughtIn
    | i.ConflictSolved
    | i.Ask
    | i.FailedTry
    | i.Interrupted
)

EMPLOYEES = frozenset({PRODUCT_MANAGER, DEV_LEAD, QA_LEAD, CODER, CI_AGENT, ENGINEERING_MANAGER})

# Who works on a ticket in which state. The swarm itself makes an epic's branch, brings main in, runs the suite and
# merges, without an agent
WORKERS: dict[tuple[Level, State], frozenset[str]] = {
    (L.EPIC, S.BACKLOG): frozenset({PRODUCT_MANAGER}),
    (L.EPIC, S.READY): frozenset({PRODUCT_MANAGER, SWARM}),
    (L.EPIC, S.IN_PROGRESS): frozenset({PRODUCT_MANAGER, DEV_LEAD, SWARM}),  # `_workers` says which
    (L.STORY, S.BACKLOG): frozenset({PRODUCT_MANAGER}),
    (L.STORY, S.READY): frozenset({PRODUCT_MANAGER}),
    (L.STORY, S.IN_PROGRESS): frozenset({DEV_LEAD}),
    (L.STORY, S.PRODUCT_REVIEW): frozenset({PRODUCT_MANAGER}),
    (L.TASK, S.READY): frozenset({CODER}),
    (L.TASK, S.IN_PROGRESS): frozenset({CODER}),
    **{(level, state): frozenset({role}) for level in (L.EPIC, L.TASK) for state, role in REVIEWERS.items()},
    (L.EPIC, S.CI): frozenset({CI_AGENT, SWARM}),
    (L.EPIC, S.RELEASE): frozenset({CI_AGENT, SWARM}),
    (L.TASK, S.CI): frozenset({CI_AGENT, SWARM}),
    (L.TASK, S.RELEASE): frozenset({SWARM}),
}


def save(
    con: sqlite3.Connection,
    event: int,
    given: i.Input,
    machines: Mapping[Level, Machine],
    repositories: Repositories = NONE,
) -> None:
    """`repositories`: those of the project. Without one, nothing is named."""
    match given:
        case i.WriteEpic():
            _write_epic(con, event, given)
        case i.MainMoved():
            insert(con, "main_version", id=event, sha=given.sha)
        case i.Reorder():
            _reorder(con, event, given)
        case i.GivenUp():
            runs.goes_on(con, event, given.run)
        case i.RunEnded(ticket=None):
            runs.end(con, event, given)
        case _:
            _for_a_ticket(con, event, given, machines, repositories)


def _for_a_ticket(
    con: sqlite3.Connection,
    event: int,
    given: i.Input,
    machines: Mapping[Level, Machine],
    repositories: Repositories,
) -> None:
    assert not isinstance(given, i.WriteEpic | i.MainMoved | i.Reorder | i.GivenUp)
    assert given.ticket is not None
    facts = _load(con, given.ticket, repositories)
    match given:
        case i.Agree():
            _agree(con, event, facts, given)
        case i.RoomForEpic():
            _of_an_epic(facts, S.READY)
            _by(given.role, SWARM)
            _result(con, event, facts, "room", role=given.role)
        case i.TakeWork():
            _take_work(con, event, facts, given)
        case i.Reply():
            _reply(con, event, facts, given, repositories)
        case i.PassOn():
            _pass_on(con, event, facts, given)
        case i.Note():
            _by(given.role, SWARM, *sorted(EMPLOYEES))
            need(given.text.strip(), "a note needs a text")
            who = {"role": given.role, "employee": given.employee}
            insert(con, "note", id=event, ticket=given.ticket, text=given.text, **who)
        case i.DoesNotFit():
            _of_an_epic(facts)
            need(facts.ticket.counts_as == S.IN_PROGRESS, f"epic {facts.ticket.id} isn't in In Progress")
            problem = given.problem
            add_finding(con, event, facts.ticket.id, problem.what, problem.place, problem.fix)
        case i.ProtectedChanged():
            _protected_changed(con, event, facts, given)
        case i.Approval():
            _approval(con, event, facts, given)
        case i.MrComment():
            _of_an_epic(facts)
            said = {"author": given.author, "text": given.text, "news": given.news, "repository": given.repository}
            insert(con, "change_request", id=event, epic=facts.ticket.id, **said)
        case i.MrChangesRequested():
            _of_an_epic(facts)
            said = {"author": given.author, "text": given.text.strip(), "news": given.news}
            said |= {"kind": "review", "repository": given.repository}
            said |= {"size": given.size if given.text.strip() else None}
            insert(con, "change_request", id=event, epic=facts.ticket.id, **said)
            _ask_what_should_change(con, event, facts, given)
        case i.MrReviewWithdrawn():
            _of_an_epic(facts)  # what you're asked about now stays, and so does what you've agreed to
            query = """UPDATE change_request SET state = 'withdrawn'
              WHERE epic = ? AND author = ? AND kind = 'review' AND state = 'open' AND answered IS NULL
                AND (question IS NULL OR question IS NOT ?)"""
            con.execute(query, (facts.ticket.id, given.author, facts.ticket.question))
        case i.MrApprovals():
            _mr_approvals(con, event, facts, given)
        case i.MrInterfered():
            need(facts.ticket.level != L.STORY, "a story has no merge request")
            _open(facts)
            need(not _before_it_starts(facts), f"epic {facts.epic.id} hasn't started, so it has no branch yet")
            # a draft is only there for CI, but what was pushed to it is never forgotten
            matters = facts.ticket.level == L.EPIC or facts.ticket.counts_as == S.CI or given.what == "commits"
            need(matters, f"task {facts.ticket.id} isn't in CI, so it needs no draft")
            need(given.commit or given.what != "commits", "it has to say which commit the branch is now")
            there = {"what": given.what, "who": given.by, "sha": given.commit, "commits": json.dumps(given.commits)}
            insert(con, "interference", id=event, ticket=facts.ticket.id, repository=given.repository, **there)
        case i.MrMergedByHand():
            _of_an_epic(facts)
            _open(facts)
            need(facts.merged_by_hand is None, f"it's known already that somebody else merged epic {facts.epic.id}")
            several = len(changed(facts, repositories)) > 1 or facts.release_tasks
            need(not several, f"epic {facts.epic.id} changes several repositories, so say which one was merged")
            there = {"who": given.by, "sha": given.commit, "passed_ci": int(given.passed_ci)}
            insert(con, "merged_by_hand", id=event, epic=facts.epic.id, **there)
        case i.RepositoryMerged():
            _repository_merged(con, event, facts, given, repositories)
        case i.WaitOver():
            _wait_over(con, event, facts, given)
        case i.ReadyFromImport():
            _of_an_epic(facts, S.BACKLOG)
            need(not facts.at_once, f"epic {facts.epic.id} is Ready at once already")
            need(not facts.epic.from_improvement, f"epic {facts.epic.id} comes from an improvement")
            lacks = unwritten(facts)
            need(lacks is None, f"epic {facts.epic.id} can't be Ready yet: {lacks}")
            insert(con, "approved_by_import", epic=facts.epic.id, event=event, holds_up=int(given.holds_up))
            agree(con, event, facts)
        case i.Sorted():
            _of_an_epic(facts)
            query = "SELECT size FROM change_request WHERE id = ? AND epic = ?"
            there = con.execute(query, (given.comment, facts.epic.id)).fetchone()
            need(there, f"there is no comment {given.comment} on the merge request of epic {facts.epic.id}")
            need(there[0] is None, f"comment {given.comment} is sorted already")
            con.execute("UPDATE change_request SET size = ? WHERE id = ?", (given.size, given.comment))
        case i.TurnDown():
            _turn_down(con, event, facts, given)
        case i.Cancel():
            _by(given.role, OWNER, PRODUCT_MANAGER)
            need(facts.ticket.level != L.TASK, "a task is only cancelled together with a new plan")
            _open(facts)
            merged = sorted(facts.ever_merged)
            if facts.ticket.level == L.EPIC and merged and not given.knows_what_stays:
                verb = "is" if len(merged) == 1 else "are"
                stays = f"{' and '.join(merged)} of epic {facts.epic.id} {verb} in main already"
                raise NotAllowed(
                    f"{stays}, and that stays when it's cancelled. Tell the human first, and then cancel it"
                )
            _result(con, event, facts, "cancel", role=given.role, text=given.text)
        case i.LlmAnswer():
            _llm_answer(con, event, facts, given)
        case i.ReplaceTask():
            _replace_task(con, event, facts, given, machines[L.TASK], repositories)
        case i.RunStarted():
            runs.start(con, event, given)
        case i.RunEnded():
            then = runs.end(con, event, given)
            if then is not None:
                _work(con, event, facts, then, repositories)
        case i.GateEnded():
            runs.gate_ended(con, event, given)
        case _:
            _work(con, event, facts, given, repositories)


# ---- small checks ---------------------------------------------------------------------------------------------------


def _load(con: sqlite3.Connection, ticket: int, repositories: Repositories = NONE) -> Facts:
    try:
        return stored.load(con, ticket, repositories)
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
    query = "SELECT visit, about, transitions, comment FROM llm_question WHERE id = ? AND ticket = ?"
    asked = con.execute(query, (number, ticket)).fetchone()
    need(asked is not None, f"there is no question {number} about ticket {ticket} for a model")
    answered = con.execute("SELECT 1 FROM llm_answer WHERE question = ?", (number,)).fetchone()
    need(answered is None, f"question {number} was answered already")
    names = json.loads(asked["transitions"])
    need(set(said) == set(names), f"asked about {', '.join(names)}, but the answer is {dict(said)}")
    need(asked["comment"] is not None or not given.asks, f"question {number} isn't about a comment that asks something")
    insert(con, "llm_answer", id=event, question=number, answers=json.dumps(dict(said)))
    # that stays true, also when the rest comes too late
    query = "UPDATE change_request SET asks = ? WHERE id = ? AND kind = 'comment'"
    con.execute(query, (int(given.asks), asked["comment"]))
    query = "UPDATE change_request SET size = ? WHERE id = ? AND kind = 'review' AND size IS NULL"
    con.execute(query, (given.size or "unclear", asked["comment"]))
    fits = (facts.ticket.visit, facts.about) == (asked["visit"], asked["about"])
    wants = [said[name] for name in ON_MERGE_REQUEST if name in said]
    if fits and wants:
        _sort_comments(con, facts, given, wants=any(wants))


def _sort_comments(con: sqlite3.Connection, facts: Facts, given: i.LlmAnswer, *, wants: bool) -> None:
    """Each new comment for itself. `wants`: whether any of them wants a change. What was sorted before stays so."""
    for comment, _ in facts.new_requests:
        size = given.sizes.get(comment, given.size)
        if not wants or comment in given.sizes and size is None:
            con.execute("UPDATE change_request SET state = 'no_change' WHERE id = ?", (comment,))
        else:
            con.execute("UPDATE change_request SET size = ? WHERE id = ?", (size, comment))


# ---- on the merge request --------------------------------------------------------------------------------------------


def _ask_what_should_change(con: sqlite3.Connection, event: int, facts: Facts, given: i.MrChangesRequested) -> None:
    """Under each review that doesn't say it, whatever the epic does now, unless its author has said it in another."""
    says = given.text.strip() or any(review.text for review in facts.reviews if review.author == given.author)
    if says or given.news is None or facts.ticket.state in FINAL:
        return
    text = (
        f"@{given.author}, this review requests changes and doesn't say which. What should change? The epic isn't "
        "merged until you say it, or withdraw the review."
    )
    reply(con, event, f"explain-{event}", facts.ticket.id, given.news, text)


def reply(con: sqlite3.Connection, event: int, id: str, epic: int, to: int, text: str) -> None:
    """What the swarm says under the news with this number, there where that is from. The loop sends it, once."""
    row = con.execute("SELECT repository FROM change_request WHERE epic = ? AND news = ?", (epic, to)).fetchone()
    where = {} if row is None or row[0] is None else {"repository": row[0]}
    payload = json.dumps({"ticket": epic, "to": to, "text": text, **where})
    insert(con, "outbox", id=id, event=event, kind="reply", payload=payload)


# ---- epics and stories ----------------------------------------------------------------------------------------------


def _write_epic(con: sqlite3.Connection, event: int, given: i.WriteEpic) -> None:
    _by(given.role, PRODUCT_MANAGER)
    lacks = _wrong_texts(given)
    write = Writer(con, event)
    if given.ticket is None:
        _none(lacks)
        last = con.execute("SELECT coalesce(max(priority), 0) FROM ticket WHERE level = 'epic'").fetchone()[0]
        columns = {
            "priority": last + 1,
            "source": given.source,
            "from_improvement": int(given.from_improvement),
            "approval": given.approval,
        }
        epic = write.create(L.EPIC, None, None, **columns)
        new_version(con, event, epic, given.title, given.text)
        created = [epic, *_new_stories(con, write, epic, given.stories)]
        if given.from_improvement:  # approving the improvement was your yes to what is written first
            for ticket in created:
                insert(con, "agreement", ticket=ticket, version=1, event=event)
        write.end(epic, epic, "created", {})
        if given.wished_in is not None:
            there = con.execute("SELECT 1 FROM chat_message WHERE id = ?", (given.wished_in,)).fetchone()
            need(there is not None, f"there is no message {given.wished_in} that the epic could come from")
            insert(con, "chat_epic", epic=epic, message=given.wished_in)
        return
    need(given.wished_in is None, "only a new epic comes from a message")
    facts = _changeable(con, given.ticket, lacks)
    _none(lacks + _wrong_stories(con, facts, given.stories))
    new = [story for story in given.stories if story.ticket is None]
    writes = facts.epic.state == S.IN_PROGRESS  # what you've agreed to on the merge request comes into the stories
    if writes:
        _agreed_to_the_text(facts, given)
    else:
        need(given.agreed is None, "whether the owner agrees to it is asked after it's written")
    if new:
        _new_stories(con, write, facts.epic.id, new)
    changed_ = [facts.epic.id] if _text(con, facts.epic) != (given.title, given.text, {}) else []
    if _text(con, facts.epic) != (given.title, given.text, {}):
        new_version(con, event, facts.epic.id, given.title, given.text)
    for story in given.stories:
        if story.ticket is None:
            continue
        if _text(con, facts.tickets[story.ticket]) != (story.title, story.text, dict(story.rules)):
            new_version(con, event, story.ticket, story.title, story.text, story.rules)
            changed_.append(story.ticket)
    if writes:
        need(new or changed_, "nothing in it is different")
        _result(con, event, facts, "agreement", role=OWNER, text=given.agreed)
        agree(con, event, _load(con, facts.epic.id))
        _now_in_the_stories(con, event, facts, changed_)
        _end_work(con, event, facts)
    if new:
        write.end(facts.epic.id, facts.epic.id, "created", {})


def _agreed_to_the_text(facts: Facts, given: i.WriteEpic) -> None:
    """Nothing is built from it before your yes, so it's only written after that."""
    need(
        given.agreed and given.agreed.strip(),
        "the epic is being built, so ask the owner first, and say what the yes was",
    )
    _owner_has_seen_it(facts)


def _owner_has_seen_it(facts: Facts) -> None:
    asked = any(result.kind == "reply" and result.role == OWNER for result in facts.results)
    need(asked, "the owner hasn't seen it yet: ask first, with what would change")


def _turn_down(con: sqlite3.Connection, event: int, facts: Facts, given: i.TurnDown) -> None:
    """A no to the new text is a no to the change. The epic goes on as it was once nothing else is left to write."""
    _by(given.role, PRODUCT_MANAGER)
    _of_an_epic(facts)
    _open(facts)
    one = next((one for one in facts.to_write if one.id == given.change), None)
    there = f"there is no change {given.change} that the owner agreed to and that the stories don't say yet"
    need(one is not None, there)
    assert one is not None
    need(given.text.strip(), "say why the owner doesn't want it: that is the answer to who asked for it")
    _owner_has_seen_it(facts)
    closed(con, event, [one.id, *facts.says_nothing(one.author)], "declined")
    tell(con, event, f"turned-down-{one.id}", facts.epic.id, one, TURNED_DOWN, words=given.text)
    _end_pause(con, facts)
    if len(facts.to_write) == 1:
        _end_work(con, event, facts)


def _now_in_the_stories(con: sqlite3.Connection, event: int, facts: Facts, changed_: list[int]) -> None:
    """The dev lead plans new stories like all others. What changed in finished ones, or in the epic, is a finding."""
    for one in facts.to_write:
        silent = facts.says_nothing(one.author)
        if not changed_:
            con.execute("UPDATE change_request SET state = 'stories' WHERE id = ?", (one.id,))
            closed(con, event, silent, "stories")
            continue
        what, fix = f"{one.author}: {one.text}", "What the epic and its stories say now"
        finding = add_finding(con, event, facts.epic.id, what, "the merge request", fix)
        for request in (one.id, *silent):
            became(con, request, finding)


def _wrong_texts(given: i.WriteEpic) -> list[str]:
    """What is wrong with what is written, wherever the epic is. The places are those of the file it comes from."""
    wrong = [] if given.title.strip() else ["title: is empty"]
    for at, story in enumerate(given.stories):
        place = f"stories[{at}]"
        if not story.title.strip():
            wrong.append(f"{place}.title: is empty")
        for number, text in story.rules.items():
            if number < 1:
                wrong.append(f"{place}.rules.{number}: a rule's number is 1 or more")
            if not text.strip():
                wrong.append(f"{place}.rules.{number}: is empty")
        if given.ticket is None and story.ticket is not None:
            wrong.append(f"{place}.ticket: a new epic can't have a story of another one, such as {story.ticket}")
    return wrong


def _changeable(con: sqlite3.Connection, epic: int, lacks: list[str]) -> Facts:
    """An epic whose text can change now. `lacks`: what is wrong anyway, and is said with it."""
    try:
        facts = _load(con, epic)
        _of_an_epic(facts)
        now = _before_it_starts(facts) or facts.epic.state == S.PRODUCT_REVIEW and facts.latest("review") is None
        now = now or facts.epic.state == S.IN_PROGRESS and facts.to_write and not protected_conflict(facts)
        need(now, "an epic and its stories only change before it starts, or during the product review")
    except NotAllowed as error:
        raise NotAllowed(*lacks, *(f"ticket: {problem}" for problem in error.problems)) from None
    return facts


def _before_it_starts(facts: Facts) -> bool:
    return facts.epic.counts_as in (S.BACKLOG, S.READY)


def _wrong_stories(con: sqlite3.Connection, facts: Facts, stories: Iterable[i.StoryText]) -> list[str]:
    """Which of them can't be added to the epic or changed in it."""
    wrong: list[str] = []
    before, writes = _before_it_starts(facts), facts.epic.state == S.IN_PROGRESS
    for at, story in enumerate(stories):
        place = f"stories[{at}]"
        if story.ticket is None:
            if not before and not writes:
                wrong.append(f"{place}: a new story can only be added before the epic starts")
            continue
        there = facts.tickets.get(story.ticket)
        if there is None or there.level != L.STORY:
            wrong.append(f"{place}.ticket: ticket {story.ticket} is no story of this epic")
            continue
        fits = there.counts_as in ((S.BACKLOG, S.READY) if before else (S.DONE,) if writes else (S.PRODUCT_REVIEW,))
        if not fits and _text(con, there) != (story.title, story.text, dict(story.rules)):
            wrong.append(f"{place}.ticket: story {there.id} is in {there.state} and can't change any more")
        elif writes and (new := set(story.rules) - there.rules):
            wrong.append(f"{place}.rules: story {there.id} is built, so rule {min(new)} belongs into a new story")
    return wrong


def _new_stories(con: sqlite3.Connection, write: Writer, epic: int, stories: Iterable[i.StoryText]) -> list[int]:
    created: list[int] = []
    for story in stories:
        created.append(write.create(L.STORY, epic, epic))
        new_version(con, write.id, created[-1], story.title, story.text, story.rules)
    return created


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


def _mr_approvals(con: sqlite3.Connection, event: int, facts: Facts, given: i.MrApprovals) -> None:
    """The service can need approvals although the project needs none, or yours. Then the epic waits for them from now
    on, and only for them."""
    _of_an_epic(facts)
    me = facts.epic
    if facts.nothing_to_merge:  # so nothing needs one
        return
    if me.approval != "merge_request":
        need(me.approval == "none" or given.needed, "the epic isn't approved on its merge request")
        if not given.needed:
            return
        _open(facts)
        insert(con, "approval_needed", id=event, epic=me.id, instead_of=me.approval)
        if not facts.merge_begun:  # else it counts once that is over, see `Writer.move`
            approved_there(con, me.id)
            if facts.ticket.blocked_by == "needs-approval":  # you were asked, and don't have to answer any more
                _passed_on(con, event, facts, SWARM, COLLEAGUES, "approvals are required on the merge request now")
        if me.counts_as not in (S.CI, S.RELEASE):
            return
    else:
        need(me.counts_as in (S.CI, S.RELEASE), "the epic has no merge request that can be approved")
    _result(con, event, facts, "approval", ok=int(given.ok), sha=given.sha, place="merge_request")


def _approval(con: sqlite3.Connection, event: int, facts: Facts, given: i.Approval) -> None:
    _by(given.role, OWNER)
    waiting = facts.ticket.blocked_by == "needs-approval" and facts.epic.approval == "owner"
    need(waiting, "the epic doesn't wait for your approval")
    _result(con, event, facts, "reply", role=OWNER, text=given.text, question=facts.ticket.question)


def settle(con: sqlite3.Connection, event: int, ticket: int, text: str, id: str) -> Use | None:
    """Saves what you wrote about this ticket as what it waits for. None: it waits for nothing that you could settle."""
    use = waiting.use(con, ticket)
    if use is None:
        return None
    facts = _load(con, use.ticket)
    said: dict[str, Any] = {"id": id, "ticket": use.ticket, "text": text}
    match use.used_as:
        case "agreement":
            _agree(con, event, facts, i.Agree(**said))
        case "approval":
            _approval(con, event, facts, i.Approval(**said))
        case "answer" if facts.ticket.kind == WAIT:
            _wait_over(con, event, facts, i.WaitOver(**said, role=OWNER))
        case "answer":
            _reply(con, event, facts, i.Reply(**said, role=OWNER))
    return use


def pass_on(con: sqlite3.Connection, event: int, ticket: int, to: str, text: str) -> None:
    """You are asked, and want this role to answer it instead. The event is that of what led to it."""
    _pass_on(con, event, _load(con, ticket), i.PassOn(id="", ticket=ticket, role=OWNER, to=to, text=text))


def _reorder(con: sqlite3.Connection, event: int, given: i.Reorder) -> None:
    _by(given.role, OWNER, PRODUCT_MANAGER)
    named = dict.fromkeys(given.epics)
    wrong = [f"epic {epic} is in the order twice" for epic in named if given.epics.count(epic) > 1]
    places: dict[int, int] = {}
    for epic in named:
        row = con.execute("SELECT priority FROM ticket WHERE id = ? AND level = 'epic'", (epic,)).fetchone()
        if row is None:
            wrong.append(f"ticket {epic} isn't an epic")
        else:
            places[epic] = row[0]
    _none(wrong)
    old, new = json.dumps(sorted(places, key=places.__getitem__)), json.dumps(given.epics)
    insert(con, "reorder", id=event, role=given.role, old_order=old, new_order=new)
    for epic, place in zip(given.epics, sorted(places.values()), strict=True):
        con.execute("UPDATE ticket SET priority = ? WHERE id = ?", (place, epic))


# ---- plans ----------------------------------------------------------------------------------------------------------


def _repository_merged(
    con: sqlite3.Connection, event: int, facts: Facts, given: i.RepositoryMerged, repositories: Repositories
) -> None:
    """What somebody else merged counts as merged when everything was ready for it. Otherwise you're asked."""
    _of_an_epic(facts)
    _open(facts)
    me, where = facts.epic, given.repository
    need(where in changed(facts, repositories), f"epic {me.id} doesn't change {where}")
    left = releasing.left(facts, repositories)
    need(where in left, f"{where} of epic {me.id} is merged already")
    landed = facts.merging and not given.by_hand
    missing = missing_for_a_merge(facts, landed=landed)
    first = releasing.not_yet(facts, where, missing)
    other_main = given.other_main or landed and untested(facts) is not None  # that of another repository counts too
    there = {"repository": where, "sha": given.sha, "other_main": int(other_main)}
    if not given.by_hand:
        need(first is None, f"{where} can't be merged yet: {first}")
        insert(con, "repository_merged", id=event, epic=me.id, by_hand=0, **there)
        insert(con, "main_version", id=event, sha=given.main or given.sha)
        _end_work(con, event, facts)
        _end_pause(con, facts)
        return
    need(given.by, "it has to say who merged it")
    need(not given.other_main, "what somebody else merged was never tested by the swarm")
    need(facts.merged_by_hand is None, f"it's known already that somebody else merged epic {me.id}")
    insert(con, "repository_merged", id=event, epic=me.id, by_hand=1, **there)
    # with the last one the epic is done, and what is still planned besides it, such as a wait, isn't needed any more
    last = left == [where] and releasing.change_left(facts, where) is None and not _asked_elsewhere(con, facts, where)
    besides = [t for t in facts.release_tasks if t.state not in FINAL and (t.kind, t.repository) != (MERGE, where)]
    counts = first is None and not besides if last else releasing.counts_by_hand(facts, where, missing)
    if counts:
        insert(con, "main_version", id=event, sha=given.main or given.sha)
        return
    if given.main is not None:
        insert(con, "main_version", id=event, sha=given.main)
    if last:  # nothing is left that could still be held up
        passed = {"who": given.by, "sha": given.sha, "passed_ci": int(untested(facts) is None)}
        insert(con, "merged_by_hand", id=event, epic=me.id, **passed)
        return
    what = {"what": "merged", "who": given.by, "sha": given.sha, "commits": "[]", "repository": where}
    insert(con, "interference", id=event, ticket=me.id, **what)


def _asked_elsewhere(con: sqlite3.Connection, facts: Facts, repository: str) -> bool:
    """Whether something is wanted or wrong in another repository of the epic, and no task has come of it yet."""
    if any(finding.repository not in (None, repository) for finding in facts.findings):
        return True
    query = "SELECT 1 FROM change_request WHERE epic = ? AND state = 'open' AND repository IS NOT ?"
    asked = con.execute(query, (facts.epic.id, repository)).fetchone() is not None
    return asked or any(one.what == "commits" and one.repository != repository for one in facts.interference)


def _wait_over(con: sqlite3.Connection, event: int, facts: Facts, given: i.WaitOver) -> None:
    me = facts.ticket
    _by(given.role, SWARM, OWNER)
    need(me.level == L.TASK and me.kind == WAIT, f"ticket {me.id} is no task that waits")
    _open(facts)
    need(facts.latest("waited") is None, f"what task {me.id} waits for has happened already")
    early = f"task {me.id} builds on one that isn't done yet"
    if given.role == OWNER:  # a model decides what it means, once the epic is in Release
        need(builds_on_done(facts), early)
        need(given.text.strip(), "it has to say what you said")
        _result(con, event, facts, "agreement", role=OWNER, text=given.text)
        return
    need(facts.epic.state == S.RELEASE, f"epic {facts.epic.id} isn't in Release")
    need(builds_on_done(facts), early)
    _result(con, event, facts, "waited", role=given.role)


def _plan_release(con: sqlite3.Connection, event: int, facts: Facts, given: i.Plan, repositories: Repositories) -> None:
    """What happens between the merges of an epic, in place of what was planned for it before."""
    me = facts.ticket
    _by(given.role, DEV_LEAD)
    need(facts.latest("review") is None, f"epic {me.id} is reviewed already")
    need(given.tasks, "a plan needs at least one task")
    old = [task for task in facts.release_tasks if task.state not in FINAL]
    _none(
        _wrong_in_plan(facts, me, given.tasks, set(), frozenset(task.id for task in old))
        + releasing.wrong_places(given.tasks, repositories, release=True)
    )
    replaced = {task.id for task in old}
    stay = {number: ticket for number, ticket in facts.tickets.items() if number not in replaced}
    _none(releasing.wrong_release(replace(facts, tickets=stay), given.tasks, repositories))
    write = Writer(con, event)
    for task in old:
        write.move(task, "cancel", S.CANCELLED)
    _create_tasks(con, write, me, given.tasks, repositories)
    write.end(me.id, me.id, "created", {})


def _plan(con: sqlite3.Connection, event: int, facts: Facts, given: i.Plan, repositories: Repositories) -> None:
    _at(facts, (L.STORY, S.IN_PROGRESS), (L.EPIC, S.IN_PROGRESS), (L.EPIC, S.CODE_REVIEW))
    parent = facts.ticket
    if parent.state == S.CODE_REVIEW:
        _plan_release(con, event, facts, given, repositories)
        return
    found = {finding.id for finding in facts.findings_of(parent.id)}
    first = parent.level == L.STORY and not facts.tasks_of(parent.id)
    need(first or found, f"there is nothing to plan for {parent.level} {parent.id}")
    # while the epic is blocked, you may still accept its findings
    need(first or facts.epic.state == S.IN_PROGRESS, f"epic {facts.epic.id} is {facts.epic.state}")
    need(given.tasks, "a plan needs at least one task")
    lacks = _wrong_in_plan(facts, parent, given.tasks, found)
    lacks += releasing.wrong_places(given.tasks, repositories, release=False)
    missing = uncovered(facts, parent.id) - {rule for task in given.tasks for rule in task.covers}
    left = found - {finding for task in given.tasks for finding in task.fixes}
    lacks += [f"no task covers {_these('rule', missing)}"] if missing else []
    lacks += [f"no task fixes {_these('finding', left)}"] if left else []
    _none(lacks)
    write = Writer(con, event)
    _create_tasks(con, write, parent, given.tasks, repositories)
    write.end(facts.epic.id, parent.id, "created", {})


def _none(problems: list[str]) -> None:
    """Refuses with all of them at once."""
    if problems:
        raise NotAllowed(*problems)


def _these(what: str, numbers: Iterable[int]) -> str:
    there = [str(number) for number in sorted(numbers)]
    return f"{what} {there[0]}" if len(there) == 1 else f"{what}s {', '.join(there)}"


def _wrong_in_plan(
    facts: Facts,
    parent: Ticket,
    tasks: tuple[i.TaskPlan, ...],
    fixable: set[int],
    without: frozenset[int] = frozenset(),
) -> list[str]:
    """Everything that is wrong with the tasks themselves. A task without a title is named by its place."""
    wrong: list[str] = []
    where = f"{parent.level} {parent.id}"
    after = [{on for on in task.after if 0 <= on < len(tasks)} for task in tasks]
    for place, task in enumerate(tasks):
        name = task.title.strip() or f"tasks[{place}]"
        if not task.title.strip():
            wrong.append(f"{name} needs a title")
        if unknown := set(task.covers) - parent.rules:
            wrong.append(f"{name}: {where} has no {_these('rule', unknown)}")
        if others := set(task.fixes) - fixable:
            wrong.append(f"{name} fixes what isn't open on {where}: {_these('finding', others)}")
        for on in sorted(set(task.after) - after[place]):
            wrong.append(f"{name} comes after tasks[{on}], which isn't in the plan")
        for on in task.builds_on:
            if not _will_be_merged(facts, on, without):
                wrong.append(f"{name} builds on {on}, which is no task of this epic that will be merged")
            elif task.kind == WORK and facts.tickets[on].in_release:
                wrong.append(f"{name} builds on {on}, which only happens once the epic is released")
        seen, following = set[int](), after[place]
        while following:
            seen |= following
            following = {on for other in following for on in after[other]} - seen
        if place in seen:
            wrong.append(f"the plan has a circle: {name} builds on itself")
    return wrong


def _will_be_merged(facts: Facts, task: int, without: frozenset[int]) -> bool:
    """Or is already. `without`: those that the plan replaces."""
    there = facts.tickets.get(task)
    return there is not None and there.level == L.TASK and there.state != S.CANCELLED and task not in without


def _create_tasks(
    con: sqlite3.Connection, write: Writer, parent: Ticket, tasks: tuple[i.TaskPlan, ...], repositories: Repositories
) -> None:
    created = [write.create(L.TASK, parent.id, parent.epic, requires_ci=int(task.requires_ci)) for task in tasks]
    for ticket, task in zip(created, tasks, strict=True):
        builds_on = {*task.builds_on, *(created[place] for place in task.after)}
        place = releasing.placed(task, repositories)
        new_plan(con, write.id, ticket, task.title, task.text, place, builds_on, task.covers, task.fixes)


def _replace_task(
    con: sqlite3.Connection,
    event: int,
    facts: Facts,
    given: i.ReplaceTask,
    machine: Machine,
    repositories: Repositories,
) -> None:
    _by(given.role, DEV_LEAD)
    me = facts.ticket
    need(me.level == L.TASK, f"ticket {me.id} isn't a task")
    _open(facts)
    need(not me.in_release, _why_it_stays(facts))
    assert me.parent is not None
    parent = facts.tickets[me.parent]
    going = {task.id for task in below(facts, me)}
    own = [task for task in facts.tasks_of(parent.id) if task.id in going]
    stay = [task for task in facts.tasks_of(parent.id) if task.id not in going and task.state != S.CANCELLED]
    freed = {finding for task in own for finding in task.fixes}
    open_ = {finding.id for finding in facts.findings_of(parent.id)}
    lacks = _wrong_in_plan(facts, parent, given.tasks, freed | open_, frozenset(going))
    lacks += releasing.wrong_places(given.tasks, repositories, release=False)
    done = facts.tasks if parent.level == L.EPIC else facts.tasks_of(parent.id)
    replaced = given.tasks or any(task.state == S.DONE for task in done)
    if not replaced:
        lacks.append("another task has to take over, since none is finished yet")
    rules = {rule for task in own for rule in task.covers} & parent.rules
    rules -= {rule for task in (*stay, *given.tasks) for rule in task.covers}
    if rules:
        lacks.append(f"no other task covers {_these('rule', rules)}")
    for finding, task in given.settled.items():
        if finding not in freed:
            lacks.append(f"finding {finding} isn't one that the cancelled tasks were for")
        there = facts.tickets.get(task)
        fits = there is not None and there.level == L.TASK and there.state == S.DONE
        if not fits:
            lacks.append(f"ticket {task} is no finished task of this epic")
    left = freed - {finding for task in (*stay, *given.tasks) for finding in task.fixes} - set(given.settled)
    if left:
        lacks.append(f"no other task fixes {_these('finding', left)}")
    _none(lacks)

    _result(con, event, facts, "cancel", role=given.role, text=given.text)
    facts = stored.load(con, me.id)
    choice = choose(machine, facts)
    if choice.taken is None or choice.taken.name != "cancel":
        raise NotAllowed(choice.asked.get("cancel", Answer(False, "it can't be cancelled")).reason)

    def also(write: Writer) -> None:
        if given.tasks:
            _create_tasks(con, write, parent, given.tasks, repositories)
        values = [(task, event, finding) for finding, task in given.settled.items()]
        con.executemany("UPDATE finding SET settled = 'covered', covered_by = ?, settled_by = ? WHERE id = ?", values)

    take(con, event, machine, facts, choice, also)


def _why_it_stays(facts: Facts) -> str:
    """Why nothing takes the place of a release task, and what the dev lead can do instead."""
    me = facts.ticket
    stays = f"task {me.id} belongs to the release, so no other task takes its place"
    if facts.epic.counts_as != S.RELEASE:
        return f"{stays}. The release is planned anew as a whole, in the code review of the epic"
    if me.kind == CHANGE:
        return f"{stays}. Say what the coder should do with `swarm answer`. {ASK_THE_OWNER}"
    return f"{stays}. It goes on by itself, or once the owner has answered what is asked about the epic"


ASK_THE_OWNER = (
    "If it needs more than was planned, pass its question on to the owner, and say what you would plan. "
    "Once the owner has answered that, you can change the plan when you're asked again"
)


# ---- work -----------------------------------------------------------------------------------------------------------


def _workers(facts: Facts) -> frozenset[str]:
    """Who works on the ticket now. A conflict in protected files comes before everything else, and so does what you've
    agreed to on the merge request."""
    me = facts.ticket
    allowed = WORKERS[me.level, me.state]
    if (me.level, me.state) != (L.EPIC, S.IN_PROGRESS):
        return allowed
    first = frozenset({PRODUCT_MANAGER})
    return first if protected_conflict(facts) or facts.to_write else allowed - first


def _take_work(con: sqlite3.Connection, event: int, facts: Facts, given: i.TakeWork) -> None:
    me = facts.ticket
    _open(facts)
    if me.state == S.BLOCKED:
        asked = facts.question.asked if facts.question is not None else None
        _by(given.role, asked or DEV_LEAD)
    else:
        _by(given.role, *sorted(_workers(facts)))
    need(facts.worker is None, f"somebody is working on {me.level} {me.id} already")
    above = {me.id, me.parent, me.epic} & facts.cancelling
    need(not above, f"{me.level} {me.id} is being cancelled")
    over = facts.merged_by_hand is not None and me.state != S.RELEASE  # a task's merge is still finished
    need(not over, f"somebody else merged epic {me.epic}, so nothing is left to do for it")
    if (me.level, me.state) in ((L.EPIC, S.CI), (L.EPIC, S.RELEASE)):
        need(me.turn, f"it's not the turn of epic {me.id}")
    if (me.level, me.state) == (L.TASK, S.READY):
        need(builds_on_done(facts), f"task {me.id} builds on one that isn't merged yet")
        taken = worktree(facts)
        need(taken is None, taken or "")
        need(me.kind not in (MERGE, WAIT), f"no coder works on task {me.id}: it's a {me.kind}")
        early = too_early(facts)
        need(early is None, f"task {me.id} is for later: {early}")
        query = """SELECT t.id FROM work w JOIN ticket t ON t.id = w.ticket
            WHERE t.epic = ? AND t.level = 'task' AND t.state = 'ready' AND w.ended IS NULL"""
        need(con.execute(query, (me.epic,)).fetchone() is None, "another task of the epic was taken just now")
    who = {"role": given.role, "employee": given.employee}
    insert(con, "work", id=event, ticket=me.id, visit=me.visit, **who)


def _work(
    con: sqlite3.Connection, event: int, facts: Facts, given: WorkInput, repositories: Repositories = NONE
) -> None:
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
            _plan(con, event, facts, given, repositories)
            if me.state == S.CODE_REVIEW:  # the review itself goes on
                return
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
            if given.ok and me.level == L.EPIC and not on_latest_main(facts, given.base):
                given = replace(given, other_main=True)  # it had moved before anybody could say that this is merged
        case i.MainBroughtIn():
            _of_an_epic(facts, S.IN_PROGRESS)
            missing = unbuilt(facts)
            need(missing is None, f"main comes in once everything is built: {missing}")
            _main_in(given)
        case i.ConflictSolved():
            _solve(con, event, facts, given)
        case i.CheckedAgainstMain():
            _of_an_epic(facts, S.READY)
        case i.Ask():
            can_ask = (me.level, me.state) in WORKERS and (me.level, me.state) != (L.TASK, S.RELEASE)
            need(can_ask, f"nothing can be asked in {me.state}")
            merged = facts.latest("merge")
            need(merged is None or not merged.ok, f"epic {me.id} is merged already")
            need(not _is_decided(facts), "the result is handed in already, and work never has both")
        case i.FailedTry():
            # in Blocked it's the answer that failed, and the result is why somebody was asked
            need(me.state == S.BLOCKED or not _is_decided(facts), "the result is handed in already, so no try can fail")
        case i.Interrupted():
            need(facts.worker is not None, f"nobody works on {me.level} {me.id}")
    if isinstance(given, i.Plan | i.ConflictSolved):
        _end_pause(con, facts)
    elif not isinstance(given, i.Interrupted):
        _result(con, event, facts, **_columns(given))
    _left_behind(con, event, facts, given)
    if isinstance(given, i.MergeResult) and given.ok and me.level == L.EPIC:
        there = {"repository": next(iter(changed(facts, repositories)), named(None, repositories)), "sha": given.sha}
        there |= {"by_hand": 0, "other_main": int(given.other_main)}
        insert(con, "repository_merged", id=event, epic=me.id, **there)
    if not isinstance(given, i.CheckResult):  # check runs after the coder's work
        _end_work(con, event, facts)


def _end_work(con: sqlite3.Connection, event: int, facts: Facts) -> None:
    con.execute("UPDATE work SET ended = ? WHERE ticket = ? AND ended IS NULL", (event, facts.ticket.id))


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
        allowed = set(_workers(facts))
        if isinstance(given, i.CheckResult):
            allowed.add(SWARM)
        elif isinstance(given, i.MainBroughtIn) and SWARM in allowed:
            allowed = {SWARM}  # the dev lead only plans there
        elif (me.level, me.state) == (L.EPIC, S.READY) and not isinstance(given, i.FailedTry | i.Interrupted):
            allowed = {PRODUCT_MANAGER}  # the swarm only makes the branch
        elif isinstance(given, i.ConflictSolved) and me.level == L.EPIC:
            allowed = {PRODUCT_MANAGER}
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
    need(not isinstance(given, i.ConflictSolved), f"{me.level} {me.id} has moved on since this was solved")
    _by(given.role, *sorted(late.roles))
    if isinstance(given, i.Interrupted):
        return
    if isinstance(given, i.MergeResult):
        _says_what_it_became(me, given)
    if isinstance(given, i.MainBroughtIn):
        _main_in(given)
    if isinstance(given, i.CiResult) and facts.half_way:
        _fixes_what_is_left(facts, given)
    there: dict[str, Any] = {"visit": late.visit, "version": late.version, "late": 1}
    _result(con, event, facts, **_columns(given) | there)
    if isinstance(given, i.Commit):
        _checked(con, event, facts, given, **there)
    if isinstance(given, i.Review | i.CiResult):
        _none([wrong for at, problem in enumerate(given.findings) for wrong in _incomplete(at, problem)])
        for problem in given.findings:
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
            values = {"kind": "ci", "ok": int(given.ok), "sha": given.sha, "base": given.base, "tested": given.where}
            return who | ran | values
        case i.MergeResult():
            values = {"kind": "merge", "ok": int(given.ok), "sha": given.sha, "base": given.base}
            return who | values | {"text": given.text, "merged": given.merged, "other_main": int(given.other_main)}
        case i.MainBroughtIn():
            values = {"kind": "main_in", "ok": int(given.ok), "base": given.base, "text": given.text}
            return who | values | {"sha": given.sha, "output": given.check_failed}
        case i.Ask():
            return who | {"kind": "question", "asked": given.asked, "text": given.text}
        case i.FailedTry():
            return who | {"kind": "failure", "text": given.text}
        case i.Plan() | i.ConflictSolved() | i.Interrupted():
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
            fix = "Bring main in and solve the conflict"
            files = {"conflicts": json.dumps(given.conflicts), "protected": json.dumps(given.protected)}
            add_finding(con, event, me.id, what, f"main at {given.base}", fix, **files)
        case i.MainBroughtIn() if given.check_failed is not None:
            _fails_with_main(con, event, me, given.base, given.check_failed)
        case i.FailedTry():
            pause = runs.pause(facts.counts.tries + 1)
            query = "INSERT INTO pause VALUES (?, ?) ON CONFLICT (ticket) DO UPDATE SET until = excluded.until"
            con.execute(query, (me.id, (time_of(con, event) + pause).isoformat()))
            _nobody_can_answer(con, event, facts, given)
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
    values |= {"conflicts": json.dumps(problem.conflicts), "protected": json.dumps(problem.protected)}
    values |= {"repository": problem.repository}
    add_finding(con, event, problem.ticket or me.id, problem.what, problem.place, problem.fix, **values)


def _fails_with_main(con: sqlite3.Connection, event: int, me: Ticket, base: str, said: str) -> None:
    what = f"Check fails with the latest main\n\n{said}".strip()
    add_finding(con, event, me.id, what, f"main at {base}", "Make check pass again")


NOT_AMONG = "a protected file that doesn't fit is among the conflicts too"


def _fit_together(conflicts: tuple[str, ...], protected: tuple[str, ...]) -> bool:
    return set(protected) <= set(conflicts)


def _main_in(given: i.MainBroughtIn) -> None:
    """Either main is in, and check may fail with it, or there was a conflict."""
    if given.ok:
        need(given.sha, "once main is in, it has to say which commit the epic is now")
        need(not given.conflicts and not given.protected, "there was no conflict when it came in")
    else:
        need(given.check_failed is None, "check only runs once main is in")
        need(_fit_together(given.conflicts, given.protected), NOT_AMONG)


def _solve(con: sqlite3.Connection, event: int, facts: Facts, given: i.ConflictSolved) -> None:
    """Saves the solution of the protected files. When nothing else was in conflict, main has come in with it."""
    me = facts.ticket
    _of_an_epic(facts, S.IN_PROGRESS)
    row = con.execute(
        """SELECT f.conflicts, f.protected, f.solution, r.base FROM finding f JOIN result r ON r.id = f.event
          WHERE f.id = ? AND f.ticket = ? AND f.settled IS NULL AND f.protected <> '[]'""",
        (given.finding, me.id),
    ).fetchone()
    need(row is not None, f"there is no conflict {given.finding} in protected files of epic {me.id}")
    need(row["solution"] is None, f"conflict {given.finding} is solved already")
    need(given.solution.strip(), "a solution is a commit")
    need(given.main_is_in or given.check_failed is None, "check only runs once main is in")
    if not given.main_is_in:
        con.execute("UPDATE finding SET solution = ? WHERE id = ?", (given.solution, given.finding))
        return
    others = set(json.loads(row["conflicts"])) - set(json.loads(row["protected"]))
    need(not others, f"main can't be in yet, since these don't fit either: {', '.join(sorted(others))}")
    missing = unbuilt(replace(facts, findings=tuple(f for f in facts.findings if f.id != given.finding)))
    need(missing is None, f"main comes in once everything is built: {missing}")
    query = "UPDATE finding SET solution = ?, settled = 'solved', settled_by = ? WHERE id = ?"
    con.execute(query, (given.solution, event, given.finding))
    came_in = {"ok": 1, "sha": given.solution, "base": row["base"], "output": given.check_failed}
    _result(con, event, facts, "main_in", role=given.role, employee=given.employee, **came_in)
    if given.check_failed is not None:
        _fails_with_main(con, event, me, row["base"], given.check_failed)


def _protected_changed(con: sqlite3.Connection, event: int, facts: Facts, given: i.ProtectedChanged) -> None:
    me = facts.ticket
    query = "SELECT role, ended FROM work WHERE id = ? AND ticket = ?"
    work = con.execute(query, (given.work, me.id)).fetchone()
    need(work is not None, f"there is no work {given.work} on {me.level} {me.id}")
    need(work["ended"] is None, f"work {given.work} on {me.level} {me.id} has ended")
    _of_an_epic(facts, S.READY, S.PRODUCT_REVIEW, *((S.IN_PROGRESS,) if facts.to_write else ()))
    _by(work["role"], PRODUCT_MANAGER)
    need(given.sha.strip() and given.files, "it has to say which files changed, and in which commit")
    values = {"sha": given.sha, "files": json.dumps(given.files), "check_failed": given.check_failed}
    insert(con, "protected_change", id=event, ticket=me.id, work=given.work, **values)


def _commit(con: sqlite3.Connection, facts: Facts, given: i.Commit) -> None:
    _at(facts, (L.TASK, S.IN_PROGRESS))
    _none(wrong_tests(con, facts, given.tests))


def wrong_tests(con: sqlite3.Connection, facts: Facts, tests: Mapping[int, tuple[str, ...]]) -> list[str]:
    """Every rule that a task covers needs a test, named now or with an earlier commit."""
    me = facts.ticket
    assert me.parent is not None
    unknown = set(tests) - facts.tickets[me.parent].rules
    wrong = [f"the story of task {me.id} has no {_these('rule', unknown)}"] if unknown else []
    query = "SELECT rule FROM rule_test x JOIN result r ON r.id = x.result WHERE r.ticket = ? AND r.late = 0"
    tested = {row[0] for row in con.execute(query, (me.id,))} | {rule for rule, named in tests.items() if named}
    missing = me.covers - tested
    return wrong + ([f"no test is named for {_these('rule', missing)}"] if missing else [])


def _review(con: sqlite3.Connection, facts: Facts, given: i.Review) -> None:
    me = facts.ticket
    _at(facts, *((level, state) for level in (L.EPIC, L.TASK) for state in REVIEWERS))
    need(facts.latest("review") is None, f"{me.level} {me.id} is reviewed already")
    _is_what_was_built(con, facts, given.sha)
    _is_the_epics_commit(con, facts, given.sha)
    lacks = [wrong for at, problem in enumerate(given.findings) for wrong in _wrong_finding(facts, given, at, problem)]
    missing = not_agreed(facts) if me.state == S.PRODUCT_REVIEW else None
    _none(lacks + ([missing] if missing else []))


def _wrong_finding(facts: Facts, given: i.Review, at: int, problem: i.Problem) -> list[str]:
    """What is wrong with one finding of a review, each with its place in the file it comes from."""
    me, place = facts.ticket, f"findings[{at}]"
    wrong = _incomplete(at, problem)
    if problem.conflicts or problem.protected:
        wrong.append(f"{place}: only bringing main in finds a conflict, not a review")
    if problem.needs_plan and not (me.level == L.TASK and given.role == QA_LEAD):
        wrong.append(f"{place}.needs_plan: only the QA lead sends a task's finding back to the dev lead")
    if problem.ticket not in (None, me.id):
        there = facts.tickets.get(problem.ticket)
        if there is None or there.level != L.STORY or there.counts_as != S.PRODUCT_REVIEW:
            only = f"only on the {me.level} or a story in its review"
            wrong.append(f"{place}.ticket: a finding can't be on ticket {problem.ticket}, {only}")
    return wrong


def _is_the_epics_commit(con: sqlite3.Connection, facts: Facts, sha: str) -> None:
    me = facts.ticket
    if me.level == L.EPIC:
        newest = shown.epic_commit(con, me.id)
        need(newest in (None, sha), f"{sha} isn't the commit of epic {me.id}, which is {newest}")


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


def _incomplete(at: int, problem: i.Problem) -> list[str]:
    """A finding says what is wrong, where, and what would fix it."""
    parts = {"what": problem.what, "place": problem.place, "fix": problem.fix}
    return [f"findings[{at}].{key}: is empty" for key, text in parts.items() if not text.strip()]


def _is_what_was_built(con: sqlite3.Connection, facts: Facts, sha: str) -> None:
    """A task is reviewed and tested on the commit that passed check."""
    if facts.ticket.level != L.TASK:
        return
    query = """SELECT sha FROM result WHERE ticket = ? AND kind = 'check' AND ok = 1 AND late = 0 AND id < ?
        ORDER BY id DESC LIMIT 1"""
    row = con.execute(query, (facts.ticket.id, facts.ticket.visit)).fetchone()
    need(row is None or row[0] == sha, f"{sha} isn't the commit that passed check")


def _is_decided(facts: Facts) -> bool:
    """Whether the work of this visit has its result. CI that passed on an older main has to run again. Half way through
    a release it passes in between, and the merges go on."""
    if (facts.ticket.level, facts.ticket.state) == (L.EPIC, S.RELEASE):
        return _ci_has_failed(facts)
    ci = facts.latest("ci")
    passed = ci is not None and (facts.ticket.level == L.TASK or on_latest_main(facts, ci.base))
    return facts.latest("review") is not None or passed or _ci_has_failed(facts)


def _ci_has_failed(facts: Facts) -> bool:
    ci = facts.latest("ci")
    return ci is not None and not ci.ok


def _ci(con: sqlite3.Connection, facts: Facts, given: i.CiResult) -> None:
    me = facts.ticket
    _at(facts, (L.EPIC, S.CI), (L.TASK, S.CI), *([(L.EPIC, S.RELEASE)] if facts.half_way else []))
    if me.state == S.RELEASE:
        change = facts.next_change
        need(change is None, f"task {change.id if change else 0} isn't done yet, so there is nothing to test")
        passed = facts.passed.get("ci")  # what failed or changed after that is something new
        new = not given.ok or passed is None or passed.sha != given.sha
        need(new or untested(facts) is not None, f"the suite has passed already for epic {me.id}")
        _fixes_what_is_left(facts, given)
    need(not _ci_has_failed(facts), f"CI failed already for {me.level} {me.id}")
    _is_what_was_built(con, facts, given.sha)
    need(not (given.ok and given.findings), "CI can't pass with real problems")
    if me.level == L.TASK:
        need(not given.findings and not given.small_fixes, "a task goes back to its coder with the results")
        return
    need(me.turn, f"it's not the turn of epic {me.id}")
    need(given.base, "it has to say which version of main the epic was tested on")
    need(given.ok or given.findings, "the real problems have to be listed")
    lacks: list[str] = []
    for at, problem in enumerate(given.findings):
        lacks += _incomplete(at, problem)
        if not _fit_together(problem.conflicts, problem.protected):
            lacks.append(f"findings[{at}].protected: {NOT_AMONG}")
        if problem.ticket not in (None, me.id):
            lacks.append(f"findings[{at}].ticket: what CI finds belongs to the epic")
    _none(lacks)


def _fixes_what_is_left(facts: Facts, given: i.CiResult) -> None:
    """A repository that is merged already isn't merged again after a small fix, only after a change."""
    if not given.small_fixes:
        return
    need(given.fixed_in, "a part is merged already, so it has to say in which repositories it fixed something")
    there = sorted(set(given.fixed_in) & facts.in_main)
    if there:
        verb = "is" if len(there) == 1 else "are"
        raise NotAllowed(f"{' and '.join(there)} {verb} merged already, so what is wrong there has to be a finding")


def _merge(con: sqlite3.Connection, facts: Facts, given: i.MergeResult) -> None:
    me = facts.ticket
    _at(facts, (L.EPIC, S.RELEASE), (L.TASK, S.RELEASE))
    need(me.level == L.EPIC or not given.other_main, "only an epic is merged into main")
    need(given.ok or not given.other_main, "only a merge that worked can say that main had moved in that moment")
    whole = me.level == L.TASK or not facts.release_tasks
    need(whole or not given.ok, f"epic {me.id} is merged one repository after the other, so say which one it was")
    if not given.ok:
        return
    passed = con.execute("SELECT sha, base FROM mergeable WHERE ticket = ?", (me.id,)).fetchone()
    if passed is None or passed["sha"] != given.sha:
        raise NotAllowed(f"{given.sha} isn't the commit that passed")
    _says_what_it_became(me, given)
    if me.level == L.EPIC:
        same = given.other_main or passed["base"] == given.base
        need(same, f"the epic passed CI on {passed['base']}, not on {given.base}")
        need(me.approval == "none" or "approval" in facts.passed, "the merge isn't approved yet")


def _says_what_it_became(me: Ticket, given: i.MergeResult) -> None:
    need(me.level == L.EPIC or given.merged or not given.ok, f"the merge of task {me.id} has to say what it became")


def _pass_on(con: sqlite3.Connection, event: int, facts: Facts, given: i.PassOn) -> None:
    me, question = facts.ticket, facts.question
    need(me.state == S.BLOCKED and question is not None, f"{me.level} {me.id} doesn't wait for an answer")
    assert question is not None
    waits_for = OWN_WAYS_OUT.get(me.blocked_by or "")
    need(waits_for is None, f"{me.level} {me.id} waits for {waits_for}, and that isn't passed on")
    need(me.id not in facts.answered, f"the question of {me.level} {me.id} is settled already")
    if given.work is not None:
        query = "SELECT 1 FROM work WHERE id = ? AND ticket = ? AND ended IS NULL"
        there = con.execute(query, (given.work, me.id)).fetchone()
        need(there is not None, f"work {given.work} on {me.level} {me.id} has ended")
    _by(given.role, question.asked or DEV_LEAD)
    known = sorted(EMPLOYEES | {OWNER})
    need(given.to in known, f"nobody is a {given.to}: pass it on to one of {', '.join(known)}")
    need(given.to != given.role, f"the {given.to} is asked already")
    need(given.text.strip(), "say why somebody else has to answer it")
    query = "SELECT 1 FROM passed_on WHERE question = ? AND by_role = ?"
    yours = OWNER in (given.role, given.to)  # you can always be asked, and ask anybody
    before = not yours and con.execute(query, (question.id, given.to)).fetchone() is not None
    need(not before, f"the {given.to} has passed this question on, so ask somebody else, or the owner")
    _passed_on(con, event, facts, given.role, given.to, given.text)
    _end_work(con, event, facts)


def _passed_on(con: sqlite3.Connection, event: int, facts: Facts, by: str, to: str, why: str) -> None:
    me, question = facts.ticket, facts.question
    assert question is not None
    insert(con, "passed_on", id=event, question=question.id, by_role=by, to_role=to, text=why)
    waits = f"an answer from the {to}: {question.text}"
    con.execute("UPDATE ticket SET waits_for = ?, waits_since = ? WHERE id = ?", (waits, event, me.id))
    said = {"ticket": me.id, "asked": to, "text": question.text, "by": by, "why": why}
    insert(con, "outbox", id=f"question-{question.id}-{event}", event=event, kind="question", payload=json.dumps(said))
    _end_pause(con, facts)


def _nobody_can_answer(con: sqlite3.Connection, event: int, facts: Facts, given: i.FailedTry) -> None:
    """After too many failed tries to answer a question, you are asked it."""
    me, question = facts.ticket, facts.question
    if me.state != S.BLOCKED or question is None or me.blocked_by in OWN_WAYS_OUT or question.asked == OWNER:
        return
    if facts.counts.tries + 1 >= TRIES:
        _passed_on(con, event, facts, SWARM, OWNER, given.text)


def _reply(
    con: sqlite3.Connection, event: int, facts: Facts, given: i.Reply, repositories: Repositories = NONE
) -> None:
    me = facts.ticket
    need(me.state == S.BLOCKED and facts.question is not None, f"{me.level} {me.id} doesn't wait for an answer")
    assert facts.question is not None
    asked = facts.question.asked or DEV_LEAD
    _by(given.role, *dict.fromkeys((asked, OWNER)))
    who = {"role": given.role, "employee": given.employee}
    _result(con, event, facts, "reply", **who, text=given.text, question=facts.question.id)
    _end_work(con, event, facts)
    if given.plan is None:
        return
    _by(given.role, DEV_LEAD)
    changes = me.level == L.TASK and me.came_from == S.IN_PROGRESS and asked == DEV_LEAD
    need(changes, "a plan only changes while its task is blocked in In Progress, after a question to the dev lead")
    assert me.parent is not None
    parent, plan = facts.tickets[me.parent], given.plan
    need(not me.in_release or _owner_agreed(con, me.id), f"task {me.id} belongs to the release. {ASK_THE_OWNER}")
    lacks = ["a changed plan has no other tasks beside it"] if plan.after else []
    if others := set(plan.fixes) - me.fixes:
        lacks.append(f"a changed plan can't take over other findings: {_these('finding', others)}")
    itself = frozenset({me.id})
    where = plan.repository or me.repository  # it goes on where it was, unless the plan says something else
    if me.in_release and where != me.repository:
        lacks.append(f"task {me.id} is merged with {me.repository} in the release, so it can't work in {where}")
    if where:
        lacks += releasing.wrong_places((replace(plan, repository=where, kind=WORK),), repositories, release=False)
    lacks += _wrong_in_plan(facts, parent, (replace(plan, after=(), fixes=(), kind=me.kind),), set(), itself)
    for on in plan.builds_on:
        if _will_be_merged(facts, on, itself) and facts.tickets[on].state != S.DONE:
            lacks.append(f"task {me.id} has started, and {on} isn't merged yet")
    beside = [t for t in facts.tasks_of(parent.id) if t.id != me.id and t.state != S.CANCELLED]
    missing = (me.covers & parent.rules) - {rule for t in beside for rule in t.covers} - set(plan.covers)
    if missing:
        lacks.append(f"no task covers {_these('rule', missing)} any more")
    _none(lacks)
    place = Placed(me.kind, named(where, repositories) or None)
    new_plan(con, event, me.id, plan.title, plan.text, place, plan.builds_on, plan.covers, me.fixes)


def _owner_agreed(con: sqlite3.Connection, task: int) -> bool:
    """Whether the owner has settled what the dev lead passed on about this task, since it was planned last."""
    query = """SELECT 1 FROM you_decided WHERE task = :task
      AND asked > (SELECT max(event) FROM version WHERE ticket = :task)"""
    return con.execute(query, {"task": task}).fetchone() is not None
