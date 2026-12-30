"""What the machines are made of, and the facts their transitions look at."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

Kind = Literal["fixed", "code", "llm"]


class Level(StrEnum):
    EPIC = "epic"
    STORY = "story"
    TASK = "task"


class State(StrEnum):
    BACKLOG = "backlog"
    READY = "ready"
    IN_PROGRESS = "in_progress"
    PRODUCT_REVIEW = "product_review"
    CODE_REVIEW = "code_review"
    QA_REVIEW = "qa_review"
    CI = "ci"
    RELEASE = "release"
    BLOCKED = "blocked"
    DONE = "done"
    CANCELLED = "cancelled"


FINAL = frozenset({State.DONE, State.CANCELLED})
CODING = frozenset({State.IN_PROGRESS, State.CODE_REVIEW, State.QA_REVIEW, State.CI, State.RELEASE})
SHARED = ("cancel", "ask", "clash", "answered")
# What somebody else did to a merge request. The first one comes before everything, the second before the rest
FROM_OUTSIDE = ("merged-by-hand", "interfered")
# What blocks a ticket and has its own ways out, so that no answer just continues it. Each with what it waits for
OWN_WAYS_OUT = {
    "needs-approval": "an approval",
    "needs-explanation": "what a review wants changed",
    "interfered": "what should happen after somebody else changed its merge request, or wants a change there",
}

# What a model decides about the comments on a merge request
ON_MERGE_REQUEST = ("mr-findings", "mr-findings-while-waiting", "mr-findings-half-way")

OWNER, SWARM = "owner", "swarm"
PRODUCT_MANAGER, DEV_LEAD, QA_LEAD = "product_manager", "dev_lead", "qa_lead"
CODER, CI_AGENT, ENGINEERING_MANAGER = "coder", "ci_agent", "engineering_manager"
COLLEAGUES = "colleagues"  # those who approve on the merge request

# What is done in a task. All but the first belong to the epic, and are only done while it's released
WORK, MERGE, WAIT, CHANGE = "work", "merge", "wait", "change"
CHANGES = (WORK, CHANGE)  # those that change a repository
# The repository with what every other one is tested with: the settings' part of a project, in an epic's folder too.
# So no repository of a project can have that name
GATES = "gates"


# ---- facts ----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Ticket:
    id: int
    level: Level
    parent: int | None
    epic: int
    state: State
    came_from: State | None
    blocked_by: str | None  # the transition that blocked it
    question: int | None
    visit: int
    step: int  # the last one that moved it
    entered: int  # the step that brought it where it is; going to Blocked and coming back doesn't count
    priority: int
    from_improvement: bool
    approval: str
    turn: bool
    requires_ci: bool
    version: int
    agreed: bool  # to its current version
    rules: frozenset[int]
    builds_on: frozenset[int]
    covers: frozenset[int]
    fixes: frozenset[int]
    kind: str = WORK  # only of a task
    repository: str = ""  # the one a task works in. Empty: the project's first one, or none for one that waits

    @property
    def counts_as(self) -> State:
        """A blocked ticket is still where it was blocked."""
        return self.came_from or self.state

    @property
    def in_release(self) -> bool:
        """Whether it's a task that is only done while its epic is released."""
        return self.kind != WORK


@dataclass(frozen=True)
class Result:
    id: int
    kind: str
    version: int | None
    role: str | None
    ok: bool | None
    sha: str | None
    base: str | None
    text: str | None
    asked: str | None
    question: int | None
    place: str | None
    needs_plan: bool  # at least one of its findings does


@dataclass(frozen=True)
class Finding:
    """An open finding on an epic or a story, that no task fixes yet."""

    id: int
    ticket: int
    text: str
    lost: bool  # it stands for work that was cancelled, and wasn't found by anyone
    unsolved: bool = False  # it's a conflict in protected files that the product manager still has to solve
    repository: str | None = None  # None: nobody said which one it's about


