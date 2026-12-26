"""`auth`, `check` and `remove`, and what all commands refuse."""

import os
import signal
import stat
import subprocess
from collections.abc import Callable
from itertools import takewhile
from pathlib import Path

import pytest
import yaml

from swarm_cafe.cli import main
from swarm_cafe.providers import REAL
from swarm_cafe.runner.containers import Job
from swarm_cafe.runner.machine import of_namespace
from swarm_cafe.settings import DEFAULT, read
from swarm_cafe.store.db import Store
from tests.repo.conftest import Project
from tests.support.commands import Commands, Terminal, ctrl_c
from tests.support.swarms import ONLY_CHECK, SwarmUnderTest


@pytest.fixture
def ready(swarmcafe: Commands, project: Project) -> Commands:
    """Nothing is missing."""
    swarmcafe.configure(project.path)
    swarmcafe.home().save_sign_in("scripted", "right")
    return swarmcafe


# ---- auth -----------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R1.1-1")
def test_auth_tries_the_sign_in_before_it_saves_it(swarmcafe: Commands, project: Project):
    swarmcafe.configure(project.path)
    home = swarmcafe.home()
    wrong = swarmcafe("auth", "scripted", stdin="wrong\n")
    assert wrong.code == 1 and home.sign_in("scripted") is None
    assert "Authentication required" in wrong.err and "Take any text but" in wrong.err
    assert "Authentication required: wrong" not in wrong.err + wrong.out  # that's the token
    good = swarmcafe("auth", "scripted", stdin="  right\n")
    assert good.code == 0 and good.err == ""
    assert home.sign_in("scripted") == "right" and "right" not in good.out
    assert good.out.startswith("Take any text but `wrong`")
    (job, _) = swarmcafe.machine().jobs
    assert "wrong" not in str(job)
    assert list(home.sockets.iterdir()) == []


def test_auth_keeps_the_old_sign_in_when_the_new_one_is_wrong(ready: Commands):
    assert ready("auth", "scripted", stdin="wrong").code == 1
    assert ready.home().sign_in("scripted") == "right"


@pytest.mark.parametrize("given", ["scripted my-token", "scripted --token=my-token", "--token my-token"])
def test_a_token_in_the_command_isnt_repeated(ready: Commands, given: str):
    said = ready("auth", *given.split())
    assert said.code == 1 and "my-token" not in said.out + said.err
    assert "asks for the token" in said.err


@pytest.mark.parametrize("given", ["auth my-token", "my-token", "--help=my-token", "--=my-token"])
def test_a_token_in_the_wrong_place_isnt_repeated(ready: Commands, given: str):
    said = ready(*given.split())
    assert said.code == 1 and said.err != "" and "my-token" not in said.out + said.err


def test_ctrl_d_instead_of_a_token(ready: Commands, monkeypatch: pytest.MonkeyPatch):
    def ctrl_d(prompt: str) -> str:
        raise EOFError

    monkeypatch.setattr("getpass.getpass", ctrl_d)
    said = ready("auth", "scripted", stdin=Terminal())
    assert said.code == 1 and "there was no sign-in. Take any text" in said.err
    assert ready.home().sign_in("scripted") == "right"


def test_auth_needs_no_project(swarmcafe: Commands):
    swarmcafe.configure(None)
    assert swarmcafe("auth", "scripted", stdin="right").code == 0


def test_auth_when_the_provider_is_busy_or_used_up(ready: Commands):
    """A used-up limit belongs to somebody, so the sign-in is right. Of a busy provider nobody knows."""
    busy = ready("auth", "scripted", stdin="busy")
    assert busy.code == 1 and "Overloaded" in busy.err and "again" in busy.err
    assert ready.home().sign_in("scripted") == "right"
    used_up = ready("auth", "scripted", stdin="used-up")
    assert used_up.code == 0 and "limit" in used_up.out
    assert ready.home().sign_in("scripted") == "used-up"


