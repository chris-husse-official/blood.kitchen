"""Sessions of employees: what one is about, what it holds, and what counts as handled."""

from datetime import timedelta

import pytest

from swarm_cafe.chat.chat import Newer, Place, Post
from swarm_cafe.core.inputs import NotAllowed, RunEnded
from swarm_cafe.store.db import Refused
from tests.chat.conftest import FACTS, LEAD, PM, QA, THE_CODER, Timed


def new(chat: Timed, employee: str) -> list[str]:
    there = chat.waits(employee)
    return [] if there is None else [message.text for message in there.messages]


def test_a_session_gets_all_that_is_new(chat: Timed):
    chat.says(LEAD, "#dev", "The cache is in")
    chat.says(THE_CODER, "#dev", "I'm on it")  # its own
    chat.you("#product", "A wish")  # which it doesn't follow
    chat.you("#general", "Hello")
    asked = chat.you("ticket", "@coder, how is it going?")
    assert new(chat, THE_CODER) == ["The cache is in", "Hello", "@coder, how is it going?"]
    there = chat.waits(THE_CODER)
    assert there is not None and there.must == {asked}
    chat.ends(chat.session(THE_CODER))
    assert chat.awake() == [PM]
    chat.you("ticket", "@coder, and now?")
    assert new(chat, THE_CODER) == ["@coder, and now?"]


@pytest.mark.refusals
def test_two_sessions_of_one_employee_are_in_different_threads(chat: Timed):
    first = chat.you("#dev", "@coder, how is it going?")
    chat.session(THE_CODER)
    chat.you(first, "@coder, hello?")
    assert chat.awake() == []  # that comes after the session
    second = chat.you("#dev", "@coder, something else")
    assert new(chat, THE_CODER) == ["@coder, something else"]
    chat.session(THE_CODER)
    third = chat.you("ticket", "@coder, and this")
    for message in (first, second):
        with pytest.raises(Refused, match="one-session-in-a-thread"):
            chat.chat.start_session(chat.id(), FACTS, THE_CODER, [third, message])
    chat.session(THE_CODER)
    chat.you(first, "@dev-lead, you too")
    chat.session(LEAD)  # somebody else can be there meanwhile


def test_what_comes_during_a_session_starts_the_next_one(chat: Timed):
    thread = chat.you("#dev", "@coder, how is it going?")
    run = chat.session(THE_CODER)
    chat.you(thread, "@coder, and when is it done?")
    chat.ends(run)
    assert new(chat, THE_CODER) == ["@coder, and when is it done?"]
    assert chat.running.all("SELECT employee, message, run FROM chat_handled") == [(THE_CODER, thread, run)]
    assert chat.running.all("SELECT * FROM chat_holds") == []


def test_what_was_shown_in_a_session_wakes_nobody_again(chat: Timed):
    """A call can choose somebody who has read the message meanwhile."""
    message = chat.says(LEAD, "#dev", "The import still reads it")
    call = chat.call_starts()
    chat.you("#dev", "@coder, look")
    chat.ends(chat.session(THE_CODER))
    chat.ends(call, chosen={message: [THE_CODER]})
    assert chat.awake() == []


def test_newer_messages_are_shown_before_an_answer_is_saved(chat: Timed):
    thread = chat.you("#dev", "@coder, how is it going?")
    run = chat.session(THE_CODER)
    newest = [chat.says(LEAD, thread, "It's nearly done"), chat.you(thread, "Good")]
    answer = "Nearly done"
    with pytest.raises(Newer) as error:
        chat.says(THE_CODER, thread, answer, run=run)
    assert isinstance(error.value, NotAllowed)
    assert [message.id for message in error.value.messages] == newest
    assert answer not in [message.text for message in chat.messages(thread)]
    chat.says(THE_CODER, thread, answer, run=run)
    chat.says(THE_CODER, thread, "And tested", run=run)  # its own are no news
    assert [message.text for message in chat.messages(thread)][-2:] == [answer, "And tested"]
    chat.ends(run)
    handled = chat.running.all("SELECT message FROM chat_handled WHERE employee = ? ORDER BY message", THE_CODER)
    assert handled == [(message,) for message in (thread, *newest)]


