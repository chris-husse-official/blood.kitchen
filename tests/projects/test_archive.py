"""Archiving a project, taking it back, and deleting it for good."""

import fcntl
import json
import os
import signal
import subprocess
import sys
import threading
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

from checks import stamp
from swarm_cafe.projects.adding import CanNot
from swarm_cafe.projects.store import Refusal
from swarm_cafe.runner.halting import PAUSED
from swarm_cafe.runner.swarm import Swarm
from swarm_cafe.store.db import reading
from tests.support.projects import Together, together
from tests.support.recorded import unpack
from tests.support.swarms import HAND_IN, HOLD, configure, does

BOTH = ("api", "shop")
BUILD = f"echo 1 > one\n{HAND_IN}"
HELD = f"echo half > half\n{HOLD}\n{HAND_IN}"


@pytest.fixture
def there(tmp_path: Path) -> Generator[Together]:
    with together(tmp_path, *BOTH) as swarm:
        yield swarm


def rows(there: Together, query: str, *values: Any) -> list[tuple[Any, ...]]:
    """From the database of the shop, also when its loop doesn't run."""
    with reading(there.home.project("shop").database) as con:
        return [tuple(row) for row in con.execute(query, values)]


def files(folder: Path) -> list[str]:
    return sorted(str(file.relative_to(folder)) for file in folder.rglob("*") if ".git" not in file.parts)


def named(folder: Path) -> list[Path]:
    """The files that have the name of the shop in them."""
    return [file for file in folder.rglob("*") if file.is_file() and b"shop" in file.read_bytes()]


def history(there: Together, *of: str) -> str:
    command = ["git", "log", "--format=%s", "-p", "--", *of]
    return subprocess.run(command, cwd=there.home.settings, capture_output=True, text=True, check=True).stdout


def archived(there: Together) -> None:
    there.outer.archive("shop")
    there.until_settled("shop")
    assert there.states()["shop"] == "archived"


def deleted(there: Together) -> None:
    there.outer.delete("shop", "shop")
    there.until(lambda: "shop" not in there.states())


# ---- archiving ------------------------------------------------------------------------------------------------------


def test_a_merge_is_finished_first(there: Together, monkeypatch: pytest.MonkeyPatch):
    shop = there["shop"]
    epic, begins, goes_on = shop.epic(BUILD), threading.Event(), threading.Event()

    def reached(self: Swarm, point: str) -> None:
        if self is shop.swarm and point == "merge begins":
            begins.set()
            assert goes_on.wait(60)

    monkeypatch.setattr(Swarm, "reached", reached)
    try:
        there.until(begins.is_set)
        other = shop.epic(HELD)
        shop.until_held()
        there.outer.archive("shop")
        (task,) = shop.tasks(other)
        there.until(lambda: shop.ends(task) == ["interrupted"])
        assert there.is_open("shop") and shop.state(epic) == "release"
        assert there.states() == {"api": "ready", "shop": "archived"}
        later = shop.epic(BUILD)
        for _ in range(5):
            there.tick()
        (waiting,) = shop.tasks(later)
        assert shop.ends(waiting) == []  # nothing new starts meanwhile
    finally:
        goes_on.set()
    there.until_settled("shop")
    assert rows(there, "SELECT state FROM ticket WHERE id = ?", epic) == [("done",)]
    assert "one" in there.projects["shop"].git("ls-tree", "--name-only", "main").split()


def killed_in_a_merge(there: Together, point: str, then: str) -> int:
    """The swarm gets SIGKILL there, once you've archived the shop, or also deleted it. Gives back the epic."""
    epic = there["shop"].epic(BUILD)
    there.close()
    code = f"from tests.projects.test_archive import die_merging; die_merging({str(there.root)!r}, {point!r}, {then!r})"
    done = subprocess.run([sys.executable, "-c", code], cwd=stamp.ROOT, capture_output=True, text=True, timeout=120)
    assert done.returncode == -signal.SIGKILL, done.stdout + done.stderr
    return epic


def die_merging(root: str, point: str, then: str) -> None:
    begun, wanted = threading.Event(), point

    def reached(self: Swarm, point: str) -> None:
        if point == wanted:
            begun.set()
            threading.Event().wait()

    def killed(self: Swarm | None = None) -> None:
        os.kill(os.getpid(), signal.SIGKILL)

    Swarm.reached = reached
    there = Together(Path(root))
    there.open()
    there.until(begun.is_set)
    there.outer.archive("shop")
    for _ in range(3):
        there.tick()
    assert there.is_open("shop")
    if then == "delete":
        Swarm.stop = killed  # its state is saved then, and nothing else is done
        there.outer.delete("shop", "shop")
    killed()