@dataclass(frozen=True)
class ChangeReview:
    """An open review on the merge request that requests changes."""

    id: int
    author: str
    text: str  # empty when it doesn't say which
    size: str | None = None  # small, unclear or large. None: nobody has sorted it yet


@dataclass(frozen=True)
class WantedChange:
    """What somebody asks for on the merge request, and isn't small. So it's up to you."""

    id: int
    author: str
    text: str
    size: str  # unclear or large
    asked: bool  # it's part of the question that the epic waits for
    decided: int | None  # since when you've agreed to it. The stories change first, and don't say it yet
    repository: str | None = None  # None: the epic has only one


@dataclass(frozen=True)
class Interference:
    """What somebody else did to the epic's branch or merge request, until you've said what should happen."""

    id: int
    what: str  # commits, closed, branch_deleted, or merged for one of several repositories
    by: str
    commits: tuple[str, ...]  # their titles
    asked: bool  # it's part of the question that the epic waits for
    repository: str | None = None  # None: the epic has only one


@dataclass(frozen=True)
class Judgement:
    """What the product manager said about the stories, in the review of their epic."""

    review: int
    found: frozenset[int]  # the tickets with findings


@dataclass(frozen=True)
class Counts:
    """What makes a ticket stuck, counted since the last answer."""

    tries: int = 0  # failed ones, in the current visit
    merges: int = 0  # failed tries at the merge that brought a task back
    checks: int = 0  # failed ones in a row
    reviews: int = 0  # rounds
    follow_ups: int = 0  # rounds


