"""The commands of the chat, in the session of an employee that was woken up and in every other run."""

import pytest

from swarm_cafe.chat.chat import Place, Post
from swarm_cafe.workflow.types import CI_AGENT, DEV_LEAD
from tests.runner.conftest import Opens
from tests.support.swarms import APPROVE, HAND_IN, HOLD, SwarmUnderTest, does, gives

CHANNELS = {"product": ["Pam"], "dev": ["Dev", "Ada", "Quinn"]}
ONE = f"echo one > one\n{HAND_IN}"


def session(there: SwarmUnderTest, who: str, lines: str, where: str = "#general") -> list[str]:
    """What each command of its last session was told."""
    there.you(where, f"@{who.lower()} please\n\n{does(lines)}")
    there.until(lambda: not there.tick() and there.sessions(who))
    return [part.partition("\n")[2] for part in there.heard_in(there.sessions(who)[-1]).split("$ ")[1:]]


def says(there: SwarmUnderTest, name: str, text: str, place: Place) -> int:
    return there.core.chat.hand_in(Post(f"test-{len(there.all('SELECT id FROM event'))}", name, place, text))


def test_messages(opens: Opens):
    with opens(channels=CHANNELS) as there:
        epic = there.written()
        other = says(there, "Pam", "The wish is old", Place("product"))  # where Ada isn't
        lines = [
            "swarm message '#general' 'A new thread'",
            f"swarm message {other} 'I look into it'",
            f"swarm message '#{epic}' 'I have read it'",
            """swarm message {here} First | tee "$HOME/said\"""",
            """swarm message {here} --replaces "$(tr -dc 0-9 < "$HOME/said")" Second""",
        ]
        replies = session(there, "Ada", "\n".join(lines))
        query = "SELECT id FROM chat_message WHERE author = 'Ada' ORDER BY id"
        numbers = [number for (number,) in there.all(query)]
        # it hasn't seen yet what is in the other thread
        assert "Nothing is sent yet. This was written meanwhile:" in replies[1] and "The wish is old" in replies[1]
        assert len(numbers) == 4
        for reply, number in zip([replies[0], *replies[2:]], numbers, strict=True):
            assert f"It's sent, as message {number}." in reply
        assert there.said(f"#{epic}") == [("Ada", "I have read it")]
        assert there.all("SELECT text, replaces FROM chat_message WHERE replaces IS NOT NULL") == [
            ("Second", numbers[2])
        ]
        assert there.all("SELECT DISTINCT run FROM chat_message WHERE author = 'Ada'") == [(there.sessions("Ada")[0],)]


@pytest.mark.parametrize(
    ("command", "reasons"),
    [
        ("swarm message", ["swarm message <where>", "the text is missing"]),
        ("swarm message '#general'", ["the text is missing", "swarm message <where>"]),
        ("swarm message general Hello", ["'general' is no place", "swarm message <where>"]),
        ("swarm message 999 Hello", ["there is no message 999"]),
        ("swarm message '#999' Hello", ["there is no ticket 999"]),
        ("swarm message '#product' Hello", ["Ada isn't in #product"]),
        ("swarm message '#instructions' Hello", ["only the human writes in #instructions"]),
        ("swarm message '#general' '@bob hello'", ["nobody has the tag @bob", "@quinn"]),
        ("swarm message {here} --replaces {here} Hello", ["is from human"]),
        ("swarm message {here} --replaces x Hello", ["'x' isn't the number of a message"]),
        ("swarm message {here} --quick Hello", ["'--quick' isn't known here"]),
        ("swarm thread", ["swarm thread 42"]),
        ("swarm thread '#general'", ["swarm thread 42"]),
        ("swarm thread 999", ["there is no message 999"]),
        ("swarm thread '#999'", ["there is no ticket 999"]),
        ("swarm search", ['swarm search "<words>"']),
        ("swarm search ' '", ['swarm search "<words>"']),
        ("swarm react {here}", ["swarm react <message> <emoji>"]),
        ("swarm react 999 👍", ["there is no message 999"]),
        ("swarm react {here} good", ["isn't an emoji"]),
        ("swarm ticket", ["swarm ticket <number>"]),
        ("swarm ticket 999", ["There is no ticket 999"]),
        ("swarm note Hello", ["swarm note <number>"]),
        ("swarm note 999 Hello", ["there is no ticket 999"]),
        (f"swarm note {10**20} Hello", [f"there is no ticket {10**20}"]),
        (f"swarm note '#{10**20}' Hello", [f"there is no ticket {10**20}"]),
    ],
)
def test_what_is_refused(running_swarm: SwarmUnderTest, command: str, reasons: list[str]):
    there = running_swarm
    (said, _) = session(there, "Ada", f"{command}\nswarm message {{here}} Done")
    for reason in reasons:
        assert reason in said
    assert "(exit code 1)" in said
    query = "SELECT text FROM chat_message WHERE author = 'Ada'"
    assert there.all(query) == [("Done",)] and there.all("SELECT * FROM note") == []


