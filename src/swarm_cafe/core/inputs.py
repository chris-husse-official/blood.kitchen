"""What comes in from agents, from you, and from outside.

Each has an id from its caller. The same id twice is the same input, and the second one changes nothing.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from swarm_cafe.workflow.types import (
    CI_AGENT,
    CODER,
    DEV_LEAD,
    OWNER,
    PRODUCT_MANAGER,
    SWARM,
)


class NotAllowed(Exception):
    """This can't be handed in, for the reasons it says."""

    def __init__(self, *problems: str):
        super().__init__(", and ".join(problems))
        self.problems = problems


def need(holds: object, reason: str) -> None:
    if not holds:
        raise NotAllowed(reason)


@dataclass(frozen=True)
class Problem:
    """A finding: what is wrong, where, and what would fix it."""

    what: str
    place: str
    fix: str
    ticket: int | None = None  # None: the reviewed ticket itself. A review of an epic can name one of its stories
    needs_plan: bool = False  # a coder can't fix it within the plan
    conflicts: tuple[str, ...] = ()  # the files that don't fit with main, when it's about bringing main in
    protected: tuple[str, ...] = ()  # those of them that only the product manager may change


@dataclass(frozen=True)
class StoryText:
    title: str
    text: str
    rules: Mapping[int, str]  # a rule keeps its number from version to version
    ticket: int | None = None  # None: a new story


@dataclass(frozen=True)
class TaskPlan:
    title: str
    text: str
    covers: tuple[int, ...] = ()  # rules of its story
    fixes: tuple[int, ...] = ()  # findings
    builds_on: tuple[int, ...] = ()  # tasks that exist already
    after: tuple[int, ...] = ()  # tasks of the same plan, by their place in it from 0
    requires_ci: bool = False


@dataclass(frozen=True, kw_only=True)
class _Input:
    id: str


@dataclass(frozen=True, kw_only=True)
class _Work(_Input):
    """What somebody hands in for the ticket it works on."""

    ticket: int
    role: str
    employee: str | None = None
    visit: int | None = None  # the visit the work was started in; None: the current one
    work: int | None = None  # the id of the work it was started for, which says its visit too; None: the open one


@dataclass(frozen=True, kw_only=True)
class WriteEpic(_Input):
    """A new epic, or a new version of one and of its stories. What stays the same gets no new version."""

    title: str
    text: str
    stories: tuple[StoryText, ...] = ()
    ticket: int | None = None  # None: a new epic
    role: str = PRODUCT_MANAGER
    # only of a new one
    source: str | None = None
    from_improvement: bool = False
    approval: Literal["none", "owner", "merge_request"] = "none"


@dataclass(frozen=True, kw_only=True)
class Agree(_Input):
    """What you said about an epic and its stories.

    In Backlog a model decides whether it's a yes. In Ready, in Product Review, and in Backlog for an epic from an
    improvement, the product manager judges that, and only hands in a clear yes: there it counts at once.
    """

    ticket: int
    text: str


@dataclass(frozen=True, kw_only=True)
class RoomForEpic(_Input):
    ticket: int
    role: str = SWARM


@dataclass(frozen=True, kw_only=True)
class CheckedAgainstMain(_Work):
    role: str = PRODUCT_MANAGER
    ok: bool = True
    text: str | None = None


@dataclass(frozen=True, kw_only=True)
class TakeWork(_Input):
    ticket: int
    role: str
    employee: str


@dataclass(frozen=True, kw_only=True)
class Plan(_Work):
    """The tasks of a story, or the follow-ups of a story or an epic."""

    tasks: tuple[TaskPlan, ...]
    role: str = DEV_LEAD


@dataclass(frozen=True, kw_only=True)
class Checked:
    """Check passed on exactly this commit."""

    tree: str  # Git's id of the content it ran on
    output: str | None = None
    seconds: float | None = None


@dataclass(frozen=True, kw_only=True)
class Commit(_Work):
    """The coder is finished."""

    sha: str
    branch: str
    role: str = CODER
    text: str | None = None
    tests: Mapping[int, tuple[str, ...]] = field(default_factory=dict[int, tuple[str, ...]])  # by rule
    requires_ci: bool = False  # the coder asks for a CI run
    check: Checked | None = None  # None: its result comes later, as a `CheckResult`


