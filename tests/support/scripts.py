"""What the scripted team does in each test: the main epic, every detour from its way, and several epics at once."""

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from checks.shapes import TODAY, Shape, TaskShape
from swarm_cafe.chat.chat import Place, Post, React
from swarm_cafe.chat.team import HUMAN, Team
from swarm_cafe.core import inputs as i
from swarm_cafe.core.handin import WORKERS
from swarm_cafe.workflow.types import (
    CI_AGENT,
    CODER,
    DEV_LEAD,
    OWNER,
    PRODUCT_MANAGER,
    QA_LEAD,
    SWARM,
    Level,
    State,
)
from tests.support.team import (
    ALWAYS,
    ANYONE,
    CHANGE_IT,
    IT_BREAKS,
    IT_IS_THERE,
    KEEP_THEM,
    LEAVE_THEM,
    RULES,
    UNCLEAR,
    Act,
    Do,
    EpicScript,
    Given,
    Here,
    Moment,
    Script,
    release,
    usually,
)

S = State
# One story and two stories, with enough follow-ups for every detour
ONE = Shape(1, (TaskShape(1), TaskShape(1, (1,), True)), follow_ups=6, max_findings=8)
TWO = Shape(2, (TaskShape(1), TaskShape(1, (1,)), TaskShape(2, (1,), True)), follow_ups=6, max_findings=8)


API_AND_WEB = ("api", "web")
# One story in two repositories: the swarm adds their merges itself, or the dev lead plans something for between them
_BUILT = (TaskShape(1), TaskShape(1, (1,), True))
MERGES = Shape(1, (*_BUILT, TaskShape(0, kind="merge"), TaskShape(0, (3,), kind="merge")), 6, 8)
IN_MERGES = ("api", "web", "api", "web")
PUBLISHED = Shape(
    1,
    (
        *_BUILT,
        TaskShape(0, kind="merge"),
        TaskShape(0, (3,), kind="wait"),
        TaskShape(0, (4,), kind="change"),
        TaskShape(0, (5,), kind="merge"),
    ),
    follow_ups=6,
    max_findings=8,
)
IN_PUBLISHED = ("api", "web", "api", "", "web", "web")


# ---- what somebody does in one turn ---------------------------------------------------------------------------------


def _one(gives: Callable[[Here], i.Input], who: str = ANYONE) -> Do:
    return Do(lambda here: [gives(here)], who)


def usual(who: str = ANYONE, **once: State) -> Do:
    """What happens without a line too, but only once these tickets are there: `A_epic=State.CI`."""
    return Do(lambda here: [usually(here)], who, {name.replace("_", " "): state for name, state in once.items()})


def once(do: Do, **there: State) -> Do:
    return replace(do, once={name.replace("_", " "): state for name, state in there.items()})


def together(*turns: Do, who: str = ANYONE) -> Do:
    """All of it comes in before the core looks at any of it."""
    return Do(lambda here: [given for turn in turns for given in turn.gives(here)], who)


def finds(*tickets: str, needs_plan: bool = False) -> Do:
    """A review with a finding on each of these tickets, or on the reviewed one."""

    def gives(here: Here) -> i.Input:
        where = [here.names[ticket] for ticket in tickets] or [None]
        found = tuple(i.Problem("It's wrong", "here", "Do it right", ticket, needs_plan) for ticket in where)
        review = usually(here)
        assert isinstance(review, i.Review)
        return replace(review, findings=found)

    return _one(gives)


def _ci_fails(here: Here) -> i.Input:
    ran = usually(here)
    assert isinstance(ran, i.CiResult)
    problems = (i.Problem("A test fails", "the suite", "Fix it"),) if here.me.level == Level.EPIC else ()
    return replace(ran, ok=False, findings=problems)


def _ci_passes_after_a_fix(here: Here) -> i.Input:
    ran = usually(here)
    assert isinstance(ran, i.CiResult)
    return replace(ran, sha=here.turn, small_fixes=("An import was missing",))


def _merge_fails(why: str) -> Do:
    return _one(lambda here: i.MergeResult(id="", ticket=here.me.id, role=str(here.role), ok=False, text=why))


def _check(ok: bool, sha: Callable[[Here], str]) -> Callable[[Here], i.Input]:
    return lambda here: i.CheckResult(id="", ticket=here.me.id, role=SWARM, ok=ok, sha=sha(here))


CART, CART_RULES = "src/cart.py", "docs/design/cart.md"


