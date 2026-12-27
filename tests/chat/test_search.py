"""Messages and tickets are found by their words, and never by the syntax of a search."""

from pathlib import Path

import pytest

from swarm_cafe.chat.reading import Message
from swarm_cafe.chat.search import Found, FoundTicket, find
from swarm_cafe.core.inputs import ReplaceTask, StoryText, TaskPlan, WriteEpic
from swarm_cafe.store import db
from tests.chat.conftest import ADA, LEAD, PM, Talk


def found(talk: Talk, words: str, last: int = 50) -> list[Found]:
    with talk.con() as con:
        return find(con, words, last)


def numbers(talk: Talk, words: str, last: int = 50) -> list[int]:
    return [one.id for one in found(talk, words, last)]


@pytest.mark.rule("R3.2-2", "R3.6-1")
def test_messages_of_every_channel_are_found_by_all_their_words(talk: Talk):
    first = talk.you("#product", "The login page is slow")
    talk.says(ADA, "#dev", "The login works")
    second = talk.says(LEAD, "ticket", "Slow, since the LOGIN asks twice")
    assert numbers(talk, "login slow") == [second, first]  # the newest first
    assert numbers(talk, "login slow", last=1) == [second]
    (one,) = found(talk, "page")
    assert isinstance(one, Message)
    assert (one.id, one.text, one.place.channel) == (first, "The login page is slow", "product")


def test_accents_dont_matter(talk: Talk):
    message = talk.you("#dev", "Ask Jörg Müller")
    assert numbers(talk, "Muller") == numbers(talk, "MÜLLER") == [message]


def test_what_is_typed_is_never_search_syntax(talk: Talk):
    message = talk.you("#dev", "a and b, and nothing else")
    talk.you("#dev", "only a")
    assert numbers(talk, "a AND (b*") == [message]
    for words in ('"', "NOT", "title:a", "a* OR", "b NEAR(", "^b x", "a\0b", "-", "", "  ", "👍"):
        found(talk, words)
    assert numbers(talk, "- b") == [message]  # what has no letters is no word
    assert numbers(talk, "") == numbers(talk, "?!") == []


def test_a_ticket_is_found_by_its_latest_version(talk: Talk):
    core = talk.running.core
    story = StoryText("Sort by price", "Cheapest at the top", {1: "Equal prices keep their order"})
    given = WriteEpic(id="wish", title="A better catalogue", text="Customers get lost", stories=(story,))
    epic, sorting = core.created(core.hand_in(given))
    for words, ticket in (("catalogue", epic), ("customers lost", epic), ("price", sorting), ("equal", sorting)):
        assert numbers(talk, words) == [ticket]
    assert numbers(talk, "sort cheapest equal") == [sorting]  # wherever each of them is
    (one,) = found(talk, "keep")
    assert isinstance(one, FoundTicket)
    assert (one.level, one.title) == ("story", "Sort by price")
    assert "Equal prices keep their order" in one.text
    again = StoryText("Sort by name", "From A to Z", {1: "Accents don't matter"}, ticket=sorting)
    core.hand_in(
        WriteEpic(id="again", title="A better catalogue", text="Customers get lost", stories=(again,), ticket=epic)
    )
    assert numbers(talk, "cheapest") == numbers(talk, "equal") == []
    assert numbers(talk, "accents") == [sorting]


def test_a_task_is_found_by_its_plan(talk: Talk):
    plan = TaskPlan("Index the orders", "A new column for the postcode", covers=(1,))
    talk.running.hand(ReplaceTask, talk.task, text="Too slow", tasks=(plan,))
    (task,) = talk.running.all("SELECT max(id) FROM ticket")[0]
    assert numbers(talk, "postcode orders") == [task]


def test_newest_first_over_messages_and_tickets(talk: Talk):
    core = talk.running.core
    before = talk.you("#dev", "The catalogue is long")
    (epic,) = core.created(core.hand_in(WriteEpic(id="wish", title="Catalogue", text="Shorter")))
    after = talk.says(PM, "#product", "I wrote the catalogue down")
    assert numbers(talk, "catalogue") == [after, epic, before]


def test_searching_works_beside_the_swarm(talk: Talk, database: Path):
    message = talk.you("#dev", "The login page")
    with db.reading(database) as con:
        assert [one.id for one in find(con, "login")] == [message]
