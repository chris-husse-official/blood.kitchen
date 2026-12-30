"""Several projects in one swarm: they work beside each other, and none sees or stops another."""

import sqlite3
import subprocess
import threading
from collections.abc import Callable, Generator
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest

from swarm_cafe.chat import search
from swarm_cafe.connectors.merge_requests import Unreachable
from swarm_cafe.projects.commands import RepositoryShown
from swarm_cafe.runner.swarm import Swarm
from tests.support.git_daemon import serve
from tests.support.projects import OneOfThem, Together, running, together
from tests.support.swarms import HAND_IN, HOLD, USUAL, team

BOTH = ("api", "shop")


@pytest.fixture
def there(tmp_path: Path) -> Generator[Together]:
    with together(tmp_path, *BOTH) as swarm:
        yield swarm


def merged(one: OneOfThem, epic: int) -> Callable[[], bool]:
    return lambda: one.state(epic) == "done"


# ---- each has its own -----------------------------------------------------------------------------------------------


@pytest.mark.rule("R4.3-1", "R8.1-4")
def test_two_epics_are_merged_at_the_same_time(tmp_path: Path):
    """Each whole suite only ends when that of the other project runs too."""
    begun = tmp_path / "begun"
    begun.mkdir()
    verify = f"touch {begun}/$$; while [ $(ls {begun} | wc -l) -lt 2 ]; do sleep 0.02; done"
    gates = {**USUAL, "verify": {"command": verify, "slots": 2}}
    with together(tmp_path, *BOTH, gates=gates) as there:
        api, shop = there["api"], there["shop"]
        epics = api.epic(f"echo 1 > one\n{HAND_IN}"), shop.epic(f"echo 1 > one\n{HAND_IN}")
        assert epics == (1, 1)  # each project counts its own
        there.until(lambda: merged(api, 1)() and merged(shop, 1)())
        for project in there.projects.values():
            assert "one" in project.git("ls-tree", "--name-only", "main").split()


@pytest.mark.rule("R2.1-9", "R2.2-2", "R3.1-1", "R3.1-2", "R3.4-1", "R3.6-1", "R8.1-1", "R8.1-4")
def test_nothing_of_one_is_in_the_other(tmp_path: Path):
    there = Together(tmp_path)
    ada = {"name": "Ada", "role": "coder", "provider": "scripted", "model": "one high"}
    bea = {"name": "Bea", "role": "coder"}
    there.add("api", employees=[ada, *team()], channels={"velvet": ["Ada"]})
    high = {"other": {"difficulties": {"high": "one high"}}}
    others = {"default_provider": "other", "providers": high, "employees": [{**bea, "difficulty": "high"}, *team()]}
    there.add("shop", **others)
    with running(there):
        api, shop = there["api"], there["shop"]
        api.you("#instructions", "Always say velvet")
        api.you("#velvet", "Velvet is a secret of the api")
        there.until(lambda: api.said("#velvet"))
        epics = api.epic(f"echo velvet > velvet\n{HAND_IN}", text="Velvet"), shop.epic(f"echo 1 > one\n{HAND_IN}")
        there.until(lambda: merged(api, epics[0])() and merged(shop, epics[1])())

        assert [one for one in shop.settings.team.channels if one == "velvet"] == []
        assert {one.name for one in shop.settings.employees} == {"Bea", "Pam", "Dev", "Quinn", "Cy"}
        assert next(one.model.provider for one in shop.settings.employees if one.name == "Bea") == "other"
        assert set(shop.settings.team.channels["general"]) >= {"Bea", "Pam", "Dev", "Quinn", "Cy"}
        with api.store.transaction() as con:
            assert search.find(con, "velvet", 50) != []
        with shop.store.transaction() as con:
            assert search.find(con, "velvet", 50) == []
        (coder,) = shop.tasks(epics[1])
        (other,) = api.tasks(epics[0])
        assert "velvet" not in "".join(shop.requests(coder)).lower()
        assert "Always say velvet" in api.requests(other)[0]
        for name, one in (("api", api), ("shop", shop)):
            rooms = there.machine(name).there.values()
            assert rooms
            own = (one.home.folder, one.home.slots)
            for mount in (mount for room in rooms for mount in room.mounts):
                assert any(mount.source.is_relative_to(folder) for folder in own), mount
        assert "velvet" not in _everything(shop.home.folder).lower()


