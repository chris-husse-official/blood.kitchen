"""`projects`, `logout` and the chat in `#help`, beside a swarm that runs or not, and starting without any."""

import shutil
import signal
import subprocess
from collections.abc import Generator
from pathlib import Path
from threading import Event

import pytest

from swarm_cafe import letters
from swarm_cafe.chat.reading import Place
from swarm_cafe.chat.team import HELP, HUMAN
from swarm_cafe.projects.commands import orders
from swarm_cafe.projects.store import Refusal
from swarm_cafe.runner.swarm import Swarm
from tests.repo.conftest import Project
from tests.support.commands import Commands, read_until
from tests.support.git_daemon import holding, is_waiting, serve
from tests.support.projects import Together, running, together
from tests.support.swarms import HAND_IN, configure

NOW, LATER = "The swarm does it now.", "The next start of the swarm does it."


class You:
    """At the command line, beside a swarm that runs or not."""

    def __init__(self, there: Together, runs: bool = True):
        self.there = there
        self.swarmcafe = Commands(there.root / "home")
        self.runs = runs
        if not runs:
            there.close()

    def __call__(self, *words: str, stdin: str = "") -> str:
        """What it prints. It has to work."""
        said = self.swarmcafe(*words, stdin=stdin)
        assert (said.code, said.err) == (0, ""), said.err
        return said.out

    def asks(self, *words: str, stdin: str = "") -> str:
        """For something that the swarm does. Then it has done it."""
        said = self("projects", *words, stdin=stdin)
        assert (NOW if self.runs else LATER) in said and ("swarmcafe serve" in said) != self.runs
        assert len(orders(self.there.home)) == 1
        self.start()
        self.there.until(lambda: not orders(self.there.home))
        return said

    def refused(self, *words: str, stdin: str = "") -> str:
        """Why. Nothing is asked of the swarm."""
        before = orders(self.there.home)
        said = self.swarmcafe("projects", *words, stdin=stdin)
        assert said.code == 1 and orders(self.there.home) == before, words
        return said.err

    def start(self) -> None:
        if not self.runs:
            self.there.open()
            self.runs = True

    def until_ready(self, name: str) -> None:
        """Its loop runs."""
        self.there.until(lambda: self.there.states().get(name) == "ready" and self.there.is_open(name))

    def again(self, *words: str, stdin: str = "") -> str:
        """The swarm is killed after it has done this, and before it has saved that. Gives back what you're told
        afterwards."""
        self("projects", *words, stdin=stdin)
        ((_, file),) = orders(self.there.home)
        kept = file.read_bytes()
        self.there.until(lambda: not orders(self.there.home))
        self.there.restart()
        before = len(self.there.told())
        file.write_bytes(kept)
        self.there.until(lambda: not orders(self.there.home))
        return "\n".join(self.there.told()[before:])


@pytest.fixture
def open_swarm(tmp_path: Path) -> Generator[Together]:
    with together(tmp_path, "shop") as there:
        yield there


@pytest.fixture
def you(open_swarm: Together) -> You:
    return You(open_swarm)


@pytest.fixture(params=[True, False], ids=["running", "stopped"])
def either(open_swarm: Together, request: pytest.FixtureRequest) -> Generator[You]:
    """While the swarm runs, and while it doesn't."""
    there = You(open_swarm, request.param)
    yield there
    there.start()


def imported(root: Path, name: str) -> Project:
    """One that the scripted agent can import."""
    there = Project(root / name)
    there.save({"check.sh": "true\n", "verify.sh": "true\n"}, "a check")
    return there


# ---- which there are ------------------------------------------------------------------------------------------------


def test_it_shows_all_of_them(either: You):
    said = either("projects")
    address = either.there.projects["shop"].address
    assert said == f"shop: ready\n  shop (adopted): {address}\n"


def test_an_archived_one_is_hidden_unless_you_ask(either: You):
    either.asks("archive", "shop")
    said = either("projects")
    assert "shop: archived" not in said and "1 archived. `swarmcafe projects --archived` shows that too" in said
    assert "shop: archived" in either("projects", "--archived")


