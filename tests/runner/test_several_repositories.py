"""Epics of a project with several repositories, and of one that is only imported, so nothing in it shows the swarm."""

import json
import re
import subprocess
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.core.inputs import CiResult, Input
from swarm_cafe.home import Home, write_whole
from swarm_cafe.runner.containers import BuildFailed, Image, Mount
from swarm_cafe.runner.gates import with_just
from swarm_cafe.settings import SCRIPTS, Tools
from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD, PRODUCT_MANAGER
from tests.repo.conftest import Project
from tests.runner.conftest import Opens
from tests.support.containers import Local, Room
from tests.support.swarms import (
    HAND_IN,
    HOLD,
    OWNER,
    SECRET,
    TEAM,
    TOOLS,
    SwarmUnderTest,
    configure,
    own_gates,
    running,
    says,
)

YOU = f"{OWNER['name']} <{OWNER['address']}>"
TOGETHER = """\
echo "in $(pwd)"
ls -d api web gates
test ! -e web/bad || { echo "bad is there"; exit 1; }
"""

type Several = Callable[..., AbstractContextManager[SwarmUnderTest]]


@pytest.fixture
def web(tmp_path: Path) -> Project:
    return Project(tmp_path / "web")


@pytest.fixture
def api(tmp_path: Path) -> Project:
    return Project(tmp_path / "api")


@pytest.fixture
def several(tmp_path: Path, web: Project, api: Project, containers: Local) -> Several:
    """A swarm on both, with these gates in its settings. The repositories themselves have nothing for it."""

    @contextmanager
    def opened(
        check: str = TOGETHER, verify: str = "echo all of it\n", only: tuple[str, ...] = ("api", "web"), **others: Any
    ) -> Generator[SwarmUnderTest]:
        home, addresses = Home(tmp_path / "home", "default"), {"api": api.address, "web": web.address}
        there = [{"name": name, "address": addresses[name]} for name in only]
        others = {"protected": []} | others
        settings = configure(home, addresses[only[0]], repositories=there, **others).settings
        for name, script in zip(SCRIPTS, (check, verify), strict=True):
            write_whole(settings / "gates" / name, script, 0o755)
        home.save_sign_in("scripted", SECRET)
        with running(SwarmUnderTest(home.root, containers, [])) as swarm:
            yield swarm

    return opened


def writes(repository: str, file: str = "one") -> str:
    return f"echo one > {repository}/{file}\n{HAND_IN}"


def log_of(there: SwarmUnderTest, ticket: int, number: int = 1) -> str:
    return (there.home.gates / f"{ticket}-{number}.log").read_text()


def copies(there: SwarmUnderTest) -> dict[str, Path]:
    """The central one of each repository."""
    home = there.home
    return {
        name: home.gates_copy if name == "gates" else one.central.git.repo for name, one in there.worktrees.each.items()
    }


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", f"--git-dir={repo}", *args], check=True, capture_output=True, text=True)
    return done.stdout.strip()


# ---- the epic's folder ----------------------------------------------------------------------------------------------


@pytest.mark.rule("R4.1-5")
def test_the_working_folder_is_the_epics(several: Several):
    """A gate sees all repositories and the gates beside each other, with what the epic changes in any of them."""
    check = TOGETHER + "cat api/one\n"
    with several(check=check) as there:
        epic = there.epic(writes("api"), writes("web", "two"), chained=True, repositories=["api", "web"])
        first, second = there.tasks(epic)
        there.until_done(first, second)
        for task in (first, second):
            _, pwd, *seen = log_of(there, task).splitlines()
            assert Path(pwd.removeprefix("in ")).parent == there.home.worktrees and seen == [
                "api",
                "gates",
                "web",
                "one",
            ]
        api, web = copies(there)["api"], copies(there)["web"]
        assert git(api, "show", f"swarm/epic-{epic}:one") == git(web, "show", f"swarm/epic-{epic}:two") == "one"


