"""When a model is asked who has to wake up, and about what."""

from datetime import timedelta

import pytest

from swarm_cafe.core.inputs import NotAllowed, RunEnded
from tests.chat.conftest import FACTS, LEAD, PM, QA, THE_CODER, Timed

MINUTE = timedelta(minutes=1)


@pytest.mark.rule("R5.1-3")
def test_your_message_takes_the_collected_ones_along(chat: Timed):
    chat.a_call_ends()
    chat.says(THE_CODER, "#dev", "The cache is in")
    there = chat.call()
    assert there is not None and there.not_before == chat.now + MINUTE and not there.by_you
    chat.you("#general", "Is it slow?")
    there = chat.call()
    assert there is not None and there.by_you and there.not_before is None and len(there.messages) == 2


def test_200_messages_in_ten_minutes_are_at_most_ten_calls(chat: Timed):
    assert 9 <= chat.play(messages=200, minutes=10, restart_after=100).calls <= 10


def test_no_call_when_nothing_waits(chat: Timed):
    assert chat.call() is None
    with pytest.raises(NotAllowed, match="no message waits for a call"):
        chat.call_starts()
    chat.a_call_ends()
    chat.later(minutes=5)
    assert chat.call() is None


def test_what_a_call_chose_wakes_up(chat: Timed):
    message = chat.you("#general", "Why SQLite?")
    other = chat.says(THE_CODER, "#dev", "The cache is in")
    run = chat.a_call_ends(chosen={message: [LEAD, LEAD]})
    there = chat.waits(LEAD)
    assert there is not None and there.by_you and there.must == frozenset()  # it may stay silent
    assert [one.id for one in there.messages] == [message, other]
    assert chat.awake() == [LEAD]
    assert chat.messages(message)[0].woken == (LEAD,)
    assert chat.running.all("SELECT message, run FROM chat_called") == [(message, run), (other, run)]
    assert chat.running.all("SELECT why, call FROM chat_wake") == [("model", run)]


def test_what_a_call_says_has_to_fit(chat: Timed):
    message = chat.you("#general", "Why SQLite?")
    run = chat.call_starts()
    ending = RunEnded(id="end", run=run, how="handed_in")
    for chosen, reason in (
        (None, "whom it chose"),
        ({}, "every message"),
        ({message: [], 999: []}, "every message"),
        ({message: ["Bob"]}, "no employee Bob"),
    ):
        with pytest.raises(NotAllowed, match=reason):
            chat.chat.end_call(run, ending, chosen)
    with pytest.raises(NotAllowed, match="another run"):
        chat.chat.end_call(run + 1, ending, {message: []})
    with pytest.raises(NotAllowed, match="is a call"):
        chat.chat.end_session(run, ending)
    with pytest.raises(NotAllowed, match="is ended as such"):  # the core doesn't know what belongs to its end
        chat.running.core.hand_in(ending)
    other = chat.says(QA, "#general", "It's tested")
    mine = chat.says(THE_CODER, "#dev", "Hello")
    chat.chat.end_call(run, ending, {message: []})
    chat.chat.end_call(run, ending, {message: []})  # it comes twice after a crash
    with pytest.raises(NotAllowed, match="its own message"):
        chat.a_call_ends(chosen={other: [], mine: [THE_CODER]})


def test_the_same_call_twice_is_one(chat: Timed):
    chat.you("#general", "Hello")
    first = chat.chat.start_call("once", FACTS)
    assert chat.chat.start_call("once", FACTS) == first


def test_one_call_at_a_time(chat: Timed):
    chat.you("#general", "Why SQLite?")
    run = chat.call_starts()
    later = chat.you("#general", "And why not Postgres?")
    assert chat.call() is None
    with pytest.raises(NotAllowed, match=f"call {run} is still going on"):
        chat.call_starts()
    chat.ends(run)
    there = chat.call()
    assert there is not None and there.not_before is None and [one.id for one in there.messages] == [later]


def test_a_failed_call_is_tried_again(chat: Timed):
    chat.you("#general", "Why SQLite?")
    for pause in (1, 5):
        chat.a_call_ends("failed")
        there = chat.call()
        assert there is not None and there.not_before == chat.now + timedelta(minutes=pause) and there.by_you
        chat.later(minutes=pause)
    chat.a_call_ends("failed")
    chat.later(days=1)
    assert chat.call() is None
    chat.says(THE_CODER, "#dev", "The cache is in")  # something new
    there = chat.call()
    assert there is not None and len(there.messages) == 2
    assert there.not_before is not None and there.not_before <= chat.now


def test_a_new_message_of_an_employee_is_no_reason_to_hurry_a_failed_call(chat: Timed):
    chat.you("#general", "Why SQLite?")
    chat.a_call_ends("failed")
    chat.says(THE_CODER, "#dev", "The cache is in")
    there = chat.call()
    assert there is not None and there.not_before == chat.now + MINUTE
    chat.you("#general", "Hello?")  # but one of yours is
    there = chat.call()
    assert there is not None and there.not_before is None and len(there.messages) == 3


def test_the_next_start_tries_it_again(chat: Timed):
    chat.you("#general", "Why SQLite?")
    for _ in range(3):
        chat.a_call_ends("failed")
        chat.later(minutes=10)
    assert chat.call() is None
    chat.restart()
    there = chat.call()
    assert there is not None and there.not_before is None


def test_an_interrupted_call_is_no_try(chat: Timed):
    message = chat.you("#general", "Why SQLite?")
    for _ in range(4):
        chat.call_starts()
        chat.restart()
        there = chat.call()
        assert there is not None and there.not_before is None and [one.id for one in there.messages] == [message]


def test_a_restart_doesnt_shorten_the_minute(chat: Timed):
    chat.a_call_ends()
    chat.later(seconds=20)
    chat.restart()
    chat.says(THE_CODER, "#dev", "The cache is in")
    there = chat.call()
    assert there is not None and there.not_before == chat.now + timedelta(seconds=40)


@pytest.mark.parametrize("how", ["handed_in", "failed"])
def test_a_clock_that_was_put_back_delays_at_most_a_minute(chat: Timed, how: str):
    chat.says(THE_CODER, "#dev", "The cache is in")
    chat.a_call_ends("failed" if how == "failed" else "handed_in")
    chat.later(hours=-1)
    if how == "handed_in":
        chat.says(PM, "#general", "Good morning")
    began = chat.now
    for _ in range(6):  # it's asked all the time, and that doesn't move it
        there = chat.call()
        assert there is not None and there.not_before == began + MINUTE
        chat.later(seconds=10)
    chat.you("#general", "Is it slow?")
    there = chat.call()
    assert there is not None and there.not_before is None


def test_messages_for_which_nobody_can_wake_up(chat: Timed):
    """They are settled without a call, and the next one doesn't wait for that."""
    message = chat.says(THE_CODER, "#dev", "The cache is in")
    chat.chat.pass_over(chat.id(), [message])
    assert chat.call() is None and chat.awake() == []
    chat.says(THE_CODER, "#dev", "The import too")
    there = chat.call()
    assert there is not None and there.not_before is None
    with pytest.raises(NotAllowed, match="waits for no call"):
        chat.chat.pass_over(chat.id(), [message])
