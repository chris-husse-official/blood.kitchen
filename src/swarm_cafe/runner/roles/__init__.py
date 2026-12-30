"""What each role does in a run, by the kind of its work."""

from typing import Literal

from swarm_cafe.runner.agent import AgentRun, ChatRun, Part
from swarm_cafe.runner.desk import Shop
from swarm_cafe.runner.roles.chat import Chats
from swarm_cafe.runner.roles.ci_agent import Fixes
from swarm_cafe.runner.roles.coder import Builds
from swarm_cafe.runner.roles.dev_lead import ChatsAboutRequirements, Decides, Plans, ReviewsCode
from swarm_cafe.runner.roles.product_manager import (
    AnswersAboutEpics,
    ChangesStories,
    ChatsAboutEpics,
    ReviewsEpic,
    Solves,
    Starts,
)
from swarm_cafe.runner.roles.qa_lead import ReviewsTests
from swarm_cafe.runner.roles.shared import Answers
from swarm_cafe.workflow.shared import REVIEWERS
from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD, OWNER, PRODUCT_MANAGER, QA_LEAD, SWARM, Level, State

type Kind = Literal[
    "task",
    "review",
    "plan",
    "start",
    "conflict",
    "stories",
    "question",
    "ci",
    "main",
    "suite",
    "project_ci",
    "draft",
    "release",
    "merge",
    "decision",
    "wake",
    "session",
]
# a reading one, or none
WITHOUT_WORKTREE: frozenset[Kind] = frozenset({"plan", "question", "release", "merge", "project_ci", "draft"})
IN_CI: frozenset[Kind] = frozenset({"suite", "ci"})  # they take turns in CI's worktree
_KINDS: dict[tuple[str, Level, State], Kind] = {
    (CODER, Level.TASK, State.READY): "task",
    (CODER, Level.TASK, State.IN_PROGRESS): "task",
    (DEV_LEAD, Level.STORY, State.IN_PROGRESS): "plan",
    (DEV_LEAD, Level.EPIC, State.IN_PROGRESS): "plan",
    (PRODUCT_MANAGER, Level.EPIC, State.IN_PROGRESS): "conflict",  # or the stories, as the loop knows
    (PRODUCT_MANAGER, Level.EPIC, State.READY): "start",
    # plain code does these first, and the loop knows how far it is. A CI agent only starts once something has failed
    (CI_AGENT, Level.EPIC, State.CI): "suite",
    (CI_AGENT, Level.TASK, State.CI): "suite",
    (CI_AGENT, Level.EPIC, State.RELEASE): "release",
}


def kind_of(role: str, level: Level, state: State) -> Kind | None:
    """What this role does for a ticket that waits for it there. None: nothing that is started for it yet."""
    if (role, level, state) == (SWARM, Level.EPIC, State.IN_PROGRESS):
        return "main"
    if role in (OWNER, SWARM):
        return None
    if state == State.BLOCKED:
        return "question"
    if REVIEWERS.get(state) == role:
        return "review"
    return _KINDS.get((role, level, state))


def part(kind: Kind, run: AgentRun, shop: Shop) -> Part:
    role = run.work.role
    match kind:
        case "task":
            return Builds(run, shop)
        case "review":
            return {PRODUCT_MANAGER: ReviewsEpic, DEV_LEAD: ReviewsCode, QA_LEAD: ReviewsTests}[role](run, shop)
        case "plan":
            return Plans(run, shop)
        case "start":
            return Starts(run, shop)
        case "conflict":
            return Solves(run, shop)
        case "stories":
            return ChangesStories(run, shop)
        case "question":
            return {PRODUCT_MANAGER: AnswersAboutEpics, DEV_LEAD: Decides}.get(role, Answers)(run, shop)
        case "ci":
            return Fixes(run, shop)
        case "decision" | "wake" | "session":
            raise ValueError(f"{kind} isn't work on a ticket")
        case "main" | "suite" | "project_ci" | "draft" | "release" | "merge":
            raise ValueError(f"no agent does {kind}, that's for plain code")


def in_chat(run: ChatRun, shop: Shop) -> Part:
    """The same for every role but these two."""
    return {PRODUCT_MANAGER: ChatsAboutEpics, DEV_LEAD: ChatsAboutRequirements}.get(run.employee.role, Chats)(run, shop)