def on_main(there: Together) -> list[str]:
    return there.projects["shop"].git("ls-tree", "--name-only", "main").split()


@pytest.mark.parametrize("point", ["merge begins", "main has it"])
def test_the_next_start_finishes_a_merge_that_was_killed(there: Together, point: str):
    epic = killed_in_a_merge(there, point, "archive")
    assert ("one" in on_main(there)) == (point == "main has it")
    there.open()
    later = there["shop"].epic(BUILD)
    assert there.states() == {"api": "ready", "shop": "archived"}
    there.until_settled("shop")
    assert rows(there, "SELECT state FROM ticket WHERE id = ?", epic) == [("done",)]
    assert rows(there, "SELECT count(*) FROM run WHERE ticket > ?", later) == [(0,)]  # nothing else started
    assert "one" in on_main(there) and there.states() == {"api": "ready", "shop": "archived"}
    assert there.machine("shop").built == [] and not there.home.project("shop").caches.exists()
    main = there.projects["shop"].git("rev-parse", "main")
    there.restart()
    assert not there.is_open("shop")  # only that merge needed it
    assert there.projects["shop"].git("rev-parse", "main") == main


def test_a_killed_merge_waits_for_its_remote(there: Together):
    """Meanwhile the others go on, and the project stays archived."""
    epic = killed_in_a_merge(there, "main has it", "archive")
    project = there.projects["shop"]
    away = project.path.with_name("away")
    project.path.rename(away)
    there.open()
    api = there["api"]
    other = api.epic(BUILD)
    there.until(lambda: api.state(other) == "done")
    assert there.states() == {"api": "ready", "shop": "archived"}
    assert rows(there, "SELECT state FROM ticket WHERE id = ?", epic) != [("done",)]
    away.rename(project.path)
    there.restart()
    there.until_settled("shop")
    assert rows(there, "SELECT state FROM ticket WHERE id = ?", epic) == [("done",)]


@pytest.mark.parametrize("point", ["merge begins", "main has it"])
def test_deleting_leaves_a_killed_merge_as_it_is(there: Together, point: str):
    """The remote has all of the epic or nothing, and nobody touches it any more."""
    killed_in_a_merge(there, point, "delete")
    refs = there.projects["shop"].git("for-each-ref")
    there.open()
    assert not there.is_open("shop")
    there.until(lambda: "shop" not in there.states())
    assert not there.home.project("shop").folder.exists() and len(there.told()) == 1
    assert there.projects["shop"].git("for-each-ref") == refs
    assert ("one" in on_main(there)) == (point == "main has it")


def test_everything_else_halts_and_goes_on_after_unarchiving(there: Together):
    shop = there["shop"]
    epic = shop.epic(HELD)
    shop.until_held()
    (task,) = shop.tasks(epic)
    archived(there)
    assert there.machine("shop").left() == [] and there.machine("shop").there == {}
    ((how, file),) = rows(there, "SELECT how, file FROM run WHERE ticket = ?", task)
    ended = json.loads(Path(file).read_text().splitlines()[-1])
    assert how == ended["how"] == "interrupted" and ended["why"] == "the project was archived"
    there.restart()
    there.tick()
    assert there.states() == {"api": "ready", "shop": "archived"} and not there.is_open("shop")

    assert there.outer.unarchive("shop") is None
    there.until(lambda: there.is_open("shop"))
    assert there.states() == {"api": "ready", "shop": "ready"} and there.told() == []
    shop = there["shop"]
    assert list(shop.home.worktrees.rglob("half")) and shop.results(task, "failure") == []
    (shop.home.caches / "scripted").mkdir(parents=True, exist_ok=True)  # the caches are new
    shop.let_go()
    there.until(lambda: shop.state(epic) == "done")
    assert "half" in there.projects["shop"].git("ls-tree", "--name-only", "main").split()