def test_a_change_in_another_repository_isnt_handed_in(several: Several):
    with several() as there:
        lines = f"echo one > web/one\necho no > api/no\n{HAND_IN}\nrm api/no\n{HAND_IN}"
        (task,) = there.tasks(there.epic(lines, repositories=["web"]))
        there.until_done(task)
        assert "api/no isn't in web" in there.heard(task)


def test_a_pass_counts_for_all_repositories_and_the_gates(several: Several):
    with several(approval="owner") as there:
        epic = there.epic(writes("web"), repositories=["web"])
        there.until(lambda: there.state(epic) == "blocked")
        assert there.gates(epic, "verify") == [1]
        there.close()
        there.restart()
        there.until(lambda: not there.tick())
        assert there.gates(epic, "verify") == [1]  # nothing is different

        there.close()
        write_whole(there.home.settings / "gates" / "verify", "echo more of it\n", 0o755)
        there.restart()
        there.approve(epic, f"Yes\n\n{says({'changes-wanted': False})}")
        there.until_done(epic)
        first, second = there.all("SELECT command, tree, file FROM gate_run WHERE gate = 'verify' ORDER BY id")
        assert first[0] == second[0] and "more of it" in Path(second[2]).read_text()
        before, after = (there.worktrees.parts(tree) for tree in (first[1], second[1]))
        assert [name for name in before if before[name] != after[name]] == ["gates"]


@pytest.mark.rule("R4.1-5", "R9.4-4")
def test_code_and_check_change_in_one_epic(several: Several):
    """They are tried out together, and cancelled together."""
    with several() as there:
        mains = {name: git(repo, "rev-parse", "origin/main") for name, repo in copies(there).items()}
        stricter = f"echo 'test -e web/one || exit 1' >> gates/check\n{HAND_IN}"
        epic = there.epic(writes("web"), stricter, chained=True, repositories=["web", "gates"])
        code, check = there.tasks(epic)
        there.until_done(code, check)
        assert there.gates(check)[-1] == 1 and "test -e web/one" in git(
            there.home.gates_copy, "show", f"swarm/epic-{epic}:check"
        )
        there.cancel(epic)
        there.until(lambda: not there.tick())
        for name, repo in copies(there).items():
            assert git(repo, "for-each-ref", "refs/heads", "refs/swarm") == ""
            assert git(repo, "rev-parse", "origin/main") == mains[name]
        assert (there.home.settings / "gates" / "check").read_text() == TOGETHER


def test_the_ci_agent_puts_right_what_is_wrong_in_several(several: Several, monkeypatch: pytest.MonkeyPatch):
    """Each commit is in its own repository, and it's known where each fix was."""
    verify = 'test ! -e web/broken && test ! -e api/broken || { echo "broken is there"; exit 1; }\n'
    fixes = "rm web/broken api/broken\nswarm hand-in --fix 'Removed what was broken'"
    with several(verify=verify, approval="owner") as there:
        coders = [f"echo > {name}/broken\necho one > {name}/one\n{HAND_IN}" for name in ("web", "api")]
        text = f"What it's for\n\n```script {CI_AGENT}\n{fixes}\n```"
        epic = there.epic(*coders, chained=True, repositories=["web", "api"], text=text)
        given, hand_in = list[Input](), there.core.hand_in
        monkeypatch.setattr(there.core, "hand_in", lambda one: given.append(one) or hand_in(one))
        there.until(lambda: there.state(epic) == "blocked")
        for name in ("web", "api"):
            copy, branch = copies(there)[name], f"swarm/epic-{epic}"
            assert git(copy, "log", "--format=%s", f"origin/main..{branch}") == "An epic"
            assert git(copy, "diff", "--name-only", f"origin/main..{branch}") == "one"
        fixed = ["Removed what was broken"]
        tip = there.worktrees.tip(epic)
        base = there.worktrees.base(epic, tip, task=False)
        assert there.worktrees.fixes(base, tip) == {"api": fixed, "web": fixed}
        said = there.one("SELECT small_fixes FROM result WHERE kind = 'ci' AND ok = 1")
        assert json.loads(said) == fixed  # it's one, however many repositories it needed
        assert [one.fixed_in for one in given if isinstance(one, CiResult)] == [("api", "web")]