def main_conflicts(*files: str) -> Do:
    """`main` and the epic both changed these files. Those below `docs/` are protected."""
    protected = tuple(file for file in files if file.startswith("docs/"))
    what = {"text": "Both changed the cart", "conflicts": files, "protected": protected}
    return _one(lambda here: i.MainBroughtIn(id="", ticket=here.me.id, ok=False, base=here.main, **what), SWARM)


def _check_fails_with_main(here: Here) -> i.Input:
    came_in = usually(here)
    assert isinstance(came_in, i.MainBroughtIn)
    return replace(came_in, check_failed="A test of the cart is red")


def _solves_it_all(here: Here) -> i.Input:
    """Nothing but protected files didn't fit, so `main` has come in with the solution."""
    solved = usually(here)
    assert isinstance(solved, i.ConflictSolved)
    return replace(solved, main_is_in=True)


def _solves_it_but_check_fails(here: Here) -> i.Input:
    solved = _solves_it_all(here)
    assert isinstance(solved, i.ConflictSolved)
    return replace(solved, check_failed="A test of the cart is red")


def passes_on(to: str) -> Do:
    """Whoever is asked says that somebody else has to answer."""
    return _one(lambda here: i.PassOn(id="", ticket=here.me.id, role=str(here.role), to=to, text="It isn't mine"))


def _commits(here: Here) -> i.Input:
    return usually(replace(here, role=CODER))


def asks(ticket: str | None = None) -> Do:
    """The work ends with a question for the dev lead."""

    def gives(here: Here) -> i.Input:
        there = here.me if ticket is None else here.facts.tickets[here.names[ticket]]
        role = min(WORKERS[there.level, there.state])
        return i.Ask(id="", ticket=there.id, role=role, asked=DEV_LEAD, text="Which table?")

    return _one(gives, ALWAYS)


def says(text: str) -> Do:
    """What the owner says instead of the usual yes."""

    def gives(here: Here) -> i.Input:
        said = usually(here)
        assert isinstance(said, i.Agree | i.Approval | i.Reply)
        return replace(said, text=text)

    return _one(gives)


def comments(text: str) -> Do:
    """A colleague writes on the merge request."""
    return _one(lambda here: i.MrComment(id="", ticket=here.me.id, author="Ben", text=text), ALWAYS)


def requests_changes(text: str) -> Do:
    """A colleague does it in a review, and perhaps doesn't say which."""
    return _one(
        lambda here: i.MrChangesRequested(id="", ticket=here.me.id, author="Eve", text=text, size="small"), ALWAYS
    )


def _pushes(here: Here) -> i.Input:
    what: dict[str, Any] = {"commit": f"what Ben pushed {here.turn}", "commits": ("Fix the button", "Fix a typo")}
    return i.MrInterfered(id="", ticket=here.names["epic"], what="commits", by="Ben", **what)


def _closes(here: Here) -> i.Input:
    return i.MrInterfered(id="", ticket=here.names["epic"], what="closed", by="Ben", commit=None, commits=())


def _of_the_draft(change: Callable[[Here], i.Input]) -> Callable[[Here], i.Input]:
    """The same with the merge request of the task, which is only there for CI."""

    def gives(here: Here) -> i.Input:
        given = change(here)
        assert isinstance(given, i.MrInterfered)
        return replace(given, ticket=here.me.id)

    return gives


def _merges_by_hand(here: Here) -> i.Input:
    return i.MrMergedByHand(id="", ticket=here.names["epic"], by="Ben", commit=f"merged {here.turn}", passed_ci=False)


def cancels(ticket: str, *, knows: bool = False) -> Do:
    """`knows`: what is merged already stays in main."""
    text = "Not needed any more"
    return _one(lambda here: i.Cancel(id="", ticket=here.names[ticket], text=text, knows_what_stays=knows), ALWAYS)


def replaces(*, by_a_new_one: bool) -> Do:
    """The dev lead cancels a task. A new one takes over, or what is finished covers it already."""

    def gives(here: Here) -> i.Input:
        new = i.TaskPlan("Instead", "What to build", tuple(sorted(here.me.covers)), tuple(sorted(here.me.fixes)))
        tasks = (new,) if by_a_new_one else ()
        return i.ReplaceTask(id="", ticket=here.me.id, text="It was planned wrongly", tasks=tasks)

    return _one(gives, ALWAYS)


def reorders(*epics: str) -> Do:
    return _one(lambda here: i.Reorder(id="", epics=tuple(here.names[epic] for epic in epics)), ALWAYS)