@pytest.mark.rule("R11.2-2")
def test_an_unarchived_project_continues_its_sessions(there: Together):
    """As those that were halted for another reason. Its agent knows what it did before."""
    shop = there["shop"]
    epic = shop.epic(HELD)
    shop.until_held()
    (task,) = shop.tasks(epic)
    shop.you("#general", f"@ada\n{does(f'swarm message {{here}} One\n{HOLD}\nswarm message {{here}} Two')}")
    there.until(lambda: ("Ada", "One") in shop.said("#general"))
    archived(there)
    there.restart()
    assert there.outer.unarchive("shop") is None
    there.until(lambda: there.is_open("shop"))
    shop = there["shop"]
    (shop.home.caches / "scripted").mkdir(parents=True, exist_ok=True)  # the caches are new
    shop.let_go()
    there.until(lambda: shop.state(epic) == "done" and ("Ada", "Two") in shop.said("#general"))
    assert shop.ends(task) == ["interrupted", "handed_in"] and shop.heard(task).count("$ echo half") == 1
    first, second = shop.requests(task)
    assert f"# Task {task}:" in first and second.startswith(f"{PAUSED}, since the project was archived.")
    assert [text for who, text in shop.said("#general") if who == "Ada"] == ["One", "Two"]
    assert not list(shop.home.halted.iterdir())


def test_the_others_do_not_wait_for_one_that_is_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """It waited for the only coder, and what is left of it takes long. It has no turn any more."""
    goes_on, close = threading.Event(), Swarm.close
    with together(tmp_path, *BOTH, limits={"coders": 1}) as there:
        api, shop = there["api"], there["shop"]
        first = api.epic(HELD)
        api.until_held()
        shop.epic(BUILD)
        for _ in range(5):
            there.tick()

        def closes(self: Swarm) -> None:
            if self is shop.swarm:
                assert goes_on.wait(60)
            close(self)

        monkeypatch.setattr(Swarm, "close", closes)
        there.outer.archive("shop")
        try:
            second = api.epic(BUILD)
            api.let_go()
            there.until(lambda: api.state(first) == api.state(second) == "done", seconds=30)
            assert there.is_open("shop")
        finally:
            goes_on.set()
        there.until_settled("shop")


def test_still_readable(there: Together):
    shop = there["shop"]
    shop.you("#general", "Velvet is nice")
    there.until(lambda: shop.said("#general"))
    archived(there)
    assert ("Velvet is nice",) in rows(there, "SELECT text FROM chat_message")
    shown = there.shown("shop")
    assert shown.state == "archived" and [one.name for one in shown.repositories] == ["shop"]
    there.restart()
    assert ("Velvet is nice",) in rows(there, "SELECT text FROM chat_message")


def test_an_archived_database_gets_the_tables_of_this_version(there: Together):
    """Otherwise no command of this version could read it any more."""
    archived(there)
    there.close()
    database = there.home.project("shop").database
    database.unlink()
    unpack("0001/all-done", database)
    there.open()
    assert there.told() == [] and there.states()["shop"] == "archived"
    assert ("done",) in rows(there, "SELECT state FROM ticket WHERE level = 'epic'")
    assert len(list(there.home.project("shop").copies.iterdir())) == 1


def test_containers_images_and_caches_go(there: Together):
    shop, api = there["shop"], there["api"]
    epics = shop.epic(BUILD), api.epic(BUILD)
    there.until(lambda: shop.state(epics[0]) == "done" and api.state(epics[1]) == "done")
    home, machine = shop.home, there.machine("shop")
    assert machine.there and machine.built and home.caches.exists() and home.ci_caches.exists()
    archived(there)
    assert machine.there == {} and machine.built == []
    assert not home.caches.exists() and not home.ci_caches.exists()
    assert home.database.exists() and home.repo.exists() and list(home.runs.iterdir())
    assert there.machine("api").built and api.home.caches.exists()


def test_the_remote_is_checked_again(there: Together):
    archived(there)
    project = there.projects["shop"]
    away = project.path.with_name("away")
    project.path.rename(away)
    assert there.outer.unarchive("shop") is None  # that is only known once somebody has asked there
    there.until(there.told)
    there.until_settled("shop")
    (told,) = there.told()
    assert told.startswith("The project shop stays archived") and project.address in told and "Unarchive it" in told
    assert there.states()["shop"] == "archived" and project.address in (there.shown("shop").why or "")
    there.restart()
    there.until_settled("shop")
    assert there.told() == [told] and there.states()["shop"] == "archived"
    away.rename(project.path)
    assert there.outer.unarchive("shop") is None
    there.until(lambda: there.is_open("shop"))
    assert there.told() == [told] and there.shown("shop").why is None


def test_what_can_be_said_at_once_about_unarchiving(there: Together):
    """Its code is another project's by now, for which nobody has to be asked."""
    archived(there)
    file = there.home.project("shop").settings / "project.yaml"
    file.write_text(file.read_text().replace(there.projects["shop"].address, there.projects["api"].address))
    refused = there.outer.unarchive("shop")
    assert isinstance(refused, CanNot) and refused.why == "it's there already as api"
    assert there.states()["shop"] == "archived" and there.told() == []


