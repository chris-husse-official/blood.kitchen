"""`just try-task`, with a scripted coder and a stand-in for Docker."""

import io
import shlex
import subprocess
import threading
from collections.abc import Generator, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from checks import stamp, try_task
from swarm_cafe.home import Home, ProjectHome
from swarm_cafe.projects.accounts import BETWEEN
from swarm_cafe.projects.settings import settings_of
from swarm_cafe.providers import REAL, Provider
from swarm_cafe.store.db import Store
from swarm_cafe.store.versions import CHAIN, Chain
from tests.repo.conftest import Project
from tests.support.chains import after_ours, ours
from tests.support.commands import Ended, ctrl_c
from tests.support.containers import Local
from tests.support.gates import Clock, until
from tests.support.git_daemon import daemon
from tests.support.swarms import CHECK, HAND_IN, SwarmUnderTest, configure, own_gates, plan, scripted


@dataclass
class Trying:
    folder: Path
    providers: Mapping[str, Provider]
    containers: Local = field(default_factory=Local)
    variables: dict[str, str] = field(default_factory=lambda: {"SCRIPTED_SIGN_IN": "from a variable"})
    chain: Chain = CHAIN
    clock: Clock = field(default_factory=Clock)

    @property
    def root(self) -> Path:
        return self.folder / "home"

    def configure(self, project: Project, **settings: Any) -> ProjectHome:
        """As the last time left it, when it was served at another port."""
        address = f"git://127.0.0.1:1{project.path}"
        return configure(Home(self.root, f"try-{project.path.name}"), address, **settings)

    def __call__(self, project: Path, task: str, *, stdin: str = "", stops_with: str | None = None) -> Ended:
        """Ctrl-C is pressed when a coder has made the file `stops_with`."""
        file = self.folder / "task.md"
        file.write_text(task)
        out = io.StringIO()
        if stops_with is not None:
            threading.Thread(target=self._stop, args=(stops_with,)).start()
        code = try_task.run(
            [str(project), str(file)],
            root=self.root,
            containers=lambda namespace, project: self.containers,
            providers=self.providers,
            clock=self.clock,
            variables=self.variables,
            out=out,
            stdin=io.StringIO(stdin),
            chain=self.chain,
        )
        return Ended(code, out.getvalue(), "")

    def _stop(self, name: str) -> None:
        until(lambda: list(self.root.glob(f"*/projects/*/worktrees/*/*/{name}")))
        ctrl_c()


@pytest.fixture
def trying(tmp_path: Path) -> Generator[Trying]:
    there = Trying(tmp_path, scripted(Home(tmp_path / "agents", "default").project("shop")))
    try:
        yield there
        assert there.containers.left() == []
    finally:
        there.containers.clean()


@pytest.fixture
def project(tmp_path: Path) -> Project:
    there = Project(tmp_path / "shop")
    there.save({"check.sh": CHECK, **own_gates()}, "a check")
    there.git("config", "--unset", "daemon.receivepack")  # as in any repository, so nobody can push there
    return there


def test_a_task_is_built_and_the_repository_stays_as_it_was(trying: Trying, project: Project):
    home = trying.configure(project)
    before = project.git("for-each-ref"), project.git("status", "--porcelain"), project.git("count-objects", "-v")
    said = trying(project.path, "Carts can be empty\n\n" + plan(f"echo one > one\n{HAND_IN}"))
    assert said.code == 0, said.out
    after = project.git("for-each-ref"), project.git("status", "--porcelain"), project.git("count-objects", "-v")
    assert after == before

    assert str(home.runs) in said.out and "$0.25" in said.out
    [fetch] = [line.strip() for line in said.out.splitlines() if line.strip().startswith("git ")]
    subprocess.run(shlex.split(fetch), check=True, capture_output=True)  # what it says to do works
    assert project.git("log", "-1", "--format=%s", "swarm/epic-1") == "Carts can be empty"
    assert project.git("show", "swarm/epic-1:one") == "one"
    assert home.sign_in("scripted") == "from a variable"


def test_only_a_copy_is_served(trying: Trying, project: Project):
    """Each time as the repository is then, and nothing of the swarm asks the repository itself."""
    trying.configure(project)
    daemon().asked.clear()
    assert trying(project.path, "One\n" + plan(f"echo one > one\n{HAND_IN}")).code == 0
    project.save({"later": "later\n"}, "later")
    assert trying(project.path, "Two\n" + plan(f"cat later && echo two > two\n{HAND_IN}")).code == 0
    asked = {Path(there) for there in daemon().asked}
    assert asked and not any(there.is_relative_to(project.path) for there in asked)
    assert all(there.is_relative_to(trying.root) for there in asked)


def test_an_older_database_is_migrated_first(trying: Trying, project: Project, tmp_path: Path):
    home = trying.configure(project)
    Store.open(home.database, chain=ours(tmp_path / "ours")).close()
    trying.chain = after_ours(tmp_path / "chain")
    trying.containers.problems = lambda: ["Docker: it isn't running. Start Docker"]
    assert trying(project.path, "A title").code == 1 and not home.copies.exists()  # its own checks come first
    del trying.containers.problems
    said = trying(project.path, "A title\n" + plan(f"echo one > one\n{HAND_IN}"))
    assert said.code == 0, said.out
    [copy] = home.copies.iterdir()
    assert "from version 1 to 3" in said.out and str(copy) in said.out


def test_a_newer_database_is_refused(trying: Trying, project: Project):
    home = trying.configure(project)
    with Store.open(home.database) as store, store.transaction() as con:
        con.execute("PRAGMA user_version = 7")
    said = trying(project.path, "A title")
    assert said.code == 1 and "Update swarm.cafe" in said.out
    assert trying.containers.jobs == []


@pytest.mark.parametrize("text", ["", "\n\nOnly a description\n"])
def test_a_task_needs_a_title(trying: Trying, project: Project, text: str):
    said = trying(project.path, text)
    assert said.code == 1 and "task.md" in said.out and "first line" in said.out
    assert not trying.root.exists()


def test_what_isnt_a_repository_is_refused(trying: Trying, tmp_path: Path):
    said = trying(tmp_path / "nothing", "A title")
    assert said.code == 1 and "nothing" in said.out and not trying.root.exists()


def test_another_repository_with_the_same_folder_name(trying: Trying, project: Project, tmp_path: Path):
    trying.configure(project)
    (tmp_path / "elsewhere").mkdir()
    other = Project(tmp_path / "elsewhere" / "shop")
    said = trying(other.path, "A title")
    assert said.code == 1 and "try-shop" in said.out and str(project.path) in said.out
    assert trying.containers.jobs == []
    assert trying(project.path, "A title\n" + plan(f"echo one > one\n{HAND_IN}")).code == 0
    jobs = len(trying.containers.jobs)
    said = trying(other.path, "A title")  # also when a copy is there
    assert said.code == 1 and str(project.path) in said.out and len(trying.containers.jobs) == jobs


def test_an_address_that_isnt_served(trying: Trying, project: Project):
    """It was changed by hand, and there is no copy that says whose namespace it is."""
    file = trying.configure(project).settings / "project.yaml"
    before = file.read_text()
    by_hand = "https://me:a-password@example.com/shop.git"
    file.write_text(before.replace(f"git://127.0.0.1:1{project.path}", by_hand))
    assert file.read_text() != before
    said = trying(project.path, "A title")
    assert said.code == 1 and "None" not in said.out and trying.containers.jobs == []
    assert "the address https://example.com/shop.git" in said.out and str(file) in said.out
    assert "a-password" not in said.out + said.err
    file.write_text(file.read_text().replace(by_hand, daemon().address(project.path)))
    assert trying(project.path, "A title\n" + plan(f"echo one > one\n{HAND_IN}")).code == 0


def without_gates(project: Project) -> None:
    project.git("rm", "--quiet", "justfile", "swarm.yaml")
    project.git("commit", "--quiet", "-m", "No gates")


def test_the_first_time_it_says_where_the_settings_are(trying: Trying, project: Project):
    """The project has no `just check`, which is what runs without settings."""
    without_gates(project)
    trying.providers = REAL
    said = trying(project.path, "A title")
    home = Home(trying.root, "try-shop").project("project")
    assert said.code == 1 and "just check" in said.out and "justfile" in said.out and str(home.of.settings) in said.out
    assert settings_of(home, REAL).repository.address == daemon().address(home.of.folder / "repository.git")
    assert "# any text" in (home.settings / "project.yaml").read_text()  # with all explanations


@pytest.mark.parametrize(
    ("command", "files", "missing"),
    [
        ("just check", {}, True),
        ("just check", {"justfile": "test:\n    true\n"}, True),
        ("just check", {"justfile": "check *args: build\n    true\n"}, False),
        ("just check", {"Justfile": "@check:\n    true\n"}, False),
        ("just check", {"justfile": "import 'more.just'\n"}, False),
        ("sh check.sh", {}, False),
        ("sh tests.sh", {}, True),
        ("./run/tests --all", {}, True),
        ("./run/tests --all", {"run/tests": "true\n"}, False),
        ("cargo test", {}, False),
        ("sh check.sh; echo done", {}, False),
        ("sh tests.sh||true", {}, False),
        ("(./run/tests)", {}, False),
        ("just check && echo done", {}, False),
        ("CARGO_TARGET_DIR=out/x cargo test", {}, False),
    ],
)
def test_whether_checks_command_is_in_the_project(project: Project, command: str, files: dict[str, str], missing: bool):
    without_gates(project)
    if files:
        project.save(files, "more")
    assert (try_task.missing(command, project.path, "main") is not None) == missing


def test_a_repository_with_checks_of_its_own(tmp_path: Path):
    """The recipe runs in its folder, and still imports what is here."""
    (tmp_path / "checks").mkdir()
    for name in ("__init__.py", "try_task.py"):
        (tmp_path / "checks" / name).write_text("raise SystemExit('the wrong checks')\n")
    command = ["just", "--justfile", str(stamp.ROOT / "justfile"), "try-task", "--help", "x"]
    said = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True)
    assert said.returncode == 0, said.stderr
    assert "just try-task" in said.stdout


def test_damaged_sign_ins_are_refused(trying: Trying, project: Project):
    file = trying.configure(project).of.folder / "sign-ins.json"
    file.write_text("{")
    said = trying(project.path, "A title")
    assert said.code == 1 and str(file) in said.out and "Remove it" in said.out


def test_a_question_is_printed_and_its_answer_reaches_the_coder(trying: Trying, project: Project):
    home = trying.configure(project)
    task = "A title\n" + plan(f"echo one > one\nswarm ask dev_lead 'Which colour?'\nnext run\nswarm ticket\n{HAND_IN}")
    said = trying(project.path, task, stdin="\nDark green\n")
    assert said.code == 0 and "Which colour?" in said.out
    with_answer = [file for file in home.runs.glob("*.ndjson") if "The owner answered: Dark green" in file.read_text()]
    assert len(with_answer) == 1


def test_the_coder_can_write_and_react(trying: Trying, project: Project):
    home = trying.configure(project)
    react = "swarm react $(swarm message '#general' Hello | tr -dc 0-9) 👍"
    lines = f"swarm message '#3' 'It is nearly done'\n{react}\necho one > one\n{HAND_IN}"
    said = trying(project.path, "A title\n" + plan(lines))
    assert said.code == 0, said.out
    there = SwarmUnderTest(trying.root, trying.containers, [], namespace=home.namespace)
    there.open()
    assert there.all("SELECT author, text FROM chat_message WHERE told IS NULL ORDER BY id") == [
        ("Ada", "It is nearly done"),
        ("Ada", "Hello"),
    ]
    assert there.all("SELECT author, emoji FROM chat_reaction") == [("Ada", "👍")]
    there.close()


def test_without_an_answer_it_goes_on_the_next_time(trying: Trying, project: Project):
    trying.configure(project)
    task = "A title\n" + plan(f"echo one > one\nswarm ask dev_lead 'Which colour?'\nnext run\n{HAND_IN}")
    said = trying(project.path, task)
    assert said.code == 1 and "Which colour?" in said.out and "git -C" not in said.out
    said = trying(project.path, task, stdin="Dark green\n")
    assert said.code == 0 and "Which colour?" in said.out and "swarm/epic-1" in said.out


def test_after_ctrl_c_it_goes_on_and_an_older_task_does_not(trying: Trying, project: Project):
    home = trying.configure(project)
    older = "Older\n" + plan("touch older; sleep 1000")
    said = trying(project.path, older, stops_with="older")
    assert said.code == 1 and "The same command goes on with it" in said.out
    task = "Newer\n" + plan(f"echo half > half; touch newer; sleep 1000\nnext run\ncat half\n{HAND_IN}")
    assert trying(project.path, task, stops_with="newer").code == 1
    said = trying(project.path, task)
    assert said.code == 0
    there = SwarmUnderTest(trying.root, trying.containers, [], namespace=home.namespace)
    there.open()
    titles = "SELECT v.title, t.state FROM ticket t JOIN version v ON v.ticket = t.id WHERE t.level = 'task'"
    assert sorted(there.all(titles)) == [("Newer", "done"), ("Older", "cancelled")]
    there.close()


def test_the_sign_in_comes_from_the_namespace_default(trying: Trying, project: Project):
    home = trying.configure(project)
    trying.variables = {}
    said = trying(project.path, "A title")
    assert said.code == 1 and "SCRIPTED_SIGN_IN" in said.out and "swarmcafe login scripted" in said.out
    Home(trying.root, "default").save_sign_in("scripted", "yours")
    assert trying(project.path, "A title\n" + plan(f"echo one > one\n{HAND_IN}")).code == 0
    assert home.sign_in("scripted") == "yours"


def test_a_refused_sign_in_ends_it(trying: Trying, project: Project):
    trying.configure(project)
    refused = 'fail {"code": -32000, "message": "Authentication required"}'
    said = trying(project.path, "A title\n" + plan(refused))
    assert said.code == 1 and "SCRIPTED_SIGN_IN" in said.out


def test_it_goes_on_after_the_account_was_loaded_up(trying: Trying, project: Project):
    """Nobody knows when its limit resets, so a small request finds out."""
    home = trying.configure(project)
    trying.variables = {"SCRIPTED_SIGN_IN": "used-up"}

    def asked() -> int:
        return len(list(home.of.trials.glob("account-*")))

    def load_up() -> None:
        until(lambda: list(home.halted.glob("*/state.json")))
        (home.caches / "scripted" / "loaded-up").touch()
        trying.clock.ahead += BETWEEN + timedelta(minutes=1)
        if not ended.wait(60):
            ctrl_c()  # else it would wait forever

    ended = threading.Event()
    threading.Thread(target=load_up).start()
    used_up = """fail {"code": -32003, "message": "You've hit your session limit"}"""
    said = trying(project.path, "A title\n" + plan(f"echo half > half\n{used_up}\n{HAND_IN}"))
    ended.set()
    assert said.code == 0, said.out
    assert "is used up since" in said.out and "can be used again" in said.out and asked() == 1
    assert trying.containers.there == {}