def test_it_says_why_one_does_not_run(tmp_path: Path):
    with together(tmp_path, "shop", main_branch=7) as there:
        said = You(there)("projects")
        assert said.startswith("shop: wrong\n    settings: shop/project.yaml: ") and "branch: 7" in said


def test_before_the_first_start(swarmcafe: Commands, project: Project):
    said = swarmcafe("projects")
    assert said.code == 1 and "there is no namespace default" in said.err
    swarmcafe.configure(None)
    said = swarmcafe("projects")
    assert said.code == 0 and "there is none. Add one with `swarmcafe projects add <address>#<branch>`" in said.out
    swarmcafe.configure(project.address)
    assert swarmcafe("projects").out.startswith("shop: new. The next start of the swarm begins with it\n")
    assert not swarmcafe.home().shared_database.exists()


# ---- adding ---------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R1.2-5")
def test_a_new_project(either: You):
    api = imported(either.there.root, "api")
    api.git("branch", "trunk")
    said = either.asks("add", f"{api.address}#trunk")
    assert "The project api can be added" in said and "says in #help how that went" in said
    either.until_ready("api")
    assert f"api (imported): {api.address}" in either("projects")
    assert either.there["api"].settings.repository.branch == "trunk"


@pytest.mark.rule("R9.3-5")
def test_a_new_project_with_two_repositories_and_a_name(either: You):
    web, api = imported(either.there.root, "web"), imported(either.there.root, "api")
    either.asks("add", web.address, f"{api.address}#main", "--name", "both")
    assert [one.name for one in either.there.shown("both").repositories] == ["web", "api"]
    either.until_ready("both")


def test_what_cannot_be_added(either: You):
    api, shop = imported(either.there.root, "api"), either.there.projects["shop"]
    for words, reasons in {
        (str(api.path),): ["a local folder can't be a project"],
        ("https://me:s3cret@example.com/api",): ["leave the password out"],
        (f"{api.address}#develop",): ["there is no branch develop"],
        ("git://127.0.0.1:9/api.git",): ["git://127.0.0.1:9/api.git"],
        (shop.address,): ["it's there already as shop"],
        (api.address, f"{api.address}#main"): ["was given twice"],
        (api.address, "--name", "shop"): ["there is a project shop already"],
        (api.address, "--name", "My Shop"): ["can't be the name of a project"],
        (): ["address"],
    }.items():
        said = either.refused("add", *words)
        assert all(reason in said for reason in reasons) and "s3cret" not in said, said
    assert not (either.there.home.settings / "api").exists()


def test_two_that_wait_have_two_names(you: You):
    """Also when nobody has taken in the first one yet."""
    for folder in ("one", "two"):
        (you.there.root / folder).mkdir()
    first, second = imported(you.there.root / "one", "api"), imported(you.there.root / "two", "api")
    assert "The project api can" in you("projects", "add", first.address)
    assert "it's there already as api" in you.refused("add", first.address)
    assert "The project api-2 can" in you("projects", "add", second.address)
    said = you("projects")
    assert f"- add api, with {first.address}\n- add api-2, with {second.address}\n" in said
    you.there.tick()
    assert you.there.states().keys() == {"api", "api-2", "shop"} and "asked for" not in you("projects")


@pytest.mark.rule("R9.3-5")
def test_another_repository_for_a_project(either: You):
    api = imported(either.there.root, "api")
    said = either.asks("add-repository", "shop", f"{api.address}#main")
    assert "api can be added to shop, which works on as before" in said
    either.there.until(lambda: len(either.there.shown("shop").repositories) == 2 and either.there.is_open("shop"))
    assert "there is no project velvet" in either.refused("add-repository", "velvet", api.address)
    assert "is in shop already" in either.refused("add-repository", "shop", api.address)


def test_what_is_refused_only_by_the_swarm_is_told(you: You):
    """It was right when you asked for it."""
    api = imported(you.there.root, "api")
    you.there.close()
    you.runs = False
    you("projects", "add", api.address)
    configure(you.there.home, api.address, name="other")
    you.start()
    you.there.until(lambda: not orders(you.there.home))
    (told,) = [one for one in you.there.told() if "You asked to" in one]
    assert told.startswith(f"You asked to add api, with {api.address}. That can't be done: ")
    assert "it's there already as other" in told and "api" not in you.there.states()


