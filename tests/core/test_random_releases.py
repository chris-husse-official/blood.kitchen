"""Releases in which anything happens at any time. Whatever that is, an epic is only done when everything that was
changed for it is in main, and the swarm merges nothing there that hasn't passed."""

import random
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.core.inputs import (
    Approval,
    Ask,
    Cancel,
    CheckResult,
    CiResult,
    Commit,
    FailedTry,
    MainBroughtIn,
    MainMoved,
    MergeResult,
    MrApprovals,
    MrChangesRequested,
    MrComment,
    MrInterfered,
    MrReviewWithdrawn,
    NotAllowed,
    PassOn,
    Plan,
    Problem,
    ReplaceTask,
    Reply,
    RepositoryMerged,
    Review,
    TakeWork,
    TaskPlan,
    WaitOver,
)
from tests.support.running import Running, opened
from tests.support.world import DEV, MAIN, PM, QA, World

REPOSITORIES = ("api", "web", "app", "gates")
SEEDS = (*range(18), 161, 289, 330, 621, 742)  # the last ones found something once
SURPRISES = 60  # so many things happen before only the usual ones do
LONGEST = 60


class Release:
    """What everybody hands in, and beside it which changes are in which repository, and in its main.

    What the swarm refuses isn't there. A part is a task that changes something, by its number, and one of the epic's
    branches has it in the repository where its coder worked.
    """

    def __init__(self, running: Running, seed: int):
        self.running, self.random = running, random.Random(seed)
        self.branch: defaultdict[str, set[int]] = defaultdict(set)
        self.main: defaultdict[str, set[int]] = defaultdict(set)
        self.passed: dict[str, set[int]] | None = None  # what the suite saw last, unless it failed
        self.tested: dict[str, set[int]] = {}  # what the run of the suite that goes on now looks at
        self.runs: int | None = None  # the work of that run
        self.sending: str | None = None  # the repository whose merge has begun
        self.worked_in: dict[int, str] = {}
        self.version = MAIN  # of main
        self.said: list[str] = []
        self.numbers = iter(range(1, 10**6))
        self.epic = self._write()

    # ---- the beginning ----

    def _write(self) -> int:
        world, repositories = World(), self.random.sample(REPOSITORIES, self.random.randint(2, 4))
        approval = self.random.choice(["none", "none", "owner", "merge_request"])
        epic = world.epic("code_review", approval=approval)
        story = world.story(epic, "done")
        for where in repositories:
            self.branch[where].add(world.task(story, "done", repository=where))
        self.running.save(world)
        self.hand(MainMoved, sha=MAIN)
        return epic

    # ---- what is saved ----

    def hand(self, kind: Callable[..., Any], ticket: int | None = None, **values: Any) -> bool:
        """Whether it was taken."""
        try:
            self.running.hand(kind, ticket, **values)
        except NotAllowed as error:
            self.said.append(f"refused: {kind.__name__} {ticket} {values}: {error}")
            return False
        self.said.append(f"{kind.__name__} {ticket} {values}")
        return True

    def tasks(self, *states: str) -> list[tuple[int, str, str, str]]:
        """All of the epic itself: its number, its kind, its repository and its state."""
        query = """SELECT t.id, p.kind, coalesce(p.repository, ''), t.state FROM ticket t
          JOIN current_place p ON p.task = t.id WHERE t.parent = ? ORDER BY t.id"""
        return [row for row in self.running.all(query, self.epic) if row[3] in states]

    def some(self, kinds: str, *states: str) -> tuple[int, str] | None:
        there = [(task, where) for task, kind, where, _ in self.tasks(*states) if kind in kinds.split()]
        return self.random.choice(there) if there else None

    @property
    def state(self) -> str:
        return self.running.state(self.epic)

    def acts(self, ticket: int) -> str | None:
        """Who has to do something for it, when nobody does yet."""
        return next((one.role for one in self.running.core.waiting() if one.ticket == ticket), None)

    def sha(self) -> str:
        return f"c-{next(self.numbers)}"

    # ---- what usually happens ----

    def usual(self) -> None:
        """One thing that brings the release on, tried in any order."""
        ways = [self.review, self.suite, self.merge, self.wait, self.build, self.answer, self.approve, self.fix]
        self.random.shuffle(ways)
        for way in ways:
            way()
            self.settle()

    def review(self) -> None:
        for role in (PM, DEV, QA):
            self.hand(Review, self.epic, role=role, sha="c1")
            self.running.run()

    def fix(self) -> None:
        """Before the first merge, what was found is planned as follow-ups, and main comes in after them."""
        if self.state != "in_progress":
            return
        found = self.running.all("SELECT id, repository FROM open_finding WHERE ticket = ?", self.epic)
        plans = [TaskPlan("Fix it", "", fixes=(one,), repository=where or self.anywhere()) for one, where in found]
        if plans:
            self.hand(Plan, self.epic, tasks=tuple(plans))
        self.build()
        self.hand(MainBroughtIn, self.epic, ok=True, base=self.version, sha="c1")

    def suite(self) -> None:
        self.suite_begins()
        self.suite_ends(always=True)

    def suite_begins(self) -> None:
        self.running.run()
        if self.acts(self.epic) == "ci_agent" and self.hand(TakeWork, self.epic, role="ci_agent", employee="Cy"):
            self.tested = {where: set(parts) for where, parts in self.branch.items()}
            self.runs = self.running.one("SELECT max(id) FROM work WHERE ticket = ?", self.epic)

    def suite_ends(self, *, always: bool = False) -> None:
        """It passes, or finds something now and then. The run can also have been stopped, and says so too late."""
        if self.runs is None:
            return
        ok = always or self.random.random() < 0.8
        where = self.random.choice([None, *self.branch])
        values: dict[str, Any] = {} if ok else {"findings": (Problem("wrong", "here", "so", repository=where),)}
        there = {"sha": self.sha(), "base": self.version, "work": self.runs, "employee": "Cy", "ok": ok}
        if self.hand(CiResult, self.epic, **there, **values):
            late = self.running.one("SELECT late FROM result ORDER BY id DESC LIMIT 1")
            if not late:
                self.passed = self.tested if ok else None
        self.runs = None

    def merge(self) -> None:
        self.begin()
        self.land()

    def begin(self) -> None:
        """The swarm asks what comes next, as the runner does."""
        self.running.run()
        there = [
            where for task, kind, where, _ in self.tasks("ready") if kind == "merge" and self.acts(task) == "swarm"
        ]
        if self.sending is None and there:
            self.sending = there[0]
            self.running.core.send(f"merge-{next(self.numbers)}", "merge", self.epic, repository=there[0])
            self.said.append(f"The merge of {there[0]} begins")

    def land(self) -> None:
        """It's in main, whatever happened since it was sent."""
        if self.sending is None:
            return
        where = self.sending
        passed = {} if self.passed is None else self.passed
        assert passed.get(where) == self.branch[where], f"{where} hasn't passed like that"
        assert self.hand(RepositoryMerged, self.epic, repository=where, sha=self.moved()), "it's in main already"
        self.main[where] = set(self.branch[where])
        self.over()

    def fails(self) -> None:
        if self.sending is not None and self.hand(FailedTry, self.epic, role="ci_agent", text="No answer"):
            self.over()

    def over(self) -> None:
        self.sending = None
        for one in self.running.core.sending("merge"):
            self.running.core.sent(one.id)

    def moved(self) -> str:
        self.version = f"m-{next(self.numbers)}"
        return self.version

    def wait(self) -> None:
        if there := self.some("wait", "ready"):
            self.hand(WaitOver, there[0])

    def build(self) -> None:
        for _ in range(6):
            self.build_on()
            self.running.run()

    def build_on(self) -> None:
        """One step of a task: a coder takes it, builds it, it's reviewed, and merged into the epic's branch."""
        begun = self.some("change work", "in_progress", "code_review", "qa_review", "release")
        there = begun or self.some("change work", "ready")
        if there is None:
            return
        task, _ = there
        sha = f"c-{task}"
        match self.running.state(task):
            case "ready":
                self.hand(TakeWork, task, role="coder", employee="Ada")
            case "in_progress":
                self.worked_in[task] = there[1]  # a changed plan can say another one before the release
                self.hand(Commit, task, sha=sha, branch=f"task-{task}")
                self.hand(CheckResult, task, ok=True, sha=sha)
            case "code_review":
                self.hand(Review, task, role=DEV, sha=sha)
            case "qa_review":
                needs = Problem("wrong", "here", "so", needs_plan=self.random.random() < 0.5)
                self.hand(Review, task, role=QA, sha=sha, findings=(needs,) if self.random.random() < 0.2 else ())
            case _:
                self.hand(MergeResult, task, ok=True, sha=sha, merged=sha, role="swarm")

    def answer(self) -> None:
        for ticket in (self.epic, *(task for task, *_ in self.tasks("blocked"))):
            self.hand(Reply, ticket, role="owner", text="Go on")

    def approve(self) -> None:
        self.hand(Approval, self.epic, text="Yes")
        self.hand(MrApprovals, self.epic, sha="c1", needed=False)
        self.hand(MrReviewWithdrawn, self.epic, author="Eve")

    def start(self) -> None:
        """Until the first repository is in main, since most of what can go wrong is after that."""
        self.plan()
        for way in [self.review, self.suite, self.approve, self.suite, self.merge]:
            way()
            self.running.script.says = {"changes-wanted": False}
            self.running.run()

    # ---- what else can happen ----

    def surprise(self) -> None:
        ways = {
            self.build_on: 8,
            self.wait: 2,
            self.suite_begins: 3,
            self.suite_ends: 4,
            self.begin: 3,
            self.land: 3,
            self.fails: 1,
            self.request: 4,
            self.push: 1,
            self.by_hand: 1,
            self.main_moves: 1,
            self.ask: 3,
            self.pass_on: 3,
            self.replan: 5,
            self.replace: 1,
            self.answer: 1,
            self.approve: 3,
            self.fix: 1,
            self.review: 1,
            self.cancel: 1,
        }
        self.random.choices(list(ways), list(ways.values()))[0]()

    def anywhere(self) -> str:
        return self.random.choice(REPOSITORIES)

    def plan(self) -> None:
        """Waits and changes before some of the merges, which come one after the other or beside each other."""
        order = self.random.sample(sorted(self.branch), len(self.branch))
        order = [order[0], *sorted(order[1:], key=lambda where: where != "gates")]  # those right after the first one
        tasks = [TaskPlan(f"Merge {order[0]}", "", kind="merge", repository=order[0])]
        first = 0
        for where in order[1:]:
            on = self.random.choice([first, len(tasks) - 1])
            if where != "gates" and self.random.random() < 0.5:
                tasks.append(TaskPlan("Published", "Is it?", kind="wait", after=(on,)))
                on = len(tasks) - 1
            if where != "gates" and self.random.random() < 0.5:
                tasks.append(TaskPlan(f"Change {where}", "", kind="change", repository=where, after=(on,)))
                on = len(tasks) - 1
            tasks.append(TaskPlan(f"Merge {where}", "", kind="merge", repository=where, after=(on,)))
            first = len(tasks) - 1 if where == "gates" else first
        self.hand(Plan, self.epic, tasks=tuple(tasks))

    def replan(self) -> None:
        """The dev lead changes the plan of a change that is stuck, also to another repository."""
        if there := self.some("change work", "blocked"):
            if self.random.random() < 0.5:  # you agree
                self.hand(PassOn, there[0], role=DEV, to="owner", text="It needs more")
                self.hand(PassOn, there[0], role="owner", to=DEV, text="Yes, do that")
            where = self.random.choice(["", there[1], self.anywhere()])
            on = tuple(task for task, *_ in self.tasks("done") if self.random.random() < 0.3)
            plan = TaskPlan("Do it differently", "More", repository=where, builds_on=on)
            self.hand(Reply, there[0], role=DEV, text="Like this", plan=plan)

    def replace(self) -> None:
        if there := self.random.choice([self.some(kind, "ready", "blocked") for kind in ("change", "merge")]):
            self.hand(ReplaceTask, there[0], text="No", tasks=(TaskPlan("Another", "", repository=self.anywhere()),))

    def ask(self) -> None:
        asked = self.random.choice([DEV, DEV, "owner"])
        if there := self.some("change work", "in_progress"):
            self.hand(Ask, there[0], role="coder", asked=asked, text="How?")
        elif self.sending is None and self.random.random() < 0.2:
            self.hand(Ask, self.epic, role="ci_agent", asked="owner", text="How?")

    def pass_on(self) -> None:
        if there := self.some("change work", "blocked"):
            by, to = self.random.choice([(DEV, "owner"), ("owner", DEV)])
            self.hand(PassOn, there[0], role=by, to=to, text="Your turn")

    def request(self) -> None:
        there: dict[str, Any] = {"author": "Eve", "repository": self.random.choice(sorted(self.branch))}
        if self.random.random() < 0.3:
            self.hand(MrComment, self.epic, text="Blue", **there)
        else:
            self.hand(MrChangesRequested, self.epic, text=self.random.choice(["Blue", "Blue", ""]), **there)

    def push(self) -> None:
        if self.random.random() < 0.5:
            where = self.random.choice(sorted(self.branch))
            there: dict[str, Any] = {"what": "commits", "by": "Ben", "commit": self.sha(), "commits": ("Fix",)}
            self.hand(MrInterfered, self.epic, **there, repository=where)

    def main_moves(self) -> None:
        if self.random.random() < 0.4:
            self.hand(MainMoved, sha=self.moved())

    def cancel(self) -> None:
        if self.random.random() < 0.1:
            self.hand(Cancel, self.epic, knows_what_stays=True)

    def by_hand(self) -> None:
        """Ben merges a repository as it is now. That is in main also when the swarm doesn't want to know."""
        where = self.random.choice(sorted(self.branch))
        if self.random.random() < 0.3 and where != self.sending and self.main[where] != self.branch[where]:
            there = {"repository": where, "sha": self.sha(), "main": self.moved(), "by_hand": True, "by": "Ben"}
            assert self.hand(RepositoryMerged, self.epic, **there)
            self.main[where] = set(self.branch[where])

    # ---- playing ----

    def settle(self) -> None:
        """What a model has to decide is decided in any way. Then what was built is on the epic's branch."""
        if self.random.random() < 0.8:
            names = ("changes-wanted", "changes-wanted-half-way", "drop-wanted", "mr-findings-half-way")
            self.running.script.says = {name: self.random.random() < 0.5 for name in names}
            self.running.run()
        else:  # something else comes in first
            self.running.core.step_once(self.random.choice([self.epic, *(task for task, *_ in self.tasks("ready"))]))
        for task, _, _, _ in [there for there in self.tasks("done") if there[1] in ("change", "work")]:
            self.branch[self.worked_in[task]].add(task)
        self.promise()

    def promise(self) -> None:
        if self.state == "done":
            for where, parts in self.branch.items():
                assert parts == self.main[where], f"{where} isn't in main as it is"

    def play(self) -> str:
        if self.random.random() < 0.8:
            self.start()
        for _ in range(SURPRISES):
            if self.state not in ("done", "cancelled"):
                self.surprise()
                self.settle()
        for _ in range(LONGEST):
            if self.state in ("done", "cancelled"):
                return self.state
            self.usual()
        raise AssertionError(f"it never ends: {self.state}, {self.tasks('ready', 'blocked', 'in_progress')}")


def play(path: Path, seed: int) -> str:
    with opened(path, repositories=REPOSITORIES) as running:
        release = Release(running, seed)
        try:
            return release.play()
        except AssertionError as error:
            taken = [line for line in release.said if not line.startswith("refused")]
            raise AssertionError("\n".join([f"release {seed}: {error}", *taken[-40:]])) from error


@pytest.mark.rule("R7.4-11", "R7.4-14")
@pytest.mark.parametrize("seed", SEEDS)
def test_an_epic_is_only_done_with_all_that_was_changed_for_it(tmp_path: Path, seed: int):
    play(tmp_path / "swarm.db", seed)
