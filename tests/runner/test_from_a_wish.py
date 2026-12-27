"""From a wish in the chat to an epic that starts, with everything that is said about it on the way."""

import json
import shlex

import pytest

from swarm_cafe.workflow.types import CODER, DEV_LEAD
from tests.runner.conftest import Opens
from tests.support.swarms import APPROVE, HAND_IN, HOLD, SwarmUnderTest, does, finds, gives, says

TOO_LONG = 2**63  # for a number in the database
STORY = {"title": "An empty cart", "text": "It doesn't include tips.", "rules": {"1": "A new cart is empty"}}


def quiet(there: SwarmUnderTest) -> None:
    there.until(lambda: not there.tick())


def new_epic(title: str, *more: str) -> str:
    """What the product manager does to write one that comes from the message, and to say so there."""
    file = {"title": title, "text": "What it's for", "stories": [STORY]}
    write = f'swarm epic "$HOME/{title}.json" --for {{here}}'
    return "\n".join([gives(f"{title}.json", file), write, *more, f"swarm message {{here}} 'It is {title}'"])


def epics(there: SwarmUnderTest) -> list[int]:
    return [epic for (epic,) in there.all("SELECT id FROM ticket WHERE level = 'epic' ORDER BY id")]


def last_request(there: SwarmUnderTest, employee: str = "Pam") -> str:
    return there.told_in(there.sessions(employee)[-1])[0]