# ---- adopting, archiving and deleting -------------------------------------------------------------------------------


@pytest.mark.rule("R9.3-2")
@pytest.mark.parametrize("runs", [True, False], ids=["running", "stopped"])
def test_a_repository_is_adopted(tmp_path: Path, runs: bool):
    with running(Together(tmp_path)) as there:
        there.sign_in()
        there.imports(web := imported(tmp_path, "web"), imported(tmp_path, "api"))
        there.until(lambda: there.is_open("shop"))
        you = You(there, runs)
        assert "Say which one: web and api" in you.refused("adopt", "shop")
        assert "there is no repository velvet in shop" in you.refused("adopt", "shop", "velvet")
        assert "#help says which one it is" in you.asks("adopt", "shop", "web")
        assert "That is epic 1 of shop. It's Ready already" in there.told()[-1]
        assert there["shop"].one("SELECT title FROM version WHERE ticket = 1") == "Adopt web"
        assert web.git("status", "--porcelain") == ""


def test_an_adopted_one_is_not_adopted_again(either: You):
    assert "shop is adopted already" in either.refused("adopt", "shop")


def test_archived_and_back_and_deleted(either: You):
    there = either.there
    assert "Archive shop first" in either.refused("delete", "shop", stdin="shop\n")
    assert "shop isn't archived" in either.refused("unarchive", "shop")
    either.asks("archive", "shop")
    there.until_settled("shop")
    assert there.states() == {"shop": "archived"}
    assert "archived already" in either.refused("archive", "shop")
    either.asks("unarchive", "shop")
    either.until_ready("shop")
    either.asks("archive", "shop")
    there.until_settled("shop")
    for typed in ("", "velvet\n"):
        assert "Type its name, shop, to confirm it" in either.refused("delete", "shop", stdin=typed)
    said = either.asks("delete", "shop", stdin="shop\n")
    assert "The remote isn't touched" in said
    there.until(lambda: there.states() == {})
    assert not there.home.project("shop").folder.exists() and "The project shop is deleted" in there.told()[-1]


def test_one_that_is_not_there(either: You):
    for words in (("archive", "velvet"), ("unarchive", "velvet"), ("delete", "velvet"), ("adopt", "velvet")):
        assert "there is no project velvet, only shop" in either.refused(*words)


def test_nobody_writes_to_an_archived_one(you: You):
    you.asks("archive", "shop")
    said = you.swarmcafe("chat", "--project", "shop", "write", "#general", "Hello")
    assert said.code == 1 and "`swarmcafe projects unarchive shop` lets it go on" in said.err
    assert "nothing new" in you("chat", "--project", "shop")  # but it can be read


# ---- one command after another, for the same project ----------------------------------------------------------------


def given(there: Together, first: str, what: str) -> tuple[tuple[str, ...], str]:
    """What you type for this command, and then. `first`: the one before."""
    name = "api" if first == "add" else "shop"
    match what:
        case "add":
            return (what, there.projects[name].address), ""
        case "add-repository":
            return (what, name, there.projects["more"].address), ""
        case "adopt" if first == "add-repository":
            return (what, name, "more"), ""
        case _:
            return (what, name), f"{name}\n"


@pytest.fixture(params=[True, False], ids=["running", "stopped"])
def waits(tmp_path: Path, first: str, request: pytest.FixtureRequest) -> Generator[You]:
    """The first command still waits, for a project that can be adopted."""
    with running(Together(tmp_path)) as there:
        there.sign_in()
        for name in ("shop", "api", "more"):
            there.projects[name] = imported(tmp_path, name)
        there.imports(there.projects["shop"])
        there.until(lambda: there.is_open("shop"))
        you = You(there)
        if first in ("unarchive", "delete"):
            you.asks("archive", "shop")
            there.until_settled("shop")
        if not request.param:
            there.close()
            you.runs = False
        words, stdin = given(there, first, first)
        you("projects", *words, stdin=stdin)
        yield you
        you.start()


