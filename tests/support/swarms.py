"""A whole swarm on a project of a test, with scripted agents: only the containers can be a stand-in.

What a coder does is the text of its task (scripted_agent.py). Reviews, answers and models are played here, and they say
yes to everything, unless a test wants something else.
"""

import json
import os
import pickle
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

import yaml

from checks import stamp
from swarm_cafe.core import inputs as i
from swarm_cafe.core.core import Core
from swarm_cafe.home import Home
from swarm_cafe.providers import REAL, Trouble
from swarm_cafe.repo.worktrees import Worktrees
from swarm_cafe.runner.containers import Containers
from swarm_cafe.runner.swarm import Swarm
from swarm_cafe.settings import Model, read
from swarm_cafe.store.db import Store
from swarm_cafe.workflow.types import DEV_LEAD, QA_LEAD
from tests.repo.conftest import Project
from tests.support.gates import Clock

HAND_IN = "swarm hand-in --message 'Build it' --test 1=test_it"
SECRET = 'a "secret" of Ada'
REVIEWER = {"code_review": DEV_LEAD, "qa_review": QA_LEAD}
# It fails when the file `bad` is there, and also when `left` and `right` are
CHECK = """\
echo checking
test ! -e bad || { echo "bad is there"; exit 1; }
test ! -e left || test ! -e right || { echo "left and right are there"; exit 1; }
"""


class Scripted:
    """A provider whose agent is scripted_agent.py. Its errors read like Claude's."""

    models = ("one",)
    efforts = ("low", "high")
    secret_variable = "SCRIPTED_SIGN_IN"
    how_to_sign_in = "Take any text but `wrong`"

    def __init__(self, name: str, folder: Path):
        self.name = name
        self.cheapest = Model(name, "one", "low")
        self._agent = folder / "scripted_agent.py"

    def agent(self, model: Model) -> list[str]:
        return ["--agent", f"python3 {self._agent}"]

    def trouble(self, line: Mapping[str, Any]) -> Trouble | None:
        return REAL["claude"].trouble(line)


def scripted(home: Home) -> dict[str, Scripted]:
    """Two of them, with their agent where the containers of this namespace see it at the same path."""
    folder = home.caches / "scripted"
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy(Path(__file__).with_name("scripted_agent.py"), folder)
    return {name: Scripted(name, folder) for name in ("scripted", "other")}


class _Swarm(Swarm):
    at: Callable[[str], None] = staticmethod(lambda point: None)

    def reached(self, point: str) -> None:
        self.at(point)