@dataclass(frozen=True, kw_only=True)
class CheckResult(_Work):
    """Without a commit it's a hand-in that check refused."""

    ok: bool
    sha: str | None = None
    tree: str | None = None  # Git's id of the content it ran on
    role: str = CODER
    output: str | None = None
    seconds: float | None = None


@dataclass(frozen=True, kw_only=True)
class Review(_Work):
    """Without findings it's an approval."""

    sha: str
    findings: tuple[Problem, ...] = ()
    changed_tests: tuple[str, ...] = ()  # existing ones that were changed or removed
    text: str | None = None


@dataclass(frozen=True, kw_only=True)
class CiResult(_Work):
    ok: bool
    sha: str
    base: str | None = None  # the version of main an epic was tested on
    role: str = CI_AGENT
    findings: tuple[Problem, ...] = ()  # the real problems of an epic
    small_fixes: tuple[str, ...] = ()  # what the CI agent fixed itself
    output: str | None = None
    seconds: float | None = None


@dataclass(frozen=True, kw_only=True)
class MergeResult(_Work):
    """The swarm itself merges, or the CI agent."""

    ok: bool
    sha: str | None = None  # what was merged
    base: str | None = None  # the version of main an epic was merged into
    main: str | None = None  # what main is afterwards; None: the merged commit itself
    merged: str | None = None  # the commit that a task became on the epic's branch
    role: str = CI_AGENT
    text: str | None = None


@dataclass(frozen=True, kw_only=True)
class MainMoved(_Input):
    sha: str


@dataclass(frozen=True, kw_only=True)
class MainBroughtIn(_Work):
    """Main came into the epic's branch, or there was a conflict."""

    ok: bool
    base: str
    sha: str | None = None  # what the epic is afterwards
    conflicts: tuple[str, ...] = ()  # the files
    protected: tuple[str, ...] = ()  # those of them that only the product manager may change
    check_failed: str | None = None  # main is in, but check fails now: what it said
    role: str = SWARM
    text: str | None = None


@dataclass(frozen=True, kw_only=True)
class ConflictSolved(_Work):
    """The product manager solved the protected files of a conflict with main."""

    finding: int
    solution: str  # a commit
    main_is_in: bool  # nothing else was in conflict, so the solution is the epic with main in it
    check_failed: str | None = None  # main is in, but check fails now: what it said
    role: str = PRODUCT_MANAGER


@dataclass(frozen=True, kw_only=True)
class ProtectedChanged(_Input):
    """The product manager changed protected files while it works on an epic. Its work goes on."""

    ticket: int
    work: int
    sha: str
    files: tuple[str, ...]
    check_failed: str | None = None


@dataclass(frozen=True, kw_only=True)
class Ask(_Work):
    """The work ended with a question."""

    asked: str
    text: str


@dataclass(frozen=True, kw_only=True)
class Reply(_Input):
    """An answer to the question of a blocked ticket. The dev lead can change a task's plan with it."""

    ticket: int
    role: str
    text: str
    plan: TaskPlan | None = None


@dataclass(frozen=True, kw_only=True)
class PassOn(_Input):
    """Somebody else has to answer the question of a blocked ticket."""

    ticket: int
    role: str  # who was asked
    to: str
    text: str  # why
    work: int | None = None


@dataclass(frozen=True, kw_only=True)
class Note(_Input):
    """What somebody found out about a ticket. It moves nothing."""

    ticket: int
    role: str
    employee: str | None
    text: str


@dataclass(frozen=True, kw_only=True)
class FolderSeen(_Input):
    """What is in the way in the project's folder, and nothing when both are empty."""

    files: tuple[str, ...]  # with uncommitted changes
    error: str | None = None  # what else it is, such as an unfinished merge, or why nobody can look


@dataclass(frozen=True, kw_only=True)
class Approval(_Input):
    """What you said when you were asked to approve the merge. A model decides whether it's a yes."""

    ticket: int
    text: str
    role: str = OWNER


@dataclass(frozen=True, kw_only=True)
class MrComment(_Input):
    ticket: int
    author: str
    text: str


@dataclass(frozen=True, kw_only=True)
class MrApprovals(_Input):
    """Whether all approvals that are needed are there on the merge request."""

    ticket: int
    sha: str
    ok: bool = True


