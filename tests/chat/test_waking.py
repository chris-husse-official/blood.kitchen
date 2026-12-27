"""Who wakes up by code, who follows what, and the limit on messages between employees."""

import pytest

from swarm_cafe.chat import waking
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.core.inputs import TakeWork
from swarm_cafe.workflow.types import CODER, DEV_LEAD, PRODUCT_MANAGER, QA_LEAD
from tests.chat.conftest import CHANNELS, LEAD, PM, QA, THE_CODER, Timed
from tests.support.running import Running

ALL = {PM: PRODUCT_MANAGER, LEAD: DEV_LEAD, THE_CODER: CODER, QA: QA_LEAD}


def followers(chat: Timed, where: str | int) -> list[str]:
    place = chat.place(where)
    with chat.con() as con:
        return [member.name for member in waking.followers(con, chat.chat.team, place)]


@pytest.fixture
def limited(running: Running) -> Timed:
    """With at most three messages between employees."""
    return Timed(running, limit=3)


# ---- tags -----------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R5.4-1")
def test_a_tag_wakes_only_the_tagged(chat: Timed):
    message = chat.says(THE_CODER, "#dev", "@qa-lead, how do you want this tested?")
    assert chat.awake() == [QA]
    assert chat.call() is None
    there = chat.waits(QA)
    assert there is not None and (there.by_you, there.must, there.not_before) == (False, {message}, None)
    assert chat.messages(message)[0].woken == (QA,)


def test_a_tag_of_yours_wakes_without_a_call(chat: Timed):
    chat.you("#general", "@dev-lead and @coder, look")
    assert chat.awake() == [LEAD, THE_CODER]
    assert all(there.by_you for there in chat.chat.sessions())
    assert chat.call() is None


def test_nobody_is_woken_by_their_own_message(chat: Timed):
    chat.says(THE_CODER, "#dev", "I am @coder")
    chat.says(LEAD, "#dev", "@human, it's done")
    assert chat.awake() == []
    assert chat.call() is None


def test_your_instructions_wake_nobody(chat: Timed):
    chat.you("#instructions", "Use British English")
    chat.you("#instructions", "@coder writes the tests first")
    assert chat.awake() == []
    assert chat.call() is None


@pytest.mark.rule("R3.5-2")
def test_a_reaction_wakes_nobody_and_doesnt_count(limited: Timed):
    thread = limited.says(THE_CODER, "#dev", "@qa-lead, it's done")
    limited.ends(limited.session(QA))
    for author, emoji in ((HUMAN, "👍"), (LEAD, "👍"), (LEAD, "🎉"), (PM, "👍")):
        limited.react(author, thread, emoji)
    assert limited.awake() == []
    assert limited.call() is None
    limited.says(LEAD, thread, "@coder, thanks")
    assert limited.awake() == [THE_CODER]


# ---- followers ------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R3.2-1")
def test_an_employee_follows_its_own_channels(chat: Timed):
    assert followers(chat, "#dev") == [LEAD, THE_CODER]
    assert followers(chat, "#product") == [PM]
    assert followers(chat, "#general") == [PM, LEAD, THE_CODER, QA]
    chat.you("#dev", "Something about the build")
    asked = chat.says(PM, "#general", "@coder, can you look?")
    there = chat.waits(THE_CODER)
    assert there is not None
    assert [message.text for message in there.messages] == ["Something about the build", "@coder, can you look?"]
    chat.says(LEAD, asked, "@product-manager, I can")
    there = chat.waits(PM)  # which has nothing from #dev
    assert there is not None
    assert [message.text for message in there.messages] == ["@product-manager, I can"]


@pytest.mark.rule("R3.2-3", "R5.1-2")
def test_a_tag_brings_an_employee_into_a_thread(chat: Timed):
    thread = chat.you("#product", "A wish")
    assert followers(chat, thread) == [PM]
    chat.says(PM, thread, "@coder, is that hard to build?")
    assert followers(chat, thread) == [PM, THE_CODER]
    there = chat.waits(THE_CODER)
    assert there is not None
    assert [message.text for message in there.messages] == ["A wish", "@coder, is that hard to build?"]
    chat.ends(chat.session(THE_CODER))
    chat.says(LEAD, thread, "I think so")  # writing there does it too
    assert followers(chat, thread) == [PM, LEAD, THE_CODER]
    chat.you("#product", "Another wish")
    assert followers(chat, chat.you("#product", "One more")) == [PM]
    chat.you("#dev", "@coder, tell me")
    there = chat.waits(THE_CODER)
    assert there is not None
    assert [message.text for message in there.messages] == ["I think so", "@coder, tell me"]