@pytest.mark.parametrize(
    ("first", "reasons"),
    {
        "add": {
            "add": "it's there already as api",
            "add-repository": "api is still being imported. Add more once that is done",
            "adopt": "api is still being imported. Adopt it once that is done",
            "unarchive": "api isn't archived",
            "delete": "Archive api first",
        },
        "add-repository": {
            "add": "it's there already as shop",
            "add-repository": "other repositories are being added to shop",
            "adopt": "more is still being added to shop. Adopt it once that is done",
            "unarchive": "shop isn't archived",
            "delete": "Archive shop first",
        },
        "adopt": {
            "add": "it's there already as shop",
            "unarchive": "shop isn't archived",
            "delete": "Archive shop first",
        },
        "archive": {
            "add": "shop is archived, unarchive it",
            "add-repository": "shop is archived. Unarchive it first",
            "adopt": "shop is archived. Unarchive it first",
            "archive": "shop is being archived already",
        },
        "unarchive": {
            "add": "it's there already as shop",
            "add-repository": "shop is being unarchived. Add more once that is done",
            "unarchive": "shop is being unarchived already",
        },
        "delete": {
            "add": "it's there as shop, which is being deleted",
            "add-repository": "shop is being deleted",
            "adopt": "shop is being deleted",
            "archive": "shop is being deleted",
            "unarchive": "shop is being deleted",
            "delete": "shop is being deleted",
        },
    }.items(),
    ids=lambda one: one if isinstance(one, str) else "refused",
)
def test_what_is_refused_while_another_one_waits(waits: You, first: str, reasons: dict[str, str]):
    """With the true reason."""
    for second, reason in reasons.items():
        words, stdin = given(waits.there, first, second)
        assert reason in waits.refused(*words, stdin=stdin), second


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("add", "archive"),
        ("add-repository", "archive"),
        ("adopt", "add-repository"),
        ("adopt", "adopt"),  # it's the same epic
        ("adopt", "archive"),
        ("archive", "unarchive"),
        ("archive", "delete"),
        ("unarchive", "adopt"),
        ("unarchive", "archive"),
        ("unarchive", "delete"),
    ],
)
def test_the_last_one_counts_while_another_one_waits(waits: You, first: str, second: str):
    there, name = waits.there, "api" if first == "add" else "shop"
    words, stdin = given(there, first, second)
    waits("projects", *words, stdin=stdin)
    waits.start()
    there.until(lambda: not orders(there.home))
    match second:
        case "archive":
            there.until_settled(name)
            assert there.states()[name] == "archived"
        case "delete":
            there.until(lambda: name not in there.states())
        case "add-repository":
            there.until(lambda: len(there.shown(name).repositories) == 2)
        case _:
            waits.until_ready(name)
    if "adopt" in (first, second):
        assert any("That is epic 1 of shop" in one for one in there.told())
    assert not [one for one in there.told() if "can't be done" in one]


@pytest.mark.parametrize("runs", [True, False], ids=["running", "stopped"])
@pytest.mark.parametrize("second", ["archive", "delete", "adopt", "unarchive", "add-repository"])
def test_while_its_remote_is_asked(tmp_path: Path, runs: bool, second: str):
    """It's being unarchived, and the swarm has begun with that."""
    with together(tmp_path, "shop") as there:
        you, remote = You(there), there.projects["shop"].path / ".git"
        you.asks("archive", "shop")
        there.until_settled("shop")
        with holding(remote):
            you.asks("unarchive", "shop")
            there.until(lambda: is_waiting(remote))
            if not runs:
                there.close()
                you.runs = False
            match second:
                case "unarchive":
                    assert "shop is being unarchived already" in you.refused(second, "shop")
                case "add-repository":
                    more = imported(tmp_path, "more")
                    assert "shop is being unarchived. Add" in you.refused(second, "shop", more.address)
                case "adopt":
                    assert "shop is adopted already" in you.refused(second, "shop")
                case _:
                    you("projects", second, "shop", stdin="shop\n")
            if not runs:
                there.open(settled=False)
                you.runs = True
            if second in ("archive", "delete"):  # nobody waits for the answer any more
                there.until(lambda: not orders(there.home))
                there.until_settled("shop")
                assert there.states() == ({"shop": "archived"} if second == "archive" else {})
        if second not in ("archive", "delete"):
            you.until_ready("shop")
        assert not [one for one in there.told() if "can't be done" in one]