# ---- check ----------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R1.1-3")
def test_check_says_what_is_ready_and_what_isnt(ready: Commands):
    good = ready("check")
    assert good.code == 0
    lines = [line for line in good.out.splitlines() if ": " in line]
    abouts = ["settings", "Docker", "project", "employees", "whole suite", "sign-in for scripted", "tools"]
    assert [line.split(": ")[0] for line in lines] == abouts
    assert all(": ready" in line for line in lines)
    assert ready.machine().jobs == []

    ready.home().config.write_text(ready.home().config.read_text().replace("provider: scripted", "provider: other"))
    ready.machine().unbuildable = "no such package: jsut"
    bad = ready("check")
    assert bad.code == 1
    assert "sign-in for other: there is none. Run `swarmcafe auth other`" in bad.out
    assert "no such package: jsut" in bad.out and "Docker: ready" in bad.out


def lines_to_add(said: str, begin: str) -> str:
    """What is indented below the line that says so."""
    below = said[said.index(begin) :].splitlines()[1:]
    return "\n".join(takewhile(lambda line: line.startswith("  "), below)) + "\n"


@pytest.mark.parametrize("command", ["check", "serve"])
def test_roles_that_nobody_has_are_named_with_the_lines_to_add(ready: Commands, project: Project, command: str):
    ada = {"name": "CI agent", "role": "coder", "provider": "scripted", "model": "one high"}
    ready.configure(project.path, employees=[ada])
    said = ready(command)
    told = said.out + said.err
    assert said.code == 1 and str(ready.home().config) in told
    assert "employees: nobody is product_manager, dev_lead, qa_lead, ci_agent" in told
    given = yaml.safe_load(lines_to_add(told, "employees: nobody is"))
    assert [one["role"] for one in given] == ["product_manager", "dev_lead", "qa_lead", "ci_agent"]
    ready.configure(project.path, employees=[ada, *given])  # they fit beside those that are there
    assert ready("check").code == 0


@pytest.mark.parametrize("command", ["check", "serve"])
def test_a_missing_command_for_the_whole_suite_is_told_with_the_lines_to_add(
    ready: Commands, project: Project, command: str
):
    ready.configure(project.path, gates=ONLY_CHECK)
    said = ready(command)
    told = said.out + said.err
    assert said.code == 1 and str(ready.home().config) in told
    assert "gates.verify.command: there is none" in told
    given = yaml.safe_load(lines_to_add(told, "gates.verify.command: there is none"))
    ready.configure(project.path, gates=ONLY_CHECK | given["gates"])
    assert ready("check").code == 0


def test_a_project_that_is_an_address_is_refused(ready: Commands):
    an_address(ready)
    how = "Merging there comes later. Give the path of a folder on this machine"
    for command in ("check", "serve"):
        said = ready(command)
        assert said.code == 1 and f"project: {ADDRESS} is an address. {how}\n" in said.out + said.err


def test_check_goes_on_after_wrong_settings(ready: Commands):
    ready.configure(Path("/nowhere"), limits={"coders": 0}, main_branch=7)
    ready.machine().wrong = ["Docker: it isn't running. Start Docker"]
    said = ready("check")
    assert said.code == 1
    assert "limits.coders: 0 isn't allowed" in said.out and "main_branch: 7 isn't text" in said.out
    assert "Docker: it isn't running" in said.out


def test_a_new_namespace_gets_its_settings(tmp_path: Path, swarmcafe: Commands):
    """And is told where they are. Those are for Claude, which isn't there in these tests."""
    said = swarmcafe("check", "--namespace", "new")
    config = tmp_path / "home" / "new" / "config.yaml"
    assert config.read_text() == DEFAULT and str(config) in said.out
    assert read(DEFAULT, REAL).project is None