def _changes_a_story(here: Here) -> i.Input:
    """Story 1 gets one more rule. The epic itself stays as it is."""
    story = i.StoryText("Story 1", "What it does", {**RULES, 2: "It's fast"}, here.names["story 1"])
    return i.WriteEpic(id="", ticket=here.me.id, title=here.name, text="What it's for", stories=(story,))


def _agrees(here: Here) -> i.Input:
    return i.Agree(id="", ticket=here.me.id, text="Yes, with that rule too.")


ci_fails, ci_passes_after_a_fix = _one(_ci_fails), _one(_ci_passes_after_a_fix)
conflict, merge_is_blocked = _merge_fails("A conflict"), _merge_fails("A required status is missing")
check_fails_after_the_merge = _merge_fails("Check fails on the merged code")
commits, check_fails = _one(_commits, CODER), _one(_check(False, lambda here: here.commit), SWARM)
check_fails_with_main, solves_it_all = _one(_check_fails_with_main, SWARM), _one(_solves_it_all, PRODUCT_MANAGER)
solves_it_but_check_fails = _one(_solves_it_but_check_fails, PRODUCT_MANAGER)
begins_the_merge = _one(lambda here: i.TakeWork(id="", ticket=here.me.id, role=SWARM, employee="swarm"))
main_moves = _one(lambda here: i.MainMoved(id="", sha=f"main after {here.turn}"), ALWAYS)
approves_on_the_merge_request = _one(lambda here: i.MrApprovals(id="", ticket=here.me.id, sha=here.commit), ALWAYS)
needs_approvals = _one(lambda here: i.MrApprovals(id="", ticket=here.me.id, sha=here.commit, ok=False), ALWAYS)
withdraws_the_review = _one(lambda here: i.MrReviewWithdrawn(id="", ticket=here.me.id, author="Eve"), ALWAYS)
pushes, closes, merges_by_hand = _one(_pushes, ALWAYS), _one(_closes, ALWAYS), _one(_merges_by_hand, ALWAYS)
pushes_to_the_draft, closes_the_draft = _one(_of_the_draft(_pushes), ALWAYS), _one(_of_the_draft(_closes), ALWAYS)
the_try_fails = _one(lambda here: i.FailedTry(id="", ticket=here.me.id, role=str(here.role), text="No connection"))
changes_a_story, agrees = _one(_changes_a_story), _one(_agrees)
says_its_there = _one(lambda here: i.WaitOver(id="", ticket=here.me.id, role=OWNER, text=IT_IS_THERE), SWARM)
plans_the_release = _one(release, DEV_LEAD)
is_from_an_import = _one(lambda here: i.ReadyFromImport(id="", ticket=here.me.id))
passes_check = _one(_check(True, lambda here: here.turn))  # what was committed in the same turn


# ---- scripts --------------------------------------------------------------------------------------------------------


def at(ticket: str, state: State, *turns: Do, visit: int = 1) -> dict[Moment, Act]:
    return {Moment(ticket, state, visit): turns}


def _script(
    shape: Shape,
    turns: dict[Moment, Act],
    *shows: str,
    approval: str = "none",
    from_improvement: bool = False,
    ends: State = State.DONE,
    without: tuple[Level, str, str] | None = None,
    works_in: tuple[str, ...] = (),
) -> Script:
    epic = EpicScript(shape, approval=approval, from_improvement=from_improvement, ends=ends, works_in=works_in)
    return Script((epic,), turns, shows, without, repositories=API_AND_WEB if works_in else ())


MAIN_NAME = "the main epic"
MAIN = _script(
    TODAY,
    at("epic", S.PRODUCT_REVIEW, finds("story 1")) | at("epic", S.QA_REVIEW, finds()),
    *("epic agreed", "epic started", "epic built", "epic product-findings", "epic product-approved"),
    *("epic code-approved", "epic qa-findings", "epic qa-approved", "epic ci-passed", "epic merged"),
    *("story agreed", "story started", "story built", "story product-findings", "story product-approved"),
    *("task take", "task built", "task code-approved", "task qa-approved", "task qa-approved-to-ci"),
    *("task ci-passed", "task merged"),
)

_TASK_STATES = (S.READY, S.IN_PROGRESS, S.CODE_REVIEW, S.QA_REVIEW, S.CI)
_STORY_STATES = (S.BACKLOG, S.READY, S.IN_PROGRESS, S.PRODUCT_REVIEW)
_EPIC_STATES = (*_STORY_STATES, S.CODE_REVIEW, S.QA_REVIEW, S.CI)


def _asked_in(ticket: str, states: tuple[State, ...]) -> dict[Moment, Act]:
    return {Moment(ticket, state): (asks(),) for state in states}


def _found_in_reviews(rounds: int) -> dict[Moment, Act]:
    return {Moment("epic", S.PRODUCT_REVIEW, n): (finds(),) for n in range(1, rounds + 1)}


def _in_two(turns: dict[Moment, Act], *shows: str, **values: Any) -> Script:
    return _script(MERGES, turns, *shows, works_in=IN_MERGES, **values)


def half_way(do: Do) -> Do:
    """Once the first of the two repositories is merged."""
    return once(do, task_3=S.DONE)


DETOURS: dict[str, Script] = {
    # ---- findings ----
    "findings in every review of a task": _script(
        ONE,
        at("task 1", S.CODE_REVIEW, finds()) | at("task 1", S.QA_REVIEW, finds()),
        *("task code-findings", "task qa-findings"),
    ),
    "findings in every review of an epic": _script(
        ONE,
        at("epic", S.PRODUCT_REVIEW, finds("epic", "story 1"))
        | at("epic", S.CODE_REVIEW, finds())
        | at("epic", S.QA_REVIEW, finds()),
        *("epic product-findings", "epic code-findings", "epic qa-findings"),
    ),
    "QA findings that need a new plan": _script(
        ONE, at("task 1", S.QA_REVIEW, finds(needs_plan=True)), "task qa-findings-to-lead", "task answered"
    ),
    "a story changes in the review": _script(
        ONE, at("epic", S.PRODUCT_REVIEW, changes_a_story, agrees), "epic product-findings", "story product-findings"
    ),
    # ---- questions ----
    "a question from every state of a task": _script(
        ONE, _asked_in("task 2", _TASK_STATES), *["task ask", "task answered"] * len(_TASK_STATES)
    ),
    "a question from every state of a story": _script(
        ONE,
        # the epic waits for it, or it would start as soon as it's Ready
        _asked_in("story 1", _STORY_STATES) | at("epic", S.READY, usual(story_1=S.READY)),
        *["story ask", "story answered"] * len(_STORY_STATES),
    ),
    "a question from every state of an epic": _script(
        ONE, _asked_in("epic", _EPIC_STATES), *["epic ask", "epic answered"] * len(_EPIC_STATES)
    ),
    "a question is passed on": _script(
        ONE,
        at("task 1", S.IN_PROGRESS, asks()) | at("task 1", S.BLOCKED, passes_on(PRODUCT_MANAGER)),
        *("task ask", "task answered"),
    ),
    # ---- stuck ----
    "three tries to answer a question fail, and the owner is asked": _script(
        ONE,
        at("task 1", S.IN_PROGRESS, asks()) | at("task 1", S.BLOCKED, *[the_try_fails] * 3),
        *("task ask", "task answered"),
    ),
    "three tries of a task fail": _script(ONE, at("task 1", S.IN_PROGRESS, *[the_try_fails] * 3), "task ask"),
    "three tries of a story fail": _script(ONE, at("story 1", S.IN_PROGRESS, *[the_try_fails] * 3), "story ask"),
    "three tries to start an epic fail, and the owner is asked": _script(
        ONE, at("epic", S.READY, *[replace(the_try_fails, who=PRODUCT_MANAGER)] * 3), "epic ask", "epic answered"
    ),
    "three tries of an epic fail": _script(ONE, at("epic", S.PRODUCT_REVIEW, *[the_try_fails] * 3), "epic ask"),
    "check fails ten times": _script(ONE, at("task 1", S.IN_PROGRESS, *[commits, check_fails] * 10), "task ask"),
    "ten rounds of review": _script(
        ONE,
        {Moment("task 1", S.CODE_REVIEW, n): (finds(),) for n in range(1, 11)},
        *("task code-findings", "task ask", "task answered"),
    ),
    "three tries to merge a task fail": _script(
        ONE, at("task 1", S.RELEASE, *[the_try_fails] * 3), "task merge-failed", "task ask", "task answered"
    ),
    "three tries to merge an epic fail": _script(ONE, at("epic", S.RELEASE, *[the_try_fails] * 3), "epic main-moved"),
    "three rounds of follow-ups, and they have to be fixed": _script(
        ONE, _found_in_reviews(4), "epic ask", "epic answered"
    ),
    "findings are accepted": _script(
        ONE,
        _found_in_reviews(4) | at("epic", S.BLOCKED, says(LEAVE_THEM)),
        *("epic ask", "epic findings-accepted"),
    ),
    # ---- CI, merges and main ----
    "CI of a task fails": _script(ONE, at("task 2", S.CI, ci_fails), "task ci-failed"),
    "CI of an epic fails": _script(ONE, at("epic", S.CI, ci_fails), "epic ci-failed"),
    "a conflict and a failed check when a task is merged": _script(
        ONE,
        at("task 1", S.RELEASE, conflict) | at("task 1", S.RELEASE, check_fails_after_the_merge, visit=2),
        *["task merge-failed"] * 2,
    ),
    "a conflict when main comes in": _script(ONE, at("epic", S.IN_PROGRESS, main_conflicts(CART))),
    "a conflict in protected files, and in others": _script(
        ONE, at("epic", S.IN_PROGRESS, main_conflicts(CART, CART_RULES))
    ),
    "a conflict in protected files only": _script(
        ONE, at("epic", S.IN_PROGRESS, main_conflicts(CART_RULES), solves_it_all)
    ),
    "check fails with the solution of a conflict": _script(
        ONE, at("epic", S.IN_PROGRESS, main_conflicts(CART_RULES), solves_it_but_check_fails)
    ),
    "check fails with the latest main": _script(ONE, at("epic", S.IN_PROGRESS, check_fails_with_main)),
    "main moves in Release, and then the merge is blocked": _script(
        ONE,
        at("epic", S.RELEASE, main_moves) | at("epic", S.RELEASE, merge_is_blocked, visit=2),
        *["epic main-moved"] * 2,
    ),
    # ---- approvals ----
    "approved in the chat": _script(
        ONE,
        at("epic", S.BACKLOG, says(UNCLEAR)) | at("epic", S.BLOCKED, says(UNCLEAR)),
        *("epic agreed", "epic needs-approval", "epic approved"),
        approval="owner",
    ),
    "changes wanted in the chat": _script(
        ONE, at("epic", S.BLOCKED, says(CHANGE_IT)), "epic changes-wanted", "epic approved", approval="owner"
    ),
    "approved on the merge request": _script(
        ONE,
        at("epic", S.BLOCKED, comments(UNCLEAR)),
        *("epic needs-approval", "epic mr-approved"),
        approval="merge_request",
    ),
    "approved on the merge request before anybody asks": _script(
        ONE, at("epic", S.CI, approves_on_the_merge_request), "epic mr-approved", approval="merge_request"
    ),
    "changes wanted on the merge request": _script(
        ONE,
        at("epic", S.BLOCKED, comments(IT_BREAKS)),
        *("epic mr-findings-while-waiting", "epic mr-approved"),
        approval="merge_request",
    ),
    "a fix in CI loses the approval": _script(
        ONE,
        at("epic", S.CI, ci_passes_after_a_fix, visit=2),
        *["epic needs-approval", "epic approved"] * 2,  # the owner is asked again
        approval="owner",
    ),
    # ---- changes asked for on the merge request ----
    "a change is asked for in CI": _script(
        ONE, at("epic", S.CI, comments(UNCLEAR), comments(IT_BREAKS)), "epic mr-findings"
    ),
    "a change is asked for while the owner is waited for": _script(
        ONE, at("epic", S.BLOCKED, comments(IT_BREAKS)), "epic mr-findings-while-waiting", approval="owner"
    ),
    "a change is asked for in Release, and the merge is blocked": _script(
        ONE, at("epic", S.RELEASE, comments(IT_BREAKS), merge_is_blocked), "epic main-moved", "epic mr-findings"
    ),
    "a change is asked for in Release, and it's merged": _script(
        ONE, at("epic", S.RELEASE, comments(IT_BREAKS)), "epic merged"
    ),
    "a review requests changes in CI": _script(
        ONE, at("epic", S.CI, requests_changes(IT_BREAKS)), "epic mr-changes-requested"
    ),
    "a review requests changes while the owner is waited for": _script(
        ONE,
        at("epic", S.BLOCKED, requests_changes(IT_BREAKS)),
        *("epic needs-approval", "epic mr-changes-requested-while-waiting", "epic approved"),
        approval="owner",
    ),
    "a review doesn't say what should change": _script(
        ONE, at("epic", S.CI, requests_changes("")), "epic needs-explanation", "epic mr-findings-while-waiting"
    ),
    "a review that doesn't say what should change is withdrawn": _script(
        ONE,
        at("epic", S.CI, requests_changes("")) | at("epic", S.BLOCKED, withdraws_the_review),
        *("epic needs-explanation", "epic review-withdrawn"),
    ),
    "approvals are needed although the project asks for none": _script(
        ONE, at("epic", S.CI, needs_approvals), "epic needs-approval", "epic mr-approved"
    ),
    "approvals are needed while the owner is waited for": _script(
        ONE, at("epic", S.BLOCKED, needs_approvals), "epic needs-approval", "epic mr-approved", approval="owner"
    ),
    "approvals are needed after the owner has approved": _script(
        ONE,
        at("epic", S.CI, needs_approvals, visit=2),
        *("epic approved", "epic needs-approval", "epic mr-approved"),
        approval="owner",
    ),
    # ---- what somebody else does to the merge request ----
    "commits of somebody else become part of the epic": _script(
        ONE,
        at("epic", S.CODE_REVIEW, pushes) | at("epic", S.BLOCKED, says(KEEP_THEM)),
        *("epic interfered", "epic import-wanted"),
    ),
    "commits of somebody else are thrown away": _script(
        ONE, at("epic", S.RELEASE, pushes), "epic interfered", "epic drop-wanted"
    ),
    "more commits come in before the answer": _script(
        ONE,
        at("epic", S.QA_REVIEW, pushes) | at("epic", S.BLOCKED, pushes),
        *["epic interfered"] * 2,
        "epic drop-wanted",
    ),
    "somebody closes the merge request while a task is built": _script(
        ONE, at("task 1", S.IN_PROGRESS, closes), "epic interfered", "epic reopen-wanted"
    ),
    "commits of somebody else become part of a task": _script(
        ONE,
        at("task 2", S.CI, pushes_to_the_draft) | at("task 2", S.BLOCKED, says(KEEP_THEM)),
        *("task interfered", "task import-wanted"),
    ),
    "commits of somebody else to a task are thrown away": _script(
        ONE, at("task 2", S.CI, pushes_to_the_draft), "task interfered", "task drop-wanted"
    ),
    "somebody closes the draft of a task": _script(
        ONE, at("task 2", S.CI, closes_the_draft), "task interfered", "task reopen-wanted"
    ),
    "somebody else merges the epic": _script(ONE, at("task 1", S.QA_REVIEW, merges_by_hand), "epic merged-by-hand"),
    "somebody else merges the epic during the merge of a task": _script(
        ONE, at("task 1", S.RELEASE, merges_by_hand), "task merged", "epic merged-by-hand"
    ),
    # ---- cancelling ----
    "a task is replaced, and another story loses one with it": _script(
        TWO, at("task 1", S.IN_PROGRESS, replaces(by_a_new_one=True)), "task cancel"
    ),
    "a task isn't needed any more": _script(
        ONE, at("task 2", S.READY, once(replaces(by_a_new_one=False), task_1=S.DONE)), "task cancel"
    ),
    "a story is cancelled": _script(TWO, at("task 1", S.CODE_REVIEW, cancels("story 1")), "story cancel"),
    "a story is cancelled during a merge": _script(TWO, at("task 1", S.RELEASE, cancels("story 1")), "story cancel"),
    "an epic is cancelled": _script(
        ONE, at("task 1", S.QA_REVIEW, cancels("epic")), "epic cancel", ends=State.CANCELLED
    ),
    "an epic is cancelled during the merge of a task": _script(
        ONE, at("task 1", S.RELEASE, cancels("epic")), "task merged", "epic cancel", ends=State.CANCELLED
    ),
    "an epic is cancelled during its merge, which fails": _script(
        ONE,
        at("epic", S.RELEASE, begins_the_merge, cancels("epic"), merge_is_blocked),
        *("epic main-moved", "epic cancel"),
        ends=State.CANCELLED,
    ),
    "an epic is cancelled during its merge, which succeeds": _script(
        ONE, at("epic", S.RELEASE, begins_the_merge, cancels("epic")), "epic merged"
    ),
    "an epic is cancelled while it waits for its merge": _script(
        ONE, at("epic", S.RELEASE, cancels("epic")), "epic main-moved", "epic cancel", ends=State.CANCELLED
    ),
    "all stories of an epic are cancelled": _script(
        TWO,
        at("task 1", S.CODE_REVIEW, cancels("story 2"), cancels("story 1")),
        *("story cancel", "story cancel", "epic cancel"),
        ends=State.CANCELLED,
    ),
    # ---- several repositories ----
    "two repositories are merged one after the other": _in_two(
        {}, "epic ci-passed", *["task repository-merged"] * 2, "epic merged"
    ),
    "something has to happen between two merges": _script(
        PUBLISHED,
        at("epic", S.CODE_REVIEW, plans_the_release),
        *("task repository-merged", "task wait-over", "epic ci-passed-half-way", "task repository-merged"),
        works_in=IN_PUBLISHED,
    ),
    "the owner says that a wait is over": _script(
        PUBLISHED,
        at("epic", S.CODE_REVIEW, plans_the_release) | at("task 4", S.READY, says_its_there),
        *("task repository-merged", "task said-over", "epic ci-passed-half-way", "task repository-merged"),
        works_in=IN_PUBLISHED,
    ),
    "main moves half way, and then CI fails": _in_two(
        at("epic", S.RELEASE, half_way(main_moves), ci_fails),
        *("epic ci-failed-half-way", "epic ci-passed-half-way"),
    ),
    "a comment asks for a change half way": _in_two(
        at("epic", S.RELEASE, half_way(comments(IT_BREAKS))), "epic mr-findings-half-way", "epic ci-passed-half-way"
    ),
    "a review requests changes half way": _in_two(
        at("epic", S.RELEASE, half_way(requests_changes(IT_BREAKS))),
        *("epic mr-changes-requested-half-way", "epic ci-passed-half-way"),
    ),
    "the owner is asked again half way, and wants changes first": _in_two(
        # the first time in Release it's only asked for the approval, and goes through CI again
        at("epic", S.RELEASE, half_way(requests_changes(IT_BREAKS)), visit=2)
        | at("epic", S.BLOCKED, says(CHANGE_IT), visit=2),
        *("epic approved", "epic changes-wanted-half-way", "epic approved-half-way"),
        approval="owner",
    ),
    "approvals on the merge request are needed again half way": _in_two(
        at("epic", S.RELEASE, half_way(requests_changes(IT_BREAKS)), visit=2)
        | at("epic", S.RELEASE, approves_on_the_merge_request, visit=4),
        *("epic mr-approved", "epic mr-approved-half-way"),
        approval="merge_request",
    ),
    "commits of somebody else become a change half way": _in_two(
        at("epic", S.RELEASE, half_way(pushes)) | at("epic", S.BLOCKED, says(KEEP_THEM)),
        *("epic interfered", "epic import-wanted-half-way"),
    ),
    "commits of somebody else are thrown away half way": _in_two(
        at("epic", S.RELEASE, half_way(pushes)), "epic interfered", "epic drop-wanted", "epic ci-passed-half-way"
    ),
    "a merge is refused half way": _in_two(
        at("epic", S.RELEASE, half_way(asks())), "epic ask", "epic answered", "task repository-merged"
    ),
    "an epic is cancelled half way": _in_two(
        at("epic", S.RELEASE, half_way(cancels("epic", knows=True))), "epic cancel", ends=State.CANCELLED
    ),
    # ---- the rest ----
    "an epic from an import": _script(ONE, at("epic", S.BACKLOG, is_from_an_import), "epic ready-at-once"),
    "an epic from an improvement": _script(ONE, {}, "epic proposal-approved", from_improvement=True),
    "a clash of an epic": _script(
        ONE,
        at("epic", S.CI, together(usual(), comments(IT_BREAKS), who=CI_AGENT)),
        *("epic clash", "epic answered", "epic mr-findings"),
        without=(Level.EPIC, "mr-findings", "ci-passed"),
    ),
    "a clash of a story": _script(
        ONE,
        at("task 2", S.RELEASE, together(asks("story 1"), usual())),
        *("story clash", "story answered"),
        without=(Level.STORY, "ask", "built"),
    ),
    "a clash of a task": _script(
        ONE,
        at("task 1", S.IN_PROGRESS, together(commits, asks(), passes_check)),
        *("task clash", "task answered"),
        without=(Level.TASK, "ask", "built"),
    ),
}


# ---- several epics --------------------------------------------------------------------------------------------------


def _several(turns: dict[Moment, Act], *shows: str, approval: str = "none", first_ends: State = State.DONE) -> Script:
    epics = tuple(
        EpicScript(ONE, name, approval=approval, ends=first_ends if name == "A" else State.DONE) for name in "ABC"
    )
    return Script(epics, turns, shows)


def _arrive_in_ci(second: str, third: str) -> dict[Moment, Act]:
    """A comes into CI first, then these two. So all three are there, and only one can have the turn."""
    return at(f"{second} epic", S.CODE_REVIEW, usual(A_epic=S.CI)) | at(
        f"{third} epic", S.CODE_REVIEW, usual(**{f"{second}_epic": S.CI})
    )


_ALL_THERE = {"B_epic": S.CI, "C_epic": S.CI}

SEVERAL: dict[str, Script] = {
    "three epics, one at a time": _several(
        _arrive_in_ci("C", "B") | at("A epic", S.CI, usual(**_ALL_THERE)), "epic merged"
    ),
    "the order changes": _several(
        _arrive_in_ci("B", "C")
        | at("A epic", S.CI, once(reorders("A epic", "C epic", "B epic"), **_ALL_THERE), usual()),
        "epic merged",
    ),
    "one waits for its approval": _several(
        at("A epic", S.BLOCKED, usual(B_epic=S.DONE, C_epic=S.DONE)),
        *("epic needs-approval", "epic approved"),
        approval="owner",
    ),
    "one waits for what a review wants changed": _several(
        at("A epic", S.CI, requests_changes("")) | at("A epic", S.BLOCKED, usual(B_epic=S.DONE, C_epic=S.DONE)),
        *("epic needs-explanation", "epic mr-findings-while-waiting"),
    ),
    "somebody else moves main": _several(
        _arrive_in_ci("C", "B") | at("A epic", S.CI, usual(**_ALL_THERE)) | at("A epic", S.RELEASE, main_moves),
        "epic main-moved",
    ),
    "the epic whose turn it is gets cancelled": _several(
        _arrive_in_ci("C", "B") | at("A epic", S.CI, once(cancels("A epic"), **_ALL_THERE)),
        "epic cancel",
        first_ends=State.CANCELLED,
    ),
    # A changes both repositories, B what A still has to merge, and C what A has merged already
    "one waits in the middle of its release": Script(
        (
            EpicScript(PUBLISHED, "A", works_in=IN_PUBLISHED),
            EpicScript(ONE, "B", works_in=("web", "web")),
            EpicScript(ONE, "C", works_in=("api", "api")),
        ),
        at("A epic", S.CODE_REVIEW, plans_the_release)
        | at("A epic", S.CI, usual(B_epic=S.CI, C_epic=S.CI))
        | at("A task 4", S.READY, usual(C_epic=S.DONE)),
        ("task wait-over", "epic ci-passed-half-way", "epic merged"),
        repositories=API_AND_WEB,
    ),
}


