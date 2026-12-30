"""A remote that holds its answer back only holds up its own project, whatever that is doing: the others still merge."""

import os
import signal
import subprocess
import sys
import time
from collections.abc import Generator
from datetime import timedelta
from pathlib import Path

import pytest

from checks import stamp
from swarm_cafe.runner.swarm import Swarm
from tests.support.git_daemon import daemon, holding, is_waiting, serve
from tests.support.projects import Together, running, together
from tests.support.swarms import HAND_IN

BOTH = ("api", "shop")
BUILD = f"echo 1 > one\n{HAND_IN}"
FIRST, LAST = "the first look", "the first fetch"


@pytest.fixture
def there(tmp_path: Path) -> Generator[Together]:
    with together(tmp_path, *BOTH) as swarm:
        yield swarm


def its(there: Together, name: str = "shop") -> Path:
    """The repository as the server knows it."""
    return there.projects[name].path / ".git"


def before(there: Together, point: str, *, back: bool = False) -> int:
    """How many answers the shop gets until then. `back`: it's asked first whether it can come back."""
    if point == FIRST:
        return 0
    start = daemon().asked.count(str(its(there, "api")))  # which has only started, and is of the same kind
    return start - 1 + (2 if back else 0)


def the_other_one_merges(there: Together) -> None:
    """While the shop waits for an answer."""
    there.until(lambda: is_waiting(its(there)) and there.is_open("api"))
    api = there["api"]
    epic = api.epic(BUILD)
    there.until(lambda: api.state(epic) == "done")
    assert is_waiting(its(there)) and not there.is_open("shop")


def it_works(there: Together) -> None:
    there.until(lambda: there.is_open("shop"))
    assert there.states() == {"api": "ready", "shop": "ready"}
    shop = there["shop"]
    epic = shop.epic(BUILD)
    there.until(lambda: shop.state(epic) == "done")


def archived(there: Together) -> None:
    there.outer.archive("shop")
    there.until_settled("shop")
    assert there.states()["shop"] == "archived"


def still_reached(there: Together) -> list[str]:
    """What is asked about the shop by some Git on this machine."""
    address = there.projects["shop"].address.encode()
    found: list[str] = []
    for file in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            command = file.read_bytes()
        except OSError:
            continue
        if address in command:
            found.append(command.replace(b"\0", b" ").decode(errors="replace"))
    return found


# ---- before a loop begins -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("point", [FIRST, LAST])
def test_at_the_start(tmp_path: Path, point: str):
    there = Together(tmp_path)
    there.add("api")
    with running(there):
        answers = before(there, point)
        there.close()
        there.add("shop")
        there.says.clear()
        with holding(its(there), answers):
            there.open(settled=False)
            the_other_one_merges(there)
            assert "The swarm default is running." not in there.says
        it_works(there)
        assert there.says.count("The swarm default is running.") == 1
        assert there.told() == []


@pytest.mark.parametrize("point", [FIRST, LAST])
def test_one_that_is_tried_again(tmp_path: Path, point: str):
    there = Together(tmp_path)
    there.add("api")
    with running(there):
        answers = before(there, point)
        there.close()
        shop = there.add("shop", main_branch="next")
        there.open()
        assert there.states() == {"api": "ready", "shop": "wrong"}
        shop.git("branch", "next")
        with holding(its(there), answers):
            there.clock.ahead += timedelta(minutes=6)
            the_other_one_merges(there)
            assert there.states()["shop"] == "wrong"
        there.until(lambda: there.is_open("shop"))
        assert there.states() == {"api": "ready", "shop": "ready"} and len(there.told()) == 1


@pytest.mark.parametrize("point", [FIRST, LAST])
def test_one_that_is_unarchived(tmp_path: Path, point: str):
    there = Together(tmp_path)
    there.add("api")
    with running(there):
        answers = before(there, point, back=True)
        there.close()
        there.add("shop")
        there.open()
        archived(there)
        with holding(its(there), answers):
            assert there.outer.unarchive("shop") is None
            the_other_one_merges(there)
            assert there.states()["shop"] == ("archived" if point == FIRST else "ready")
            if point == FIRST:
                assert there.outer.unarchive("shop") is None  # to say it twice changes nothing
        it_works(there)
        assert there.told() == []


def test_archived_again_while_its_remote_is_asked(there: Together):
    archived(there)
    with holding(its(there)):
        there.outer.unarchive("shop")
        the_other_one_merges(there)
        there.outer.archive("shop")
        there.until_settled("shop")  # nobody waits for that answer any more
        assert still_reached(there) == []
    there.restart()
    there.until_settled("shop")
    assert there.states()["shop"] == "archived" and there.told() == [] and there.machine("shop").built == []