def test_who_follows_a_ticket(chat: Timed):
    assert followers(chat, "ticket") == []
    chat.running.hand(TakeWork, chat.task, role=CODER, employee=THE_CODER)
    assert followers(chat, "ticket") == [THE_CODER]
    chat.says(QA, "ticket", "How will it be tested?")
    chat.you("ticket", "@dev-lead, please help")
    assert followers(chat, "ticket") == [LEAD, THE_CODER, QA]
    chat.running.change("UPDATE work SET ended = (SELECT max(id) FROM event)")
    assert followers(chat, "ticket") == [LEAD, QA]


def test_an_employee_who_is_gone_is_never_woken(chat: Timed):
    """It was renamed or removed while messages waited for it."""
    thread = chat.you("#dev", "@coder, how is it going?")
    chat.says(THE_CODER, thread, "Well. What do you think?")
    chat.says(LEAD, thread, "@coder, me too")
    roles = {name: role for name, role in ALL.items() if name != THE_CODER} | {"Ada": CODER}
    chat.team(roles, CHANNELS | {"dev": [LEAD, "Ada"]})
    assert chat.awake() == []
    assert followers(chat, thread) == [LEAD, "Ada"]
    assert [message.author for message in chat.messages(thread)] == [HUMAN, THE_CODER, LEAD]
    there = chat.call()  # what it wrote still waits like everything else
    assert there is not None and [message.author for message in there.messages] == [THE_CODER]
    chat.a_call_ends()
    chat.says(LEAD, thread, "@ada, then you")
    assert chat.awake() == ["Ada"]


# ---- the limit ------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R5.4-2")
def test_at_the_limit_nobody_is_woken_until_you_write(limited: Timed):
    thread = limited.says(LEAD, "#dev", "What about the cache?")
    limited.says(THE_CODER, thread, "It's slow")
    running = limited.call_starts()
    limited.says(LEAD, thread, "@coder, make it faster")
    limited.ends(running, chosen={thread: [THE_CODER]})
    limited.says(LEAD, thread, "And smaller")
    assert limited.awake() == []
    assert limited.call() is None
    place = limited.place(thread)
    with limited.con() as con:
        assert waking.at_the_limit(con, limited.chat.team, place)
    limited.says(LEAD, "#dev", "@coder, and something else")  # other threads go on
    there = limited.waits(THE_CODER)
    assert there is not None
    assert [message.text for message in there.messages] == ["@coder, and something else"]
    limited.ends(limited.session(THE_CODER))
    limited.you(thread, "@qa-lead, what do you say?")
    assert limited.awake() == [THE_CODER, QA]  # the tag that waited wakes up now
    there = limited.waits(THE_CODER)
    assert there is not None and len(there.must) == 1
    assert len(there.messages) == 4


def test_a_thread_at_the_limit_in_a_channel_that_is_gone_isnt_listed(limited: Timed):
    """Nobody can write there any more, so nothing lets it go on."""
    threads = [limited.says(LEAD, channel, "One") for channel in ("#dev", "#general")]
    for thread in threads:
        for text in ("Two", "Three"):
            limited.says(THE_CODER, thread, text)

    def stopped() -> list[int | None]:
        with limited.con() as con:
            return [place.thread for place in waking.stopped(con, limited.chat.team)]

    assert stopped() == [threads[1], threads[0]]
    limited.team(ALL, {"product": [PM]})
    assert stopped() == [threads[1]]


@pytest.mark.rule("R5.4-2")
def test_a_running_session_may_still_post_at_the_limit(limited: Timed):
    thread = limited.says(LEAD, "#dev", "@coder, look")
    run = limited.session(THE_CODER)
    limited.says(THE_CODER, thread, "One", run=run)
    limited.says(THE_CODER, thread, "Two", run=run)
    limited.says(THE_CODER, thread, "@dev-lead, three", run=run)
    assert limited.awake() == []
    limited.ends(run)
    limited.you(thread, "@coder, go on")
    assert limited.awake() == [LEAD, THE_CODER]