@dataclass
class SwarmUnderTest:
    root: Path
    containers: Containers
    says: list[str]
    clock: Clock = field(default_factory=Clock)
    approves: bool = True
    findings: dict[tuple[int, str], list[tuple[i.Problem, ...]]] = field(
        default_factory=dict[tuple[int, str], list[tuple[i.Problem, ...]]]
    )  # of the next reviews, by the task and the role
    at: Callable[[str], None] = lambda point: None  # what happens at the points that the swarm reaches
    namespace: str = "default"
    patience: float = 30  # seconds that something may take

    def open(self) -> None:
        self.home = Home(self.root, self.namespace)
        providers = scripted(self.home)
        settings = self.settings = read(self.home.config.read_text(), providers)
        assert settings.project is not None
        self.store = Store.open(self.home.database)
        self.core = Core(self.store, self.clock)
        there = (self.home.repo, self.home.worktrees, settings.project, settings.main_branch, settings.branch_prefix)
        self.worktrees = Worktrees(*there)
        given = (self.core, settings, self.home, self.worktrees, self.containers, providers, self.clock)
        self.swarm = _Swarm(*given, self.says.append)
        self.swarm.at = lambda point: self.at(point)
        self.swarm.recover()

    def close(self) -> None:
        self.swarm.stop()
        self.store.close()

    def restart(self) -> None:
        self.open()

    def kill(self, point: str) -> None:
        """Goes on in a process of its own, which gets SIGKILL at this point. Then nothing runs until `restart`."""
        self.close()
        file = self.home.folder / "killed"
        file.write_bytes(pickle.dumps((self.root, self.containers, self.clock, self.namespace)))
        code = f"from tests.support.swarms import die; die({str(file)!r}, {point!r})"
        done = subprocess.run([sys.executable, "-c", code], cwd=stamp.ROOT, capture_output=True, text=True, timeout=120)
        assert done.returncode == -signal.SIGKILL, done.stdout + done.stderr

    def tick(self) -> bool:
        runs = self.swarm.tick()
        return self.play() or runs

    def until(self, condition: Callable[[], object], seconds: float | None = None) -> None:
        end = time.monotonic() + (seconds or self.patience)
        while not condition():
            assert time.monotonic() < end, f"it didn't happen in time: {self.states()}, {self.says}"
            if not self.tick():
                time.sleep(0.02)

    def until_done(self, *tasks: int) -> None:
        self.until(lambda: all(self.state(task) == "done" for task in tasks))

    def move_clock(self, minutes: float) -> None:
        self.clock.ahead += timedelta(minutes=minutes)

    # ---- the others -------------------------------------------------------------------------------------------------

    def epic(self, *tasks: str, chained: bool = False) -> int:
        """Started, with one story and its rule, and a task for each script. Gives back its number."""
        story = i.StoryText("A story", "What it does", {1: "It works"})
        event = self._hand(i.WriteEpic, title="An epic", text="What it's for", stories=(story,))
        epic, number = self.core.created(event)
        self._hand(i.Agree, ticket=epic, text="Yes")
        self.play()
        self._hand(i.RoomForEpic, ticket=epic)
        self._hand(i.CheckedAgainstMain, ticket=epic)
        self.core.run_until_quiet()
        plans = [
            i.TaskPlan(f"Task {n}", plan(script), (1,), after=(n - 1,) if chained and n > 0 else ())
            for n, script in enumerate(tasks)
        ]
        self._hand(i.Plan, ticket=number, tasks=tuple(plans))
        self.core.run_until_quiet()
        return epic

    def answer(self, task: int, text: str = "Like this") -> None:
        role = self.one("SELECT asked FROM result WHERE id = (SELECT question FROM ticket WHERE id = ?)", task)
        self._hand(i.Reply, ticket=task, role=role, text=text)

    def cancel(self, epic: int) -> None:
        self._hand(i.Cancel, ticket=epic)

    def _hand(self, kind: Callable[..., i.Input], **values: Any) -> int:
        return self.core.hand_in(kind(id=f"test-{time.monotonic_ns()}", **values))

    def play(self) -> bool:
        """The reviews and the models. Whether there was something for them."""
        acted = False
        self.core.run_until_quiet()
        while questions := self.core.questions():
            asked = questions[0]
            self._hand(
                i.LlmAnswer, ticket=asked.ticket, question=asked.id, answers=dict.fromkeys(asked.transitions, True)
            )
            self.core.run_until_quiet()
            acted = True
        if self.approves:
            for task, state in self.all("SELECT id, state FROM ticket WHERE level = 'task' ORDER BY id"):
                if state in REVIEWER:
                    role = REVIEWER[state]
                    waiting = self.findings.get((task, role), [])
                    found = waiting.pop(0) if waiting else ()
                    self._hand(i.Review, ticket=task, role=role, sha=self.commit_of(task), findings=found)
                    acted = True
        return acted

    # ---- what there is ----------------------------------------------------------------------------------------------

    def all(self, query: str, *values: Any) -> list[tuple[Any, ...]]:
        with self.store.transaction() as con:
            return [tuple(row) for row in con.execute(query, values)]

    def one(self, query: str, *values: Any) -> Any:
        return self.all(query, *values)[0][0]

    def state(self, ticket: int) -> str:
        return self.one("SELECT state FROM ticket WHERE id = ?", ticket)

    def states(self) -> dict[int, str]:
        return dict(self.all("SELECT id, state FROM ticket"))

    def tasks(self, epic: int) -> list[int]:
        return [row[0] for row in self.all("SELECT id FROM ticket WHERE epic = ? AND level = 'task' ORDER BY id", epic)]

    def commit_of(self, task: int) -> str:
        """The last one that passed check."""
        query = "SELECT sha FROM result WHERE ticket = ? AND kind = 'check' AND ok = 1 ORDER BY id DESC LIMIT 1"
        return self.one(query, task)

    def results(self, task: int, kind: str) -> list[tuple[Any, ...]]:
        """Whether each was ok, and its text."""
        query = "SELECT ok, coalesce(output, text) FROM result WHERE ticket = ? AND kind = ? ORDER BY id"
        return self.all(query, task, kind)

    def ends(self, task: int) -> list[str | None]:
        """How its runs ended. None: it's going on."""
        return [row[0] for row in self.all("SELECT how FROM run WHERE ticket = ? ORDER BY id", task)]

    def lines(self, task: int, run: int = -1) -> list[dict[str, Any]]:
        """The file of a run, the last one if nothing else is said."""
        files = self.all("SELECT file FROM run WHERE ticket = ? ORDER BY id", task)
        return [json.loads(line) for line in Path(files[run][0]).read_text().splitlines() if line]

    def requests(self, task: int, run: int = -1) -> list[str]:
        """What the agent was told in each turn."""
        asked = [line["params"] for line in self.lines(task, run) if line.get("method") == "session/prompt"]
        return [one["prompt"][0]["text"] for one in asked]

    def heard(self, task: int, run: int = -1) -> str:
        """What the agent's commands printed."""
        updates = [line["params"]["update"] for line in self.lines(task, run) if line.get("method") == "session/update"]
        return "".join(one["content"]["text"] for one in updates if "content" in one)

    def gates(self, task: int) -> list[int]:
        return [row[0] for row in self.all("SELECT ok FROM gate_run WHERE ticket = ? ORDER BY id", task)]

    def git(self, *args: str) -> str:
        """What Git says about the central copy."""
        done = subprocess.run(["git", f"--git-dir={self.home.repo}", *args], check=True, capture_output=True, text=True)
        return done.stdout.strip()

    def git_with(self, index: Path, *args: str) -> str:
        """With an index of its own, so that it can make trees and commits without a worktree."""
        who = {
            f"GIT_{role}_{what}": "bob@example.com" for role in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")
        }
        variables = {**os.environ, **who, "GIT_INDEX_FILE": str(index)}
        command = ["git", f"--git-dir={self.home.repo}", *args]
        return subprocess.run(command, env=variables, check=True, capture_output=True, text=True).stdout.strip()

    def built(self, epic: int) -> list[str]:
        """The commits of the epic, the first one first."""
        return self.git("log", "--reverse", "--format=%H", f"origin/main..swarm/epic-{epic}").split()

    def files(self, commit: str) -> list[str]:
        return self.git("ls-tree", "-r", "--name-only", commit).split("\n")


