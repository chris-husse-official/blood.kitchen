---- MODULE workflow ----
\* The model of the ticket workflow (workflow.md): one epic, two stories, three planned tasks and two follow-ups.
\* Actions are named after the transitions, invariants after the ones in workflow.md.
EXTENDS Naturals, FiniteSets
CONSTANTS
  MaxFindings,          \* how many findings an epic can have, at most 2
  Bounded               \* TRUE: at most one other setback in total, for EpicFinishes

VARIABLES
  e, eFrom,             \* the epic's state, and the one it was blocked in
  verdict,              \* the product manager's review of the epic: "", "ok" or "bad"
  passed,               \* who approved the epic since it was last In Progress
  manual, approved,     \* an approval is required, by the owner or on the merge request, and it was given
  s, sFrom, sVerdict,   \* the same for each story
  t, tFrom, tPassed,    \* the same for each task
  owner,                \* the story of a task, 0 for the epic itself
  findings,             \* findings that are not a task yet, by the story they belong to (0: the epic)
  found, setbacks       \* counters that keep the model finite
vars == <<e, eFrom, verdict, passed, manual, approved, s, sFrom, sVerdict, t, tFrom, tPassed, owner, findings, found, setbacks>>
epicVars == <<e, eFrom, verdict, passed, approved>>
storyVars == <<s, sFrom, sVerdict>>
taskVars == <<t, tFrom, tPassed, owner>>
rest == <<manual, findings, found, setbacks>>