@pytest.mark.rule("R8.1-4", "R8.3-1")
def test_who_has_the_slot_is_no_news_about_another_project(tmp_path: Path):
    """You read in the record and in the log who has it."""
    begun, go = tmp_path / "begun", tmp_path / "go"
    slow = f"test ! -e slow || {{ touch {begun}; while [ ! -e {go} ]; do sleep 0.02; done; }}"
    gates = {**USUAL, "check": {"command": slow, "slots": 1}}
    with together(tmp_path, "shop", "velvet", gates=gates) as there:
        shop, velvet = there["shop"], there["velvet"]
        (first,) = velvet.tasks(velvet.epic(f"touch slow\n{HAND_IN}"))
        there.until(begun.exists)
        (task,) = shop.tasks(shop.epic(f"echo 1 > one\nswarm check\n{HAND_IN}"))
        there.until(lambda: shop.ends(task) and _waits(shop, task))
        go.touch()
        there.until(lambda: shop.ends(task) == ["handed_in"])
        assert _waits(shop, task)[0] == f"waiting for a slot of check, held by default, velvet, task {first}"
        assert "held by default, velvet" in (shop.home.gates / f"{task}-1.log").read_text()
        assert "waiting for a slot of check, held by another project\n" in shop.heard(task)
        assert "velvet" not in shop.heard(task) + "".join(shop.requests(task))


def _waits(one: OneOfThem, task: int) -> list[str]:
    return [line["text"] for line in one.lines(task) if line.get("swarm") == "waiting"]


def _everything(folder: Path) -> str:
    found = subprocess.run(["grep", "-rail", "velvet", str(folder)], capture_output=True, text=True, check=False)
    return found.stdout


@pytest.mark.rule("R8.3-1", "R8.3-2")
def test_all_of_them_share_the_coders(tmp_path: Path):
    """With one coder for all, the next one goes to the project whose turn it is."""
    with together(tmp_path, *BOTH, limits={"coders": 1}) as there:
        api, shop = there["api"], there["shop"]
        asks = "swarm ask owner Well"
        for one in (api, shop):
            one.epic(asks, asks)
        there.until(lambda: sum(one.ends(task) == ["asked"] for one in (api, shop) for task in one.tasks(1)) == 4)
        started = [line for line in there.says if "Ada starts" in line]
        assert [line.split(": ")[0] for line in started] in (["api", "shop"] * 2, ["shop", "api"] * 2)


# ---- none stops another ---------------------------------------------------------------------------------------------


def test_an_error_in_one_does_not_stop_the_other(there: Together, monkeypatch: pytest.MonkeyPatch):
    api, shop = there["api"], there["shop"]
    held = f"echo 1 > one\n{HOLD}\n{HAND_IN}"
    epic, other = shop.epic(held), api.epic(f"echo 1 > one\n{HAND_IN}")
    shop.until_held()

    def broken(self: Swarm) -> bool:
        if self is shop.swarm:
            raise sqlite3.OperationalError("disk I/O error")
        return tick(self)

    tick = Swarm.tick
    monkeypatch.setattr(Swarm, "tick", broken)
    there.until(merged(api, other))
    assert there.states() == {"api": "ready", "shop": "wrong"} and there.machine("shop").left() == []
    (told,) = there.told()
    assert told.startswith("The project shop doesn't run:") and "disk I/O error" in told
    monkeypatch.undo()
    there.restart()
    assert there.states() == {"api": "ready", "shop": "ready"} and len(there.told()) == 1
    shop = there["shop"]
    shop.let_go()
    there.until(merged(shop, epic))


