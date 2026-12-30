"""`chat`: reading and writing in it, while the swarm runs or not."""

import signal
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import pytest

from swarm_cafe import letters
from swarm_cafe.chat.chat import Place, Post, RunFacts
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.core.inputs import RunEnded
from tests.repo.conftest import Project
from tests.support.commands import Commands, Ended, Machine, read_until
from tests.support.swarms import SwarmUnderTest, swarm

SHOP = ("--project", "shop")
TAKEN = {True: "The swarm takes it in now.", False: "The next start of the swarm takes it in."}


@dataclass
class Desk:
    """You at the command line, beside a swarm that runs or not."""

    there: SwarmUnderTest
    swarmcafe: Commands
    runs: bool = True

    def __call__(self, *words: str) -> str:
        """What it prints. It has to work."""
        said = self.swarmcafe("chat", *SHOP, *words)
        assert (said.code, said.err) == (0, ""), said.err
        return said.out

    def refused(self, *words: str) -> str:
        """Why. No file is written."""
        before = self.waiting()
        said: Ended = self.swarmcafe("chat", *SHOP, *words)
        assert said.code == 1 and said.out == "" and self.waiting() == before, words
        return said.err

    def stop(self) -> None:
        self.there.close()
        self.runs = False

    def start(self) -> None:
        self.there.restart()
        self.runs = True

    @contextmanager
    def running(self) -> Generator[None]:
        """Started when it doesn't run. Then all is as it was."""
        ran = self.runs
        if not ran:
            self.start()
        yield
        if not ran:
            self.stop()

    def take_in(self) -> None:
        with self.running():
            self.there.tick()
            assert self.waiting() == []

    def waiting(self) -> list[str]:
        folder = self.there.home.chat
        return sorted(file.name for file in folder.iterdir()) if folder.exists() else []

    def says(self, author: str, place: Place, text: str) -> int:
        """An employee does, or you did before. Gives back the number."""
        with self.running():
            number = self.there.core.chat.hand_in(Post(f"test-{time.monotonic_ns()}", author, place, text))
        return number

    def epic(self) -> int:
        with self.running():
            epic = self.there.written()
        return epic

    def texts(self) -> list[tuple[str, str]]:
        """Everything that is saved, with its authors."""
        with self.running():
            found = self.there.all("SELECT author, text FROM chat_message ORDER BY id")
        return [(author, text) for author, text in found]


@pytest.fixture
def desk(tmp_path: Path, project: Project) -> Generator[Desk]:
    machine = Machine()
    with swarm(tmp_path, project, containers=machine, says=[], limits={"thread_messages": 3}) as there:
        desk = Desk(there, Commands(there.root, machine))
        yield desk
        if not desk.runs:
            desk.start()


@pytest.fixture(params=[True, False], ids=["running", "stopped"])
def either(desk: Desk, request: pytest.FixtureRequest) -> Desk:
    """While the swarm runs, and while it doesn't."""
    if not request.param:
        desk.stop()
    return desk


def test_a_new_thread_and_an_answer(either: Desk):
    said = either("write", "#general", "Is it slow?")
    assert TAKEN[either.runs] in said and ("swarmcafe serve" in said) != either.runs
    either.take_in()
    thread = either.says("Ada", Place("general"), "Hello")
    assert TAKEN[either.runs] in either("write", str(thread), "Hello, Ada")
    either.take_in()
    said = either("read", str(thread))
    assert said.index("Hello") < said.index("Hello, Ada") and "Is it slow?" not in said
    assert f"{thread} " in said and "Ada" in said and "You" in said and "#general" in said
    said = either("read", "#general")
    assert said.index("Hello, Ada") < said.index("Is it slow?")  # the thread where somebody wrote last


def test_two_messages_arrive_in_their_order(either: Desk):
    either("write", "#general", "yes")
    either("write", "#general", "no, wait")
    either.take_in()
    assert either.texts() == [(HUMAN, "yes"), (HUMAN, "no, wait")]


@pytest.mark.parametrize(
    "text",
    ["mit \"Anführungszeichen\" und 'einem'", "Zwei\nZeilen\n\n  und mehr", "🙂", "$HOME `ls`", "-nope", "--help me"],
)
def test_the_text_arrives_unchanged(desk: Desk, text: str):
    desk("write", "#general", text)
    desk.take_in()
    assert desk.texts() == [(HUMAN, text)]


def test_the_text_can_be_any_option_after_two_hyphens(desk: Desk):
    desk("write", "#general", "--", "--replaces")
    desk.take_in()
    assert desk.texts() == [(HUMAN, "--replaces")]