def test_a_name_that_is_being_deleted(you: You):
    you.asks("archive", "shop")
    you.there.until_settled("shop")
    you("projects", "delete", "shop", stdin="shop\n")
    api = imported(you.there.root, "api")
    assert "shop is being deleted. Give the new one another name" in you.refused("add", api.address, "--name", "shop")


def test_several_in_a_row_before_the_next_start(open_swarm: Together):
    """Each counts on the one before, also for a project that nobody has begun with."""
    you = You(open_swarm, runs=False)
    api = imported(open_swarm.root, "api")
    you("projects", "add", api.address)
    for what in ("archive", "unarchive", "archive"):
        you("projects", what, "api")
        you("projects", what, "shop")
    you("projects", "delete", "api", stdin="api\n")
    you.start()
    open_swarm.until(lambda: not orders(open_swarm.home) and open_swarm.states() == {"shop": "archived"})
    assert not [one for one in open_swarm.told() if "can't be done" in one]


def test_an_archived_one_adopts_nothing_while_it_ends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Its loop still finishes a merge then."""
    with running(Together(tmp_path)) as there:
        there.sign_in()
        there.imports(imported(tmp_path, "shop"))
        there.until(lambda: there.is_open("shop"))
        ends = Event()
        finish = Swarm.finish
        monkeypatch.setattr(Swarm, "finish", lambda self, how: finish(self, how) or not ends.is_set())
        there.outer.archive("shop")
        there.tick()
        assert there.is_open("shop")
        with pytest.raises(Refusal, match="shop doesn't run now: archived"):
            there.outer.adopt("shop", None)
        you = You(there)
        you("projects", "unarchive", "shop")
        you("projects", "adopt", "shop")
        there.tick()
        assert [one.what for one, _ in orders(there.home)] == ["adopt"]  # it waits until the project runs again
        ends.set()
        there.until(lambda: not orders(there.home))
        assert "That is epic 1 of shop" in there.told()[-1] and there.states() == {"shop": "ready"}


# ---- the backup -----------------------------------------------------------------------------------------------------


@pytest.mark.rule("R9.4-2")
def test_a_backup_is_named(either: You):
    remote = either.there.root / "backup.git"
    subprocess.run(["git", "init", "--quiet", "--bare", "--initial-branch=main", str(remote)], check=True)
    said = either.asks("backup", address := serve(remote))
    assert "has to be private" in said
    settings = either.there.home.settings

    def commit(repository: Path) -> str:
        command = ["git", f"--git-dir={repository}", "rev-parse", "--verify", "--quiet", "main"]
        return subprocess.run(command, capture_output=True, text=True, check=False).stdout

    either.there.until(lambda: commit(remote) == commit(settings / ".git") != "")
    assert f"backup: {address}\n" in (settings / "shared.yaml").read_text()
    either.there.restart()
    assert either.there.states() == {"shop": "ready"}


def test_what_cannot_be_a_backup(either: You):
    reading = Project(either.there.root / "theirs")
    for address, reason in {
        str(reading.path): "a local folder can't be a project",
        "https://me:s3cret@example.com/x": "leave the password out",
        "git://127.0.0.1:9/x.git": "git://127.0.0.1:9/x.git: ",
        serve(reading.path / ".git", pushing=False): "you can read it, but not push",
    }.items():
        said = either.refused("backup", address)
        assert reason in said and "s3cret" not in said


# ---- killed in the middle -------------------------------------------------------------------------------------------


def test_what_was_done_is_not_done_again(you: You):
    """You're told nothing about it either."""
    api, more = imported(you.there.root, "api"), imported(you.there.root, "more")
    assert "You asked" not in you.again("add", api.address)
    you.until_ready("api")
    assert "You asked" not in you.again("add-repository", "api", more.address)
    you.there.until(lambda: len(you.there.shown("api").repositories) == 2 and you.there.is_open("api"))
    assert "You asked" not in you.again("archive", "shop")
    you.there.until_settled("shop")
    assert "You asked" not in you.again("unarchive", "shop")
    you.until_ready("shop")
    you.asks("archive", "shop")
    you.there.until_settled("shop")
    assert "You asked" not in you.again("delete", "shop", stdin="shop\n")
    you.there.until(lambda: you.there.states().keys() == {"api"})