def test_check_goes_on_after_damaged_sign_ins(ready: Commands):
    damaged_sign_ins(ready)
    said = ready("check")
    assert said.code == 1 and said.err == ""
    assert "sign-in for scripted: " in said.out and "sign-ins.json is damaged" in said.out
    assert "tools: ready" in said.out


# ---- refusals -------------------------------------------------------------------------------------------------------


def no_project(there: Commands) -> None:
    there.configure(None)


ADDRESS = "https://example.com/team/shop.git"


def an_address(there: Commands) -> None:
    there.configure(Path("/unused"))
    config = there.home().config
    config.write_text(config.read_text().replace("/unused", ADDRESS))


def no_files(there: Commands) -> None:
    """A repository like the ones on a server."""
    folder = there.root / "shop.git"
    subprocess.run(["git", "clone", "--quiet", "--bare", str(there.root.parent / "project"), str(folder)], check=True)
    there.configure(folder)


def no_docker(there: Commands) -> None:
    there.machine().wrong = ["Docker: it isn't running. Start Docker"]


def no_sign_in(there: Commands) -> None:
    (there.home().folder / "sign-ins.json").unlink()


def damaged_sign_ins(there: Commands) -> None:
    (there.home().folder / "sign-ins.json").write_text('{"scripted": "right')


def wrong_settings(there: Commands) -> None:
    there.configure(Path("/nowhere"), limits={"coders": 0})


def no_text(there: Commands) -> None:
    there.home().config.write_bytes(b"project: \xff\xfe")


def other_tables(there: Commands) -> None:
    with Store.open(there.home().database) as store, store.transaction() as con:
        con.execute("PRAGMA user_version = 7")


def nothing(there: Commands) -> None:
    pass


CASES: list[tuple[Callable[[Commands], None], str, str, str]] = [
    (no_project, "serve", "project: there is none", "Give the path of a folder with a Git repository in"),
    (an_address, "serve", f"project: {ADDRESS} is an address. Merging there comes later", "Give the path of a folder"),
    (no_files, "serve", "is a repository without any files checked out", "Give the path of an ordinary folder"),
    (no_docker, "serve", "Docker: it isn't running", "Start Docker"),
    (no_docker, "auth scripted", "Docker: it isn't running", "Start Docker"),
    (no_sign_in, "serve", "sign-in for scripted: there is none", "Run `swarmcafe auth scripted`"),
    (damaged_sign_ins, "serve", "sign-ins.json is damaged", "Remove it"),
    (damaged_sign_ins, "auth scripted", "sign-ins.json is damaged", "Remove it"),
    (wrong_settings, "serve", "limits.coders: 0 isn't allowed", "it has to be 1 or more"),
    (wrong_settings, "auth scripted", "limits.coders: 0 isn't allowed", "it has to be 1 or more"),
    (no_text, "serve", "isn't text in UTF-8", "Save "),
    (other_tables, "serve", "made with other tables", "`swarmcafe remove --namespace default`"),
    (nothing, "auth nobody", "there is no such provider", "only scripted, other"),
    (nothing, "auth scripted", "there was no sign-in", "Take any text"),
    (nothing, "serve --namespace a/b", "'a/b' can't be the name of a namespace", "Use letters, digits"),
    (nothing, "remove --namespace x", "there is no namespace x", "There is default"),
    (nothing, "dance", "there is no such command", "{auth,check,serve,tell,tickets,remove}"),
    (nothing, "check now", "more than `check` takes", "usage: swarmcafe"),
    (nothing, "", "are required: command", "usage: swarmcafe"),
]


@pytest.mark.rule("R1.1-5")
@pytest.mark.parametrize("case", CASES, ids=[f"{case[0].__name__}-{case[1]}" for case in CASES])
def test_every_refusal_says_how_to_fix_it(ready: Commands, case: tuple[Callable[[Commands], None], str, str, str]):
    """Those of a swarm that is running are in test_serve.py."""
    breaks, command, wrong, to_do = case
    breaks(ready)
    said = ready(*command.split())
    assert said.code == 1
    assert wrong in said.err and to_do in said.err
    assert ready.machine().jobs == []