def test_what_you_read_is_no_longer_new(either: Desk):
    first = either.says("Ada", Place("general"), "The cache is in")
    other = either.says("Quinn", Place("general"), "@human which browsers?")
    said = either()
    assert "The cache is in" in said and "which browsers?" in said and "for you" in said
    either("read", "#general")  # shows only the beginning and the end of each thread
    assert "The cache is in" in either()
    either("read", str(first))
    for _ in range(2):  # at once, and when the swarm has taken it in
        said = either()
        assert "The cache is in" not in said and "which browsers?" in said
        either.take_in()
    either("read", str(first))
    assert either.waiting() == []  # there was nothing new
    either.says("Ada", Place("general", first), "And it's fast")
    either("read", str(other))
    said = either()
    assert "And it's fast" in said and "The cache is in" not in said and "which browsers?" not in said
    either("read", str(first))
    assert "nothing new" in either()


def test_the_comments_on_a_ticket(either: Desk):
    epic = either.epic()
    assert "Nobody has written" in either("read", f"#{epic}")
    either("write", f"#{epic}", "In blue, please")
    either.take_in()
    comment = either.says("Pam", Place(ticket=epic), "Which blue?")
    assert "Which blue?" in either() and f"icket {epic}" in either()
    said = either("read", f"#{epic}")
    assert said.index("In blue, please") < said.index("Which blue?") and "An epic" in said
    assert "Which blue?" not in either()
    either("write", str(comment), "Dark blue")  # the number of a message works there too
    either.take_in()
    assert "Dark blue" in either("read", str(comment))


def test_a_correction(either: Desk):
    thread = either.says(HUMAN, Place("general"), "At eight")
    either("write", str(thread), "At nine", "--replaces", str(thread))
    either.take_in()
    correction = thread + 1
    said = either("read", str(thread))
    assert f"replaced by {correction}" in said and f"replaces {thread}" in said


def test_a_reaction(either: Desk):
    message = either.says("Ada", Place("general"), "Done")
    assert TAKEN[either.runs] in either("react", str(message), "👍")
    either.take_in()
    assert "👍 You" in either("read", str(message))


def test_a_search(either: Desk):
    either.says("Ada", Place("general"), "Ask Müller about the cart")
    either.says("Ada", Place("general"), "The cart is empty")
    for words in (("muller cart",), ("muller", "cart")):
        said = either("search", *words)
        assert "Ask Müller" in said and "empty" not in said and "Ada" in said and "#general" in said
    assert "Nothing" in either("search", '"a AND (b*')


def test_a_search_finds_tickets(desk: Desk):
    epic = desk.there.written(text="A shop with a cart")
    said = desk("search", "cart")
    assert f"Epic {epic}" in said and "An epic" in said and "A shop with a cart" in said


def test_it_says_who_was_woken_up(desk: Desk):
    chat = desk.there.core.chat
    tagged = desk.says(HUMAN, Place("general"), "@quinn look")
    chosen = desk.says(HUMAN, Place("general"), "Is it slow?")
    run = chat.start_call("call", RunFacts(provider="scripted", model="one", effort="low", file="run.ndjson"))
    chat.end_call(run, RunEnded(id="ended", run=run, how="handed_in"), {chosen: ["Ada", "Dev"]})
    assert "woken up: Quinn" in desk("read", str(tagged))
    assert "woken up: Ada, Dev" in desk("read", str(chosen))


def test_a_thread_at_the_limit_is_listed_until_you_write_there(either: Desk):
    thread = either.says("Ada", Place("general"), "Ping")
    for author in ("Quinn", "Ada"):
        assert "stopped" not in either()
        either.says(author, Place("general", thread), "Pong")
    either("read", str(thread))
    said = either()
    assert "stopped" in said and f"thread {thread} of #general" in said and "Ping" in said
    either("write", str(thread), "Go on")
    for _ in range(2):  # at once, and when the swarm has taken it in
        assert "stopped" not in either()
        either.take_in()