@pytest.mark.rule("R4.2-6", "R4.2-8", "R4.7-3", "R5.2-1")
def test_from_a_wish_to_the_start(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#product", f"I'd like carts\n\n{does("swarm message {here} 'How many items?'")}")
    quiet(there)
    thread = there.one("SELECT id FROM chat_message")
    assert there.said(str(thread))[-1] == ("Pam", "How many items?") and epics(there) == []
    there.you(str(thread), f"100\n\n{does(new_epic('Carts'))}")
    quiet(there)
    (epic,) = epics(there)
    assert there.all("SELECT m.thread FROM chat_epic e JOIN chat_message m ON m.id = e.message") == [(thread,)]
    assert there.said(str(thread))[-1] == ("Pam", "It is Carts")
    # a comment on the story is answered there, with a new version of it
    story = there.one("SELECT id FROM ticket WHERE level = 'story'")
    other = {**STORY, "ticket": story, "text": "It doesn't include prices."}
    change = gives("epic.json", {"ticket": epic, "title": "Carts", "text": "What it's for", "stories": [other]})
    lines = f'{change}\nswarm epic "$HOME/epic.json"\nswarm message {{here}} "Without prices now. Do you agree?"'
    there.you(f"#{story}", f"No prices, please\n\n{does(lines)}")
    quiet(there)
    assert there.said(f"#{story}")[-1] == ("Pam", "Without prices now. Do you agree?")
    assert there.one("SELECT text FROM version WHERE ticket = ? ORDER BY number DESC", story) == other["text"]
    assert there.said(f"#{epic}") == [] and there.state(epic) == "backlog"
    # one yes is enough
    there.you(f"#{epic}", "Yes, like that")
    there.until(lambda: "started" in there.moves(epic))
    quiet(there)
    assert there.said(f"#{epic}") == [("human", "Yes, like that"), ("Pam", "Fine")]


def test_a_second_wish_in_the_thread_is_a_second_epic(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#product", f"I'd like carts\n\n{does(new_epic('Carts'))}")
    quiet(there)
    thread = there.one("SELECT id FROM chat_message")
    no_yes = says({"agreed": False})
    there.you(str(thread), f"And tips\n\n{does(new_epic('Tips'))}\n\n{no_yes}")
    quiet(there)
    first, second = epics(there)
    place = there.core.chat.place_of(thread)
    assert place is not None and there.core.chat.linked_epics(place) == [first, second]
    # now nobody can know which one a yes is for
    there.you(str(thread), "Yes")
    quiet(there)
    assert there.states()[first] == there.states()[second] == "backlog"
    told = last_request(there)
    assert f"- epic {first}: Carts" in told and f"- epic {second}: Tips" in told and "none of them" in told
    assert f"# Epic {first}: Carts" in told and f"# Epic {second}: Tips" in told
    there.you(f"#{first}", "Yes")
    there.until(lambda: "started" in there.moves(first))
    there.you(str(thread), "Yes to the other one too")
    there.until(lambda: "agreed" in there.moves(second))


def test_a_new_epic_says_where_it_comes_from(running_swarm: SwarmUnderTest):
    """With two threads in one session nobody can know it."""
    there = running_swarm
    file = gives("epic.json", {"title": "Carts", "text": "What it's for", "stories": [STORY]})
    write = 'swarm epic "$HOME/epic.json"'
    alone = f"{file}\n{write}\nswarm message {{here}} Done"
    there.you("#general", f"@pam carts, please\n\n{does(alone)}")
    quiet(there)
    (epic,) = epics(there)
    thread = there.one("SELECT id FROM chat_message")
    query = "SELECT m.thread FROM chat_epic e JOIN chat_message m ON m.id = e.message WHERE e.epic = ?"
    assert there.one(query, epic) == thread
    wrong = f"{write} --for 999\n{write} --for\n{write} --for one\n{write} --for {TOO_LONG}"
    lines = f"{file}\n{write}\n{wrong}\n{write} --for {{here}}\nswarm message {{here}} Done"
    there.you("#general", "@pam hello")
    there.you("#general", f"@pam and again\n\n{does(lines)}")
    quiet(there)
    heard = there.heard_in(there.sessions("Pam")[-1])
    for refused in (
        "which message it comes from",
        "no message 999",
        "--for has nothing after it",
        "'one' isn't",
        f"'{TOO_LONG}' isn't",
    ):
        assert refused in heard
    last = there.one("SELECT max(id) FROM chat_message WHERE author = 'human'")
    assert len(epics(there)) == 2 and there.one(query, epics(there)[-1]) == last


@pytest.mark.rule("R5.1-5")
def test_a_reply_waits_for_what_the_message_settles(running_swarm: SwarmUnderTest):
    """The ticket moves first, and the request says so."""
    there = running_swarm
    epic = there.written()
    seen: list[str] = []
    there.at = lambda point: seen.append(there.state(epic)) if point == "session taken" else None
    there.you(f"#{epic}", f"Yes\n\n{says('wait')}")
    there.until_held()
    for _ in range(3):
        there.tick()
    assert there.sessions("Pam") == [] and there.state(epic) == "backlog"
    there.let_go()
    quiet(there)
    assert seen and "backlog" not in seen
    told = last_request(there)
    assert f"This counts as an agreement to epic {epic}. A model decided that it settles that." in told


def test_a_running_session_learns_what_a_message_settles_when_it_sees_it(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.written()
    write = f"swarm message '#{epic}' 'It is short'"
    lines = f"{HOLD}\n{write}\n{write}\nswarm thread '#{epic}'"
    there.you(f"#{epic}", f"@pam what is it for?\n\n{does(lines)}\n\n{says({'agreed': False})}")
    there.until_held()
    there.you(f"#{epic}", "Yes")
    there.until(lambda: len(there.all("SELECT 1 FROM llm_answer")) == 2)
    there.tick()
    there.let_go()
    quiet(there)
    _, _, refused, sent, thread = there.heard_in(there.sessions("Pam")[0]).split("$ ")
    assert "Nothing is sent yet" in refused and "It's sent" in sent
    for said in (refused, thread):
        assert f"This counts as an agreement to epic {epic}. A model decided that" in said.split("    Yes")[1]


def test_a_no_is_answered_by_the_product_manager(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.written()
    there.you(f"#{epic}", f"Good, but without tips\n\n{says({'agreed': False})}")
    quiet(there)
    assert there.state(epic) == "backlog" and there.said(f"#{epic}")[-1] == ("Pam", "Fine")
    assert "A model decided that it doesn't settle that. Its state is now: backlog." in last_request(there)


def test_after_three_failed_decisions_it_is_answered_all_the_same(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.written()
    there.you(f"#{epic}", f"Yes\n\n{says('maybe')}")
    for _ in range(3):
        assert there.sessions("Pam") == []
        quiet(there)
        there.move_clock(6)
    quiet(there)
    assert there.said(f"#{epic}")[-1] == ("Pam", "Fine") and there.state(epic) == "backlog"
    assert "a model couldn't decide 3 times" in last_request(there)


def test_what_the_product_manager_can_do_in_the_chat(running_swarm: SwarmUnderTest):
    there = running_swarm
    first, second, third = (there.written() for _ in range(3))
    lines = [
        f"swarm order {TOO_LONG} {first}",
        f"swarm cancel {TOO_LONG} 'Nobody needs it'",
        f"swarm order {second} {first}",
        f"swarm cancel {third} 'Nobody needs it'",
        "swarm agreed 'Yes'",
        f"swarm agreed {TOO_LONG} 'Yes'",
        f"swarm agreed {first} 'Yes'",
        f"swarm note {first} 'Not before May'",
        "swarm protect --message 'It says so'",
        "swarm start",
        "swarm message {here} Done",
    ]
    there.you("#product", f"Do all of it\n\n{does(chr(10).join(lines))}")
    quiet(there)
    heard = there.heard_in(there.sessions("Pam")[0])
    assert f"'{TOO_LONG}' isn't the number of an epic" in heard and heard.count("swarm cancel <number>") == 1
    assert heard.count("swarm agreed <epic>") == 2
    assert heard.count("That isn't for this request") == 2
    assert there.state(third) == "cancelled" and "agreed" in there.moves(first)
    order = "SELECT id FROM ticket WHERE level = 'epic' AND id <> ? ORDER BY priority"
    assert there.all(order, third) == [(second,), (first,)]
    assert there.one("SELECT text FROM note") == "Not before May"
    told = last_request(there)
    listed = told.partition("## The epics that aren't finished, in their order\n\n")[2]
    assert listed.startswith(f"- {first}: An epic (backlog)\n- {second}: An epic (backlog)\n- {third}: ")


def test_another_role_cant_write_epics_in_the_chat(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#general", f"@ada write one\n\n{does('swarm epic x\nswarm message {here} No')}")
    quiet(there)
    assert "Your role can't do that: epic" in there.heard_in(there.sessions("Ada")[0])


@pytest.mark.rule("R6.3-3", "R4.7-1", "R4.9-4")
def test_the_comments_on_a_task_repeat_no_findings(running_swarm: SwarmUnderTest):
    there = running_swarm
    build = f"echo one >> one\n{HAND_IN}"
    wrong = finds("The name is wrong", "one", "Rename it")
    epic = there.epic({CODER: build, DEV_LEAD: f"{wrong}\nnext run\n{APPROVE}"})
    (task,) = there.tasks(epic)
    there.until_done(task)
    quiet(there)
    assert "The name is wrong" in there.requests(task)[0] and there.said(f"#{task}") == []
    there.you(f"#{task}", "Why one?")
    quiet(there)
    assert there.said(f"#{task}") == [("human", "Why one?"), ("Dev", "Fine")]
    ((author, text),) = there.said(f"#{epic}")
    assert author == "Pam" and "is merged into main" in text and there.said("#general") == []


BREAKS = "fail " + json.dumps({"code": -32603, "message": "Broken"})


def test_an_epic_is_written_once_when_the_session_breaks_off(opens: Opens):
    with opens() as there:
        wish = new_epic("Carts", BREAKS)
        rest = "swarm message {here} " + shlex.quote("It is Carts")
        there.you("#product", f"I'd like carts\n\n{does(f'{wish}\nnext run\n{rest}')}")
        quiet(there)
        there.move_clock(1)
        quiet(there)
        (epic,) = epics(there)
        assert f"- It wrote epic {epic}: Carts" in last_request(there)
        assert [text for _, text in there.said("#product")][1:] == ["It is Carts"]