# ---- the recorded databases -----------------------------------------------------------------------------------------


def writes(author: str, text: str, *, channel: str | None = None, on: str | None = None, answers: bool = False) -> Do:
    """A message in a channel or on a ticket. `answers`: in the thread of the message before it."""

    def gives(here: Here) -> list[Given]:
        thread = here.messages[-1] if answers else None
        place = Place(channel, thread) if on is None else Place(ticket=here.names[on])
        return [Post("", author, place, text)]

    return Do(gives, ALWAYS)


def reacts(author: str, emoji: str) -> Do:
    """To the last message."""
    return Do(lambda here: [React("", author, here.messages[-1], emoji)], ALWAYS)


def _ada_asks(here: Here) -> i.Input:
    """With her name, so that it's a message on the ticket too."""
    return i.Ask(id="", ticket=here.me.id, role=CODER, asked=DEV_LEAD, text="Which table?", employee="Ada")


# This never changes: databases of old versions were recorded in the middle of it, and tests go on with it from there
# (recorded.py). What newer versions should show as well needs a script of its own.
RECORDED = Script(
    (EpicScript(Shape(2, (TaskShape(1), TaskShape(1, (1,)), TaskShape(2, (1,), True)), 6, 8)),),
    at(
        "epic",
        S.BACKLOG,
        writes(HUMAN, "The cart forgets what's in it — can we fix that? 🛒", channel="product"),
        writes(
            "product manager", "Yes, I've written an epic. @dev-lead, is a day enough?", channel="product", answers=True
        ),
        reacts(HUMAN, "👍"),
    )
    | at(
        "task 1", S.IN_PROGRESS, writes("Ada", "@dev-lead It isn't in the plan, but there's an old index.", on="task 1")
    )
    | at("task 1", S.CODE_REVIEW, finds())
    | at("task 2", S.IN_PROGRESS, _one(_ada_asks, ALWAYS))
    | at("task 2", S.BLOCKED, reacts("dev lead", "👀"))
    | at("epic", S.PRODUCT_REVIEW, finds("story 1"))
    | at("epic", S.CI, writes(HUMAN, "How long does that take?", on="epic")),
    team=Team.of(
        {"product manager": PRODUCT_MANAGER, "dev lead": DEV_LEAD, "Ada": CODER, "QA lead": QA_LEAD},
        {"product": ["product manager"], "dev": ["dev lead", "Ada", "QA lead"]},
    ),
)
