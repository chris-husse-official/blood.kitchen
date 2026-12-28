"""`login` without a terminal, `check` and `remove`, and what all commands refuse."""

import os
import shutil
import signal
import stat
import subprocess
from collections.abc import Callable, Generator
from itertools import takewhile
from pathlib import Path

import pytest
import yaml

from swarm_cafe.cli import main
from swarm_cafe.providers import REAL
from swarm_cafe.repo.git import Git
from swarm_cafe.runner.containers import Job
from swarm_cafe.runner.machine import of_namespace
from swarm_cafe.settings import DEFAULT, read
from swarm_cafe.store.db import Store
from tests.repo.conftest import Project
from tests.support.commands import Commands, ctrl_c
from tests.support.fake_github import FakeGitHub
from tests.support.swarms import ONLY_CHECK, SwarmUnderTest


@pytest.fixture
def ready(swarmcafe: Commands, project: Project) -> Commands:
    """Nothing is missing."""
    swarmcafe.configure(project.path)
    swarmcafe.home().save_sign_in("scripted", "right")
    return swarmcafe


# ---- login ----------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R1.1-1")
def test_login_tries_the_sign_in_before_it_saves_it(swarmcafe: Commands, project: Project):
    swarmcafe.configure(project.path)
    home = swarmcafe.home()
    wrong = swarmcafe("login", "scripted", stdin="wrong\n")
    assert wrong.code == 1 and home.sign_in("scripted") is None
    assert "Authentication required" in wrong.err and "Run `swarmcafe login scripted` at a terminal" in wrong.err
    assert "Authentication required: wrong" not in wrong.err + wrong.out  # that's the token
    good = swarmcafe("login", "scripted", stdin="  right\n")
    assert good.code == 0 and good.err == ""
    assert home.sign_in("scripted") == "right" and "right" not in good.out
    (job, _) = swarmcafe.machine().jobs
    assert "wrong" not in str(job)
    assert list(home.agents.iterdir()) == []


def test_login_keeps_the_old_sign_in_when_the_new_one_is_wrong(ready: Commands):
    assert ready("login", "scripted", stdin="wrong").code == 1
    assert ready.home().sign_in("scripted") == "right"


@pytest.mark.parametrize("given", ["scripted my-token", "scripted --token=my-token", "--token my-token"])
def test_a_token_in_the_command_isnt_repeated(ready: Commands, given: str):
    said = ready("login", *given.split())
    assert said.code == 1 and "my-token" not in said.out + said.err
    assert "never takes a token there" in said.err


@pytest.mark.parametrize("given", ["login my-token", "my-token", "--help=my-token", "--=my-token"])
def test_a_token_in_the_wrong_place_isnt_repeated(ready: Commands, given: str):
    said = ready(*given.split())
    assert said.code == 1 and said.err != "" and "my-token" not in said.out + said.err


def test_auth_is_no_command_any_more(ready: Commands):
    said = ready("auth", "scripted", stdin="another")
    assert said.code == 1 and "there is no such command" in said.err and "{login,check" in said.err
    assert ready.home().sign_in("scripted") == "right"


def test_login_needs_no_project(swarmcafe: Commands):
    swarmcafe.configure(None)
    assert swarmcafe("login", "scripted", stdin="right").code == 0


def test_login_when_the_provider_is_busy_or_used_up(ready: Commands):
    """A used-up limit belongs to somebody, so the sign-in is right. Of a busy provider nobody knows."""
    busy = ready("login", "scripted", stdin="busy")
    assert busy.code == 1 and "Overloaded" in busy.err and "again" in busy.err
    assert ready.home().sign_in("scripted") == "right"
    used_up = ready("login", "scripted", stdin="used-up")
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
    assert "sign-in for other: there is none. Run `swarmcafe login other`" in bad.out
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


def test_an_address_that_isnt_on_github_is_refused(ready: Commands):
    an_address(ready)
    how = "GitLab and others come later. Give an address on GitHub, or the path of a folder on this machine"
    for command in ("check", "serve"):
        said = ready(command)
        assert (
            said.code == 1 and f"project: {ADDRESS} is an address that isn't on GitHub. {how}\n" in said.out + said.err
        )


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


# ---- a project on GitHub --------------------------------------------------------------------------------------------


