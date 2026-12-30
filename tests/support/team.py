"""The scripted team: it plays every role, from the product manager to the owner, and the models too.

It decides only from what is saved, never from what it remembers, so after a crash another one goes on where it stopped.
What it hands in has an id that says for which moment it is. The ids tell which lines of a script were used already.
"""

import sqlite3
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from checks import translate
from checks.shapes import Shape
from swarm_cafe.chat.chat import Post, React
from swarm_cafe.chat.team import NOBODY, Team
from swarm_cafe.core import inputs as i
from swarm_cafe.core.core import Core, LlmQuestion
from swarm_cafe.core.shown import epic_commit
from swarm_cafe.store import facts as stored
from swarm_cafe.store.db import Store
from swarm_cafe.store.versions import CHAIN, Chain
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.shared import REVIEWERS
from swarm_cafe.workflow.story import uncovered
from swarm_cafe.workflow.types import (
    CODER,
    COLLEAGUES,
    MERGE,
    PRODUCT_MANAGER,
    SWARM,
    WAIT,
    WORK,
    Facts,
    Level,
    State,
    Ticket,
)
from tests.support.running import without_priority

LONGEST = 2000  # turns, more than any script needs
FIRST_MAIN = "m1"
RULES = {1: "It works"}  # of every story
ANYONE, ALWAYS = "anyone", "always"  # whoever has to act, and also when nobody has to


# ---- what is said, and what a model makes of it ---------------------------------------------------------------------

BUILD_IT = "Yes, build it like that."
MERGE_IT = "Ok, merge it."
LIKE_THIS = "Use the existing table, no new one."
CHANGE_IT = "Not yet, the button has to go first."
LEAVE_THEM = "Leave those, they don't matter."
IT_BREAKS = "This breaks for empty carts, please handle that."
KEEP_THEM = "Keep them, that fix is right."
THROW_THEM_AWAY = "Throw them away and go on."
OPEN_IT_AGAIN = "That was a mistake, open it again."
IT_IS_THERE = "It's published, you can go on."
UNCLEAR = "What happens to the old settings?"

# The transitions that apply after each of these; the examples are those of docs/implementation/workflow.md
MEANS: dict[str, frozenset[str]] = {
    BUILD_IT: frozenset({"agreed"}),
    MERGE_IT: frozenset({"approved", "approved-half-way"}),
    LIKE_THIS: frozenset({"answered"}),
    CHANGE_IT: frozenset({"changes-wanted", "changes-wanted-half-way"}),
    LEAVE_THEM: frozenset({"findings-accepted"}),
    IT_BREAKS: frozenset({"mr-findings", "mr-findings-while-waiting", "mr-findings-half-way"}),
    KEEP_THEM: frozenset({"import-wanted", "import-wanted-half-way"}),
    THROW_THEM_AWAY: frozenset({"drop-wanted"}),
    OPEN_IT_AGAIN: frozenset({"reopen-wanted"}),
    IT_IS_THERE: frozenset({"said-over"}),
    UNCLEAR: frozenset(),
}


class Reading:
    """The model that is asked. It knows what each of the texts above means, and nothing else."""

    def answer(self, question: LlmQuestion) -> dict[str, bool]:
        return {name: self._applies(name, question.given) for name in question.transitions}

    def _applies(self, name: str, given: Mapping[str, Any]) -> bool:
        if name in ("agreed", "said-over"):
            texts = given["said"][-1:]
        elif name.startswith("mr-"):
            texts = [text.partition(": ")[2] for text in given["merge_request"]]  # each begins with its author
        else:
            texts = [reply["text"] for reply in given["replies"]][-1:]
        return any(name in MEANS[text] for text in texts)


# ---- scripts --------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Moment:
    """A ticket comes into a state for the first, second, … time. Coming back from Blocked counts too.

    Tickets are named by their level and the order they were created in: `epic`, `story 2`, `task 1`. With several epics
    the name of theirs comes first: `A epic`, `A task 1`.
    """

    ticket: str
    state: State
    visit: int = 1

    def __str__(self) -> str:
        return f"{self.ticket} in {self.state}, time {self.visit}"


type Given = i.Input | Post | React