def test_archived_again_before_it_was_ready(there: Together):
    archived(there)
    assert there.outer.unarchive("shop") is None
    there.outer.archive("shop")
    there.until_settled("shop")
    assert there.states()["shop"] == "archived" and there.machine("shop").built == []


def test_only_what_can_be_is_archived_and_taken_back(there: Together):
    with pytest.raises(Refusal, match="there is no project nobody"):
        there.outer.archive("nobody")
    with pytest.raises(Refusal, match="shop isn't archived"):
        there.outer.unarchive("shop")
    archived(there)
    there.outer.archive("shop")  # it's no mistake to say it twice
    assert there.states()["shop"] == "archived"


# ---- deleting -------------------------------------------------------------------------------------------------------


def test_only_an_archived_one_is_deleted(there: Together):
    before = files(there.home.project("shop").folder)
    with pytest.raises(Refusal, match="Only an archived project can be deleted"):
        there.outer.delete("shop", "shop")
    assert there.states()["shop"] == "ready" and there.is_open("shop")
    assert set(before) <= set(files(there.home.project("shop").folder))


@pytest.mark.parametrize("typed", ["", "Shop", "shop ", "api", "y"])
def test_the_name_has_to_be_typed(there: Together, typed: str):
    archived(there)
    before = files(there.home.folder)
    with pytest.raises(Refusal, match="Type its name, shop"):
        there.outer.delete("shop", typed)
    assert there.states()["shop"] == "archived" and files(there.home.folder) == before


def test_nothing_is_left(there: Together):
    shop, project = there["shop"], there.projects["shop"]
    done = shop.epic(BUILD)
    there.until(lambda: shop.state(done) == "done")
    holders = there.home.holders
    assert {file.parent.name for file in named(holders)} == {"check", "verify"}
    (holders / "check" / ".1.new").write_text(f"{there.home.namespace}, shop, task 2")  # killed while it was written
    shop.epic(HELD)
    shop.until_held()
    home = shop.home
    home.copies.mkdir()
    (home.copies / "2026-01-05-093000-version-1.db").write_text("a copy")
    for name in ("runs", "gates"):  # as a namespace from before has them
        (there.home.folder / name).symlink_to(Path("projects", "shop", name))
    aside = there.root / "aside"
    aside.mkdir()
    (aside / "mine").write_text("mine")
    (home.worktrees / "a link").symlink_to(aside)
    archived(there)
    branches = project.git("for-each-ref")
    deleted(there)
    assert not home.folder.exists() and not home.settings.exists()
    assert [path for path in there.home.folder.rglob("*") if "shop" in path.name] == []
    assert not any((there.home.folder / name).is_symlink() for name in ("runs", "gates"))
    assert (aside / "mine").read_text() == "mine"
    assert there.machine("shop").left() == [] and there.machine("shop").built == []
    assert project.git("for-each-ref") == branches
    # `#help` says that it's deleted, and the history of the settings stays
    stays = (there.home.shared_database.name, ".git")
    assert [
        file for file in named(there.home.root) if not {*file.parts} & {".git"} and not file.name.startswith(stays)
    ] == []
    there.restart()
    assert there.states() == {"api": "ready"}


def test_who_has_a_slot_stays_noted_down(there: Together):
    """Only what is about this project goes, and nothing while somebody has the slot."""
    home = there.home
    for gate in ("check", "verify"):
        (home.slots / gate).mkdir(parents=True, exist_ok=True)
        (home.holders / gate).mkdir(parents=True, exist_ok=True)
        for slot in ("1", "2"):
            (home.slots / gate / f"{slot}.lock").touch()
    mine, others = f"{home.namespace}, shop, task 3", ("another, shop, task 3", f"{home.namespace}, shop-2, task 3")
    (home.holders / "check" / "1.holder").write_text(mine)
    (home.holders / "check" / "2.holder").write_text(mine)
    for slot, other in enumerate(others, 1):
        (home.holders / "verify" / f"{slot}.holder").write_text(other)
    archived(there)
    with (home.slots / "check" / "1.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        deleted(there)
    left = {str(file.relative_to(home.holders)): file.read_text() for file in named(home.holders)}
    assert left == {"check/1.holder": mine, "verify/1.holder": others[0], "verify/2.holder": others[1]}


def test_you_are_told_what_stays_in_the_history(there: Together):
    archived(there)
    file = there.home.project("shop").settings / "project.yaml"
    file.write_text(f"{file.read_text()}\n# mine\n")
    deleted(there)
    (told,) = there.told()
    assert told.startswith("The project shop is deleted") and f"history of {there.home.settings}" in told
    assert there.projects["shop"].address in told and "wasn't touched" in told
    log = history(there, "shop/project.yaml")
    assert log.startswith("The project shop is deleted") and "What was changed by hand" in log and "+# mine" in log
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=there.home.settings, capture_output=True, text=True, check=True
    )
    assert status.stdout == ""


