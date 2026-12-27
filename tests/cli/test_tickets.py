"""`tickets`: where every epic is, and all that was said about one ticket."""

from pathlib import Path

import pytest

from swarm_cafe.chat.chat import Place, Post
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import CiResult, FolderSeen, Note, Review, TakeWork
from swarm_cafe.store.db import Store, StoreInUse, take_lock
from tests.repo.conftest import Project
from tests.support.commands import Commands, ctrl_c, read_until
from tests.support.gates import Clock
from tests.support.world import MAIN, PM, SHA, World


def test_it_lists_open_epics_and_what_they_wait_for(ready: Commands):
    world = World()
    release, building, _done = world.epic("release"), world.epic(), world.epic("done")
    story = world.story(building)
    world.task(story, "done")
    world.task(story, "done")
    asks = world.task(story, "blocked", came_from="in_progress", asked="owner")
    with Store.open(ready.home().database) as store:
        core = Core(store, Clock())
        world.save(store)
        with store.transaction() as con:
            con.execute("UPDATE ticket SET waits_for = 'an answer from the owner: How?' WHERE id = ?", (asks,))
        core.hand_in(FolderSeen(id="folder", files=("notes.txt",)))
    said = ready("tickets")
    assert (said.code, said.err) == (0, "")
    first, second, told = said.out.split("\n\n")[:3]
    assert first.startswith(f"{release}: ") and "release" in first and "notes.txt" in first
    assert second.startswith(f"{building}: ") and "in progress" in second and "2 of 3 tasks merged" in second
    assert f"task {asks} waits for an answer from the owner: How?" in second
    assert "is merged into main" in told and "How?" in told and "notes.txt" in told
    assert len(said.out.split("\n\n")) == 3


def test_work_that_is_going_on_says_who_does_it(ready: Commands):
    """Also of a merge that stopped half way: there it's the folder that everything waits for."""
    world = World()
    epic, other = world.epic("release"), world.epic("product_review")
    with Store.open(ready.home().database) as store:
        core = Core(store, Clock())
        world.save(store)
        for ticket, role, name in ((epic, "swarm", "swarm"), (other, PM, "Pam")):
            core.hand_in(TakeWork(id=f"take-{ticket}", ticket=ticket, role=role, employee=name))
    first, second = ready("tickets").out.split("\n\n")[:2]
    assert "the swarm works on it" in first and "Pam works on it" in second
    with Store.open(ready.home().database) as store:
        Core(store, Clock()).hand_in(FolderSeen(id="folder", files=("notes.txt",)))
    first, second = ready("tickets").out.split("\n\n")[:2]
    assert "uncommitted changes in the project's folder: notes.txt" in first and "notes.txt" not in second


def test_one_ticket_with_everything_said_about_it(ready: Commands):
    world = World()
    epic = world.epic("product_review")
    story = world.story(epic, "product_review")
    world.task(story, "done")
    with Store.open(ready.home().database) as store:
        core = Core(store, Clock())
        world.save(store)
        shown = core.shown(epic)
        assert shown is not None
        core.hand_in(Note(id="note", ticket=epic, role=PM, employee="Pam", text="The shop closes at 8"))
        core.chat.hand_in(Post("one", HUMAN, Place(ticket=epic), "Zwei\nZeilen"))
        core.chat.hand_in(Post("two", HUMAN, Place(ticket=story), "On the story"))
        core.chat.hand_in(Post("three", HUMAN, Place(ticket=epic), "Danke"))
        core.hand_in(Review(id="review", ticket=epic, role=PM, sha=shown.commit or SHA, text="It does what it says"))
        core.run_until_quiet()
    said = ready("tickets", str(epic))
    assert said.code == 0
    for part in (shown.title, shown.text, f"- {story}: ", "It does what it says", "The shop closes at 8"):
        assert part in said.out
    # it ends with what was written on it, and on no other ticket
    _, talk = said.out.split(f"\n\nTicket {epic}, {shown.title}:\n")
    first, second = talk.split(" You:\n")[1:]
    assert first.startswith("    Zwei\n    Zeilen\n") and second == "    Danke\n" and "On the story" not in said.out
    assert "\nTicket " not in ready("tickets", str(story + 1)).out
    wrong = ready("tickets", "999")
    assert wrong.code == 1 and "there is no ticket 999" in wrong.err
    wrong = ready("tickets", "carts")
    assert wrong.code == 1 and "number" in wrong.err


@pytest.mark.rule("R7.3-2")
def test_an_epic_lists_what_ci_fixed(ready: Commands):
    world = World()
    epic, fixes = world.epic("ci", turn=True), ("An import was missing", "A name was misspelled")
    with Store.open(ready.home().database) as store:
        core = Core(store, Clock())
        world.save(store)
        for number, fix in enumerate(fixes):
            given = CiResult(id=f"ci-{number}", ticket=epic, ok=True, sha=SHA, base=MAIN, small_fixes=(fix,))
            core.hand_in(given)
    said = ready("tickets", str(epic)).out
    assert "## What CI fixed\n\n- An import was missing\n- A name was misspelled" in said


def test_nothing_is_there_yet(swarmcafe: Commands, project: Project):
    said = swarmcafe("tickets")
    assert said.code == 1 and "there is no namespace default" in said.err
    swarmcafe.configure(project.path)
    said = swarmcafe("tickets")
    assert said.code == 0 and "no tickets yet" in said.out and 'swarmcafe chat write "#product"' in said.out
    assert not swarmcafe.home().database.exists()
    with Store.open(swarmcafe.home().database):
        pass
    said = swarmcafe("tickets")
    assert said.code == 0 and "There is no open epic" in said.out


def test_a_first_wish_goes_where_you_can_write(swarmcafe: Commands, project: Project):
    swarmcafe.configure(project.path, channels={"dev": []})
    said = swarmcafe("tickets").out
    assert 'swarmcafe chat write "#general"' in said and "#product" not in said
    swarmcafe.home().config.write_text("channels: 7\n")  # nobody knows which channels there are
    assert 'swarmcafe chat write "#product"' in swarmcafe("tickets").out


def test_it_only_reads_and_works_while_serve_runs(ready: Commands):
    home = ready.home()
    with ready.serving() as serving:
        read_until(serving, "is running")
        assert ready("chat", "write", "#product", "I'd like a cart").code == 0
        read_until(serving, "for you: epic 1, I'd like a cart,")
        lock = Path(f"{home.database}.lock").read_text()
        with pytest.raises(StoreInUse):
            take_lock(home.database, "somebody else")
        said = ready("tickets")
        assert said.code == 0 and "I'd like a cart" in said.out
        assert Path(f"{home.database}.lock").read_text() == lock
    before = home.database.read_bytes()
    assert ready("tickets").code == 0 and ready("tickets", "1").code == 0
    assert home.database.read_bytes() == before
    assert ready("serve", when={"is running": ctrl_c}).code == 0


@pytest.mark.rule("R4.2-1")
def test_a_wish_that_was_written_while_nothing_ran_is_there(ready: Commands):
    assert ready("chat", "write", "#product", "I'd like a cart").code == 0
    said = ready("serve", when={"for you: epic 1, ": ctrl_c})
    assert said.code == 0, said.err
    said = ready("tickets")
    assert "I'd like a cart" in said.out and "backlog" in said.out and 'swarmcafe chat write "#1"' in said.out


def test_its_help_says_how_long_it_is_there(swarmcafe: Commands, capsys: pytest.CaptureFixture[str]):
    with pytest.raises(SystemExit):
        swarmcafe("tickets", "--help")
    assert "Until there is a website" in capsys.readouterr().out