@pytest.mark.rule("R4.1-5")
def test_an_epic_cant_take_the_suite_away(several: Several):
    """Else it would wait in CI for somebody to say what the suite is, and all others behind it."""
    away, back = 'mv gates/verify "$HOME/kept"', 'mv "$HOME/kept" gates/verify'
    with several(approval="owner") as there:
        lines = f"{away}\n{HAND_IN}\n{back}\necho '# more' >> gates/verify\n{HAND_IN}"
        epic = there.epic(lines, repositories=["gates"])
        (task,) = there.tasks(epic)
        there.until(lambda: there.state(epic) == "blocked")
        assert there.gates(task) == [0, 1] and there.gates(epic, "verify") == [1]
        assert "Nothing is handed in, because check failed" in there.heard(task)
        assert "Nothing says any more what the whole suite is" in there.heard(task)


def test_the_ci_agent_cant_take_the_suite_away(several: Several):
    verify = 'test ! -e web/broken || { echo "broken is there"; exit 1; }\n'
    away, back = 'mv gates/verify "$HOME/kept"', 'mv "$HOME/kept" gates/verify'
    fixes = f"rm web/broken\n{away}\nswarm verify\n{back}\nswarm hand-in --fix 'Removed what was broken'"
    with several(verify=verify, approval="owner") as there:
        text = f"What it's for\n\n```script {CI_AGENT}\n{fixes}\n```"
        epic = there.epic(writes("web", "broken"), repositories=["web"], text=text)
        there.until(lambda: there.state(epic) == "blocked" and not there.tick())
        assert there.gates(epic, "verify") == [0, 0, 1] and there.ends(epic, CI_AGENT) == ["handed_in"]
        assert "Nothing says any more what the whole suite is" in there.heard(epic, role=CI_AGENT)


def test_an_epic_in_ci_goes_on_once_main_has_a_suite(several: Several):
    """It began without one, which is no fault of its own."""
    with several(approval="owner") as there:
        suite = there.home.settings / "gates" / "verify"
        there.close()
        suite.unlink()
        there.restart()
        epic = there.epic(writes("web"), repositories=["web"])
        (task,) = there.tasks(epic)
        there.until(lambda: there.state(epic) == "ci" and not there.tick())
        assert there.gates(epic, "verify") == [] and there.gates(task) == [1]
        there.close()
        write_whole(suite, "echo all of it\n", 0o755)
        there.restart()
        there.until(lambda: there.state(epic) == "blocked")
        assert there.gates(epic, "verify") == [1] and there.ends(epic, CI_AGENT) == []


@pytest.mark.parametrize("passes", [True, False], ids=["passes", "fails first"])
def test_a_task_that_waits_for_ci_goes_on_once_main_has_a_suite(several: Several, passes: bool):
    """Its epic only gets main in its own CI, so the task is tested together with it. It stays as it is."""
    with several(approval="owner") as there:
        suite = there.home.settings / "gates" / "verify"
        there.close()
        suite.unlink()
        there.restart()
        coder = f"echo one > web/one\n{HAND_IN} --require-ci\nnext run\necho two > web/two\n{HAND_IN}"
        epic = there.epic(coder, repositories=["web"])
        (task,) = there.tasks(epic)
        there.until(lambda: there.state(task) == "ci" and not there.tick())
        assert there.gates(task, "verify") == []
        there.close()
        write_whole(suite, "echo all of it\n" if passes else "test -e web/two\n", 0o755)
        there.restart()
        there.until(lambda: there.state(epic) == "blocked")
        assert there.gates(task, "verify") == ([1] if passes else [0, 1])
        assert there.gates(epic, "verify") == []  # it has passed on the same content already
        assert there.ends(task) == ["handed_in"] * (1 if passes else 2)