@pytest.fixture
def github(ready: Commands, project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[FakeGitHub]:
    """Everything is as `check` wants it. `gh` is a stand-in, so the real one never runs."""
    programs = tmp_path / "programs"
    programs.mkdir()
    (programs / "gh").write_text("#!/bin/sh\necho a-token\n")
    (programs / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{programs}:{os.environ['PATH']}")
    ready.home().save_sign_in("github", '{"way": "account"}')
    with FakeGitHub(Git(project.path / ".git")) as fake:
        ready.github = fake.url
        fake.strict, fake.required_checks = True, ("test",)
        on_github(ready)
        yield fake


def on_github(there: Commands, **settings: str) -> None:
    there.configure(Path("/unused"), "default", **settings)
    config = there.home().config
    config.write_text(config.read_text().replace("/unused", "git@github.com:acme/shop.git"))


@pytest.mark.usefixtures("github")
def test_a_project_on_github_is_ready(ready: Commands):
    said = ready("check")
    assert (said.code, said.err) == (0, "")
    assert "project: ready, git@github.com:acme/shop.git" in said.out and "merging on GitHub: ready\n" in said.out
    assert said.out.count("merging on GitHub") == 1


@pytest.mark.usefixtures("github")
def test_a_project_on_github_is_served(ready: Commands, project: Project):
    said = ready("serve", when={"The swarm default is running": ctrl_c})
    assert (said.code, said.err) == (0, "")
    central = ready.home().repo
    fetched = subprocess.run(
        ["git", f"--git-dir={central}", "rev-parse", "origin/main"], check=True, capture_output=True, text=True
    )
    assert fetched.stdout.strip() == project.git("rev-parse", "main")


@pytest.mark.parametrize(
    ("merge", "allowed", "how"),
    [
        ("rebase", {"merge"}, "Set it to commit, or allow rebase merging in https://github.com/acme/shop/settings"),
        ("commit", {"rebase", "squash"}, "Set it to rebase, or allow merge commits in https://github.com/acme/shop"),
    ],
)
def test_a_way_to_merge_that_the_repository_doesnt_allow(
    ready: Commands, github: FakeGitHub, merge: str, allowed: set[str], how: str
):
    on_github(ready, merge=merge)
    github.methods = allowed
    for command in ("check", "serve"):
        said = ready(command)
        assert said.code == 1
        assert f"merge: {merge} is something that acme/shop doesn't allow. {how}" in said.out + said.err
    github.methods = {"merge", "squash"}  # an epic is one commit, so a squash is as good as a rebase
    assert ready("check").code == 0


def test_a_main_branch_that_isnt_on_github(ready: Commands, github: FakeGitHub):
    on_github(ready, main_branch="trunk")
    said = ready("check")
    assert said.code == 1 and "main_branch: there is no branch trunk in acme/shop. Set main_branch to" in said.out


def hints(there: Commands) -> list[str]:
    """Each has to say what to do, and none makes `check` fail."""
    said = there("check")
    assert said.code == 0 and "merging on GitHub: ready\n" in said.out
    return [line for line in said.out.splitlines() if line.startswith("merging on GitHub: ") and "ready" not in line]


def test_what_github_should_better_require(ready: Commands, github: FakeGitHub):
    where = "https://github.com/acme/shop/settings/rules"
    github.strict = False
    (up_to_date,) = hints(ready)
    assert "Require branches to be up to date before merging" in up_to_date and where in up_to_date
    github.strict, github.required_checks = True, ()
    (checks,) = hints(ready)
    assert "Require status checks to pass" in checks and where in checks
    assert "your machine may be all that tests" in checks
    github.required_checks, github.dismisses_stale, github.required_approvals = ("test",), True, 1
    on_github(ready, approval="merge_request")
    (approvals,) = hints(ready)
    assert "every push ends the approvals" in approvals and "turn off" in approvals and where in approvals


@pytest.mark.rule("R7.4-4")
def test_approvals_on_github_have_to_fit_the_settings(ready: Commands, github: FakeGitHub):
    """An epic never needs two kinds of approval, and never waits for one that GitHub doesn't ask for."""
    rules = "https://github.com/acme/shop/settings/rules"
    on_github(ready, approval="merge_request")
    for command in ("check", "serve"):
        said = ready(command)
        (line,) = [one for one in (said.out + said.err).splitlines() if "approval: " in one]
        assert said.code == 1 and "main requires no approvals" in line and rules in line and "none or owner" in line
    github.required_approvals = 1
    assert hints(ready) == []
    on_github(ready, approval="owner")
    said = ready("check")
    (line,) = [one for one in said.out.splitlines() if "approval: " in one]
    assert said.code == 1 and "main requires approvals on GitHub" in line and "merge_request" in line and rules in line
    on_github(ready, approval="none")
    (hint,) = hints(ready)
    assert "every epic waits for them all the same" in hint and "merge_request" in hint
    github.required_approvals = 0
    assert hints(ready) == []


def test_verify_cant_only_run_in_a_ci_that_nothing_requires(ready: Commands, github: FakeGitHub):
    """Nothing would guarantee that it ran at all."""
    on_github(ready)
    config = ready.home().config
    there = yaml.safe_load(config.read_text())
    there["gates"]["verify"]["where"] = "project"
    config.write_text(yaml.safe_dump(there))
    said = ready("check")
    assert said.code == 0, said.out
    github.required_checks = ()
    said = ready("check")
    assert said.code == 1 and "gates.verify.where: verify can't run only in the project's CI" in said.out
    assert "Require status checks to pass" in said.out and "machine" in said.out
    github.classic_protection, github.may_read_protection = True, False  # nobody can tell
    assert ready("check").code == 1


def test_what_this_sign_in_cant_see(ready: Commands, github: FakeGitHub):
    github.classic_protection, github.may_read_protection = True, False
    (said,) = hints(ready)
    assert "this sign-in can't see all that main requires" in said and "Somebody who manages the repository" in said
    assert "approval" not in said
    on_github(ready, approval="merge_request")
    (said,) = hints(ready)
    assert "at least one approval, since `approval` is merge_request" in said and "/settings/rules" in said


@pytest.mark.parametrize("where", ["folder", "github"])
def test_a_project_with_lfs_on_a_machine_without_it(
    ready: Commands, project: Project, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, where: str
):
    if where == "github":
        request.getfixturevalue("github")
    there = shutil.which
    monkeypatch.setattr("shutil.which", lambda name: None if name == "git-lfs" else there(name))
    said = ready("check")
    assert said.code == 0 and "LFS" not in said.out
    project.save({".gitattributes": "*.png filter=lfs\n"}, "Pictures")
    for command in ("check", "serve"):
        said = ready(command)
        assert said.code == 1 and "project: it keeps files in Git LFS" in said.out + said.err
        assert "sudo apt install git-lfs" in said.out + said.err
    monkeypatch.undo()
    if where == "folder":
        said = ready("check")
        assert said.code == 0 and "LFS" not in said.out


def test_check_while_github_is_away(ready: Commands, github: FakeGitHub):
    github.away = True
    said = ready("check")
    assert said.code == 0 and "merging on GitHub: ready, but it couldn't be tried now" in said.out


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


def cache_over_the_worktrees(there: Commands) -> None:
    there.configure(Path("/nowhere"), tools={"caches": {str(there.home().root): "x"}})


def no_text(there: Commands) -> None:
    there.home().config.write_bytes(b"project: \xff\xfe")


def other_tables(there: Commands) -> None:
    """From before step 4."""
    with Store.open(there.home().database) as store, store.transaction() as con:
        con.execute("PRAGMA user_version = 12345678")


def nothing(there: Commands) -> None:
    pass


CASES: list[tuple[Callable[[Commands], None], str, str, str]] = [
    (no_project, "serve", "project: there is none", "Give the path of a folder with a Git repository in"),
    (an_address, "serve", f"project: {ADDRESS} is an address that isn't on GitHub", "Give an address on GitHub"),
    (no_files, "serve", "is a repository without any files checked out", "Give the path of an ordinary folder"),
    (no_docker, "serve", "Docker: it isn't running", "Start Docker"),
    (no_docker, "login scripted", "Docker: it isn't running", "Start Docker"),
    (no_sign_in, "serve", "sign-in for scripted: there is none", "Run `swarmcafe login scripted`"),
    (damaged_sign_ins, "serve", "sign-ins.json is damaged", "Remove it"),
    (damaged_sign_ins, "login scripted", "sign-ins.json is damaged", "Remove it"),
    (wrong_settings, "serve", "limits.coders: 0 isn't allowed", "it has to be 1 or more"),
    (wrong_settings, "login scripted", "limits.coders: 0 isn't allowed", "it has to be 1 or more"),
    (cache_over_the_worktrees, "serve", "can't be a package folder, since the swarm's own", "Choose another path"),
    (no_text, "serve", "isn't text in UTF-8", "Save "),
    (other_tables, "serve", "made with other tables", "`swarmcafe remove --namespace default`"),
    (nothing, "login nobody", "there is no such provider", "only scripted, other"),
    (nothing, "login scripted", "there was no token on standard input", "Run `swarmcafe login scripted` at a terminal"),
    (nothing, "serve --namespace a/b", "'a/b' can't be the name of a namespace", "Use letters, digits"),
    (nothing, "remove --namespace x", "there is no namespace x", "There is default"),
    (nothing, "dance", "there is no such command", "{login,check,serve,chat,tickets,remove}"),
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
    assert ready("login", "scripted", "--namespace", "other", stdin="another").code == 0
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
        Job("verify-1-1", ("sleep", "1000"), ready.home().folder, {}, {}), lambda line: None
    )
    said = ready("remove")
    assert said.code == 0 and "verify-1-1" in said.out
    assert left.wait(60) == -signal.SIGKILL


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
