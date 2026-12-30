"""Questions about tickets and their answers, as messages on the ticket. The ticket's own work goes on with them.

So they wake nobody up, or a question would be answered twice.
"""

import sqlite3
from collections.abc import Sequence

from swarm_cafe.chat import saving
from swarm_cafe.chat.reading import Place
from swarm_cafe.chat.team import HUMAN, Member, Team, tag_of
from swarm_cafe.chat.text import tags
from swarm_cafe.chat.waking import with_fewest_runs
from swarm_cafe.core import handin
from swarm_cafe.core.inputs import Ask, Input, LlmAnswer, PassOn, Reply
from swarm_cafe.core.steps import insert
from swarm_cafe.store import facts as stored
from swarm_cafe.workflow.types import DEV_LEAD, OWNER, SWARM, State


def write(con: sqlite3.Connection, event: int, team: Team, given: Input) -> None:
    """Runs in the transaction that saves what was handed in, right after it."""
    match given:
        case Ask():
            late = con.execute("SELECT late FROM result WHERE id = ?", (event,)).fetchone()[0]
            if not late:  # else the ticket has moved on, and nobody has to answer it
                _write(con, event, team, given, given.asked)
        case PassOn():
            _write(con, event, team, given, given.to)
        case Reply():
            _write(con, event, team, given, None)
        case LlmAnswer():
            _pass_on_by_tag(con, event, team, given)
            if given.asks:
                _asked_there(con, event, team, given)
        case _:
            pass


def _write(con: sqlite3.Connection, event: int, team: Team, given: Ask | PassOn | Reply, to: str | None) -> None:
    """`to`: the role that has to answer."""
    author = given.employee
    if author in (None, SWARM):
        return  # it's from you, and is a message already, or you're told of it like of all that the swarm asks
    member = None if to in (None, OWNER) else with_fewest_runs(con, team, to)
    name = HUMAN if to == OWNER else None if member is None else member.name
    text = given.text if name is None else f"@{tag_of(name)} {given.text}"
    query = "SELECT id FROM run WHERE ticket = ? AND employee = ? AND work IS NOT NULL AND ended IS NULL"
    run = con.execute(query, (given.ticket, author)).fetchone()
    where, called = Place(ticket=given.ticket), {} if name is None else {name: False}
    saving.add(con, event, author, where, text, tags=called, run=None if run is None else run[0])
    insert(con, "chat_called", message=event)


def _asked_there(con: sqlite3.Connection, event: int, team: Team, given: LlmAnswer) -> None:
    """A comment on the merge request asks something. It becomes one on the epic, which the dev lead always answers."""
    query = "SELECT r.* FROM change_request r JOIN llm_question q ON q.comment = r.id WHERE q.id = ?"
    said = con.execute(query, (given.question,)).fetchone()
    saving.add(con, event, f"{said['author']} on GitHub", Place(ticket=given.ticket), said["text"], news=said["news"])
    member = with_fewest_runs(con, team, DEV_LEAD)
    if member is not None:
        insert(con, "chat_wake", message=event, employee=member.name, why="always")


def asked(con: sqlite3.Connection, team: Team, ticket: int) -> str | None:
    """Who was tagged to answer the question that this ticket waits for. None: anybody with the role that is asked."""
    question = con.execute(
        "SELECT q.id, q.asked FROM ticket t JOIN result q ON q.id = t.question WHERE t.id = ?", (ticket,)
    ).fetchone()
    if question is None:
        return None
    query = "SELECT id, by_role, to_role FROM passed_on WHERE question = ? ORDER BY id DESC LIMIT 1"
    last = con.execute(query, (question["id"],)).fetchone()
    role = question["asked"] if last is None else last["to_role"]
    if last is not None and last["by_role"] == OWNER:
        _, called = _last_tags(con, team, question["id"], last["id"])
    else:
        message = question["id"] if last is None else last["id"]
        rows = con.execute("SELECT employee FROM chat_tag WHERE message = ?", (message,))
        called = [member for (name,) in rows if (member := team.named(name)) is not None]
    return next((member.name for member in called if member.role == role), None)


# ---- you pass it on -------------------------------------------------------------------------------------------------


def _pass_on_by_tag(con: sqlite3.Connection, event: int, team: Team, given: LlmAnswer) -> None:
    """You were asked, and a model has found no answer in what you wrote. Then it's for whom you tagged there.

    But not when that is who asked: it's a question back, and a session answers that.
    """
    if "answered" not in given.answers or any(given.answers.values()):
        return
    facts = stored.load(con, given.ticket)
    query = "SELECT visit, about FROM llm_question WHERE id = ?"
    about = tuple(con.execute(query, (given.question,)).fetchone())
    question = facts.question
    waits = facts.ticket.state == State.BLOCKED and facts.ticket.blocked_by != "needs-approval"
    if about != (facts.ticket.visit, facts.about) or not waits or question is None or question.asked != OWNER:
        return
    message, called = _last_tags(con, team, question.id, event)
    asker = con.execute("SELECT employee FROM result WHERE id = ?", (question.id,)).fetchone()[0]
    if message is None or asker in [member.name for member in called]:
        return
    to = called[0]
    text = con.execute("SELECT text FROM chat_message WHERE id = ?", (message,)).fetchone()[0]
    handin.pass_on(con, event, given.ticket, to.role, text)
    # answering it is the ticket's work now, also what the other messages say that were decided with this one
    before = _decided_before(con, given.ticket, question.id, facts.about)
    together = [number for number, _ in _yours(con, question.id, event) if number > before]
    query = "UPDATE chat_wake SET dropped = ? WHERE message = ? AND employee = ?"
    con.executemany(query, [(event, number, to.name) for number in together])


def _decided_before(con: sqlite3.Connection, ticket: int, question: int, about: int) -> int:
    """The last message that a model decided on before it was asked about this one. 0: none.

    An answer that came after your next message was too late, so that one was decided together with the next.
    """
    query = """SELECT coalesce(max(q.about), 0) FROM llm_question q JOIN llm_answer a ON a.question = q.id
      WHERE q.ticket = :ticket AND q.about < :about
        AND a.id < (SELECT min(id) FROM result WHERE question = :question AND id > q.about)"""
    return con.execute(query, {"ticket": ticket, "about": about, "question": question}).fetchone()[0]


def _last_tags(con: sqlite3.Connection, team: Team, question: int, before: int) -> tuple[int | None, Sequence[Member]]:
    """The last message in which you tagged employees since you were asked this, and whom, in the order of its text."""
    for number, text in _yours(con, question, before):
        called = [member for tag in tags(text) if (member := team.tagged(tag)) is not None]
        if called:
            return number, called
    return None, []


def _yours(con: sqlite3.Connection, question: int, before: int) -> list[tuple[int, str]]:
    """What you wrote since you were asked this, with its number, the last one first."""
    rows = con.execute(
        """SELECT m.id, m.text FROM result r JOIN chat_message m ON m.id = r.id
          WHERE r.question = :question AND r.role = :you AND r.id < :before
            AND r.id > coalesce((SELECT max(id) FROM passed_on WHERE question = :question AND id < :before), 0)
          ORDER BY r.id DESC""",
        {"question": question, "you": OWNER, "before": before},
    )
    return [(number, text) for number, text in rows]