def test_a_refused_message_shows_nothing_new(chat: Timed):
    thread = chat.you("#dev", "@coder, how is it going?")
    run = chat.session(THE_CODER)
    chat.you(thread, "Hello?")
    with pytest.raises(NotAllowed, match="nobody has the tag"):
        chat.says(THE_CODER, thread, "@bob, look", run=run)
    with pytest.raises(Newer):
        chat.says(THE_CODER, thread, "Look", run=run)


def test_a_session_reads_a_thread_before_it_writes_there(chat: Timed):
    """What the employee has handled before isn't new, and a new thread has nothing new."""
    known = chat.you("#dev", "@coder, how is it going?")
    chat.ends(chat.session(THE_CODER))
    other = chat.you("#product", "A wish")
    chat.you(known, "@coder, go on")
    run = chat.session(THE_CODER)
    chat.says(THE_CODER, known, "Yes", run=run)
    chat.says(THE_CODER, "#dev", "A new thread", run=run)
    assert [message.id for message in chat.chat.newer(run, chat.place(other))] == [other]
    assert chat.chat.newer(run, chat.place(other)) == []
    assert chat.chat.newer(run, Place("dev")) == []
    chat.says(THE_CODER, other, "That's quick to build", run=run)


def test_a_failed_session_is_tried_again(chat: Timed):
    chat.you("#dev", "@coder, how is it going?")
    for pause in (1, 5):
        chat.ends(chat.session(THE_CODER), "failed")
        there = chat.waits(THE_CODER)
        assert there is not None and there.not_before == chat.now + timedelta(minutes=pause)
        assert new(chat, THE_CODER) == ["@coder, how is it going?"]
        chat.later(minutes=pause)
    chat.ends(chat.session(THE_CODER), "failed")
    chat.later(days=1)
    assert chat.awake() == []
    chat.you("#dev", "@coder, hello?")  # which takes along what was given up
    there = chat.waits(THE_CODER)
    assert there is not None and there.not_before is None
    assert (len(there.messages), len(there.must)) == (2, 2)


def test_the_next_start_tries_a_session_again(chat: Timed):
    chat.you("#dev", "@coder, how is it going?")
    for _ in range(3):
        chat.ends(chat.session(THE_CODER), "failed")
        chat.later(minutes=10)
    assert chat.awake() == []
    chat.restart()
    assert chat.awake() == [THE_CODER]


def test_the_failures_of_one_employee_dont_hold_up_another(chat: Timed):
    chat.you("#dev", "@coder and @dev-lead, look")
    chat.ends(chat.session(THE_CODER), "failed")
    there = chat.waits(LEAD)
    assert there is not None and there.not_before is None


def test_an_interrupted_session_is_no_try(chat: Timed):
    chat.you("#dev", "@coder, how is it going?")
    for _ in range(4):
        chat.session(THE_CODER)
        chat.restart()
        there = chat.waits(THE_CODER)
        assert there is not None and there.not_before is None and len(there.messages) == 1


def test_a_clock_that_was_put_back_delays_a_session_by_its_pause_at_most(chat: Timed):
    chat.you("#dev", "@coder, how is it going?")
    chat.ends(chat.session(THE_CODER), "failed")
    chat.later(hours=-1)
    began = chat.now
    for _ in range(3):
        there = chat.waits(THE_CODER)
        assert there is not None and there.not_before == began + timedelta(minutes=1)
        chat.later(seconds=10)


def test_what_a_session_is_started_with(chat: Timed):
    message = chat.you("#dev", "@coder, how is it going?")
    for employee, about, reason in (
        ("Bob", [message], "no employee Bob"),
        (THE_CODER, [], "about messages"),
        (THE_CODER, [message, 999], "no message 999"),
    ):
        with pytest.raises(NotAllowed, match=reason):
            chat.chat.start_session(chat.id(), FACTS, employee, about)
    run = chat.chat.start_session("once", FACTS, THE_CODER, [message])
    assert chat.chat.start_session("once", FACTS, THE_CODER, [message]) == run
    (there,) = chat.running.core.open_runs()
    assert (there.chat, there.role, there.employee, there.ticket) == ("session", "coder", THE_CODER, None)