def test_what_was_written_meanwhile_is_shown_first(running_swarm: SwarmUnderTest):
    """And the same command again sends the message."""
    there = running_swarm
    there.you("#general", f"@ada how is it going?\n\n{does(f'{HOLD}\n' + 'swarm message {here} Well\n' * 2)}")
    there.until_held()
    thread = there.one("SELECT id FROM chat_message")
    there.you(str(thread), "And when is it done?")
    there.until(lambda: len(there.said(str(thread))) == 2)
    there.let_go()
    there.until(lambda: not there.tick())
    (run,) = there.sessions("Ada")
    _, _, first, second = there.heard_in(run).split("$ ")
    assert "Nothing is sent yet. This was written meanwhile:" in first
    assert "from the owner" in first and "    And when is it done?" in first and "send it again" in first
    assert "It's sent" in second
    assert [text for _, text in there.said(str(thread))][1:] == ["And when is it done?", "Well"]
    handled = there.all("SELECT message FROM chat_handled WHERE employee = 'Ada'")
    assert len(handled) == 2  # so it isn't woken up again for what it was shown


def test_a_thread_is_read_as_a_whole_and_counts_as_seen(opens: Opens):
    with opens(channels=CHANNELS) as there:
        other = says(there, "Pam", "The wish is old", Place("product"))
        says(there, "Dev", "Which of them?", Place("product", other))
        lines = f"swarm thread {other}\nswarm message {other} 'All of them'\nswarm message {{here}} Done"
        read, sent, _ = session(there, "Ada", lines)
        assert "from Pam, the product manager" in read and "    The wish is old" in read
        assert "from Dev, the dev lead" in read and "    Which of them?" in read
        assert "It's sent" in sent