# ---- namespaces -----------------------------------------------------------------------------------------------------


@pytest.mark.rule("R8.1-1")
def test_namespaces_share_nothing(tmp_path: Path, ready: Commands, project: Project):
    ready.configure(project.path, "other", branch_prefix="others/")
    assert ready("auth", "scripted", "--namespace", "other", stdin="another").code == 0
    assert ready.home().sign_in("scripted") == "right" and ready.home("other").sign_in("scripted") == "another"
    first = SwarmUnderTest(ready.root, ready.machine(), [])
    first.open()
    first.epic("true")
    first.until(lambda: first.git("for-each-ref", "refs/heads"))  # it has taken the task
    first.close()
    assert ready("serve", "--namespace", "other", when={"is running": ctrl_c}).code == 0
    with Store.open(ready.home("other").database) as store, store.transaction() as con:
        assert con.execute("SELECT count(*) FROM ticket").fetchone()[0] == 0
    assert list((ready.home("other").repo / "refs" / "heads").rglob("*")) == []
    assert ready.machine("other").jobs != ready.machine().jobs


@pytest.mark.rule("R1.1-6", "R8.1-3", "R11.4-2")
def test_remove_takes_everything_and_says_what(ready: Commands, project: Project):
    home = ready.home()
    ready.configure(project.path, "other")
    ready.home("other").save_sign_in("scripted", "another")
    there = SwarmUnderTest(ready.root, ready.machine(), [])
    there.open()
    (task,) = there.tasks(there.epic("true"))
    there.until(lambda: "failed" in there.ends(task))
    there.close()
    assert ready("serve", when={"is running": ctrl_c}).code == 0
    assert list(home.runs.iterdir()) != [] and list(home.worktrees.iterdir()) != []  # serving removes no records
    slot = home.slots / "check" / "1.lock"
    slot.parent.mkdir(parents=True, exist_ok=True)
    slot.touch()
    before = {path: path.read_bytes() for path in ready.home("other").folder.rglob("*") if path.is_file()}
    locked = home.caches / "go" / "module"  # as Go leaves its packages
    locked.mkdir(parents=True)
    (locked / "file").touch()
    os.chmod(locked, stat.S_IRUSR | stat.S_IXUSR)

    said = ready("remove")
    assert said.code == 0 and said.err == ""
    assert not home.folder.exists() and slot.exists()
    assert {path: path.read_bytes() for path in ready.home("other").folder.rglob("*") if path.is_file()} == before
    assert ready.machine().images == [] and ready.machine("other").images == ["the image"]
    for part in ("the image", str(home.folder), "settings", "sign-ins", "tickets", "records", "worktrees"):
        assert part in said.out
    assert project.git("status", "--porcelain") == ""

    again = ready("remove")
    assert again.code == 1 and "there is no namespace default" in again.err
    assert not home.folder.exists()


def test_remove_ends_what_a_killed_swarm_left_on_the_machine(ready: Commands):
    left = of_namespace(ready.home(), os.environ).start(
        Job("verify-1-1", ("sleep", "60"), ready.home().folder, (), {}, {}), lambda line: None
    )
    said = ready("remove")
    assert said.code == 0 and "verify-1-1" in said.out
    assert left.wait(5) == -signal.SIGKILL


def test_remove_also_works_when_the_settings_and_tables_are_wrong(ready: Commands):
    wrong_settings(ready)
    other_tables(ready)
    assert ready("remove").code == 0
    assert not ready.home().folder.exists()


def test_remove_leaves_everything_when_docker_isnt_there(ready: Commands):
    no_docker(ready)
    said = ready("remove")
    assert said.code == 1 and "Start Docker" in said.err
    assert ready.home().sign_in("scripted") == "right"


def test_the_real_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert main(["remove", "--namespace", "x"]) == 1
    assert "there is no namespace x" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []
