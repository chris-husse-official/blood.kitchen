"""One deliberate mistake in the workflow for each assumption. TLC has to catch every one of them."""

from collections.abc import Iterable
from dataclasses import dataclass

from checks import shapes, tlc
from checks.shapes import SMALL, Shape, TaskShape

# two tasks that can be built in any order
INDEPENDENT = Shape(1, (TaskShape(1), TaskShape(1)), follow_ups=0, max_findings=0)


@dataclass(frozen=True)
class Broken:
    assumption: str
    model: str
    shape: Shape | None  # None: the model of several epics has no shape
    changes: tuple[tuple[str, str], ...]  # what is replaced, and with what

    def text(self) -> str:
        """The model before the changes."""
        return (shapes.MODELS / f"{self.model}.tla").read_text()

    def search(self) -> tlc.TlcResult:
        """Searches the changed model with only this assumption."""
        text = self.text()
        for old, new in self.changes:
            text = text.replace(old, new)
        if self.shape is None:
            return shapes.search_epics(checks=[self.assumption], model=text, workers=1)
        bounded = self.assumption in shapes.checks_of("workflow-finishes.cfg")
        return shapes.search(self.shape, bounded=bounded, checks=[self.assumption], model=text, workers=1)


def _workflow(assumption: str, old: str, new: str, shape: Shape = SMALL) -> Broken:
    return Broken(assumption, "workflow", shape, ((old, new),))


def _epics(assumption: str, old: str, new: str) -> Broken:
    return Broken(assumption, "epics", None, ((old, new),))