Stories == {1, 2}
Tasks == 1..5
FollowUps == {4, 5}
DependsOn(k) == IF k = 2 THEN {1} ELSE {}
RequiresCI == {3}
Final == {"done", "cancelled"}
Coding == {"in_progress", "code_review", "qa_review", "ci", "release"}
Open == Coding \cup {"ready", "blocked"}
TasksOf(i) == {k \in Tasks : owner[k] = i /\ t[k] # "none"}
Planned(i) == {k \in Tasks \ FollowUps : owner[k] = i}
\* a blocked ticket still counts as being where it was blocked
E == IF e = "blocked" THEN eFrom ELSE e
S(i) == IF s[i] = "blocked" THEN sFrom[i] ELSE s[i]
T(k) == IF t[k] = "blocked" THEN tFrom[k] ELSE t[k]
\* a task has the epic's worktree while it's being worked on, and gives it up when it's blocked
WorktreeFree == \A k \in Tasks : t[k] \notin Coding
Setback == IF Bounded THEN setbacks < 1 /\ setbacks' = setbacks + 1 ELSE setbacks' = setbacks
Finding(i) == found < MaxFindings /\ found' = found + 1 /\ findings' = findings \cup {i}

Init ==
  /\ e = "backlog" /\ eFrom = "" /\ verdict = "" /\ passed = {} /\ manual \in BOOLEAN /\ approved = FALSE
  /\ s = [i \in Stories |-> "backlog"] /\ sFrom = [i \in Stories |-> ""] /\ sVerdict = [i \in Stories |-> ""]
  /\ t = [k \in Tasks |-> "none"] /\ tFrom = [k \in Tasks |-> ""] /\ tPassed = [k \in Tasks |-> {}]
  /\ owner = <<1, 1, 2, 0, 0>> /\ findings = {} /\ found = 0 /\ setbacks = 0

\* ---- epic -----------------------------------------------------------------------------------------------------------
EpicGoes(from, to) == e = from /\ e' = to /\ verdict' = "" /\ UNCHANGED <<eFrom, storyVars, taskVars, manual>>
Calm == UNCHANGED <<findings, found, setbacks>>
Keep == UNCHANGED <<passed, approved>>
Restart == passed' = {} /\ approved' = FALSE

EpicAgreed == EpicGoes("backlog", "ready") /\ Keep /\ Calm
EpicProposalApproved == EpicGoes("backlog", "ready") /\ Keep /\ Calm
EpicStarted == EpicGoes("ready", "in_progress") /\ Keep /\ Calm
EpicBuilt ==
  /\ EpicGoes("in_progress", "product_review") /\ Keep /\ Calm
  /\ findings = {} /\ \A i \in Stories : s[i] \in {"product_review"} \cup Final /\ \A k \in TasksOf(0) : t[k] \in Final
EpicProductApproved ==
  /\ EpicGoes("product_review", "code_review") /\ verdict = "ok" /\ \A i \in Stories : s[i] \in Final
  /\ passed' = passed \cup {"pm"} /\ UNCHANGED approved /\ Calm
EpicProductFindings == EpicGoes("product_review", "in_progress") /\ verdict = "bad" /\ Restart /\ Calm
EpicCodeApproved == EpicGoes("code_review", "qa_review") /\ passed' = passed \cup {"dev"} /\ UNCHANGED approved /\ Calm
EpicCodeFindings == EpicGoes("code_review", "in_progress") /\ Restart /\ Finding(0) /\ UNCHANGED setbacks
EpicQaApproved == EpicGoes("qa_review", "ci") /\ passed' = passed \cup {"qa"} /\ UNCHANGED approved /\ Calm
EpicQaFindings == EpicGoes("qa_review", "in_progress") /\ Restart /\ Finding(0) /\ UNCHANGED setbacks
EpicCiPassed ==         \* the approval is lost when the CI agent had to fix something
  /\ EpicGoes("ci", "release") /\ passed' = passed \cup {"ci"} /\ UNCHANGED <<findings, found>>
  /\ \/ UNCHANGED <<approved, setbacks>>
     \/ approved /\ approved' = FALSE /\ Setback
EpicCiFailed == EpicGoes("ci", "in_progress") /\ Restart /\ Finding(0) /\ UNCHANGED setbacks
EpicMrFindings == EpicGoes("ci", "in_progress") /\ Restart /\ Finding(0) /\ UNCHANGED setbacks
EpicMainMoved ==
  EpicGoes("release", "ci") /\ passed' = passed \ {"ci"} /\ Setback /\ UNCHANGED <<approved, findings, found>>
EpicMerged == EpicGoes("release", "done") /\ (manual => approved) /\ Keep /\ Calm
EpicNeedsApproval ==
  /\ e = "release" /\ manual /\ ~approved /\ e' = "blocked" /\ eFrom' = "release"
  /\ UNCHANGED <<verdict, passed, approved, storyVars, taskVars, rest>>
Leaves(to) == e = "blocked" /\ e' = to /\ eFrom' = "" /\ UNCHANGED <<verdict, storyVars, taskVars, manual>>
EpicApproved ==         \* back through CI, which passes at once when nothing has changed
  Leaves("ci") /\ eFrom = "release" /\ approved' = TRUE /\ passed' = passed \ {"ci"} /\ Calm
EpicChangesWanted == Leaves("in_progress") /\ eFrom = "release" /\ Restart /\ Finding(0) /\ UNCHANGED setbacks
EpicMrApproved == EpicApproved                  \* the same steps, decided on the merge request
EpicMrFindingsWhileWaiting == EpicChangesWanted
EpicFindingsAccepted ==
  /\ Leaves("in_progress") /\ eFrom = "in_progress" /\ findings # {} /\ findings' = {}
  /\ Keep /\ UNCHANGED <<found, setbacks>>
EpicAsk ==              \* `clash` has the same effect
  /\ e \notin Final \cup {"blocked", "release"} /\ verdict = "" /\ e' = "blocked" /\ eFrom' = e /\ Setback
  /\ UNCHANGED <<verdict, passed, approved, storyVars, taskVars, manual, findings, found>>
EpicAnswered == Leaves(eFrom) /\ eFrom # "release" /\ Keep /\ Calm

\* the product manager's review, the only work that has to be a step of its own: it judges the stories too
Judge(bad) == sVerdict' = [i \in Stories |-> IF S(i) = "product_review" THEN (IF i \in bad THEN "bad" ELSE "ok") ELSE ""]
Reviewing == e = "product_review" /\ verdict = "" /\ UNCHANGED <<e, eFrom, passed, approved, s, sFrom, taskVars, manual, setbacks>>
WorkProductOk == Reviewing /\ verdict' = "ok" /\ Judge({}) /\ UNCHANGED <<findings, found>>
WorkProductFinds == Reviewing /\ verdict' = "bad" /\ Judge({}) /\ Finding(0)
WorkStoryChanges(i) == Reviewing /\ S(i) = "product_review" /\ verdict' = "bad" /\ Judge({i}) /\ Finding(i)

\* ---- story ----------------------------------------------------------------------------------------------------------
StoryGoes(i, from, to) ==
  /\ s[i] = from /\ s' = [s EXCEPT ![i] = to] /\ sVerdict' = [sVerdict EXCEPT ![i] = ""]
  /\ UNCHANGED <<epicVars, sFrom, taskVars, rest>>
StoryAgreed(i) == StoryGoes(i, "backlog", "ready") /\ E # "backlog"
StoryStarted(i) == StoryGoes(i, "ready", "in_progress") /\ E \notin {"backlog", "ready"}
StoryBuilt(i) ==
  /\ StoryGoes(i, "in_progress", "product_review") /\ i \notin findings
  /\ (\A k \in Planned(i) : t[k] # "none") /\ (\A k \in TasksOf(i) : t[k] \in Final)
StoryProductApproved(i) == StoryGoes(i, "product_review", "done") /\ sVerdict[i] = "ok"
StoryProductFindings(i) == StoryGoes(i, "product_review", "in_progress") /\ sVerdict[i] = "bad" /\ E = "in_progress"
StoryAsk(i) ==
  /\ s[i] \notin Final \cup {"blocked"} /\ s' = [s EXCEPT ![i] = "blocked"] /\ sFrom' = [sFrom EXCEPT ![i] = s[i]] /\ Setback
  /\ UNCHANGED <<epicVars, sVerdict, taskVars, manual, findings, found>>
StoryAnswered(i) ==
  /\ s[i] = "blocked" /\ s' = [s EXCEPT ![i] = sFrom[i]] /\ sFrom' = [sFrom EXCEPT ![i] = ""]
  /\ UNCHANGED <<epicVars, sVerdict, taskVars, rest>>

\* the dev lead's planning
WorkPlan(i) ==
  /\ s[i] = "in_progress" /\ \E k \in Planned(i) : t[k] = "none"
  /\ t' = [k \in Tasks |-> IF k \in Planned(i) THEN "ready" ELSE t[k]]
  /\ UNCHANGED <<epicVars, storyVars, tFrom, tPassed, owner, rest>>
WorkPlanFollowUp(i) ==
  /\ i \in findings /\ e = "in_progress" /\ (IF i = 0 THEN TRUE ELSE s[i] = "in_progress")
  /\ LET k == IF t[4] = "none" THEN 4 ELSE 5
     IN t[k] = "none" /\ t' = [t EXCEPT ![k] = "ready"] /\ owner' = [owner EXCEPT ![k] = i]
  /\ findings' = findings \ {i} /\ UNCHANGED <<epicVars, storyVars, tFrom, tPassed, manual, found, setbacks>>

\* ---- task -----------------------------------------------------------------------------------------------------------
TaskGoes(k, from, to) == t[k] = from /\ t' = [t EXCEPT ![k] = to] /\ UNCHANGED <<epicVars, storyVars, tFrom, owner, manual, findings, found>>
Forward(k, who) == tPassed' = [tPassed EXCEPT ![k] = @ \cup who] /\ UNCHANGED setbacks
Back(k) == tPassed' = [tPassed EXCEPT ![k] = {}] /\ Setback
TaskTake(k) == TaskGoes(k, "ready", "in_progress") /\ Forward(k, {}) /\ WorktreeFree /\ \A d \in DependsOn(k) : t[d] = "done"
TaskBuilt(k) == TaskGoes(k, "in_progress", "code_review") /\ Forward(k, {})
TaskCodeApproved(k) == TaskGoes(k, "code_review", "qa_review") /\ Forward(k, {"dev"})
TaskCodeFindings(k) == TaskGoes(k, "code_review", "in_progress") /\ Back(k)
TaskQaApproved(k) == TaskGoes(k, "qa_review", "release") /\ Forward(k, {"qa"}) /\ k \notin RequiresCI
TaskQaApprovedToCi(k) == TaskGoes(k, "qa_review", "ci") /\ Forward(k, {"qa"}) /\ k \in RequiresCI
TaskQaFindings(k) == TaskGoes(k, "qa_review", "in_progress") /\ Back(k)
TaskQaFindingsToLead(k) ==     \* counts as blocked in In Progress: the dev lead changes the plan
  /\ t[k] = "qa_review" /\ t' = [t EXCEPT ![k] = "blocked"] /\ tFrom' = [tFrom EXCEPT ![k] = "in_progress"] /\ Back(k)
  /\ UNCHANGED <<epicVars, storyVars, owner, manual, findings, found>>
TaskCiPassed(k) == TaskGoes(k, "ci", "release") /\ Forward(k, {"ci"})
TaskCiFailed(k) == TaskGoes(k, "ci", "in_progress") /\ Back(k)
TaskMerged(k) == TaskGoes(k, "release", "done") /\ Forward(k, {})
TaskMergeFailed(k) == TaskGoes(k, "release", "in_progress") /\ Back(k)
TaskAsk(k) ==
  /\ t[k] \in Open \ {"blocked", "release"} /\ t' = [t EXCEPT ![k] = "blocked"] /\ tFrom' = [tFrom EXCEPT ![k] = t[k]] /\ Setback
  /\ UNCHANGED <<epicVars, storyVars, tPassed, owner, manual, findings, found>>
TaskAnswered(k) ==
  /\ t[k] = "blocked" /\ (tFrom[k] \in Coding => WorktreeFree) /\ t' = [t EXCEPT ![k] = tFrom[k]] /\ tFrom' = [tFrom EXCEPT ![k] = ""]
  /\ UNCHANGED <<epicVars, storyVars, tPassed, owner, rest>>

\* ---- cancelling: at once, with everything unfinished below; a running merge is finished first ----------------------
Merging(K) == \E k \in K : t[k] = "release"
Stop(K) == t' = [k \in Tasks |-> IF k \in K /\ t[k] \in Open THEN "cancelled" ELSE t[k]] /\ tFrom' = [k \in Tasks |-> IF k \in K THEN "" ELSE tFrom[k]]
EpicCancel ==
  /\ e \notin Final \cup {"release"} /\ ~Merging(Tasks) /\ e' = "cancelled" /\ eFrom' = "" /\ Stop(Tasks)
  /\ s' = [i \in Stories |-> IF s[i] \in Final THEN s[i] ELSE "cancelled"] /\ sFrom' = [i \in Stories |-> ""]
  /\ UNCHANGED <<verdict, passed, approved, sVerdict, tPassed, owner, rest>>
StoryCancel(i) ==
  /\ s[i] \notin Final /\ ~Merging(TasksOf(i)) /\ Stop(TasksOf(i)) /\ findings' = findings \ {i}
  /\ s' = [s EXCEPT ![i] = "cancelled"] /\ sFrom' = [sFrom EXCEPT ![i] = ""]
  /\ UNCHANGED <<epicVars, sVerdict, tPassed, owner, manual, found, setbacks>>
TaskCancel(k) ==
  /\ t[k] \in Open /\ ~Merging({k}) /\ Stop({k} \cup {j \in Tasks : k \in DependsOn(j)})
  /\ UNCHANGED <<epicVars, storyVars, tPassed, owner, rest>>

\* ---- everything together --------------------------------------------------------------------------------------------
EpicSteps ==
  \/ EpicAgreed \/ EpicProposalApproved \/ EpicStarted \/ EpicBuilt \/ EpicProductApproved \/ EpicProductFindings
  \/ EpicCodeApproved \/ EpicCodeFindings \/ EpicQaApproved \/ EpicQaFindings \/ EpicCiPassed \/ EpicCiFailed
  \/ EpicMrFindings \/ EpicMainMoved \/ EpicMerged \/ EpicNeedsApproval \/ EpicApproved \/ EpicMrApproved
  \/ EpicChangesWanted \/ EpicMrFindingsWhileWaiting \/ EpicFindingsAccepted \/ EpicAsk \/ EpicAnswered \/ WorkProductOk \/ WorkProductFinds \/ WorkPlanFollowUp(0)
StorySteps(i) ==
  \/ StoryAgreed(i) \/ StoryStarted(i) \/ StoryBuilt(i) \/ StoryProductApproved(i) \/ StoryProductFindings(i)
  \/ StoryAsk(i) \/ StoryAnswered(i) \/ StoryCancel(i) \/ WorkStoryChanges(i) \/ WorkPlan(i) \/ WorkPlanFollowUp(i)
TaskSteps(k) ==
  \/ TaskTake(k) \/ TaskBuilt(k) \/ TaskCodeApproved(k) \/ TaskCodeFindings(k) \/ TaskQaApproved(k) \/ TaskQaApprovedToCi(k)
  \/ TaskQaFindings(k) \/ TaskQaFindingsToLead(k) \/ TaskCiPassed(k) \/ TaskCiFailed(k) \/ TaskMerged(k) \/ TaskMergeFailed(k)
  \/ TaskAsk(k) \/ TaskAnswered(k) \/ TaskCancel(k)
Progress == EpicSteps \/ (\E i \in Stories : StorySteps(i)) \/ (\E k \in Tasks : TaskSteps(k))
\* the steps that bring an epic closer to its end: no question, no cancelling, no new finding, no setback
ForwardStep ==
  \/ EpicAgreed \/ EpicStarted \/ EpicBuilt \/ EpicProductApproved \/ EpicProductFindings \/ EpicCodeApproved
  \/ EpicQaApproved \/ EpicCiPassed \/ EpicMerged \/ EpicNeedsApproval \/ EpicApproved \/ EpicAnswered
  \/ WorkProductOk \/ WorkPlanFollowUp(0)
  \/ \E i \in Stories :
       \/ StoryAgreed(i) \/ StoryStarted(i) \/ StoryBuilt(i) \/ StoryProductApproved(i) \/ StoryProductFindings(i)
       \/ StoryAnswered(i) \/ WorkPlan(i) \/ WorkPlanFollowUp(i)
  \/ \E k \in Tasks :
       \/ TaskTake(k) \/ TaskBuilt(k) \/ TaskCodeApproved(k) \/ TaskQaApproved(k) \/ TaskQaApprovedToCi(k)
       \/ TaskCiPassed(k) \/ TaskMerged(k) \/ TaskAnswered(k)
Next == Progress \/ EpicCancel \/ (e \in Final /\ UNCHANGED vars)
Safe == Init /\ [][Next]_vars
Live == Safe /\ WF_vars(Progress)

\* ---- invariants: tickets -------------------------------------------------------------------------------------------
FinalStaysFinal == [][
  /\ e \in Final => e' = e
  /\ \A i \in Stories : s[i] \in Final => s'[i] = s[i]
  /\ \A k \in Tasks : t[k] \in Final => t'[k] = t[k]]_vars
BlockedKnowsTheWayBack ==
  /\ (e = "blocked") = (eFrom # "") /\ \A i \in Stories : (s[i] = "blocked") = (sFrom[i] # "")
  /\ \A k \in Tasks : (t[k] = "blocked") = (tFrom[k] # "")
CancelledIsClosed ==
  /\ e = "cancelled" => \A i \in Stories : s[i] \in Final
  /\ e = "cancelled" => \A k \in Tasks : t[k] \notin Open
  /\ \A i \in Stories : s[i] = "cancelled" => \A k \in TasksOf(i) : t[k] \notin Open
EpicNeverStuck == e \in Final \/ ENABLED ForwardStep
EpicFinishes == <>(e \in Final)
\* ---- invariants: epic states ---------------------------------------------------------------------------------------
EpicNotStarted == E \in {"backlog", "ready"} => (\A k \in Tasks : t[k] = "none") /\ \A i \in Stories : S(i) \in {"backlog", "ready", "cancelled"}
OldApprovalsAreGone == E = "in_progress" => passed = {} /\ ~approved
NothingOpenInReview == E \in {"product_review", "code_review", "qa_review", "ci", "release", "done"} => \A k \in Tasks : t[k] \notin Open
StoriesBuiltForReview == E = "product_review" => \A i \in Stories : S(i) \in {"product_review"} \cup Final
StoriesSettledAfterReview == E \in {"code_review", "qa_review", "ci", "release", "done"} => findings = {} /\ \A i \in Stories : s[i] \in Final
EpicReviewedInOrder ==
  /\ E = "code_review" => passed = {"pm"}
  /\ E = "qa_review" => passed = {"pm", "dev"}
  /\ E = "ci" => passed = {"pm", "dev", "qa"}
  /\ E \in {"release", "done"} => passed = {"pm", "dev", "qa", "ci"}
EpicReleaseIsUndisturbed == [][(e = "release" /\ e' # e) => (EpicMerged \/ EpicMainMoved \/ EpicNeedsApproval)]_vars
ManualNeedsApproval == e = "done" /\ manual => approved
\* ---- invariants: story states --------------------------------------------------------------------------------------
StoryNotStarted == \A i \in Stories : S(i) \in {"backlog", "ready"} => TasksOf(i) = {}
StoryBuildsInItsEpic == \A i \in Stories : S(i) = "in_progress" => E = "in_progress"
StoryBuiltIsClosed == \A i \in Stories : S(i) \in {"product_review", "done"} => \A k \in TasksOf(i) : t[k] \in Final
StoryChangesOnlyInReview == [][\A i \in Stories : WorkStoryChanges(i) => E = "product_review" /\ \A k \in Tasks : t[k] \notin Open]_vars
\* ---- invariants: task states ---------------------------------------------------------------------------------------
TaskBuildsInItsStory == \A k \in Tasks : t[k] \in Open => E = "in_progress" /\ (IF owner[k] = 0 THEN TRUE ELSE S(owner[k]) = "in_progress")
DependencyIsMerged == \A k \in Tasks : T(k) \in Coding => \A d \in DependsOn(k) : t[d] = "done"
TaskReviewedInOrder == \A k \in Tasks :
  /\ T(k) \in {"in_progress", "code_review"} => tPassed[k] = {}
  /\ T(k) = "qa_review" => tPassed[k] = {"dev"}
  /\ T(k) = "ci" => tPassed[k] = {"dev", "qa"}
  /\ T(k) \in {"release", "done"} => tPassed[k] = {"dev", "qa"} \cup (IF k \in RequiresCI THEN {"ci"} ELSE {})
OneTaskPerWorktree == Cardinality({k \in Tasks : t[k] \in Coding}) <= 1
TaskReleaseIsUndisturbed == [][\A k \in Tasks : (t[k] = "release" /\ t'[k] # t[k]) => (TaskMerged(k) \/ TaskMergeFailed(k))]_vars
====