@dataclass(frozen=True)
class Do:
    """One turn of somebody: what is handed in before the core runs again. The ids are added when it is."""

    gives: Callable[[Here], Sequence[Given]]
    who: str = ANYONE  # who has to be the one to act
    once: Mapping[str, State] = field(default_factory=dict[str, State])  # it waits until these tickets are there


type Act = tuple[Do, ...]  # what happens in one moment, one after the other, and then the work succeeds


@dataclass(frozen=True)
class EpicScript:
    shape: Shape
    name: str = ""
    approval: str = "none"
    from_improvement: bool = False
    ends: State = State.DONE
    works_in: tuple[str, ...] = ()  # the repository of each task in the shape; left out: the project has only one

    def ticket(self, rest: str) -> str:
        return f"{self.name} {rest}".strip()

    def repository(self, number: int) -> str:
        return self.works_in[number - 1] if self.works_in else ""


@dataclass(frozen=True)
class Script:
    """Without an entry for its moment, all work succeeds, and whoever is asked says yes."""

    epics: tuple[EpicScript, ...]
    turns: dict[Moment, Act] = field(default_factory=dict[Moment, Act])
    shows: tuple[str, ...] = ()  # the steps it's there for, such as `task merge-failed`, as often as they come
    without: tuple[Level, str, str] | None = None  # a priority that is taken out of the machines
    team: Team = NOBODY  # who can write in the chat
    repositories: tuple[str, ...] = ()  # of the project


# ---- one ticket whose turn it could be ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Here:
    """What is saved about a ticket, for the one who acts on it."""

    name: str
    epic: EpicScript
    facts: Facts
    role: str | None  # who has to act. None: nobody
    visit: int
    turn: str  # the id of this turn
    names: Mapping[str, int]  # of all tickets
    planned: Mapping[int, int]  # the tasks of the epic, by their numbers in its shape
    main: str  # its latest version
    commit: str  # what is reviewed, tested and merged now
    base: str  # the version of main it passed CI on
    states: Mapping[int, State]  # of all tickets
    messages: Sequence[int]  # of the whole chat

    @property
    def me(self) -> Ticket:
        return self.facts.ticket

    @property
    def moment(self) -> Moment:
        return Moment(self.name, self.me.state, self.visit)

    @property
    def unsolved(self) -> int:
        """The conflict in protected files that comes first."""
        return next(finding.id for finding in self.facts.findings if finding.unsolved)

    def is_in(self, ticket: str, state: State) -> bool:
        return ticket in self.names and self.states[self.names[ticket]] == state


def usually(here: Here) -> i.Input:
    """What whoever has to act hands in when all goes well."""
    me, role = here.me, here.role
    assert role is not None
    there: dict[str, Any] = {"id": "", "ticket": me.id}
    match me.level, me.state:
        case Level.EPIC, State.BACKLOG:
            return i.Agree(**there, text=BUILD_IT)
        case Level.EPIC, State.READY:
            return i.RoomForEpic(**there) if role == SWARM else i.CheckedAgainstMain(**there)
        case Level.EPIC, State.IN_PROGRESS if role == SWARM:
            return i.MainBroughtIn(**there, ok=True, base=here.main, sha=here.turn)
        case Level.EPIC, State.IN_PROGRESS if role == PRODUCT_MANAGER:
            return i.ConflictSolved(**there, finding=here.unsolved, solution=here.turn, main_is_in=False)
        case ((Level.EPIC | Level.STORY), State.IN_PROGRESS):
            return i.Plan(**there, tasks=_plan(here))
        case Level.TASK, State.READY if me.kind == WAIT:
            return i.WaitOver(**there)
        case Level.TASK, State.READY if me.kind == MERGE:
            assert me.repository is not None
            sha, main = f"{me.repository} after {here.turn}", f"main after {here.turn}"
            return i.RepositoryMerged(id="", ticket=me.epic, repository=me.repository, sha=sha, main=main)
        case Level.TASK, State.READY:
            return i.TakeWork(**there, role=CODER, employee="Ada")
        case Level.TASK, State.IN_PROGRESS:
            if role == SWARM:
                return i.CheckResult(**there, role=SWARM, ok=True, sha=here.commit)
            tests = {rule: (f"test_rule_{rule}",) for rule in me.covers}
            return i.Commit(**there, sha=here.turn, branch=f"task-{me.id}", tests=tests)
        case _, State.CI:
            base = here.main if me.level == Level.EPIC else None
            return i.CiResult(**there, ok=True, sha=here.commit, base=base)
        case Level.EPIC, State.RELEASE if here.facts.release_tasks:
            return i.CiResult(**there, ok=True, sha=here.commit, base=here.main)
        case Level.EPIC, State.RELEASE:
            main = f"main after {here.turn}"
            return i.MergeResult(**there, role=role, ok=True, sha=here.commit, base=here.base, main=main)
        case Level.TASK, State.RELEASE:
            return i.MergeResult(**there, role=SWARM, ok=True, sha=here.commit, merged=f"m-{here.commit}")
        case _, State.BLOCKED:
            return _answer(here, there)
        case _, state if state in REVIEWERS:
            return i.Review(**there, role=role, sha=here.commit)
        case _:
            raise LookupError(f"nobody knows what to do with {here.moment}")


def _answer(here: Here, there: dict[str, Any]) -> i.Input:
    me, role = here.me, here.role
    assert role is not None
    if me.blocked_by == "needs-approval":
        return i.MrApprovals(**there, sha=here.commit) if role == COLLEAGUES else i.Approval(**there, text=MERGE_IT)
    if me.blocked_by == "needs-explanation":
        return i.MrComment(**there, author="Eve", text=IT_BREAKS)
    if me.blocked_by == "interfered":
        pushed = any(one.what == "commits" for one in here.facts.interference)
        return i.Reply(**there, role=role, text=THROW_THEM_AWAY if pushed else OPEN_IT_AGAIN)
    plan = None
    if me.blocked_by == "qa-findings-to-lead":
        covers, on = tuple(sorted(me.covers)), tuple(sorted(me.builds_on))
        plan = i.TaskPlan(here.name, "Built in another way", covers, tuple(sorted(me.fixes)), on)
    return i.Reply(**there, role=role, text=LIKE_THIS, plan=plan)


def _plan(here: Here) -> tuple[i.TaskPlan, ...]:
    """The tasks of a story as its shape has them, or one follow-up for everything that was found."""
    me, facts = here.me, here.facts
    if me.level == Level.STORY and not facts.tasks_of(me.id):
        story = [ticket.id for ticket in facts.stories].index(me.id) + 1
        numbers = [k for k, task in enumerate(here.epic.shape.tasks, 1) if task.story == story]
        plans: list[i.TaskPlan] = []
        for k in numbers:
            task = here.epic.shape.tasks[k - 1]
            after = tuple(numbers.index(on) for on in task.depends_on if on in numbers)
            others = [here.planned[on] for on in task.depends_on if on in here.planned]
            on = tuple(other for other in others if facts.tickets[other].state != State.CANCELLED)
            plans.append(
                i.TaskPlan(
                    f"Task {k}",
                    "What to build",
                    tuple(sorted(me.rules)),
                    (),
                    on,
                    after,
                    task.requires_ci,
                    here.epic.repository(k),
                )
            )
        return tuple(plans)
    fixes = tuple(finding.id for finding in facts.findings_of(me.id))
    rules = uncovered(facts, me.id) if me.level == Level.STORY else frozenset[int]()
    where = here.epic.repository(1)
    return (i.TaskPlan("Follow-up", "What was found", tuple(sorted(rules)), fixes, repository=where),)


def release(here: Here) -> i.Input:
    """What the shape has for between the merges, as the dev lead plans it."""
    shape = here.epic.shape
    numbers = [k for k, task in enumerate(shape.tasks, 1) if task.kind != WORK]
    plans = [
        i.TaskPlan(
            f"Release {k}",
            "What happens in it",
            after=tuple(numbers.index(on) for on in shape.tasks[k - 1].depends_on),
            repository=here.epic.repository(k),
            kind=shape.tasks[k - 1].kind,  # pyright: ignore[reportArgumentType]
        )
        for k in numbers
    ]
    return i.Plan(id="", ticket=here.me.id, tasks=tuple(plans))


# ---- playing --------------------------------------------------------------------------------------------------------


class NeverUsed(AssertionError):
    """A line of the script had no effect, since its moment never came."""


@contextmanager
def open_core(
    path: Path, script: Script, *, on_commit: Callable[[], None] = lambda: None, chain: Chain = CHAIN
) -> Generator[Core]:
    """A core with the machines that a script needs. Opened again, it goes on with what is saved."""
    now = datetime(2026, 1, 1, tzinfo=UTC)

    def clock() -> datetime:
        nonlocal now
        now += timedelta(seconds=1)
        return now

    machines = MACHINES if script.without is None else without_priority(*script.without)
    with Store.open(path, on_commit=on_commit, chain=chain) as store:
        yield Core(store, clock, machines, script.team, script.repositories)


def play(core: Core, script: Script) -> None:
    """Hands in one turn after the other, until nothing waits for anybody. A line that was never used is an error."""
    team = _Team(core, script)
    team.write()
    for _ in range(LONGEST):
        if team.interrupted() is None:  # else the rest of that turn comes first, as if nothing had happened
            _run(core)
        turn = team.next()
        if turn is None:
            break
        for given in turn:
            if isinstance(given, Post | React):
                core.chat.hand_in(given)
            else:
                core.hand_in(given)
    else:
        raise AssertionError(f"it still isn't finished after {LONGEST} turns")
    unused = team.unused()
    if unused:
        raise NeverUsed("; ".join(unused))


def _run(core: Core) -> None:
    """Runs until it's quiet and no model has anything left to answer. The ids aren't those of a turn."""
    model = Reading()
    core.run_until_quiet()
    while questions := core.questions():
        asked = questions[0]
        answers = model.answer(asked)
        core.hand_in(i.LlmAnswer(id=f"answer {asked.id}", ticket=asked.ticket, question=asked.id, answers=answers))
        core.run_until_quiet()