@dataclass(frozen=True)
class Facts:
    """What is saved about a ticket. The transitions decide on nothing else."""

    ticket: Ticket
    tickets: Mapping[int, Ticket]  # the whole epic
    results: tuple[Result, ...] = ()  # of the current visit, oldest first
    question: Result | None = None  # the one a blocked ticket waits for; `asked` is who has it now
    passed_on: bool = False  # somebody else was asked it first
    replies: tuple[Result, ...] = ()  # to that question
    requests: tuple[tuple[int, str], ...] = ()  # open comments on the merge request, but those in `wanted`
    small: frozenset[int] = frozenset()  # those of them that a model has found small already, so they're findings next
    reviews: tuple[ChangeReview, ...] = ()
    wanted: tuple[WantedChange, ...] = ()  # comments and reviews
    interference: tuple[Interference, ...] = ()
    merged_by_hand: str | None = None  # who merged the epic
    merge_begun: bool = False  # the one of an epic in Release, and nobody knows yet how it ended
    merging: bool = False  # a merge of the epic into main was sent, and nobody knows yet how it ended
    findings: tuple[Finding, ...] = ()  # of the whole epic
    judgement: Judgement | None = None
    passed: Mapping[str, Result] = field(default_factory=dict[str, Result])
    on_merge_request: Result | None = None  # the approvals there, if they still count
    missing: str | None = None  # of a task that merges a repository: what the epic still needs for it
    cancelling: frozenset[int] = frozenset()  # tickets of the epic that somebody asked to cancel
    answered: frozenset[int] = frozenset()  # blocked tasks whose question is settled
    asks_you: frozenset[int] = frozenset()  # of an epic: its blocked tasks that wait for your answer
    worker: str | None = None  # the role that is working on it
    main: str | None = None  # the latest version of main, if we know one
    tested_too: frozenset[str] = frozenset()  # earlier versions of main, from which only the epic's own merges led on
    planned_merges: frozenset[int] = frozenset()  # the open ones that the dev lead has planned, not the swarm
    in_main: frozenset[str] = frozenset()  # the repositories that were merged since the epic last changed them
    in_order: frozenset[str] = frozenset()  # those of them that were merged with everything ready
    unmerged: frozenset[str] = frozenset()  # those that its finished tasks changed, and that aren't in main like that
    ever_merged: frozenset[str] = frozenset()  # all of which something is in main, also when they were changed again
    at_once: bool = False  # it's Ready without your yes to its text, since it comes from an import
    import_first: int | None = None  # another epic that fixes the tests of an import, before anything else starts
    about: int = 0  # the newest thing a model could be asked about
    written: int = 0  # when the epic or one of its stories last changed, in Backlog
    answers: Mapping[str, bool] = field(default_factory=dict[str, bool])  # what a model said about it, in this visit
    counts: Counts = Counts()

    @property
    def epic(self) -> Ticket:
        return self.tickets[self.ticket.epic]

    @property
    def stories(self) -> list[Ticket]:
        return [ticket for ticket in self.tickets.values() if ticket.level == Level.STORY]

    @property
    def tasks(self) -> list[Ticket]:
        return [ticket for ticket in self.tickets.values() if ticket.level == Level.TASK]

    def tasks_of(self, parent: int) -> list[Ticket]:
        return [task for task in self.tasks if task.parent == parent]

    def findings_of(self, ticket: int) -> list[Finding]:
        return [finding for finding in self.findings if finding.ticket == ticket]

    @property
    def release_tasks(self) -> list[Ticket]:
        """Those that weren't cancelled."""
        return [task for task in self.tasks if task.in_release and task.state != State.CANCELLED]

    @property
    def half_way(self) -> bool:
        """Whether a part of the epic is merged. From then on it stays in Release until all of it is."""
        return any(task.kind == MERGE and task.state == State.DONE for task in self.tasks)

    @property
    def just_merged(self) -> bool:
        """Whether the first part of the epic is in main, and only the step of its task is missing. That comes first."""
        in_order = (task for task in self.release_tasks if task.kind == MERGE and task.repository in self.in_order)
        return self.ticket.level == Level.EPIC and not self.half_way and any(in_order)

    @property
    def all_merged(self) -> bool:
        return self.half_way and all(task.state in FINAL for task in self.tasks)

    @property
    def nothing_to_merge(self) -> bool:
        """Whether every repository is merged. A task that only waits can still be open."""
        return self.half_way and all(task.state in FINAL or task.kind == WAIT for task in self.tasks)

    @property
    def open_change(self) -> Ticket | None:
        """A task for what came up half way. Nothing else is merged before it's done."""
        open_ = (task for task in self.tasks if task.kind == CHANGE and task.fixes and task.state not in FINAL)
        return next(open_, None)

    @property
    def next_change(self) -> Ticket | None:
        """Also a planned one, once it can be built. The whole suite has to pass after it, so it isn't run now."""
        open_ = (task for task in self.tasks if task.kind == CHANGE and task.state not in FINAL)
        return next((t for t in open_ if all(self.tickets[on].state == State.DONE for on in t.builds_on)), None)

    def latest(self, *kinds: str, role: str | None = None) -> Result | None:
        """The newest result of these kinds in the current visit."""
        for result in reversed(self.results):
            if result.kind in kinds and role in (None, result.role):
                return result
        return None

    @property
    def finished(self) -> bool:
        """Whether the work of this visit left something behind."""
        return any(result.kind not in {"question", "failure", "cancel"} for result in self.results)

    @property
    def unexplained(self) -> list[ChangeReview]:
        """The reviews that don't say what should change, and whose author hasn't said it in another one."""
        explained = {review.author for review in self.reviews if review.text}
        return [review for review in self.reviews if review.author not in explained]

    @property
    def requested(self) -> list[ChangeReview]:
        """The reviews that say what should change, when that's small."""
        return [review for review in self.reviews if review.text and review.size == "small"]

    @property
    def unsorted(self) -> list[ChangeReview]:
        """The reviews of which a model still has to say how much they want changed."""
        return [review for review in self.reviews if review.text and review.size is None]

    @property
    def new_requests(self) -> list[tuple[int, str]]:
        """The comments of which a model still has to say what they want."""
        return [request for request in self.requests if request[0] not in self.small]

    def says_nothing(self, author: str) -> list[int]:
        """The open reviews of this author that don't say what should change. What else they want explains them."""
        return [review.id for review in self.reviews if review.author == author and not review.text]

    @property
    def to_decide(self) -> list[WantedChange]:
        """What you still have to decide."""
        return [one for one in self.wanted if one.decided is None]

    @property
    def to_write(self) -> list[WantedChange]:
        """What you've agreed to, and the product manager brings into the stories first."""
        return [one for one in self.wanted if one.decided is not None]

    @property
    def open_question(self) -> Result | None:
        """The one that the work of this visit ended with. After an answer it isn't open any more."""
        question = self.latest("question")
        return question if question is not None and question.id > self.ticket.step else None


# ---- machines -------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Answer:
    applies: bool | None  # None: a model has to be asked first
    reason: str


class Effect(StrEnum):
    """What a transition changes besides the state."""

    AGREE = "agree"  # the current versions of the epic and its stories are agreed to
    START_WORK = "start work"  # whoever took it goes on with it
    PASS = "pass"  # the review or CI run counts as an approval from now on
    LOSE_APPROVALS = "lose approvals"  # all of them
    LOSE_CI = "lose ci"
    LOSE_APPROVAL = "lose approval"  # of the merge
    LOSE_APPROVAL_IF_FIXED = "lose approval if fixed"  # yours, when the CI agent had to fix something
    APPROVE = "approve"  # the merge
    QUESTION = "question"  # somebody is asked
    FINDING_FROM_REPLY = "finding from reply"
    FINDINGS_FROM_REQUESTS = "findings from requests"
    FINDING_FROM_THEIRS = "finding from theirs"  # half way: the commits of somebody else that you want in the epic
    ACCEPT_FINDINGS = "accept findings"
    DROP_REVIEW = "drop review"  # the findings of this visit's review
    CANCEL_BELOW = "cancel below"  # and what builds on it
    CANCEL_OPEN = "cancel open"  # everything that is still open below the epic
    PLAN_MERGES = "plan merges"  # one for each repository that the epic changes, when it has several
    PLAN_CHANGES = "plan changes"  # one task for each repository in which something was found half way
    WAITED = "waited"  # what a task waited for has happened, since you said so
    EPIC_CHANGED = "epic changed"  # half way, so its suite and its approval were about something else


@dataclass(frozen=True)
class Transition:
    name: str
    source: State
    target: State | None  # None: the state the ticket came from
    kind: Kind
    applies: Callable[[Facts], Answer]
    new_visit: bool = True
    effects: tuple[Effect, ...] = ()


@dataclass(frozen=True)
class Machine:
    level: Level
    states: tuple[State, ...]
    transitions: tuple[Transition, ...]
    priorities: Mapping[State, tuple[tuple[str, str], ...]]  # the higher one, the lower one

    def __post_init__(self) -> None:
        for state in self.states:
            own = [t for t in self.leaving(state) if t.name not in (*SHARED, *FROM_OUTSIDE)]
            if len(own) > 1 and any(t.kind == "fixed" for t in own):
                raise ValueError(f"{self.level} {state}: a fixed transition has to be the only way out")
            names = [t.name for t in self.leaving(state)]
            if len(names) != len(set(names)):
                raise ValueError(f"{self.level} {state}: a transition is defined twice")

    def leaving(self, state: State) -> list[Transition]:
        return [t for t in self.transitions if t.source == state]

    def moves(self) -> set[tuple[str, str, str, str]]:
        """Its level, and for each move the state it leaves, its name and the state it leads to."""
        working = [state for state in self.states if state not in FINAL | {State.BLOCKED}]
        return {
            (self.level.value, t.source.value, t.name, target.value)
            for t in self.transitions
            for target in (working if t.target is None else [t.target])
        }