def test_everything_that_is_refused(either: Desk):
    message = either.says("Ada", Place("general"), "Hello")
    for words, reasons in {
        ("write", "#sales", "Hi"): ["there is no channel #sales", "#general"],
        ("write", "#general", " "): ["the message is empty"],
        ("write", "#general", "@bob hi"): ["nobody has the tag @bob", "@quinn"],
        ("write", "#999", "Hi"): ["there is no ticket 999"],
        ("write", "999", "Hi"): ["there is no message 999"],
        ("write", "9" * 5000, "Hi"): ["there is no message"],
        ("write", "#" + "9" * 5000, "Hi"): ["there is no ticket"],
        ("write", str(message), "Hi", "--replaces", str(message)): ["only Ada can correct it"],
        ("write", str(message), "Hi", "--replaces", "999"): ["there is no message 999"],
        ("write", str(message), "Hi", "--replaces", "x"): ["number"],
        ("write", "#general", "\udcff"): ["UTF-8"],
        ("write", "#\udcff", "Hi"): ["UTF-8"],
        ("read", "#\udcff"): ["UTF-8"],
        ("react", str(message), "\udcff"): ["UTF-8"],
        ("search", "cart", "\udcff"): ["UTF-8"],
        ("write", "general", "Hi"): ['"#general"'],
        ("write", "#general"): ["the text is missing"],
        ("write",): ["swarmcafe chat --project shop write", "quotes"],
        ("write", "#general", "Hi", "there"): ["quotes"],
        ("write", "#general", "Hi", "--replaces"): ["expected one argument"],
        ("read",): ["swarmcafe chat --project shop read", "quotes"],
        ("read", "#sales"): ["there is no channel #sales", "#general"],
        ("read", "#999"): ["there is no ticket 999"],
        ("read", "999"): ["there is no message 999"],
        ("react", str(message), "ok"): ["isn't an emoji"],
        ("react", "999", "👍"): ["there is no message 999"],
        ("react", str(message)): ["swarmcafe chat --project shop react"],
        ("search",): ["swarmcafe chat --project shop search"],
        ("search", " "): ["swarmcafe chat --project shop search"],
        ("read", "#general", "--replaces", "1"): ["--replaces"],
        ("dance",): ["read", "write", "react", "search"],
    }.items():
        said = either.refused(*words)
        assert all(reason in said for reason in reasons), said


def test_a_channel_that_is_gone_can_be_read(desk: Desk):
    old = desk.says(HUMAN, Place("product"), "A wish")
    desk.stop()
    config = desk.there.home.settings / "project.yaml"
    before = config.read_text()
    config.write_text(before + "channels: {}\n")
    assert "A wish" in desk("read", "#product") and "A wish" in desk("read", str(old))
    assert "#product isn't in the settings any more" in desk.refused("write", str(old), "Another")
    config.write_text(before)


def test_before_the_first_start(swarmcafe: Commands, project: Project):
    said = swarmcafe("chat", *SHOP)
    assert said.code == 1 and "there is no namespace default" in said.err and not swarmcafe.root.exists()
    swarmcafe.configure(project.address)
    assert "nothing new" in swarmcafe("chat", *SHOP).out
    assert "Nobody has written" in swarmcafe("chat", *SHOP, "read", "#general").out
    assert "Nothing" in swarmcafe("chat", *SHOP, "search", "cart").out
    for words in (("read", "1"), ("write", "1", "Hi"), ("react", "1", "👍"), ("write", "#1", "Hi")):
        said = swarmcafe("chat", *SHOP, *words)
        assert said.code == 1 and "there is no" in said.err
    said = swarmcafe("chat", *SHOP, "write", "#general", "Hello")
    assert TAKEN[False] in said.out and len(letters.read(swarmcafe.project().chat)) == 1
    assert not swarmcafe.project().database.exists()


def test_wrong_settings_are_refused(swarmcafe: Commands, project: Project):
    swarmcafe.configure(project.address, channels={"Dev": []})
    said = swarmcafe("chat", *SHOP)
    assert said.code == 1 and "'Dev' can't be the name of a channel" in said.err


def test_beside_serve(ready: Commands):
    """In a process of its own, which knows the team."""
    with ready.serving() as serving:
        read_until(serving, "is running")
        assert TAKEN[True] in ready("chat", *SHOP, "write", "#dev", "@quinn is it slow?").out
        end = time.monotonic() + 120
        while "woken up: Quinn" not in (said := ready("chat", *SHOP, "read", "#dev").out):
            assert time.monotonic() < end, said
            time.sleep(0.05)
        serving.send_signal(signal.SIGINT)
        assert serving.wait(60) == 0
    assert letters.read(ready.project().chat) == []


def test_its_help_says_how_long_it_is_there(swarmcafe: Commands, capsys: pytest.CaptureFixture[str]):
    with pytest.raises(SystemExit):
        swarmcafe("chat", "--help")
    said = capsys.readouterr().out
    assert "Until there is a website" in said
    for command in ("read", "write", "react", "search", "--replaces"):
        assert command in said
