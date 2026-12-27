"""What the commands do with a database of another version."""

import os
import signal
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest

from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import WriteEpic
from swarm_cafe.store.db import Store, in_use
from swarm_cafe.store.versions import CHAIN
from tests.support.chains import after_ours, chain_of
from tests.support.commands import Commands, ctrl_c


@pytest.fixture
def ready(ready: Commands, tmp_path: Path) -> Commands:
    """swarm.cafe was updated: its version is 3, and the database still has version 1."""
    ours = chain_of(tmp_path / "ours", CHAIN.snapshot(1))
    with Store.open(ready.home().database, chain=ours) as store:
        Core(store, ready.clock).hand_in(WriteEpic(id="wish", title="A shop", text="With carts"))
    ready.chain = after_ours(tmp_path / "chain")
    return ready


def version(there: Commands) -> int:
    with closing(sqlite3.connect(there.home().database)) as con:
        return con.execute("PRAGMA user_version").fetchone()[0]


def give_version(there: Commands, number: int) -> None:
    with closing(sqlite3.connect(there.home().database)) as con:
        con.execute(f"PRAGMA user_version = {number}")


@pytest.mark.rule("R11.1-1")
def test_serve_migrates_and_says_so(ready: Commands):
    title = "SELECT title FROM version"
    said = ready("serve", when={"is running": ctrl_c})
    assert (said.code, said.err) == (0, "")
    [copy] = ready.home().copies.iterdir()
    told = (
        f"The database was brought from version 1 to 3. The copy from before is {copy}. It's kept until you remove it."
    )
    assert told in said.out.splitlines()
    assert version(ready) == 3
    with closing(sqlite3.connect(copy)) as before, closing(sqlite3.connect(ready.home().database)) as after:
        assert before.execute(title).fetchall() == after.execute(title).fetchall() != []
        # the definition of the search index has changed, so it was filled again
        assert after.execute("SELECT count(*) FROM chat_search").fetchone() == (1,)
    assert ready("tickets").code == 0
    assert ready("chat", "write", "#product", "I'd like a cart").code == 0
    again = ready("serve", when={"for you: epic 2, I'd like a cart": ctrl_c})  # it works with what it migrated
    assert again.code == 0 and "The database was" not in again.out
    assert list(ready.home().copies.iterdir()) == [copy]


def wrong_settings(there: Commands) -> None:
    there.configure(Path("/nowhere"), limits={"coders": 0})


def no_docker(there: Commands) -> None:
    there.machine().wrong = ["Docker: it isn't running. Start Docker"]


def no_sign_in(there: Commands) -> None:
    (there.home().folder / "sign-ins.json").unlink()


def no_image(there: Commands) -> None:
    there.machine().unbuildable = "no such package: jsut"


@pytest.mark.rule("R1.2-3")
@pytest.mark.parametrize("breaks", [wrong_settings, no_docker, no_sign_in, no_image])
def test_nothing_is_migrated_while_something_is_wrong(ready: Commands, breaks: Callable[[Commands], None]):
    breaks(ready)
    assert ready("serve").code == 1
    assert version(ready) == 1 and not ready.home().copies.exists()
    assert not in_use(ready.home().database)


@pytest.mark.parametrize("command", [["tickets"], ["tickets", "1"], ["chat"], ["chat", "write", "#dev", "Hello"]])
def test_tickets_and_chat_say_to_start_the_swarm_first(ready: Commands, command: list[str]):
    before = ready.home().database.read_bytes()
    said = ready(*command)
    assert said.code == 1 and "Run `swarmcafe serve` first" in said.err
    assert ready.home().database.read_bytes() == before
    assert not ready.home().copies.exists() and not ready.home().chat.exists()


@pytest.mark.parametrize("command", ["serve", "tickets", "chat"])
def test_a_newer_database_says_to_update(ready: Commands, command: str):
    give_version(ready, 7)
    ready.machine().wrong = ["Docker: it isn't running. Start Docker"] if command == "serve" else []
    said = ready(command)
    assert said.code == 1 and "newer version of swarm.cafe. Update swarm.cafe" in said.err
    assert "Docker" not in said.err  # nothing else is looked at
    ready.machine().wrong = []


@pytest.mark.parametrize("command", ["serve", "tickets"])
def test_a_withdrawn_version_says_which_copy_to_put_back(ready: Commands, command: str):
    database = ready.home().database
    assert ready("serve", when={"is running": ctrl_c}).code == 0
    [copy] = ready.home().copies.iterdir()
    for file in ready.chain.folder.glob("0003.*"):  # it was wrong, and version 4 is there instead
        file.rename(file.with_name(file.name.replace("0003", "0004")))
    said = ready(command)
    assert said.code == 1 and "withdrawn" in said.err
    for part in (copy, f"{database}-wal", f"{database}-shm"):
        assert str(part) in said.err
    copy.unlink()
    said = ready(command)
    assert said.code == 1 and str(ready.home().copies) in said.err and "swarmcafe remove" in said.err


def test_a_failed_migration_says_what_and_where_the_copy_is(ready: Commands):
    script = ready.chain.folder / "0003.run.sql"
    right = script.read_text()
    script.write_text(right + "INSERT INTO nowhere VALUES (1);\n")
    said = ready("serve")
    [copy] = ready.home().copies.iterdir()
    assert said.code == 1 and "is running" not in said.out
    assert "no such table: nowhere" in said.err and "Nothing in it has changed" in said.err and str(copy) in said.err
    assert version(ready) == 1 and not in_use(ready.home().database)
    script.write_text(right)
    assert ready("serve", when={"is running": ctrl_c}).code == 0
    assert version(ready) == 3 and list(ready.home().copies.iterdir()) == [copy]


def test_without_a_copy_nothing_is_migrated(ready: Commands):
    ready.home().copies.touch()  # so there can't be a folder
    said = ready("serve")
    assert said.code == 1 and "couldn't be copied" in said.err and "room" in said.err
    assert version(ready) == 1 and not in_use(ready.home().database)


def test_ctrl_c_during_the_migration_changes_nothing(ready: Commands, monkeypatch: pytest.MonkeyPatch):
    def refill(con: sqlite3.Connection) -> None:
        os.kill(os.getpid(), signal.SIGINT)
        con.execute("SELECT 1")

    with monkeypatch.context() as patched:
        patched.setattr("swarm_cafe.chat.search.refill", refill)
        said = ready("serve")
    assert said.code == 0 and "is running" not in said.out
    assert version(ready) == 1 and not in_use(ready.home().database)


@pytest.mark.parametrize("command", ["serve", "tickets"])
def test_a_damaged_database_says_how_to_put_a_copy_back(ready: Commands, command: str):
    database = ready.home().database
    database.write_bytes(b"no database at all" * 1000)
    said = ready(command)
    assert said.code == 1 and "ut back a copy that works" in said.err
    assert f"{database}-wal" in said.err and f"{database}-shm" in said.err


def test_remove_names_the_copies(ready: Commands):
    assert ready("serve", when={"is running": ctrl_c}).code == 0
    assert ready.home().copies.exists()
    said = ready("remove")
    assert said.code == 0 and "the copies of its database" in said.out
    assert not ready.home().folder.exists()