BROKEN: list[Broken] = [
    # a finished story can be cancelled
    _workflow("FinalStaysFinal", r"MayCancelStory(i) == s[i] \notin Final", 'MayCancelStory(i) == s[i] # "cancelled"'),
    # a task that needs a new plan is blocked without the state it came from
    _workflow("BlockedKnowsTheWayBack", r"""tFrom' = [tFrom EXCEPT ![k] = "in_progress"]""", "UNCHANGED tFrom"),
    # an epic is cancelled, and its tasks go on
    _workflow("CancelledIsClosed", r"t' = Stopped(Tasks) /\ Stop(Tasks)", r"t' = t /\ UNCHANGED <<tFrom, tPassed>>"),
    # a clash anywhere throws away what the product manager said about the stories
    _workflow(
        "EpicNeverStuck",
        r""""product_review" THEN sVerdict' = [i \in Stories |-> ""] /\ findings' = {} ELSE UNCHANGED <<sVerdict,""",
        r""""product_review" THEN sVerdict' = [i \in Stories |-> ""] /\ findings' = {}
          ELSE sVerdict' = [i \in Stories |-> ""] /\ UNCHANGED <<""",
    ),
    # a merge can fail again and again
    _workflow(
        "EpicFinishes",
        r"""TaskGoes(k, "release", "in_progress") /\ Back(k)""",
        r"""TaskGoes(k, "release", "in_progress") /\ tPassed' = [tPassed EXCEPT ![k] = {}] /\ UNCHANGED setbacks""",
    ),
    # stories start with the epic's yes, before there is room for it
    _workflow("EpicNotStarted", r'E \notin {"backlog", "ready"}', 'E # "backlog"'),
    # an epic keeps its approvals when the dev lead finds something
    _workflow(
        "OldApprovalsAreGone",
        r'EpicGoes("code_review", "in_progress") /\ Restart',
        r'EpicGoes("code_review", "in_progress") /\ Keep',
    ),
    # an epic doesn't wait for its own follow-ups
    _workflow("NothingOpenInReview", r" /\ \A k \in TasksOf(0) \ ReleaseTasks : t[k] \in Final", ""),
    # an epic doesn't wait for its stories
    _workflow("StoriesBuiltForReview", r'(\A i \in Stories : s[i] \in {"product_review"} \cup Final)', "TRUE"),
    # the epic goes on while its stories still have to be finished
    _workflow("StoriesSettledAfterReview", r'verdict = "ok" /\ \A i \in Stories : s[i] \in Final', 'verdict = "ok"'),
    # the dev lead's approval isn't saved
    _workflow("EpicReviewedInOrder", r"""passed' = passed \cup {"dev"}""", "passed' = passed"),
    # an epic can be cancelled in the middle of its merge
    _workflow(
        "EpicReleaseIsUndisturbed",
        r"""e \notin Final /\ (e = "release" => HalfWay) /\ ~Merging(Tasks) /\ e'""",
        r"e \notin Final /\ ~Merging(Tasks) /\ e'",
    ),
    # an epic is merged without asking for the approval
    _workflow("ManualNeedsApproval", r'(manual # "none" => approved) /\ Keep', "Keep"),
    # the dev lead plans a story before it starts
    _workflow(
        "StoryNotStarted",
        r's[i] = "in_progress" /\ \E k \in Planned(i)',
        r's[i] \in {"ready", "in_progress"} /\ \E k \in Planned(i)',
    ),
    # a story goes back to work while its epic is still in review
    _workflow("StoryBuildsInItsEpic", r'sVerdict[i] = "bad" /\ E = "in_progress"', 'sVerdict[i] = "bad"'),
    # a story counts as built before its last task is
    _workflow("StoryBuiltIsClosed", r"(\A k \in TasksOf(i) : t[k] \in Final) /\ Covered(i)", "Covered(i)"),
    # the product manager reviews and changes stories while the epic is being built
    _workflow(
        "StoryChangesOnlyInReview",
        r'Reviewing == e = "product_review"',
        r'Reviewing == e \in {"product_review", "in_progress"}',
    ),
    # a follow-up of a story starts before the story does again
    _workflow("TaskBuildsInItsStory", r'(IF i = 0 THEN TRUE ELSE s[i] = "in_progress")', "TRUE"),
    # a task is taken before the one it builds on is merged
    _workflow("DependencyIsMerged", r'WorktreeFree /\ \A d \in DependsOn(k) : t[d] = "done"', "WorktreeFree"),
    # a task keeps its approvals when something is found
    _workflow(
        "TaskReviewedInOrder", "Back(k) == tPassed' = [tPassed EXCEPT ![k] = {}]", "Back(k) == UNCHANGED tPassed"
    ),
    # an answered task goes on while another one has the worktree
    _workflow("OneTaskPerWorktree", r"(tFrom[k] \in Coding => WorktreeFree) /\ ", "", INDEPENDENT),
    # a question interrupts a task's merge
    _workflow("TaskReleaseIsUndisturbed", r'Open \ {"blocked", "release"}', r'Open \ {"blocked"}'),
    # an epic passes CI without having its turn
    _epics("OneEpicAtATime", r'turn = i /\ Go(i, "ci", "release")', 'Go(i, "ci", "release")'),
    # an epic is merged although `main` has moved since CI
    _epics(
        "MergedOnLatestMain",
        r'/\ OnLatest(i) /\ IsApproved(i) /\ Go(i, "release", "done")',
        r'/\ IsApproved(i) /\ Go(i, "release", "done")',
    ),
    # a repository is merged before the epic has its approval
    _epics("NothingMergedBeforeReady", r"/\ OnLatest(i) /\ IsApproved(i) /\ merged'", r"/\ OnLatest(i) /\ merged'"),
    # an epic keeps its turn while it waits for an approval
    _epics(
        "WaitingHoldsUpNobody",
        r"""Block(i, "release", "approval") /\ turn' = 0""",
        r'Block(i, "release", "approval") /\ UNCHANGED turn',
    ),
]


def unbroken(assumptions: Iterable[str], broken: Iterable[Broken]) -> list[str]:
    """Assumptions that no mistake breaks, so nobody knows whether they can fail, and mistakes that break none."""
    known, there = sorted(assumptions), sorted(one.assumption for one in broken)
    wrong = [f"no broken workflow shows that {name} can fail" for name in known if name not in there]
    return wrong + [f"{name} is broken, but it's no assumption" for name in there if name not in known]