@pytest.mark.parametrize("point", ["deleting", "folder", "settings", "commit", "files"])
def test_killed_while_deleting(there: Together, point: str):
    archived(there)
    there.close()
    done = subprocess.run(
        [sys.executable, "-c", f"from tests.projects.test_archive import die; die({str(there.root)!r}, {point!r})"],
        cwd=stamp.ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == -signal.SIGKILL, done.stdout + done.stderr
    there.open()
    there.until(lambda: "shop" not in there.states())
    assert there.states() == {"api": "ready"} and len(there.told()) == 1
    home = there.home.project("shop")
    assert not home.folder.exists() and not home.settings.exists()
    log = history(there, "shop")
    assert log.count("The project shop is deleted") == 1 and "a secret of mine" not in log
    there.restart()
    assert len(there.told()) == 1


def die(root: str, point: str) -> None:
    """Deletes the shop in this process, and is killed at that point."""
    from swarm_cafe.projects import archive
    from swarm_cafe.repo import settings_repository

    def killed(*_: object, **__: object) -> None:
        os.kill(os.getpid(), signal.SIGKILL)

    there = Together(Path(root))
    there.open()
    ignored = there.home.settings / "shop" / ".gitignore"
    ignored.write_text("mine\n")
    ignored.with_name("mine").write_text("a secret of mine")
    match point:
        case "deleting":
            archive.delete = killed
        case "folder":
            archive.remove_folder = lambda folder: (folder / "swarm.db").unlink() or killed()
        case "settings":
            settings_repository.SettingsRepository.remove = killed
        case "commit":
            settings_repository.SettingsRepository.put = killed
        case _:
            settings_repository._remove_empty = killed  # pyright: ignore[reportPrivateUsage]
    there.outer.delete("shop", "shop")
    there.until(lambda: "shop" not in there.states())


def test_what_cannot_be_deleted_is_told_and_tried_again(there: Together, monkeypatch: pytest.MonkeyPatch):
    from swarm_cafe.projects import archive

    archived(there)

    def refused(folder: Path) -> None:
        raise PermissionError(f"not allowed: {folder}")

    with monkeypatch.context() as patched:
        patched.setattr(archive, "remove_folder", refused)
        there.outer.delete("shop", "shop")
        there.until(there.told)
        (told,) = there.told()
        assert "couldn't be deleted" in told and "not allowed" in told and there.states()["shop"] == "deleting"
        there.restart()
        there.until_settled("shop")
        assert there.told() == [told]
    with pytest.raises(Refusal, match="is being deleted"):
        there.outer.unarchive("shop")
    with pytest.raises(Refusal, match="is being deleted"):
        there.outer.archive("shop")
    there.restart()
    there.until(lambda: "shop" not in there.states())


def test_a_folder_that_is_a_link_is_left_alone(there: Together):
    """What is behind it can be anything."""
    archived(there)
    folder = there.home.project("shop").folder
    aside = there.root / "aside"
    folder.rename(aside)
    folder.symlink_to(aside)
    there.outer.delete("shop", "shop")
    there.until(there.told)
    assert (aside / "swarm.db").exists() and "is a link" in there.told()[0]
    folder.unlink()
    aside.rename(folder)


def test_other_projects_stay_as_they_are(there: Together):
    api = there["api"]
    epic = api.epic(f"echo 1 > one\n{HOLD}\n{HAND_IN}")
    api.until_held()
    settings = files(api.home.settings)
    archived(there)
    deleted(there)
    (task,) = api.tasks(epic)
    assert api.ends(task) == [None] and files(api.home.settings) == settings  # its coder works on
    api.let_go()
    there.until(lambda: api.state(epic) == "done")
    assert there.states() == {"api": "ready"} and there.machine("api").there


def test_a_project_with_the_name_can_come_again(there: Together):
    archived(there)
    deleted(there)
    there.close()
    configure(there.home, there.projects["shop"].address, name="shop")
    there.open()
    assert there.states() == {"api": "ready", "shop": "ready"}
    shop = there["shop"]
    epic = shop.epic(BUILD)
    assert epic == 1
    there.until(lambda: shop.state(epic) == "done")