@pytest.mark.rule("R1.2-1")
def test_wrong_settings_of_one(there: Together):
    file = there.home.project("shop").settings / "project.yaml"
    right = file.read_text()
    file.write_text(right.replace("protected:", "protectde:"))
    there.restart()
    assert there.states() == {"api": "ready", "shop": "wrong"}
    (told,) = there.told()
    assert "shop/project.yaml" in told and "protectde" in told and str(there.home.settings) in told
    api = there["api"]
    there.until(merged(api, api.epic(f"echo 1 > one\n{HAND_IN}")))
    there.restart()
    assert len(there.told()) == 1  # it's still the same
    file.write_text(right)
    there.restart()
    assert there.states() == {"api": "ready", "shop": "ready"}
    file.write_text(right.replace("protected:", "protectde:"))
    there.restart()
    assert len(there.told()) == 2


def test_a_database_that_is_newer_keeps_only_its_project_out(there: Together):
    there.close()
    database = there.home.project("shop").database
    with closing(sqlite3.connect(database)) as con:
        con.execute("PRAGMA user_version = 99")
    before = database.read_bytes()
    there.open()
    assert there.states() == {"api": "ready", "shop": "wrong"}
    assert "newer version of swarm.cafe. Update swarm.cafe" in there.told()[0]
    assert database.read_bytes() == before


def test_a_project_whose_settings_are_gone_is_told(there: Together):
    folder = there.home.project("shop").settings
    folder.rename(there.root / "aside")
    there.restart()
    assert there.states() == {"api": "ready", "shop": "wrong"} and str(folder) in there.told()[0]
    assert there.home.project("shop").database.exists()


def test_an_outage_is_told_once_in_help_and_once_when_over(there: Together):
    contacts = [there[name].swarm.contact for name in BOTH]
    for contact in contacts:
        contact.noted("git", Unreachable("no route to host"), "GitHub")
    there.tick()
    assert there.told() == []  # it can be over in a moment
    there.clock.ahead += timedelta(minutes=11)
    for contact in contacts:
        contact.noted("git", Unreachable("no route to host"), "GitHub")
    there.tick()
    there.tick()
    (told,) = there.told()
    assert told.startswith("GitHub can't be reached since ")
    contacts[0].noted("git", None, "GitHub")
    there.tick()
    assert there.told() == [told]  # the other project still can't
    contacts[1].noted("git", None, "GitHub")
    there.tick()
    there.tick()
    assert there.told() == [told, "GitHub can be reached again, so everything goes on."]
    assert all("GitHub" not in text for name in BOTH for _, text in there[name].said("#general"))


# ---- the settings ---------------------------------------------------------------------------------------------------


@pytest.mark.rule("R9.4-2")
def test_the_settings_are_pushed_to_the_remote_that_you_name(there: Together):
    backup = there.root / "backup.git"
    subprocess.run(["git", "init", "--quiet", "--bare", "--initial-branch=main", str(backup)], check=True)
    _name_backup(there, serve(backup))
    there.restart()
    there.until(lambda: _log(backup) == _log(there.home.settings / ".git") != [])
    assert there.told() == []

    script = there.home.project("shop").settings / "gates" / "check"  # as an epic changes it
    script.write_text("cd shop && sh check.sh\n")
    there.restart()
    there.until(lambda: _log(backup) == _log(there.home.settings / ".git") and len(_log(backup)) >= 2)

    away = backup.with_name("away.git")
    backup.rename(away)
    script.write_text("cd shop && sh ./check.sh\n")
    there.restart()
    there.until(lambda: there.told())
    (told,) = there.told()
    assert told.startswith("The settings couldn't be pushed")
    there.restart()
    away.rename(backup)
    there.restart()
    there.until(lambda: _log(backup) == _log(there.home.settings / ".git"))
    assert there.told() == [told] and there.states() == {"api": "ready", "shop": "ready"}


