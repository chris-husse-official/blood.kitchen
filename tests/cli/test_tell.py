"""`tell`: what you say to the product manager, while the swarm runs or not."""

import os
from pathlib import Path

import pytest

from swarm_cafe import inbox
from swarm_cafe.core.core import Core
from swarm_cafe.store.db import Store
from tests.repo.conftest import Project
from tests.support.commands import Commands, ctrl_c
from tests.support.world import World


@pytest.fixture
def ready(swarmcafe: Commands, project: Project) -> Commands:
    """Everything that `serve` needs."""
    project.save({"verify.sh": "true"}, "a whole suite")
    swarmcafe.configure(project.path)
    swarmcafe.home().save_sign_in("scripted", "right")
    return swarmcafe


def letters(swarmcafe: Commands) -> list[tuple[int | None, str]]:
    return [(letter.ticket, letter.text) for letter in inbox.read(swarmcafe.home().inbox)]


@pytest.mark.rule("R4.2-1")
def test_it_arrives_while_nothing_runs(ready: Commands):
    said = ready("tell", "I'd like a cart")
    assert (said.code, said.err) == (0, "") and "swarmcafe serve" in said.out
    assert letters(ready) == [(None, "I'd like a cart")]
    said = ready("serve", when={"It's epic": ctrl_c})
    assert said.code == 0, said.err
    assert letters(ready) == []
    said = ready("tickets")
    assert "I'd like a cart" in said.out and "backlog" in said.out


@pytest.mark.parametrize(
    "text",
    [
        "Zwei\nZeilen",
        'mit "Anführungszeichen"',
        "$HOME `ls`",
        "🙂",
        "-5 degrees",
        "- a list",
        "-hello there",
        "-nope",
        "--help me",
        "--namespace=shop is broken",
    ],
)
def test_the_text_arrives_unchanged(ready: Commands, text: str):
    assert ready("tell", text).code == 0
    assert letters(ready) == [(None, text)]
    assert ready("serve", when={"product manager": ctrl_c}).code == 0
    with Store.open(ready.home().database) as store, store.transaction() as con:
        assert [row[0] for row in con.execute("SELECT text FROM message WHERE sender = 'owner'")] == [text]


def test_its_options_are_not_the_text(ready: Commands):
    """They can also come after it, and after `--` everything is the text."""
    for given in (
        ("--namespace", "default", "-nope"),
        ("--namespace=default", "-nope"),
        ("-nope", "--namespace=default"),
    ):
        assert ready("tell", *given).code == 0
    assert ready("tell", "--", "--help").code == 0
    assert letters(ready) == [(None, "-nope")] * 3 + [(None, "--help")]
    said = ready("tell", "Hello", "--namespace")
    assert said.code == 1 and "--namespace: expected one argument" in said.err


def test_what_it_refuses(ready: Commands):
    world = World()
    epic = world.epic()
    one, two = (world.task(world.story(epic), "blocked", came_from="in_progress", asked="owner") for _ in range(2))
    with Store.open(ready.home().database) as store:
        Core(store, ready.clock)  # which knows the moves that there are
        world.save(store)
    before = ready.home().database.read_bytes()
    for given, reasons in {
        (): ["swarmcafe tell"],
        ("",): ["empty"],
        ("   ",): ["empty"],
        (str(epic),): ["text", "swarmcafe tell"],
        (str(epic), " "): ["empty"],
        ("999", "Yes"): ["no ticket 999", "swarmcafe tickets"],
        ("Make", "it", "blue"): ["quotes"],
        (str(epic), "Blue"): [f"{one}: How?", f"{two}: How?", f"swarmcafe tell {one}"],
    }.items():
        said = ready("tell", *given)
        assert said.code == 1 and said.out == "", given
        assert all(reason in said.err for reason in reasons), said.err
    assert letters(ready) == [] and ready.home().database.read_bytes() == before
    for given in ((str(one), "Blue"), ("Something else",)):
        assert ready("tell", *given).code == 0
    assert letters(ready) == [(one, "Blue"), (None, "Something else")]


def test_without_a_namespace_or_tickets(swarmcafe: Commands, project: Project):
    said = swarmcafe("tell", "Hello")
    assert said.code == 1 and "there is no namespace default" in said.err and not swarmcafe.root.exists()
    swarmcafe.configure(project.path)
    said = swarmcafe("tell", "1", "Hello")
    assert said.code == 1 and "no ticket 1" in said.err
    assert swarmcafe("tell", "Hello").code == 0 and letters(swarmcafe) == [(None, "Hello")]


def test_its_help_says_how_long_it_is_there(swarmcafe: Commands, capsys: pytest.CaptureFixture[str]):
    for command in ("tell", "tickets"):
        with pytest.raises(SystemExit):
            swarmcafe(command, "--help")
        assert "Until there is a chat" in capsys.readouterr().out


# ---- the letters ----------------------------------------------------------------------------------------------------


def test_letters_keep_their_order(tmp_path: Path):
    """Also when they're written at the same moment, or the machine's clock is put back."""
    texts = [f"Letter {number}" for number in range(20)]
    for number, text in enumerate(texts):
        inbox.put(tmp_path / "inbox", number or None, text, f"{99 - number}")
        for file in (tmp_path / "inbox").iterdir():
            os.utime(file, ns=(0, 0))
    there = inbox.read(tmp_path / "inbox")
    assert [letter.text for letter in there] == texts
    assert [(letter.id, letter.ticket) for letter in there[:2]] == [("99", None), ("98", 1)]
    there[0].file.unlink()
    assert len(inbox.read(tmp_path / "inbox")) == 19


def test_a_letter_that_isnt_finished_isnt_read(tmp_path: Path):
    assert inbox.read(tmp_path / "inbox") == []
    inbox.put(tmp_path / "inbox", None, "Hello", "1")
    (tmp_path / "inbox" / ".half-1").write_text('{"text": "He')
    assert [letter.text for letter in inbox.read(tmp_path / "inbox")] == ["Hello"]