def plan(script: str) -> str:
    return f"What to build\n\n```script\n{script}\n```\n"


def settings_for(project: Path | None, **others: Any) -> str:
    """`others` come above those that all these tests have."""
    usual = {
        "project": project and str(project),
        "protected": ["docs/design/**"],
        "default_provider": "scripted",
        "providers": {},
        "employees": [{"name": "Ada", "role": "coder", "provider": "scripted", "model": "one high"}],
        "gates": {"check": {"command": "sh check.sh"}},
        "tools": {"caches": {"SCRIPTED": "scripted"}},
    }
    return yaml.safe_dump(usual | others)


@contextmanager
def swarm(
    tmp_path: Path,
    project: Project,
    *,
    containers: Containers,
    says: list[str],
    namespace: str = "default",
    patience: float = 30,
    **settings: Any,
) -> Generator[SwarmUnderTest]:
    """The project gets a check."""
    project.save({"check.sh": CHECK}, "a check")
    home = Home(tmp_path / "home", namespace)
    home.create()
    home.config.write_text(settings_for(project.path, **settings))
    for provider in ("scripted", "other"):
        home.save_sign_in(provider, SECRET)
    there = SwarmUnderTest(home.root, containers, says, namespace=namespace, patience=patience)
    there.open()
    try:
        yield there
        refused = there.all("SELECT ticket, transition, assumption FROM refusal")
        assert refused == [], f"the database refused something: {refused}"
        assert not [line for line in says if "bug" in line], says
    finally:
        there.close()


def die(file: str, point: str) -> None:
    """What `kill` runs in another process."""

    def at(reached: str) -> None:
        if reached == point:
            os.kill(os.getpid(), signal.SIGKILL)

    root, containers, clock, namespace = pickle.loads(Path(file).read_bytes())
    there = SwarmUnderTest(root, containers, [], clock, at=at, namespace=namespace)
    there.open()
    there.until(lambda: False, seconds=60)