def test_settings_changed_by_hand_and_broken(there: Together):
    """Somebody else's commits are in the remote, and here the file of one project is broken. Nothing is overwritten."""
    backup = there.root / "backup.git"
    subprocess.run(["git", "init", "--quiet", "--bare", "--initial-branch=main", str(backup)], check=True)
    _name_backup(there, serve(backup))
    there.restart()
    there.until(lambda: _log(backup) == _log(there.home.settings / ".git") != [])
    theirs = there.root / "theirs"
    subprocess.run(["git", "clone", "--quiet", str(backup), str(theirs)], check=True)
    who = ("-c", "user.name=Bob", "-c", "user.email=bob@example.com")
    subprocess.run(["git", *who, "commit", "--quiet", "--allow-empty", "-m", "Bob's"], cwd=theirs, check=True)
    subprocess.run(["git", "push", "--quiet"], cwd=theirs, check=True)

    file = there.home.project("shop").settings / "project.yaml"
    right = file.read_text()
    file.write_text(broken := f"{right}\nrepositories: [\n")
    there.restart()
    there.until(lambda: len(there.told()) == 2)
    wrong = next(one for one in there.told() if "The project shop" in one)
    theirs_told = next(one for one in there.told() if "other commits" in one)
    assert "shop/project.yaml: the file isn't valid YAML in line " in wrong and str(there.home.settings) in wrong
    assert "nothing was pushed or overwritten" in theirs_told and "git pull --rebase" in theirs_told
    assert file.read_text() == broken and _log(backup)[0] == "Bob's"
    before = subprocess.run(
        ["git", "show", "HEAD^:shop/project.yaml"], cwd=there.home.settings, capture_output=True, text=True, check=True
    )
    assert before.stdout == right


def _name_backup(there: Together, address: str) -> None:
    there.home.shared.write_text(f"{there.home.shared.read_text()}\nbackup: {address}\n")


def _log(repository: Path) -> list[str]:
    command = ["git", f"--git-dir={repository}", "log", "--format=%s", "main"]
    return subprocess.run(command, capture_output=True, text=True, check=False).stdout.splitlines()


# ---- the loop -------------------------------------------------------------------------------------------------------


def test_the_swarm_starts_empty(tmp_path: Path):
    with together(tmp_path) as there:
        there.sign_in()
        assert there.outer.list() == () and not there.tick() and there.told() == []


def test_what_there_is(tmp_path: Path):
    there = Together(tmp_path)
    there.add("api")
    imported = there.add("shop", gates={"check": USUAL["check"]})
    with running(there):
        api, shop = there.shown("api"), there.shown("shop")
        assert api.repositories == (RepositoryShown("api", there.projects["api"].address, adopted=True),)
        assert (api.state, api.why) == ("ready", None)
        assert shop.repositories == (RepositoryShown("shop", imported.address, adopted=False),)
        assert shop.state == "wrong" and shop.why is not None and "verify: there is no command" in shop.why


def test_the_loop_ends_when_it_is_told_to(there: Together):
    shop = there["shop"]
    (task,) = shop.tasks(shop.epic("echo half > half\ntouch begun; sleep 1000"))
    stop = threading.Event()

    def later() -> None:
        while not list(shop.home.worktrees.glob("*/*/begun")):
            stop.wait(0.02)
        stop.set()

    watcher = threading.Thread(target=later)
    watcher.start()
    there.outer.run(stop)
    watcher.join()
    assert there.machine("shop").left() == []
    there.shared.close()
    there.lock.close()
    there.open()
    shop = there["shop"]
    assert shop.ends(task) == ["interrupted"] and "half" in shop.files(f"swarm/task-{task}")
    assert shop.results(task, "failure") == []