# ---- whose commits they are -----------------------------------------------------------------------------------------


def history(project: Project) -> str:
    """All that somebody sees of its main and its branches."""
    log = project.git("log", "--all", "--format=%an %ae %cn %ce %B", "--name-only")
    return "\n".join([log, project.git("for-each-ref"), project.git("grep", "-h", "-I", "", "main")])


def test_an_imported_repository_shows_nothing(several: Several, web: Project):
    fixes = "rm broken\nswarm hand-in --fix 'Removed what was broken'"
    verify = 'test ! -e web/broken || { echo "broken is there"; exit 1; }\n'
    with several(only=("web",), check="echo fine\n", verify=verify) as there:
        lines = {CODER: f"echo one > one\necho > broken\n{HAND_IN}"}
        epic = there.epic(lines, repositories=["web"], text=f"What it's for\n\n```script {CI_AGENT}\n{fixes}\n```")
        there.until_done(epic)
        assert there.ends(epic, CI_AGENT) == ["handed_in"]
        said = history(web)
        assert "An epic" in said and web.git("show", "main:one") == "one"
        for word in ("swarm", "claude", "agent", "Ada", *TEAM):
            assert word.lower() not in said.lower().split() and "swarm" not in said.lower(), word
        assert "Removed what was broken" in there.one("SELECT small_fixes FROM result WHERE kind = 'ci' AND ok = 1")


def people(repo: Path, *commits: str) -> set[str]:
    said = git(repo, "log", "--format=%an <%ae>%n%cn <%ce>", *commits)
    return set(said.splitlines())


def test_a_projects_own_name(several: Several):
    with several() as there:
        epic = there.epic(writes("web"), writes("api"), repositories=["web", "api"])
        there.until_done(*there.tasks(epic))
        for name in ("web", "api"):
            assert people(copies(there)[name], f"origin/main..swarm/epic-{epic}") == {YOU}