# ---- #help ----------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R3.1-4")
def test_chat_without_a_project_is_help(either: You):
    said = either("chat")
    assert "nothing new" in said and "This is #help. `swarmcafe chat --project <name>`" in said and ": shop." in said
    either("chat", "write", "#help", "What is an epic?")
    assert letters.read(either.there.home.project("shop").chat) == []
    either.start()
    either.there.until(lambda: ("assistant", "Fine") in either.there.shared.help())
    assert "Fine" in either("chat")
    thread = str(either.there.outer.help.chat.messages(Place(HELP))[0].id)
    said = either("chat", "read", thread)
    assert "What is an epic?" in said and "Fine" in said
    assert "Fine" not in either("chat")  # it's read, also before the swarm knows that
    assert "What is an epic?" in either("chat", "search", "epic")
    either("chat", "react", thread, "👍")
    either("chat", "write", thread, "And a story?")
    either.there.until(lambda: len(either.there.thread(int(thread))) == 4)
    assert either.there.thread(int(thread))[2] == (HUMAN, "And a story?")


def test_what_help_does_not_have(either: You):
    for words, reasons in {
        ("write", "#dev", "Hi"): ["there is no channel #dev", "#help"],
        ("write", "#12", "Hi"): ["there are no tickets in #help", "--project <name>"],
        ("read", "99"): ["there is no message 99", '`swarmcafe chat read "#help"`'],
    }.items():
        said = either.swarmcafe("chat", *words)
        assert said.code == 1 and all(reason in said.err for reason in reasons), said.err
    said = either.swarmcafe("chat", "--project", "velvet")
    assert said.code == 1 and "there is no project velvet, only shop" in said.err


def test_no_command_writes_a_token_into_a_file(either: You):
    token = "sk-ant-oat01-" + "aB3dE5fG7h" * 5
    either("chat", "write", "#help", f"Use {token} for claude")
    for file in either.there.home.root.rglob("*"):
        assert not file.is_file() or token.encode() not in file.read_bytes(), file


@pytest.mark.rule("R8.1-4")
@pytest.mark.parametrize("runs", [True, False], ids=["running", "stopped"])
def test_tickets_and_chat_of_the_project_you_name(tmp_path: Path, runs: bool):
    with together(tmp_path, "api", "shop") as there:
        there["api"].epic(HAND_IN)
        you = You(there, runs)
        assert "There is no open epic" in you("tickets", "--project", "shop")
        assert "An epic" in you("tickets", "--project", "api") and "An epic" in you("tickets", "--project=api", "1")
        said = you.swarmcafe("tickets")
        assert said.code == 1 and "there are several projects, api and shop" in said.err and "--project" in said.err
        you("chat", "--project", "api", "write", "#general", "Hello")
        you.start()
        there.until(lambda: there["api"].said("#general"))
        assert there["shop"].said("#general") == []


# ---- starting and checking ------------------------------------------------------------------------------------------


@pytest.mark.rule("R1.2-1")
def test_serve_without_a_project(swarmcafe: Commands, project: Project):
    """And one can be added while it runs."""
    project.save({"verify.sh": "true"}, "a whole suite")
    swarmcafe.configure(None)
    swarmcafe.home().save_sign_in("scripted", "right")
    with swarmcafe.serving() as serving:
        read_until(serving, "is running")
        assert NOW in swarmcafe("projects", "add", project.address).out
        read_until(serving, "for you: ")
        assert "project: ready" in swarmcafe("projects").out
        serving.send_signal(signal.SIGINT)
        assert serving.wait(60) == 0


@pytest.mark.rule("R1.2-1")
def test_serve_without_an_account(swarmcafe: Commands, project: Project):
    swarmcafe.configure(project.address)
    project.save({"verify.sh": "true"}, "a whole suite")
    said = swarmcafe.start()
    assert (said.code, said.err) == (0, "") and "`swarmcafe login scripted`" in swarmcafe.told()
    assert "shop: ready" in swarmcafe("projects").out


@pytest.mark.rule("R1.2-6")
def test_serve_without_docker_is_refused(ready: Commands):
    ready.machine().wrong = ["Docker: it isn't running. Start Docker"]
    said = ready("serve")
    assert said.code == 1 and "Docker: it isn't running. Start Docker" in said.err
    assert not ready.home().shared_database.exists()


@pytest.mark.rule("R1.1-3")
def test_check_goes_through_all_projects(ready: Commands, project: Project):
    configure(ready.home(), "git://127.0.0.1:9/api.git", name="api", main_branch=7)
    said = ready("check")
    assert said.code == 1
    api, shop = said.out.split("The project shop:")
    assert "The project api:" in api and "api/project.yaml: repositories[0].branch: 7" in api
    assert "project: ready" in shop and "tools: ready" in shop
    shutil.rmtree(ready.home().settings / "api")
    assert ready("check").code == 0


def test_check_without_a_project_is_no_failure(swarmcafe: Commands):
    swarmcafe.configure(None)
    said = swarmcafe("check")
    assert said.code == 0 and "project: there is none. Add one with `swarmcafe projects add" in said.out


# ---- the accounts ---------------------------------------------------------------------------------------------------


@pytest.mark.rule("R1.2-5")
def test_login_works_while_it_runs(swarmcafe: Commands, project: Project):
    """And then the work begins."""
    swarmcafe.configure(project.address)
    project.save({"verify.sh": "true"}, "a whole suite")
    with swarmcafe.serving() as serving:
        read_until(serving, "is running")
        assert swarmcafe("chat", "write", "#help", "What is an epic?").code == 0
        assert swarmcafe("login", "scripted", stdin="right").code == 0
        while "Fine" not in swarmcafe("chat").out:
            assert serving.poll() is None
        serving.send_signal(signal.SIGINT)
        assert serving.wait(60) == 0


@pytest.mark.rule("R1.2-5")
def test_logout(either: You):
    """Nobody starts to work with it any more, and that counts at once."""
    home = either.there.home
    assert "The sign-in for scripted is removed" in either("logout", "scripted")
    assert home.sign_in("scripted") is None and home.sign_in("other") is not None
    either.start()
    message = either.there.asks("What is an epic?")
    either.there.until(lambda: len(either.there.thread(message)) == 2)
    assert "no account is connected for scripted" in either.there.thread(message)[1][1]
    said = either.swarmcafe("logout", "scripted")
    assert said.code == 1 and "no account is connected for scripted, only other" in said.err


def test_logout_from_github(swarmcafe: Commands):
    """One app for each owner, or all of it."""
    swarmcafe.configure(None)
    home = swarmcafe.home()
    for name in ("scripted", "github", "github:acme", "github:globex"):
        home.save_sign_in(name, "{}")
    assert "github:acme is removed" in swarmcafe("logout", "github", "Acme/shop").out
    assert list(home.sign_ins()) == ["scripted", "github", "github:globex"]
    said = swarmcafe("logout", "github", "acme/shop")
    assert said.code == 1 and "no account is connected for what acme has on GitHub" in said.err
    assert swarmcafe("logout", "github").code == 0 and list(home.sign_ins()) == ["scripted"]
    for words in (("my-token",), ("scripted", "my-token"), ("github", "my-token")):
        said = swarmcafe("logout", *words)
        assert said.code == 1 and "my-token" not in said.out + said.err


def test_the_help_says_how_long_it_is_there(swarmcafe: Commands, capsys: pytest.CaptureFixture[str]):
    with pytest.raises(SystemExit):
        swarmcafe("projects", "--help")
    said = capsys.readouterr().out
    assert "Until there is a website" in said
    for command in ("add ", "add-repository", "adopt", "archive", "unarchive", "delete", "backup"):
        assert f"swarmcafe projects {command}" in said


def test_the_namespace_can_stand_anywhere(swarmcafe: Commands, project: Project):
    swarmcafe.configure(None, "other")
    project.git("branch", "trunk")
    assert swarmcafe("projects", "--namespace", "other", "add", project.address).code == 0
    assert swarmcafe("projects", "add", "--namespace", "other", f"{project.address}#trunk").code == 0
    assert [one.project for one, _ in orders(swarmcafe.home("other"))] == ["project", "project-2"]
    assert not swarmcafe.home().folder.exists()