def test_the_comments_on_a_ticket_are_read(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.written()
    empty, _, read = session(
        there, "Ada", f"swarm thread '#{epic}'\nswarm message '#{epic}' 'It is short'\nswarm thread '#{epic}'"
    )[:3]
    assert f"Nobody has written on ticket {epic} yet" in empty
    assert "from you" in read and "It is short" in read


def test_messages_and_tickets_are_found(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.written(text="Carts of many sizes")
    number = says(there, "Quinn", "The cart of a test is slow", Place("general"))
    lines = 'swarm search cart\nswarm search carts\nswarm search "$(echo no)thing (like"\nswarm message {here} Done'
    found, ticket, nothing, _ = session(there, "Ada", lines)
    assert f"Message {number} from Quinn, the QA lead" in found and f"In thread {number} of #general" in found
    assert "Epic 1: An epic" in ticket and "Carts of many sizes" in ticket
    assert "Nothing has all these words" in nothing


def test_a_reaction(running_swarm: SwarmUnderTest):
    there = running_swarm
    said, _ = session(there, "Ada", "swarm react {here} 👍\nswarm message {here} Done")
    assert "👍" in said
    assert there.all("SELECT author, emoji FROM chat_reaction") == [("Ada", "👍")]


@pytest.mark.rule("R5.3-2")
def test_what_is_worth_keeping_goes_onto_a_ticket(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.written()
    lines = f"swarm note {epic} 'The shop closes at 8'\nswarm ticket {epic}\nswarm message {{here}} Noted"
    noted, ticket, _ = session(there, "Dev", lines)
    assert f"It's noted on ticket {epic}" in noted
    assert "# Epic 1: An epic" in ticket and "The dev_lead found out: The shop closes at 8" in ticket
    assert there.all("SELECT ticket, role, employee, text FROM note") == [
        (epic, DEV_LEAD, "Dev", "The shop closes at 8")
    ]


def test_a_note_is_on_the_ticket_that_the_session_is_about(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.written()
    lines = "swarm note 'The shop closes at 8'\nswarm ticket\nswarm message {here} Noted"
    noted, ticket, _ = session(there, "Dev", lines, f"#{epic}")
    assert f"It's noted on ticket {epic}" in noted and "# Epic 1: An epic" in ticket


@pytest.mark.parametrize("command", ["plan x", "check", "hand-in", "ask owner Why", "answer Yes", "epic x", "review"])
def test_nothing_of_the_work_on_tickets_is_done_in_a_session(running_swarm: SwarmUnderTest, command: str):
    there = running_swarm
    said, _ = session(there, "Ada", f"swarm {command}\nswarm message {{here}} Done")
    assert (
        "isn't for this request" if command.split()[0] in ("check", "hand-in", "ask", "answer") else "Your role"
    ) in said
    assert "message, thread, search, react, ticket and note" in said


CHATS = (
    "swarm message '#general' 'Hello from {role}'\nswarm thread {thread}\nswarm search slow\nswarm react {thread} 👍"
)


def test_every_other_run_has_the_chat_too(opens: Opens):
    """That of a task, a plan, a review and CI."""
    with opens() as there:
        thread = says(there, "Quinn", "The tests are slow", Place("general"))
        roles = ("product_manager", "dev_lead", "coder", "qa_lead", "ci_agent")
        chats = {role: CHATS.format(role=role, thread=thread) for role in roles}
        epic = there.agreed()
        story = epic + 1
        plan = {"tasks": [{"title": "Build", "text": "Build it", "covers": [1]}]}
        there.script("dev_lead", story, f"{chats['dev_lead']}\n{gives('p.json', plan)}\nswarm plan $HOME/p.json")
        there.start(epic)
        there.until(lambda: there.tasks(epic) != [])
        (task,) = there.tasks(epic)
        there.script("coder", task, f"{chats['coder']}\necho > broken\n{HAND_IN}")
        there.script("qa_lead", task, f"{chats['qa_lead']}\n{APPROVE}")
        there.script("ci_agent", epic, f"{chats['ci_agent']}\nrm broken\nswarm hand-in --fix 'It was broken'")
        there.script("product_manager", epic, f"{chats['product_manager']}\n{APPROVE}")
        there.until(lambda: there.ends(epic, CI_AGENT) == ["handed_in"], 60)
        said = [text for _, text in there.said("#general")]
        assert {f"Hello from {role}" for role in roles} <= set(said)
        for ticket, role in ((story, "dev_lead"), (task, "coder"), (task, "qa_lead"), (epic, "ci_agent")):
            heard = there.heard(ticket, role=role)
            assert "It's sent" in heard and heard.count("The tests are slow") == 2, heard
        assert len(there.all("SELECT author FROM chat_reaction")) == len(roles)


def test_a_refusal_in_a_run_names_the_chats_commands(running_swarm: SwarmUnderTest):
    there = running_swarm
    (task,) = there.tasks(there.epic(f"swarm help\nswarm message nowhere Hello\n{ONE}"))
    there.until(lambda: there.ends(task) == ["handed_in"])
    said = there.heard(task)
    assert "message, thread, search, react" in said and "'nowhere' is no place" in said