def test_deleted_while_its_remote_is_asked(there: Together):
    archived(there)
    with holding(its(there)):
        there.outer.unarchive("shop")
        the_other_one_merges(there)
        there.outer.delete("shop", "shop")
        there.until(lambda: "shop" not in there.states())
    assert not there.home.project("shop").folder.exists() and len(there.told()) == 1


# ---- the swarm ends meanwhile ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("point", [FIRST, LAST])
def test_stopped_while_it_is_unarchived(tmp_path: Path, point: str):
    there = Together(tmp_path)
    there.add("api")
    with running(there):
        answers = before(there, point, back=True)
        there.close()
        there.add("shop")
        there.open()
        archived(there)
        with holding(its(there), answers):
            there.outer.unarchive("shop")
            there.until(lambda: is_waiting(its(there)))
            begun = time.monotonic()
            there.close()
            assert time.monotonic() - begun < 8 and still_reached(there) == []
        there.open(settled=False)
        it_works(there)  # it goes on by itself
        assert there.told() == []


@pytest.mark.parametrize("what", ["start", "unarchive"])
def test_killed_while_its_remote_is_asked(there: Together, what: str):
    if what == "unarchive":
        archived(there)
    there.close()
    code = f"from tests.projects.test_slow import die; die({str(there.root)!r}, {what!r})"
    with holding(its(there)):
        with subprocess.Popen([sys.executable, "-c", code], cwd=stamp.ROOT) as process:
            try:
                end = time.monotonic() + 120
                while not is_waiting(its(there)):
                    assert process.poll() is None and time.monotonic() < end
                    time.sleep(0.02)
            finally:
                process.send_signal(signal.SIGKILL)
        there.open(settled=False)
        the_other_one_merges(there)
        assert there.states()["shop"] == ("archived" if what == "unarchive" else "ready")
    it_works(there)
    assert there.told() == []


def die(root: str, what: str) -> None:
    """Runs until it's killed."""
    there = Together(Path(root))
    there.open(settled=False)
    if what == "unarchive":
        there.settle()
        there.outer.unarchive("shop")
    there.until(lambda: os.getppid() == 1)


# ---- a loop that ends -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["delete", "unarchive", "error"])
def test_a_merge_that_waits_when_its_loop_has_to_end(there: Together, monkeypatch: pytest.MonkeyPatch, how: str):
    shop, api = there["shop"], there["api"]
    epic, held = shop.epic(BUILD), holding(its(there))
    begun: list[str] = []

    def reached(self: Swarm, point: str) -> None:
        if self is shop.swarm and point == "merge begins" and not begun:
            held.__enter__()
            begun.append(point)

    monkeypatch.setattr(Swarm, "reached", reached)
    try:
        there.until(lambda: is_waiting(its(there)))
        if how == "error":
            tick = Swarm.tick

            def broken(self: Swarm) -> bool:
                if self is shop.swarm:
                    raise RuntimeError("broken")
                return tick(self)

            monkeypatch.setattr(Swarm, "tick", broken)
        else:
            there.outer.archive("shop")
            there.tick()
            if how == "delete":
                there.outer.delete("shop", "shop")
            else:
                there.outer.unarchive("shop")
        other = api.epic(BUILD)
        there.until(lambda: api.state(other) == "done")
        assert is_waiting(its(there)) and there.is_open("shop")
    finally:
        if begun:
            held.__exit__(None, None, None)
    match how:
        case "delete":
            there.until(lambda: "shop" not in there.states())
            assert not there.home.project("shop").folder.exists()
        case "error":
            there.until_settled("shop")
            assert there.states()["shop"] == "wrong" and len(there.told()) == 1
        case _:
            there.until(lambda: there.is_open("shop") and there["shop"].swarm is not shop.swarm)
            shop = there["shop"]
            there.until(lambda: shop.state(epic) == "done")
            assert there.states()["shop"] == "ready" and there.told() == []


def test_the_backup_of_the_settings(there: Together):
    backup = there.root / "backup.git"
    subprocess.run(["git", "init", "--quiet", "--bare", "--initial-branch=main", str(backup)], check=True)
    there.home.shared.write_text(f"{there.home.shared.read_text()}\nbackup: {serve(backup)}\n")
    with holding(backup):
        there.restart()
        there.until(lambda: is_waiting(backup))
        api = there["api"]
        epic = api.epic(BUILD)
        there.until(lambda: api.state(epic) == "done")
        assert is_waiting(backup)
    assert there.told() == []