@dataclass(frozen=True, kw_only=True)
class Cancel(_Input):
    """Cancels an epic or a story, with everything below it."""

    ticket: int
    role: str = OWNER
    text: str | None = None


@dataclass(frozen=True, kw_only=True)
class ReplaceTask(_Input):
    """Cancels a task together with a new plan for what it covered."""

    ticket: int
    text: str
    tasks: tuple[TaskPlan, ...] = ()
    settled: Mapping[int, int] = field(default_factory=dict[int, int])  # findings, by the finished task that fixed them
    role: str = DEV_LEAD


@dataclass(frozen=True, kw_only=True)
class FailedTry(_Work):
    """The work ended without anything to hand in."""

    text: str


@dataclass(frozen=True, kw_only=True)
class Interrupted(_Work):
    """The work ended for a reason that says nothing about it. It's no try."""

    reason: Literal["stopped", "crashed", "usage_limit", "sign_in", "moved_on"]
    text: str = ""


@dataclass(frozen=True, kw_only=True)
class RunStarted(_Input):
    """An agent was started for a piece of work or for new messages, or a model was asked to decide something.

    It's about exactly one of the three. The number this gets is the run's.
    """

    ticket: int | None = None  # None: it's about messages
    work: int | None = None
    question: int | None = None  # one of `Core.questions`
    messages: tuple[int, ...] = ()
    employee: str | None = None  # who goes through the messages. Whose work it is, the work says
    provider: str
    model: str
    effort: str | None
    file: str  # what happens in it


@dataclass(frozen=True, kw_only=True)
class RunEnded(_Input):
    """The messages of a run stay new, unless it ended with `handed_in`."""

    ticket: int | None = None  # that of the run
    run: int
    how: Literal["handed_in", "asked", "failed", "interrupted"]
    cost: float | None = None
    then: FailedTry | Interrupted | None = None  # what its work ends with, saved together with the end of the run
    why: str | None = None  # only without a work, which says it otherwise
    provider_waits: Literal["usage_limit", "sign_in"] | None = None  # the same
    provider_until: datetime | None = None  # when the usage limit is over, if the provider said so


@dataclass(frozen=True, kw_only=True)
class GateEnded(_Input):
    ticket: int
    gate: str
    command: str
    tree: str  # Git's id of the content it ran on
    ok: bool
    waited: float  # seconds until it had a slot
    seconds: float  # without the waiting
    file: str
    run: int | None = None  # the run that asked for it


@dataclass(frozen=True, kw_only=True)
class ProviderReady(_Input):
    """Work for this provider can go on, whatever it waited for."""

    provider: str


@dataclass(frozen=True, kw_only=True)
class LlmAnswer(_Input):
    """What a model said to one of `Core.questions`. One that comes too late is kept, and moves nothing."""

    ticket: int
    question: int
    answers: Mapping[str, bool]  # yes or no for each of its transitions


@dataclass(frozen=True, kw_only=True)
class Reorder(_Input):
    """These epics swap their places, so that they come in this order."""

    epics: tuple[int, ...]
    role: str = PRODUCT_MANAGER


@dataclass(frozen=True, kw_only=True)
class Tell(_Input):
    """What you say to the product manager. When its ticket waits for you, it counts as your answer too."""

    ticket: int | None = None  # None: a wish, or anything else
    text: str


@dataclass(frozen=True, kw_only=True)
class Say(_Input):
    """What the product manager says to you."""

    ticket: int | None = None
    text: str
    run: int  # the one that goes through your messages


type Input = (
    WriteEpic
    | Agree
    | RoomForEpic
    | CheckedAgainstMain
    | TakeWork
    | Plan
    | Commit
    | CheckResult
    | Review
    | CiResult
    | MergeResult
    | MainMoved
    | MainBroughtIn
    | ConflictSolved
    | ProtectedChanged
    | Ask
    | Reply
    | PassOn
    | Note
    | FolderSeen
    | Approval
    | MrComment
    | MrApprovals
    | Cancel
    | ReplaceTask
    | FailedTry
    | Interrupted
    | RunStarted
    | RunEnded
    | GateEnded
    | ProviderReady
    | LlmAnswer
    | Reorder
    | Tell
    | Say
)