def as_your_git_says(folder: Path, monkeypatch: pytest.MonkeyPatch, more: str = "") -> None:
    (folder / "gitconfig").write_text(f"[user]\nname = Nora Lind\nemail = nora@example.com\n{more}")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(folder / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@pytest.mark.rule("R9.1-1")
def test_commits_are_yours(several: Several, web: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """In every repository, also in that of the settings, and Ada is only known here."""
    as_your_git_says(tmp_path, monkeypatch)
    with several(author=None) as there:
        epic = there.epic(writes("web"), repositories=["web"])
        (task,) = there.tasks(epic)
        there.until_done(epic)
        landed = web.git("log", "-1", "--format=%an <%ae>%n%cn <%ce>", "main").splitlines()
        assert set(landed) == {"Nora Lind <nora@example.com>"}
        assert people(there.home.of.settings / ".git", "--all") == {"Nora Lind <nora@example.com>"}
        assert there.all("SELECT employee FROM commit_fact WHERE ticket = ? AND work IS NOT NULL", task) == [("Ada",)]


@pytest.mark.rule("R9.1-1")
def test_signed_commits_are_off(several: Several, web: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Nobody is there to type a passphrase."""
    as_your_git_says(tmp_path, monkeypatch, "[commit]\ngpgSign = true\n[gpg]\nprogram = false\n")
    with several(author=None) as there:
        epic = there.epic(writes("web"), repositories=["web"])
        there.until_done(epic)
        assert "gpgsig" not in web.git("cat-file", "commit", "main")


@pytest.mark.parametrize("point", ["commit known", "committed", "branch moved"])
def test_the_facts_are_there_after_a_crash(several: Several, point: str):
    """No commit says whose it is, so what wasn't handed in yet is found by what is known here."""
    with several() as there:
        epic = there.epic(writes("web"), repositories=["web"])
        (task,) = there.tasks(epic)
        there.kill(point)
        there.restart()
        there.until_done(task)
        assert there.ends(task) == (["interrupted", "handed_in"] if point == "commit known" else ["handed_in"])
        assert there.all("SELECT id FROM result WHERE kind = 'failure'") == []
        messages = git(copies(there)["web"], "log", "--all", "--format=%B", "--not", "origin/main")
        assert "Swarm" not in messages and "Ada" not in messages
        assert ("Ada",) in there.all("SELECT employee FROM commit_fact WHERE ticket = ?", task)


# ---- the tools ------------------------------------------------------------------------------------------------------


class Picky(Local):
    """It remembers its images, and one can't be built."""

    unbuildable = ""

    def __init__(self) -> None:
        super().__init__()
        self.setups: dict[str, tuple[str, ...]] = {}  # what is installed in each container that there ever was

    def build(self, tools: Tools) -> Image:
        if self.unbuildable in tools.setup:
            raise BuildFailed(f"{self.unbuildable}: not found")
        return super().build(tools)

    def begin(self, name: str, folder: Path, mounts: tuple[Mount, ...], image: Image) -> Room:
        self.setups[name] = image.tools.setup
        return super().begin(name, folder, mounts, image)


@pytest.fixture
def containers() -> Generator[Local]:
    there = Picky()
    try:
        yield there
        assert there.left() == []
    finally:
        there.clean()


def writes_file(name: str, text: str) -> str:
    """In one line, since each line of a script is a command."""
    escaped = text.replace("\\", "\\\\").replace("\n", "\\n").replace("'", "'\\''")
    return f"printf '{escaped}' > {name}"


def installs(*lines: str) -> str:
    return writes_file("swarm.yaml", own_gates(tools={**TOOLS, "setup": list(lines)})["swarm.yaml"])


@pytest.mark.rule("R8.4-1")
def test_changed_tools_get_agents_with_the_new_image(opens: Opens, containers: Picky):
    """The check of the change, everybody after it, and those of other epics keep theirs."""
    with opens() as there:
        epic = there.epic(
            {CODER: f"{installs('install jq')}\n{HAND_IN}", DEV_LEAD: f"{HOLD}\nswarm review --text Fine"}
        )
        (task,) = there.tasks(epic)
        there.until_held()
        assert there.ends(task) == ["handed_in"] and there.gates(task) == [1]
        old, new = (with_just(Tools("", setup, {})).setup for setup in ((), ("install jq",)))
        assert containers.setups == {"coder-1": old, "coder-2": new, "dev_lead-1": new}
        assert "coder-1" in containers.there  # main still needs it
        there.let_go()
        there.until_done(epic)
        there.until(lambda: not there.tick())
        now = {name: containers.setups[name] for name in containers.there}
        assert "coder-1" not in now and set(now.values()) == {new}  # that is what main has now


@pytest.mark.rule("R8.4-1")
def test_a_build_that_the_epic_broke_is_its_failed_check(opens: Opens, containers: Picky):
    """It isn't handed in, and whoever broke it can put it right."""
    containers.unbuildable = "install jp"
    with opens() as there:
        lines = f"{installs('install jp')}\nswarm check\n{HAND_IN}\n{installs('install jq')}\n{HAND_IN}"
        (task,) = there.tasks(there.epic(lines))
        there.until_done(task)
        heard = there.heard(task)
        assert "Check failed" in heard and "Nothing is handed in, because check failed" in heard
        assert "install jp: not found" in heard and there.ends(task) == ["handed_in"]
        assert there.gates(task) == [0, 0, 1]


def test_a_build_that_nobody_changed_says_nothing_about_the_epic(opens: Opens, containers: Picky):
    with opens() as there:
        lines = (
            f"echo one > one\ntouch held\nwhile [ ! -e go ]; do sleep 0.02; done\nrm held go\nswarm check\n{HAND_IN}"
        )
        (task,) = there.tasks(there.epic(lines))
        there.until(lambda: list(there.home.worktrees.glob("*/*/held")))
        containers.there["coder-1"].image = Image("an older one", Tools("debian", (), {}))
        real, containers.build = containers.build, no_build
        (held,) = there.home.worktrees.glob("*/*/held")
        held.with_name("go").touch()
        there.until(lambda: "couldn't run to its end" in there.heard(task))
        assert there.gates(task) == [] and there.results(task, "check") == []
        containers.build = real
        there.move_clock(5)
        there.until_done(task)


def test_new_tools_in_main_are_no_change_of_the_epic(opens: Opens, containers: Picky, project: Project):
    """It still has the older ones, whose image has to be built again and can't be."""
    older = {**TOOLS, "setup": ["install old"]}
    with opens(tools=older) as there:
        lines = (
            f"echo one > one\ntouch held\nwhile [ ! -e go ]; do sleep 0.02; done\nrm held go\nswarm check\n{HAND_IN}"
        )
        (task,) = there.tasks(there.epic(lines))
        there.until(lambda: list(there.home.worktrees.glob("*/*/held")))
        newer = own_gates(tools={**TOOLS, "setup": ["install new"]})
        project.save({"swarm.yaml": newer["swarm.yaml"]}, "Other tools")
        there.worktrees.sync()
        containers.there["coder-1"].image = Image("an older one", Tools("debian", (), {}))
        containers.unbuildable = "install old"
        (held,) = there.home.worktrees.glob("*/*/held")
        held.with_name("go").touch()
        there.until(lambda: "couldn't run to its end" in there.heard(task))
        assert there.gates(task) == [] and there.results(task, "check") == []
        containers.unbuildable = ""
        there.move_clock(5)
        there.until_done(task)


def no_build(tools: Tools) -> Image:
    raise BuildFailed("the registry is away")


def test_a_wrong_file_with_the_gates_is_a_failed_check(opens: Opens):
    with opens() as there:
        kept = writes_file("swarm.yaml", own_gates()["swarm.yaml"])
        lines = f"echo 'chekc: {{}}' > swarm.yaml\n{HAND_IN}\n{kept}\necho one > one\n{HAND_IN}"
        (task,) = there.tasks(there.epic(lines))
        there.until_done(task)
        assert "swarm.yaml: chekc" in there.heard(task) and there.gates(task) == [0, 1]


# ---- what the agents are told ---------------------------------------------------------------------------------------


def test_the_agent_is_told_its_repository(several: Several):
    with several() as there:
        epic = there.agreed()
        there.until(lambda: there.state(epic) == "release" or there.state(epic) == "done")
        (task,) = there.tasks(epic)
        (told,) = there.requests(task)
        assert told.count("`api`") == 1 and "`web`" not in told
        (planned,) = there.requests(there.one("SELECT parent FROM ticket WHERE id = ?", task), role=DEV_LEAD)
        assert all(f"\n- `{name}`" in planned for name in ("api", "web", "gates"))
        runs = there.all("SELECT id FROM run WHERE role = ?", PRODUCT_MANAGER)
        asked = [there.told_in(run)[0] for (run,) in runs]
        # only the review of the finished epic does, in its Git commands: that is how its changes are looked at
        reviews = [one for one in asked if "## Your request\n\nReview epic" in one]
        others = [one for one in asked if one not in reviews]
        assert len(reviews) == 1 and "`git -C api diff" in reviews[0]
        assert others and not [name for one in others for name in re.findall(r"\b(?:api|web|gates)\b", one)]


def test_the_only_repository_isnt_named(opens: Opens):
    with opens() as there:
        (task,) = there.tasks(there.epic(writes(".")))
        there.until_done(task)
        assert "## Where it works" not in there.requests(task)[0]