def test_only_its_own_session_writes_for_an_employee(chat: Timed):
    thread = chat.you("#dev", "@coder and @dev-lead, look")
    run = chat.session(THE_CODER)
    for author, number in ((LEAD, run), (THE_CODER, 999)):
        with pytest.raises(NotAllowed, match=f"{author} has no run {number} that is still going on"):
            chat.says(author, thread, "Hello", run=number)
    chat.ends(run)
    with pytest.raises(NotAllowed, match="still going on"):
        chat.says(THE_CODER, thread, "Hello", run=run)
    with pytest.raises(NotAllowed, match="still going on"):
        chat.chat.newer(run, chat.place(thread))
    with pytest.raises(NotAllowed, match="has ended already"):
        chat.chat.end_session(run, RunEnded(id="again", run=run, how="failed"))
    assert {one.employee for one in chat.chat.sessions()} == {LEAD}
    assert QA not in chat.awake() and PM not in chat.awake()


# ---- what still needs an answer, and what is done already -----------------------------------------------------------


def unanswered(chat: Timed, run: int) -> list[int]:
    return [message.id for message in chat.chat.unanswered(run)]


def test_what_a_session_still_has_to_answer(chat: Timed):
    """Whatever it was tagged in and has seen, wherever nobody of its sessions wrote afterwards."""
    chat.says(LEAD, "#dev", "The cache is in")
    first, second = chat.you("#dev", "@coder, how is it going?"), chat.you("ticket", "@coder, and here?")
    run = chat.session(THE_CODER)
    assert unanswered(chat, run) == [first, second]
    chat.says(THE_CODER, first, "I build")  # what it says while it works on something else is no answer
    assert unanswered(chat, run) == [first, second]
    chat.says(THE_CODER, first, "Well", run=run)
    assert unanswered(chat, run) == [second]
    again = chat.you(first, "@coder, really?")
    assert unanswered(chat, run) == [second]  # which it doesn't know yet
    assert [message.id for message in chat.chat.read(run, chat.place(first))][-1] == again
    assert unanswered(chat, run) == [second, again]
    chat.ends(run, "failed")
    chat.later(minutes=1)
    later = chat.session(THE_CODER)
    assert unanswered(chat, later) == [second, again]
    chat.says(THE_CODER, second, "Here too", run=later)
    chat.ends(later, "interrupted")
    assert unanswered(chat, chat.session(THE_CODER)) == [again]


def test_reading_a_thread_of_another_session_takes_nothing_from_it(chat: Timed):
    first = chat.you("#dev", "@coder, how is it going?")
    other = chat.session(THE_CODER)
    chat.you("ticket", "@coder, and here?")
    run = chat.session(THE_CODER)
    newest = chat.you(first, "@coder, hello?")
    assert [message.id for message in chat.chat.read(run, chat.place(first))] == [first, newest]
    chat.ends(run)
    assert unanswered(chat, other) == [first]
    chat.ends(other)
    assert new(chat, THE_CODER) == ["@coder, hello?"]


def test_what_a_session_that_broke_off_has_done(chat: Timed):
    thread = chat.you("#dev", "@coder, how is it going?")
    run = chat.session(THE_CODER)
    assert chat.chat.begun(run) == []
    chat.chat.hand_in(Post(f"chat-{run}-message-1", THE_CODER, chat.place(thread), "Well", run=run))
    number = chat.chat.hand_in(Post(f"chat-{run}-message-2", THE_CODER, Place("general"), "Hello", run=run))
    chat.ends(run, "interrupted")
    later = chat.session(THE_CODER)
    first, second = chat.chat.begun(later)
    assert f"in thread {thread} of #dev: Well" in first
    assert second == f"wrote message {number}, in #general: Hello"
    chat.ends(later)
    chat.you("#general", "@coder, something else")
    assert chat.chat.begun(chat.session(THE_CODER)) == []