class _Team:
    def __init__(self, core: Core, script: Script):
        self.core = core
        self.store = core._store  # there is no way to read yet but the database itself
        self.script = script

    def write(self) -> None:
        """The product manager writes all epics, in their order."""
        for epic in self.script.epics:
            stories = tuple(i.StoryText(f"Story {n}", "What it does", RULES) for n in range(1, epic.shape.stories + 1))
            what: dict[str, Any] = {"approval": epic.approval, "from_improvement": epic.from_improvement}
            name = epic.ticket("epic")
            self.core.hand_in(
                i.WriteEpic(id=f"write {name}", title=name, text="What it's for", stories=stories, **what)
            )

    def interrupted(self) -> str | None:
        """The ticket of a turn that was only handed in in part, before a crash."""
        query = "SELECT input FROM event WHERE input LIKE '%/%' ORDER BY id DESC LIMIT 1"
        last = next((key for (key,) in self._all(query)), None)
        return None if last is None or last.endswith("/last") else last.split("/")[0]

    def next(self) -> list[Given] | None:
        """What is handed in next. None: nobody has anything to do."""
        interrupted = self.interrupted()
        everywhere = self._everywhere()
        for here in everywhere:
            line = self._line(here)
            if line is not None and (interrupted == here.name if interrupted else _is_due(line, here)):
                return self._with_ids(self._turn(here, "script"), line.gives(here))
        for here in everywhere:
            line = self._line(here)
            if here.role is None or line is not None and _fits(line, here):  # its line isn't due yet, so it waits
                continue
            here = replace(here, turn=self._turn(here, "usual"))
            return self._with_ids(here.turn, [usually(here)])
        return None

    def unused(self) -> list[str]:
        used = [(moment, self._turns(moment, "script"), len(act)) for moment, act in self.script.turns.items()]
        return [f"{moment}: {there} of {all_} lines were used" for moment, there, all_ in used if there < all_]

    # ---- turns ----

    def _line(self, here: Here) -> Do | None:
        act = self.script.turns.get(here.moment, ())
        there = self._turns(here.moment, "script")
        return act[there] if there < len(act) else None

    def _key(self, moment: Moment, kind: str) -> str:
        return f"{moment.ticket}/{moment.state}/{moment.visit}/{kind}"

    def _turns(self, moment: Moment, kind: str) -> int:
        """How many were handed in, whole."""
        ((there,),) = self._all("SELECT count(*) FROM event WHERE input GLOB ?", f"{self._key(moment, kind)}/*/last")
        return there

    def _turn(self, here: Here, kind: str) -> str:
        return f"{self._key(here.moment, kind)}/{self._turns(here.moment, kind) + 1}"

    def _with_ids(self, turn: str, given: Sequence[Given]) -> list[Given]:
        places = [*map(str, range(1, len(given))), "last"]
        return [replace(one, id=f"{turn}/{place}") for one, place in zip(given, places, strict=True)]

    # ---- what is saved ----

    def _all(self, query: str, *values: Any) -> list[tuple[Any, ...]]:
        with self.store.transaction() as con:
            return [tuple(row) for row in con.execute(query, values)]

    def _everywhere(self) -> list[Here]:
        """All open tickets. The epic where nothing happened for the longest time comes first, so that all go on."""
        roles: dict[int, str | None] = {there.ticket: there.role for there in self.core.waiting()}
        roles |= dict(self._all("SELECT ticket, role FROM work WHERE ended IS NULL"))
        order = self._all(
            """SELECT t.id FROM ticket t WHERE t.state NOT IN ('done', 'cancelled') ORDER BY (
                SELECT max(v.id) FROM (SELECT id, epic FROM step UNION ALL
                  SELECT r.id, x.epic FROM result r JOIN ticket x ON x.id = r.ticket) v WHERE v.epic = t.epic), t.id"""
        )
        names = self._names()
        return [self._here(ticket, roles[ticket], names) for (ticket,) in order]

    def _names(self) -> dict[int, str]:
        epics = [epic for (epic,) in self._all("SELECT id FROM ticket WHERE level = 'epic' ORDER BY id")]
        names: dict[int, str] = {}
        for script, epic in zip(self.script.epics, epics, strict=True):
            names[epic] = script.ticket("epic")
            for level in ("story", "task"):
                below = self._all("SELECT id FROM ticket WHERE epic = ? AND level = ? ORDER BY id", epic, level)
                names |= {ticket: script.ticket(f"{level} {n}") for n, (ticket,) in enumerate(below, 1)}
        return names

    def _here(self, ticket: int, role: str | None, names: dict[int, str]) -> Here:
        with self.store.transaction() as con:
            facts = stored.load(con, ticket)
            me = facts.ticket
            place = list(con.execute("SELECT id FROM ticket WHERE level = 'epic' ORDER BY id"))
            epic = self.script.epics[[row[0] for row in place].index(me.epic)]
            query = "SELECT count(*) FROM move WHERE ticket = ? AND to_state = ?"
            visit = con.execute(query, (ticket, me.state)).fetchone()[0]
            planned = translate.tickets(con, epic.shape, me.epic).tasks
            states = {row[0]: State(row[1]) for row in con.execute("SELECT id, state FROM ticket")}
            messages = [row[0] for row in con.execute("SELECT id FROM chat_message ORDER BY id")]
            commit, base = self._commit(con, facts)
        here = Here(
            name=names[ticket],
            epic=epic,
            facts=facts,
            role=role,
            visit=visit,
            turn="",
            names={name: number for number, name in names.items()},
            planned=planned,
            main=facts.main or FIRST_MAIN,
            commit=commit,
            base=base,
            states=states,
            messages=messages,
        )
        return replace(here, turn=self._turn(here, "script"))

    def _commit(self, con: sqlite3.Connection, facts: Facts) -> tuple[str, str]:
        me = facts.ticket
        if me.state == State.RELEASE:
            row = con.execute("SELECT sha, base FROM mergeable WHERE ticket = ?", (me.id,)).fetchone()
            if row is not None:  # half way, the whole suite may have to pass again first
                return row[0], row[1] or ""
        if me.level == Level.EPIC:
            return epic_commit(con, me.id) or f"the start of epic {me.id}", ""
        kind = "commit" if me.state == State.IN_PROGRESS else "check"
        query = """SELECT sha FROM result WHERE ticket = ? AND kind = ? AND ok IS NOT 0 AND late = 0
          ORDER BY id DESC LIMIT 1"""
        row = con.execute(query, (me.id, kind)).fetchone()
        return (row[0] if row else ""), ""


def _fits(line: Do, here: Here) -> bool:
    return line.who == ALWAYS or here.role is not None and line.who in (ANYONE, here.role)


def _is_due(line: Do, here: Here) -> bool:
    return _fits(line, here) and all(here.is_in(ticket, state) for ticket, state in line.once.items())
