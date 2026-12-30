---- MODULE workflow ----
\* The model of the ticket workflow (workflow.md): one epic with its stories and tasks.
\* Actions are named after the transitions, invariants after the ones in workflow.md. `Work…` is work that is handed in.
EXTENDS Naturals, FiniteSets
CONSTANTS               \* the shape of the epic, and the limits that keep the model finite
  Stories, Tasks,       \* both numbered from 1; every story has a task that isn't a follow-up
  FollowUps,            \* the tasks that don't exist until something is found
  Deps,                 \* which task builds on which, as <<task, the one it builds on>>
  RequiresCI,           \* the tasks tagged Require CI
  Owner0,               \* the story of each task, 0 for a follow-up and a release task
  Kind,                 \* what each task is: "work", or a release task: "merge", "wait" or "change"
  MaxFindings,          \* how many findings an epic can have
  Bounded               \* TRUE: at most one other setback in total, for EpicFinishes

VARIABLES
  e, eFrom,             \* the epic's state, and the one it was blocked in
  verdict,              \* the product manager's review of the epic: "", "ok" or "bad"
  passed,               \* who approved the epic since it was last In Progress
  manual, approved,     \* the approval that is required, "none", "owner" or "merge_request", and whether it was given
  byHand,               \* somebody else merged its merge request
  s, sFrom, sVerdict,   \* the same for each story
  t, tFrom, tPassed,    \* the same for each task
  owner,                \* the story of a task, 0 for the epic itself
  deps,                 \* Deps, without the unplanned tasks' links to what was cancelled before they were planned
  findings,             \* findings that are not a task yet, by the story they belong to (0: the epic)
  found, setbacks       \* counters that keep the model finite
vars == <<e, eFrom, verdict, passed, manual, approved, byHand, s, sFrom, sVerdict, t, tFrom, tPassed, owner, deps, findings, found, setbacks>>
epicVars == <<e, eFrom, verdict, passed, approved>>
storyVars == <<s, sFrom, sVerdict>>
taskVars == <<t, tFrom, tPassed, owner, deps>>
fixed == <<manual, byHand>>
rest == <<fixed, findings, found, setbacks>>

DependsOn(k) == {d[2] : d \in {x \in deps : x[1] = k}}
Final == {"done", "cancelled"}
Coding == {"in_progress", "code_review", "qa_review", "ci", "release"}
Open == Coding \cup {"ready", "blocked"}
TasksOf(i) == {k \in Tasks : owner[k] = i /\ t[k] # "none"}
Planned(i) == {k \in Tasks \ FollowUps : owner[k] = i}
\* from the merge of its first repository on, an epic stays in Release, and what is found then becomes a `change`
HalfWay == \E k \in Tasks : Kind[k] = "merge" /\ t[k] = "done"
ReleaseTasks == {k \in Tasks : Kind[k] # "work"}
IsRelease(k) == Kind[k] # "work" \/ (HalfWay /\ k \in FollowUps)
\* one that can be built now. The whole suite has to pass after it anyway
OpenChange == \E k \in Tasks :
  t[k] \in Open /\ (Kind[k] = "change" \/ k \in FollowUps) /\ \A d \in DependsOn(k) : t[d] = "done"
\* a blocked ticket still counts as being where it was blocked
E == IF e = "blocked" THEN eFrom ELSE e
S(i) == IF s[i] = "blocked" THEN sFrom[i] ELSE s[i]
T(k) == IF t[k] = "blocked" THEN tFrom[k] ELSE t[k]
\* a task has the epic's worktree while it's being worked on, and gives it up when it's blocked
WorktreeFree == \A k \in Tasks : t[k] \notin Coding
NothingUnbuilt == (\A i \in Stories : s[i] \in {"product_review"} \cup Final) /\ \A k \in TasksOf(0) \ ReleaseTasks : t[k] \in Final
AllBuilt == findings = {} /\ NothingUnbuilt
\* something that wasn't cancelled covers what has to be built
Covered(i) == \E k \in (IF i = 0 THEN Tasks ELSE TasksOf(i)) : t[k] = "done"

Merging(K) == \E k \in K : t[k] = "release"
HasAStory == \E i \in Stories : s[i] # "cancelled"
\* once an epic was agreed to, it's cancelled with its last story: `cancel` comes before its other transitions then
MustCancel == ~HasAStory /\ E # "backlog" /\ ~Merging(Tasks) /\ e \notin Final /\ (e = "release" => HalfWay)

\* ---- the limits: no condition of the workflow, they only keep the model finite. `Limited` says what they refuse -----
Free == {k \in FollowUps : t[k] = "none"}
NextFree == CHOOSE k \in Free : \A l \in Free : k <= l
\* every open finding has a follow-up left that can fix it: `kept` stay open, `new` are added, `used` follow-ups are created
Room(kept, new, used) == found + Cardinality(new) <= MaxFindings /\ Cardinality(kept \cup new) + used <= Cardinality(Free)
RoomFor(B) == Room(findings, B \ findings, 0)
MaySetBack == Bounded => setbacks < 1
Setback == MaySetBack /\ setbacks' = IF Bounded THEN setbacks + 1 ELSE setbacks
Finding(B) == RoomFor(B) /\ found' = found + Cardinality(B \ findings) /\ findings' = findings \cup B

Init ==
  /\ e = "backlog" /\ eFrom = "" /\ verdict = "" /\ passed = {} /\ manual \in {"none", "owner", "merge_request"} /\ approved = FALSE /\ byHand = FALSE
  /\ s = [i \in Stories |-> "backlog"] /\ sFrom = [i \in Stories |-> ""] /\ sVerdict = [i \in Stories |-> ""]
  /\ t = [k \in Tasks |-> "none"] /\ tFrom = [k \in Tasks |-> ""] /\ tPassed = [k \in Tasks |-> {}]
  /\ owner = Owner0 /\ deps = Deps /\ findings = {} /\ found = 0 /\ setbacks = 0

\* ---- epic -----------------------------------------------------------------------------------------------------------
EpicMoves(from, to) == e = from /\ ~MustCancel /\ e' = to /\ verdict' = "" /\ UNCHANGED <<eFrom, storyVars, fixed>>
EpicGoes(from, to) == EpicMoves(from, to) /\ UNCHANGED taskVars
Calm == UNCHANGED <<findings, found, setbacks>>
Keep == UNCHANGED <<passed, approved>>
Restart == passed' = {} /\ approved' = FALSE

EpicAgreed == EpicGoes("backlog", "ready") /\ HasAStory /\ Keep /\ Calm
EpicReadyAtOnce == EpicGoes("backlog", "ready") /\ HasAStory /\ Keep /\ Calm      \* from an import, or to adopt a repository
EpicProposalApproved == EpicGoes("backlog", "ready") /\ HasAStory /\ Keep /\ Calm
EpicStarted == EpicGoes("ready", "in_progress") /\ Keep /\ Calm
EpicBuilt == EpicGoes("in_progress", "product_review") /\ AllBuilt /\ Keep /\ Calm
EpicProductApproved ==
  /\ EpicGoes("product_review", "code_review") /\ verdict = "ok" /\ \A i \in Stories : s[i] \in Final
  /\ passed' = passed \cup {"pm"} /\ UNCHANGED approved /\ Calm
EpicProductFindings == EpicGoes("product_review", "in_progress") /\ verdict = "bad" /\ Restart /\ Calm
EpicCodeApproved == EpicGoes("code_review", "qa_review") /\ passed' = passed \cup {"dev"} /\ UNCHANGED approved /\ Calm
EpicCodeFindings == EpicGoes("code_review", "in_progress") /\ Restart /\ Finding({0}) /\ UNCHANGED setbacks
EpicQaApproved == EpicGoes("qa_review", "ci") /\ passed' = passed \cup {"qa"} /\ UNCHANGED approved /\ Calm
EpicQaFindings == EpicGoes("qa_review", "in_progress") /\ Restart /\ Finding({0}) /\ UNCHANGED setbacks
\* without a plan for its release, the swarm adds the merges, and nothing builds on what wasn't planned
Unplanned == {k \in ReleaseTasks : t[k] = "none"}
EpicCiPassed ==         \* the approval is lost when the CI agent had to fix something
  /\ EpicMoves("ci", "release") /\ passed' = passed \cup {"ci"} /\ UNCHANGED <<findings, found, tFrom, tPassed, owner>>
  /\ t' = [k \in Tasks |-> IF k \in Unplanned /\ Kind[k] = "merge" THEN "ready" ELSE t[k]]
  /\ deps' = {d \in deps : ~(\E k \in Unplanned : Kind[k] # "merge" /\ k \in {d[1], d[2]})}
  /\ \/ UNCHANGED <<approved, setbacks>>
     \/ approved /\ approved' = FALSE /\ Setback
EpicCiFailed == EpicGoes("ci", "in_progress") /\ Restart /\ Finding({0}) /\ UNCHANGED setbacks
EpicMrFindings == EpicGoes("ci", "in_progress") /\ Restart /\ Finding({0}) /\ UNCHANGED setbacks
EpicMrChangesRequested == EpicGoes("ci", "in_progress") /\ Restart /\ Finding({0}) /\ UNCHANGED setbacks    \* the same, without a model
EpicNeedsExplanation ==
  /\ e = "ci" /\ ~MustCancel /\ e' = "blocked" /\ eFrom' = "ci" /\ Setback
  /\ UNCHANGED <<verdict, passed, approved, storyVars, taskVars, fixed, findings, found>>
EpicMainMoved ==
  ~HalfWay /\ EpicGoes("release", "ci") /\ passed' = passed \ {"ci"} /\ Setback /\ UNCHANGED <<approved, findings, found>>
AllMerged == HalfWay /\ \A k \in Tasks : t[k] \notin Open
EpicMerged ==           \* itself when it has only one repository, otherwise with the last of its release tasks
  /\ EpicGoes("release", "done") /\ ((\E k \in ReleaseTasks : t[k] # "none") => AllMerged)
  /\ (manual # "none" => approved) /\ Keep /\ Calm
EpicNeedsApproval ==    \* half way only yours: the approvals on the merge request are waited for in Release
  /\ e = "release" /\ manual # "none" /\ ~approved /\ e' = "blocked" /\ eFrom' = "release"
  /\ (HalfWay => manual = "owner" /\ "ci" \in passed /\ ~OpenChange)
  /\ UNCHANGED <<verdict, passed, approved, storyVars, taskVars, rest>>
Leaves(to) == e = "blocked" /\ ~MustCancel /\ e' = to /\ eFrom' = "" /\ UNCHANGED <<verdict, storyVars, taskVars, fixed>>
EpicApproved ==         \* back through CI, which passes at once when nothing has changed
  Leaves("ci") /\ eFrom = "release" /\ ~HalfWay /\ manual = "owner" /\ approved' = TRUE /\ passed' = passed \ {"ci"} /\ Calm
EpicChangesWanted == Leaves("in_progress") /\ eFrom = "release" /\ ~HalfWay /\ manual = "owner" /\ Restart /\ Finding({0}) /\ UNCHANGED setbacks
\* the same steps, decided on the merge request. They have bodies of their own, or TLC would report their twins' names
EpicMrApproved == Leaves("ci") /\ eFrom = "release" /\ ~HalfWay /\ manual = "merge_request" /\ approved' = TRUE /\ passed' = passed \ {"ci"} /\ Calm
\* what blocked an epic in CI isn't modelled: a question, a clash, a review that says nothing, or what somebody else did
EpicMrFindingsWhileWaiting == Leaves("in_progress") /\ eFrom \in {"release", "ci"} /\ ~HalfWay /\ Restart /\ Finding({0}) /\ UNCHANGED setbacks
EpicMrChangesRequestedWhileWaiting == Leaves("in_progress") /\ eFrom \in {"release", "ci"} /\ ~HalfWay /\ Restart /\ Finding({0}) /\ UNCHANGED setbacks
EpicReviewWithdrawn == Leaves("ci") /\ eFrom = "ci" /\ Keep /\ Calm
EpicFindingsAccepted == \* any that was found, but a story that lost its tasks still has to be built
  /\ Leaves("in_progress") /\ eFrom = "in_progress" /\ findings # {} /\ findings' = {} /\ \A i \in findings : Covered(i)
  /\ Keep /\ UNCHANGED <<found, setbacks>>
EpicWorking == e \notin Final \cup {"blocked"} /\ ~MustCancel
\* a question in Release: before the first merge, the epic counts as being in CI from then on
ToBlocked == IF e = "release" /\ ~HalfWay THEN "ci" ELSE e
EpicStops ==
  /\ EpicWorking /\ e' = "blocked" /\ eFrom' = ToBlocked /\ passed' = (IF ToBlocked = "ci" THEN passed \ {"ci"} ELSE passed)
  /\ UNCHANGED <<approved, s, sFrom, taskVars, fixed, found>>
EpicAsk == EpicStops /\ verdict = "" /\ Setback /\ UNCHANGED <<verdict, sVerdict, findings>>
EpicClash ==            \* the answer starts a new visit: a review of this one no longer counts, and neither do its findings
  /\ EpicStops /\ e # "release" /\ Setback /\ verdict' = ""
  /\ IF e = "product_review" THEN sVerdict' = [i \in Stories |-> ""] /\ findings' = {} ELSE UNCHANGED <<sVerdict, findings>>
\* half way, what blocked an epic can be told: an approval is only asked for once everything is tested, and what somebody
\* else did means that it has to be tested again
ForApproval == manual # "none" /\ ~approved /\ "ci" \in passed /\ ~OpenChange
EpicAnswered == Leaves(eFrom) /\ (eFrom = "release" => HalfWay /\ ~ForApproval) /\ Keep /\ Calm

\* half way: what has to change becomes a task at once, and the rest is only merged once it's tested and approved again
InRelease == e = "release" /\ HalfWay
WaitsInRelease == e = "blocked" /\ eFrom = "release" /\ HalfWay
Untested == InRelease /\ "ci" \notin passed /\ ~OpenChange
StaysHalfWay == HalfWay /\ UNCHANGED <<verdict, storyVars, fixed>>
InReleaseHalfWay == InRelease /\ StaysHalfWay /\ UNCHANGED <<e, eFrom>>
RoomForChange == Room(findings, {0}, 0)
BecomesChange ==
  /\ RoomForChange /\ found' = found + 1 /\ t' = [t EXCEPT ![NextFree] = "ready"]
  /\ passed' = passed \ {"ci"} /\ approved' = FALSE /\ UNCHANGED <<tFrom, tPassed, owner, deps, findings, setbacks>>
BackHalfWay == WaitsInRelease /\ e' = "release" /\ eFrom' = "" /\ StaysHalfWay
TestsAgain == Untested /\ InReleaseHalfWay
EpicCiPassedHalfWay ==
  /\ TestsAgain /\ passed' = passed \cup {"ci"} /\ UNCHANGED <<taskVars, findings, found>>
  /\ \/ UNCHANGED <<approved, setbacks>>
     \/ approved /\ approved' = FALSE /\ Setback
EpicCiFailedHalfWay == TestsAgain /\ BecomesChange
WorkMainMovesHalfWay == \* or anything else after which what isn't merged yet has to be tested again
  /\ InReleaseHalfWay /\ passed' = passed \ {"ci"} /\ UNCHANGED <<approved, taskVars, findings, found>>
  /\ IF "ci" \in passed THEN Setback ELSE UNCHANGED setbacks
EpicMrFindingsHalfWay == InReleaseHalfWay /\ BecomesChange
EpicMrChangesRequestedHalfWay == InReleaseHalfWay /\ BecomesChange
EpicMrApprovedHalfWay ==        \* also when you were asked, and approvals are needed on the merge request since then
  /\ InReleaseHalfWay \/ (BackHalfWay /\ ForApproval)
  /\ manual = "merge_request" /\ ~approved /\ approved' = TRUE /\ UNCHANGED <<passed, taskVars>> /\ Calm
EpicApprovedHalfWay == BackHalfWay /\ manual = "owner" /\ ForApproval /\ approved' = TRUE /\ UNCHANGED <<passed, taskVars>> /\ Calm
EpicChangesWantedHalfWay == BackHalfWay /\ manual = "owner" /\ ForApproval /\ BecomesChange
EpicImportWantedHalfWay == BackHalfWay /\ "ci" \notin passed /\ BecomesChange

\* what somebody else does to its merge request, also while it's blocked. In Release it counts as being in CI from then on
MayInterfere == E \notin Final \cup {"backlog", "ready"} /\ ~AllMerged
EpicInterfered ==       \* a review that nothing has followed from yet is dropped, as with a clash
  /\ MayInterfere /\ e' = "blocked" /\ eFrom' = (IF E = "release" /\ ~HalfWay THEN "ci" ELSE E) /\ Setback /\ passed' = passed \ {"ci"}
  /\ verdict' = "" /\ UNCHANGED <<approved, s, sFrom, taskVars, fixed, found>>
  /\ IF verdict # "" THEN sVerdict' = [i \in Stories |-> ""] /\ findings' = {} ELSE UNCHANGED <<sVerdict, findings>>
Interfered == eFrom \notin {"backlog", "ready"} /\ (eFrom = "release" => HalfWay /\ "ci" \notin passed)
EpicImportWanted == Leaves("in_progress") /\ ~HalfWay /\ Interfered /\ Restart /\ Calm
EpicDropWanted == Leaves(eFrom) /\ Interfered /\ Keep /\ Calm
EpicReopenWanted == Leaves(eFrom) /\ Interfered /\ Keep /\ Calm
\* GitHub needs approvals although the project needed none, or the owner's. From then on only those there count
WorkApprovalsNeeded ==
  /\ e \notin Final /\ ~AllMerged /\ manual # "merge_request" /\ manual' = "merge_request" /\ approved' = FALSE
  /\ UNCHANGED <<e, eFrom, verdict, passed, byHand, storyVars, taskVars, findings, found, setbacks>>

\* a conflict when the latest `main` comes in, or check that fails with it
WorkMainConflict ==
  /\ e = "in_progress" /\ AllBuilt /\ Finding({0})
  /\ UNCHANGED <<epicVars, storyVars, taskVars, fixed, setbacks>>
\* only protected files didn't fit: the product manager solved them, and `main` has come in with that.
\* When check fails with it, that finding takes the place of the conflict, so nothing changes here
WorkConflictSolved ==
  /\ e = "in_progress" /\ NothingUnbuilt /\ findings = {0} /\ findings' = {}
  /\ UNCHANGED <<epicVars, storyVars, taskVars, fixed, found, setbacks>>
\* the product manager's review: it judges the stories too, so it's a step of its own. B: where the findings are, 0 for the epic
Judge(bad) == sVerdict' = [i \in Stories |-> IF S(i) = "product_review" THEN (IF i \in bad THEN "bad" ELSE "ok") ELSE ""]
Reviewing == e = "product_review" /\ verdict = ""
WorkProductOk ==
  /\ Reviewing /\ verdict' = "ok" /\ Judge({})
  /\ UNCHANGED <<e, eFrom, passed, approved, s, sFrom, taskVars, rest>>
MayFind(B) == Reviewing /\ B # {} /\ \A i \in B \ {0} : S(i) = "product_review"
WorkProductFinds(B) ==
  /\ MayFind(B) /\ verdict' = "bad" /\ Judge(B) /\ Finding(B)
  /\ UNCHANGED <<e, eFrom, passed, approved, s, sFrom, taskVars, fixed, setbacks>>

\* ---- story ----------------------------------------------------------------------------------------------------------
StoryGoes(i, from, to) ==
  /\ s[i] = from /\ s' = [s EXCEPT ![i] = to] /\ sVerdict' = [sVerdict EXCEPT ![i] = ""]
  /\ UNCHANGED <<epicVars, sFrom, taskVars, rest>>
StoryAgreed(i) == StoryGoes(i, "backlog", "ready") /\ E # "backlog"
StoryStarted(i) == StoryGoes(i, "ready", "in_progress") /\ E \notin {"backlog", "ready"}
StoryBuilt(i) ==
  /\ StoryGoes(i, "in_progress", "product_review") /\ i \notin findings
  /\ (\A k \in Planned(i) : t[k] # "none") /\ (\A k \in TasksOf(i) : t[k] \in Final) /\ Covered(i)
StoryProductApproved(i) == StoryGoes(i, "product_review", "done") /\ sVerdict[i] = "ok"
StoryProductFindings(i) == StoryGoes(i, "product_review", "in_progress") /\ sVerdict[i] = "bad" /\ E = "in_progress"
StoryWorking(i) == s[i] \notin Final \cup {"blocked"}
StoryStops(i) ==        \* what the product manager said about it belongs to the epic's review, and stays
  /\ StoryWorking(i) /\ s' = [s EXCEPT ![i] = "blocked"] /\ sFrom' = [sFrom EXCEPT ![i] = s[i]]
  /\ UNCHANGED <<epicVars, sVerdict, taskVars, fixed, findings, found>>
StoryAsk(i) == StoryStops(i) /\ Setback
StoryClash(i) == StoryStops(i) /\ Setback
StoryAnswered(i) ==
  /\ s[i] = "blocked" /\ s' = [s EXCEPT ![i] = sFrom[i]] /\ sFrom' = [sFrom EXCEPT ![i] = ""]
  /\ UNCHANGED <<epicVars, sVerdict, taskVars, rest>>

\* the dev lead's planning
WorkPlan(i) ==          \* a task can only build on one that is planned already, or together with it
  /\ s[i] = "in_progress" /\ \E k \in Planned(i) : t[k] = "none"
  /\ \A k \in Planned(i) : \A d \in DependsOn(k) : d \in Planned(i) \/ t[d] # "none"
  /\ t' = [k \in Tasks |-> IF k \in Planned(i) THEN "ready" ELSE t[k]]
  /\ UNCHANGED <<epicVars, storyVars, tFrom, tPassed, owner, deps, rest>>
WorkPlanFollowUp(i) ==
  /\ i \in findings /\ e = "in_progress" /\ (IF i = 0 THEN TRUE ELSE s[i] = "in_progress")
  /\ t' = [t EXCEPT ![NextFree] = "ready"] /\ owner' = [owner EXCEPT ![NextFree] = i]
  /\ findings' = findings \ {i} /\ UNCHANGED <<epicVars, storyVars, tFrom, tPassed, deps, fixed, found, setbacks>>
\* what has to happen in its release, planned with the dev lead's review of the epic, so that it's reviewed too
WorkPlanRelease ==
  /\ e = "code_review" /\ ReleaseTasks # {} /\ Unplanned = ReleaseTasks
  /\ t' = [k \in Tasks |-> IF k \in ReleaseTasks THEN "ready" ELSE t[k]]
  /\ UNCHANGED <<epicVars, storyVars, tFrom, tPassed, owner, deps, rest>>

\* ---- task -----------------------------------------------------------------------------------------------------------
TaskGoes(k, from, to) == t[k] = from /\ t' = [t EXCEPT ![k] = to] /\ UNCHANGED <<epicVars, storyVars, tFrom, owner, deps, fixed, findings, found>>
Forward(k, who) == tPassed' = [tPassed EXCEPT ![k] = @ \cup who] /\ UNCHANGED setbacks
Back(k) == tPassed' = [tPassed EXCEPT ![k] = {}] /\ Setback
TaskTake(k) ==
  /\ TaskGoes(k, "ready", "in_progress") /\ Forward(k, {})
  /\ Kind[k] \in {"work", "change"} /\ (IsRelease(k) => E = "release" /\ HalfWay)
  /\ WorktreeFree /\ \A d \in DependsOn(k) : t[d] = "done"
TaskBuilt(k) == TaskGoes(k, "in_progress", "code_review") /\ Forward(k, {})
TaskCodeApproved(k) == TaskGoes(k, "code_review", "qa_review") /\ Forward(k, {"dev"})
TaskCodeFindings(k) == TaskGoes(k, "code_review", "in_progress") /\ Back(k)
TaskQaApproved(k) == TaskGoes(k, "qa_review", "release") /\ Forward(k, {"qa"}) /\ k \notin RequiresCI
TaskQaApprovedToCi(k) == TaskGoes(k, "qa_review", "ci") /\ Forward(k, {"qa"}) /\ k \in RequiresCI
TaskQaFindings(k) == TaskGoes(k, "qa_review", "in_progress") /\ Back(k)
TaskQaFindingsToLead(k) ==     \* counts as blocked in In Progress: the dev lead changes the plan
  /\ t[k] = "qa_review" /\ t' = [t EXCEPT ![k] = "blocked"] /\ tFrom' = [tFrom EXCEPT ![k] = "in_progress"] /\ Back(k)
  /\ UNCHANGED <<epicVars, storyVars, owner, deps, fixed, findings, found>>
TaskCiPassed(k) == TaskGoes(k, "ci", "release") /\ Forward(k, {"ci"})
TaskCiFailed(k) == TaskGoes(k, "ci", "in_progress") /\ Back(k)
TaskMerged(k) ==         \* a change of a half-merged epic: the suite and the approval are about what was there before
  /\ t[k] = "release" /\ t' = [t EXCEPT ![k] = "done"] /\ Forward(k, {})
  /\ IF IsRelease(k) THEN passed' = passed \ {"ci"} /\ approved' = FALSE ELSE UNCHANGED <<passed, approved>>
  /\ UNCHANGED <<e, eFrom, verdict, storyVars, tFrom, owner, deps, fixed, findings, found>>
\* release tasks that no agent works on. A repository waits for everything that still has to change
ItsTurn(k, kind) == Kind[k] = kind /\ e = "release" /\ \A d \in DependsOn(k) : t[d] = "done"
\* What somebody else merged doesn't wait for its order, only for the planned changes that it builds on
TaskRepositoryMerged(k) ==
  /\ Kind[k] = "merge" /\ e = "release" /\ \A d \in DependsOn(k) : Kind[d] = "change" => t[d] = "done"
  /\ TaskGoes(k, "ready", "done") /\ Forward(k, {}) /\ "ci" \in passed /\ (manual # "none" => approved)
  /\ \A f \in FollowUps : t[f] \notin Open
TaskWaitOver(k) == ItsTurn(k, "wait") /\ TaskGoes(k, "ready", "done") /\ Forward(k, {})
TaskSaidOver(k) == ItsTurn(k, "wait") /\ TaskGoes(k, "ready", "done") /\ Forward(k, {})     \* the same, since you said so
TaskMergeFailed(k) == TaskGoes(k, "release", "in_progress") /\ Back(k)
TaskWorking(k) == t[k] \in Open \ {"blocked", "release"} /\ Kind[k] \in {"work", "change"} /\ (IsRelease(k) => t[k] # "ready")
TaskStops(k) ==
  /\ TaskWorking(k) /\ t' = [t EXCEPT ![k] = "blocked"] /\ tFrom' = [tFrom EXCEPT ![k] = t[k]]
  /\ UNCHANGED <<epicVars, storyVars, tPassed, owner, deps, fixed, findings, found>>
TaskAsk(k) == TaskStops(k) /\ Setback
TaskClash(k) == TaskStops(k) /\ Setback
TaskAnswered(k) ==
  /\ t[k] = "blocked" /\ (tFrom[k] \in Coding => WorktreeFree) /\ t' = [t EXCEPT ![k] = tFrom[k]] /\ tFrom' = [tFrom EXCEPT ![k] = ""]
  /\ UNCHANGED <<epicVars, storyVars, tPassed, owner, deps, rest>>

\* what somebody else does to the draft of a task in CI, also while it's blocked there
TaskInterfered(k) ==
  /\ T(k) = "ci" /\ t' = [t EXCEPT ![k] = "blocked"] /\ tFrom' = [tFrom EXCEPT ![k] = "ci"] /\ Setback
  /\ UNCHANGED <<epicVars, storyVars, tPassed, owner, deps, fixed, findings, found>>
TaskGoesOn(k, to) ==
  /\ t[k] = "blocked" /\ tFrom[k] = "ci" /\ WorktreeFree /\ t' = [t EXCEPT ![k] = to] /\ tFrom' = [tFrom EXCEPT ![k] = ""]
  /\ UNCHANGED <<epicVars, storyVars, owner, deps, rest>>
TaskImportWanted(k) == TaskGoesOn(k, "in_progress") /\ tPassed' = [tPassed EXCEPT ![k] = {}]
TaskDropWanted(k) == TaskGoesOn(k, "ci") /\ UNCHANGED tPassed
TaskReopenWanted(k) == TaskGoesOn(k, "ci") /\ UNCHANGED tPassed

\* ---- cancelling: at once, with everything unfinished below; a running merge is finished first ----------------------
RECURSIVE Along(_)      \* K with every open task that builds on it, all the way and in every story
Along(K) == LET more == K \cup {k \in Tasks : t[k] \in Open /\ DependsOn(k) \cap K # {}} IN IF more = K THEN K ELSE Along(more)
Stopped(K) == [k \in Tasks |-> IF k \in K /\ t[k] \in Open THEN "cancelled" ELSE t[k]]
Stop(K) == tFrom' = [k \in Tasks |-> IF k \in K THEN "" ELSE tFrom[k]] /\ UNCHANGED tPassed
\* what isn't planned yet won't build on tasks that will never be merged
Unlink(K) == deps' = {d \in deps : t[d[1]] # "none" \/ d[2] \notin K}
\* a finding for every other story that loses a task: what is missing there has to be planned
Losing(K, i) == {owner[k] : k \in K} \ {i}
EpicCancel ==
  /\ e \notin Final /\ (e = "release" => HalfWay) /\ ~Merging(Tasks) /\ e' = "cancelled" /\ eFrom' = ""
  /\ t' = Stopped(Tasks) /\ Stop(Tasks) /\ Unlink({k \in Tasks : t[k] # "done"})
  /\ s' = [i \in Stories |-> IF s[i] \in Final THEN s[i] ELSE "cancelled"] /\ sFrom' = [i \in Stories |-> ""]
  /\ UNCHANGED <<verdict, passed, approved, sVerdict, owner, rest>>
EpicEnds == MustCancel /\ EpicCancel    \* with its last story
EpicMergedByHand ==     \* from any state, and what is still open below it is cancelled
  /\ e \notin Final /\ ~Merging(Tasks) /\ e' = "done" /\ eFrom' = "" /\ byHand' = TRUE
  /\ Stop(Tasks) /\ t' = Stopped(Tasks) /\ Unlink({k \in Tasks : t[k] # "done"})
  /\ s' = [i \in Stories |-> IF s[i] \in Final THEN s[i] ELSE "cancelled"] /\ sFrom' = [i \in Stories |-> ""]
  /\ UNCHANGED <<verdict, passed, approved, sVerdict, owner, manual, findings, found, setbacks>>
WithStory(i) == Along({k \in TasksOf(i) : t[k] \in Open})
MayCancelStory(i) == s[i] \notin Final /\ ~Merging(WithStory(i))
RoomToCancelStory(i) == Room(findings \ {i}, Losing(WithStory(i), i) \ findings, 0)
StoryCancel(i) ==
  LET K == WithStory(i)
      lose == Losing(K, i)
  IN /\ MayCancelStory(i) /\ RoomToCancelStory(i)
     /\ t' = Stopped(K) /\ Stop(K) /\ Unlink(K \cup {k \in Planned(i) : t[k] = "none"})
     /\ findings' = (findings \ {i}) \cup lose /\ found' = found + Cardinality(lose \ findings)
     /\ s' = [s EXCEPT ![i] = "cancelled"] /\ sFrom' = [sFrom EXCEPT ![i] = ""]
     /\ UNCHANGED <<epicVars, sVerdict, owner, fixed, setbacks>>
\* the dev lead changes the plan. r = 0: what's done covers it already, otherwise r is the task that replaces it
MayCancelTask(k, r) == t[k] \in Open \ {"release"} /\ ~IsRelease(k) /\ IF r = 0 THEN Covered(owner[k]) ELSE \A l \in Free : r \in Free /\ r <= l
RoomToCancelTask(k, r) == Room(findings, Losing(Along({k}), owner[k]) \ findings, IF r = 0 THEN 0 ELSE 1)
TaskCancel(k, r) ==
  LET K == Along({k})
      lose == Losing(K, owner[k])
  IN /\ MayCancelTask(k, r) /\ RoomToCancelTask(k, r)
     /\ t' = [j \in Tasks |-> IF j = r THEN "ready" ELSE Stopped(K)[j]] /\ Stop(K) /\ Unlink(K)
     /\ owner' = [j \in Tasks |-> IF j = r THEN owner[k] ELSE owner[j]]
     /\ findings' = findings \cup lose /\ found' = found + Cardinality(lose \ findings)
     /\ UNCHANGED <<epicVars, storyVars, fixed, setbacks>>

\* ---- everything together --------------------------------------------------------------------------------------------
EpicSteps ==
  \/ EpicAgreed \/ EpicProposalApproved \/ EpicStarted \/ EpicBuilt \/ EpicProductApproved \/ EpicProductFindings
  \/ EpicCodeApproved \/ EpicCodeFindings \/ EpicQaApproved \/ EpicQaFindings \/ EpicCiPassed \/ EpicCiFailed
  \/ EpicMrFindings \/ EpicMainMoved \/ EpicMerged \/ EpicNeedsApproval \/ EpicApproved \/ EpicMrApproved
  \/ EpicChangesWanted \/ EpicMrFindingsWhileWaiting \/ EpicFindingsAccepted \/ EpicAsk \/ EpicClash
  \/ EpicMrChangesRequested \/ EpicMrChangesRequestedWhileWaiting \/ EpicNeedsExplanation \/ EpicReviewWithdrawn
  \/ EpicReadyAtOnce \/ EpicCiPassedHalfWay \/ EpicCiFailedHalfWay \/ EpicMrFindingsHalfWay
  \/ EpicMrChangesRequestedHalfWay \/ EpicMrApprovedHalfWay \/ EpicApprovedHalfWay \/ EpicChangesWantedHalfWay
  \/ EpicImportWantedHalfWay \/ WorkPlanRelease \/ WorkMainMovesHalfWay
  \/ EpicInterfered \/ EpicImportWanted \/ EpicDropWanted \/ EpicReopenWanted
  \/ EpicAnswered \/ WorkMainConflict \/ WorkConflictSolved \/ WorkProductOk \/ (\E B \in SUBSET (Stories \cup {0}) : WorkProductFinds(B))
  \/ WorkPlanFollowUp(0)
StorySteps(i) ==
  \/ StoryAgreed(i) \/ StoryStarted(i) \/ StoryBuilt(i) \/ StoryProductApproved(i) \/ StoryProductFindings(i)
  \/ StoryAsk(i) \/ StoryClash(i) \/ StoryAnswered(i) \/ StoryCancel(i) \/ WorkPlan(i) \/ WorkPlanFollowUp(i)
TaskSteps(k) ==
  \/ TaskTake(k) \/ TaskBuilt(k) \/ TaskCodeApproved(k) \/ TaskCodeFindings(k) \/ TaskQaApproved(k) \/ TaskQaApprovedToCi(k)
  \/ TaskQaFindings(k) \/ TaskQaFindingsToLead(k) \/ TaskCiPassed(k) \/ TaskCiFailed(k) \/ TaskMerged(k) \/ TaskMergeFailed(k)
  \/ TaskRepositoryMerged(k) \/ TaskWaitOver(k) \/ TaskSaidOver(k)
  \/ TaskInterfered(k) \/ TaskImportWanted(k) \/ TaskDropWanted(k) \/ TaskReopenWanted(k)
  \/ TaskAsk(k) \/ TaskClash(k) \/ TaskAnswered(k) \/ (\E r \in FollowUps \cup {0} : TaskCancel(k, r))
Progress == EpicSteps \/ (\E i \in Stories : StorySteps(i)) \/ (\E k \in Tasks : TaskSteps(k))
\* the steps that bring an epic closer to its end: no question, no new finding, no setback, and nobody who cancels it
ForwardStep ==
  \/ EpicAgreed \/ EpicStarted \/ EpicBuilt \/ EpicProductApproved \/ EpicProductFindings \/ EpicCodeApproved
  \/ EpicQaApproved \/ EpicCiPassed \/ EpicMerged \/ EpicNeedsApproval \/ EpicApproved \/ EpicMrApproved \/ EpicAnswered
  \/ WorkProductOk \/ WorkPlanFollowUp(0) \/ EpicEnds
  \/ EpicCiPassedHalfWay \/ EpicMrApprovedHalfWay \/ EpicApprovedHalfWay
  \/ \E i \in Stories :
       \/ StoryAgreed(i) \/ StoryStarted(i) \/ StoryBuilt(i) \/ StoryProductApproved(i) \/ StoryProductFindings(i)
       \/ StoryAnswered(i) \/ WorkPlan(i) \/ WorkPlanFollowUp(i)
  \/ \E k \in Tasks :
       \/ TaskTake(k) \/ TaskBuilt(k) \/ TaskCodeApproved(k) \/ TaskQaApproved(k) \/ TaskQaApprovedToCi(k)
       \/ TaskCiPassed(k) \/ TaskMerged(k) \/ TaskAnswered(k) \/ TaskRepositoryMerged(k) \/ TaskWaitOver(k) \/ TaskSaidOver(k)
\* the product manager has to write a new story first. The model leaves that out, since its shape is fixed
NeedsAStory == e = "backlog" /\ ~HasAStory
Next == Progress \/ EpicCancel \/ EpicMergedByHand \/ WorkApprovalsNeeded \/ (e \in Final /\ UNCHANGED vars)
Safe == Init /\ [][Next]_vars
Live == Safe /\ WF_vars(Progress \/ EpicEnds)

\* the steps whose condition holds while only a limit refuses them, as <<action, arguments>>. EpicCiPassed isn't among them:
\* a limit can only refuse that the approval is lost with it. A replacement that finds no free follow-up is listed for each of them
If(holds, action, arguments) == IF holds THEN {<<action, arguments>>} ELSE {}
Limited ==
  LET full == ~RoomFor({0})
      calm == ~MaySetBack
  IN If(full /\ e = "code_review", "EpicCodeFindings", <<>>) \cup If(full /\ e = "qa_review", "EpicQaFindings", <<>>)
     \cup If(full /\ e = "ci", "EpicCiFailed", <<>>) \cup If(full /\ e = "ci", "EpicMrFindings", <<>>)
     \cup If(full /\ e = "blocked" /\ eFrom = "release" /\ ~HalfWay /\ manual = "owner", "EpicChangesWanted", <<>>)
     \cup If(full /\ e = "ci", "EpicMrChangesRequested", <<>>)
     \cup UNION {If(full /\ e = "blocked" /\ eFrom \in {"release", "ci"} /\ ~HalfWay, a, <<>>) :
                  a \in {"EpicMrFindingsWhileWaiting", "EpicMrChangesRequestedWhileWaiting"}}
     \cup If(calm /\ e = "ci", "EpicNeedsExplanation", <<>>) \cup If(calm /\ MayInterfere, "EpicInterfered", <<>>)
     \cup If(full /\ e = "in_progress" /\ AllBuilt, "WorkMainConflict", <<>>)
     \cup UNION {If(MayFind(B) /\ ~RoomFor(B), "WorkProductFinds", <<B>>) : B \in SUBSET (Stories \cup {0})}
     \cup UNION {If(MayCancelStory(i) /\ ~RoomToCancelStory(i), "StoryCancel", <<i>>) : i \in Stories}
     \cup UNION {If(MayCancelTask(k, r) /\ ~RoomToCancelTask(k, r), "TaskCancel", <<k, r>>) : k \in Tasks, r \in FollowUps \cup {0}}
     \cup If(calm /\ e = "release" /\ ~HalfWay, "EpicMainMoved", <<>>)
     \cup If(calm /\ EpicWorking /\ verdict = "", "EpicAsk", <<>>) \cup If(calm /\ EpicWorking /\ e # "release", "EpicClash", <<>>)
     \cup If(~RoomForChange /\ Untested, "EpicCiFailedHalfWay", <<>>)
     \cup If(calm /\ InRelease /\ "ci" \in passed, "WorkMainMovesHalfWay", <<>>)
     \cup UNION {If(~RoomForChange /\ InRelease, a, <<>>) : a \in {"EpicMrFindingsHalfWay", "EpicMrChangesRequestedHalfWay"}}
     \cup If(~RoomForChange /\ WaitsInRelease /\ manual = "owner" /\ ForApproval, "EpicChangesWantedHalfWay", <<>>)
     \cup If(~RoomForChange /\ WaitsInRelease /\ "ci" \notin passed, "EpicImportWantedHalfWay", <<>>)
     \cup UNION {If(calm /\ StoryWorking(i), a, <<i>>) : i \in Stories, a \in {"StoryAsk", "StoryClash"}}
     \cup UNION {If(calm /\ TaskWorking(k), a, <<k>>) : k \in Tasks, a \in {"TaskAsk", "TaskClash"}}
     \cup UNION {If(calm /\ t[k] = "code_review", "TaskCodeFindings", <<k>>) : k \in Tasks}
     \cup UNION {If(calm /\ t[k] = "qa_review", a, <<k>>) : k \in Tasks, a \in {"TaskQaFindings", "TaskQaFindingsToLead"}}
     \cup UNION {If(calm /\ t[k] = "ci", "TaskCiFailed", <<k>>) \cup If(calm /\ T(k) = "ci", "TaskInterfered", <<k>>) : k \in Tasks}
     \cup UNION {If(calm /\ t[k] = "release", "TaskMergeFailed", <<k>>) : k \in Tasks}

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
EpicNeverStuck == e \in Final \/ NeedsAStory \/ ENABLED ForwardStep
EpicFinishes == <>(e \in Final \/ NeedsAStory)
\* ---- invariants: epic states ---------------------------------------------------------------------------------------
EpicNotStarted == E \in {"backlog", "ready"} => (\A k \in Tasks : t[k] = "none") /\ \A i \in Stories : S(i) \in {"backlog", "ready", "cancelled"}
OldApprovalsAreGone == E = "in_progress" => passed = {} /\ ~approved
\* but what is only done in its release. Nothing of that starts before a part of it is merged, or is left when it's done
NothingOpenInReview ==
  /\ E \in {"product_review", "code_review", "qa_review", "ci", "release", "done"} => \A k \in Tasks : t[k] \in Open => IsRelease(k)
  /\ E = "done" => \A k \in Tasks : t[k] \notin Open
StoriesBuiltForReview == E = "product_review" => \A i \in Stories : S(i) \in {"product_review"} \cup Final
\* what somebody else merged is done as it was, only that nothing is open any more but findings
StoriesSettledAfterReview == E \in {"code_review", "qa_review", "ci", "release", "done"} => (byHand \/ findings = {}) /\ \A i \in Stories : s[i] \in Final
EpicReviewedInOrder ==
  /\ E = "code_review" => passed = {"pm"}
  /\ E = "qa_review" => passed = {"pm", "dev"}
  /\ E = "ci" => passed = {"pm", "dev", "qa"}
  /\ E \in {"release", "done"} /\ ~byHand => passed = {"pm", "dev", "qa", "ci"} \/ (HalfWay /\ passed = {"pm", "dev", "qa"})
\* once a part of it is merged, nothing leads back from here
EpicReleaseIsUndisturbed == [][(e = "release" /\ e' # e) =>
  \/ EpicMerged \/ EpicMainMoved \/ EpicNeedsApproval \/ EpicInterfered \/ EpicMergedByHand \/ EpicAsk
  \/ (HalfWay /\ EpicCancel)]_vars
ManualNeedsApproval == e = "done" /\ manual # "none" /\ ~byHand => approved
\* ---- invariants: story states --------------------------------------------------------------------------------------
StoryNotStarted == \A i \in Stories : S(i) \in {"backlog", "ready"} => TasksOf(i) = {}
StoryBuildsInItsEpic == \A i \in Stories : S(i) = "in_progress" => E = "in_progress"
StoryBuiltIsClosed == \A i \in Stories : S(i) \in {"product_review", "done"} => \A k \in TasksOf(i) : t[k] \in Final
StoryChangesOnlyInReview == [][
  \A B \in SUBSET (Stories \cup {0}) : B # {0} /\ WorkProductFinds(B) => E = "product_review" /\ \A k \in Tasks : t[k] \in Open => IsRelease(k)]_vars
\* ---- invariants: task states ---------------------------------------------------------------------------------------
TaskBuildsInItsStory == \A k \in Tasks : t[k] \in Open =>
  IF IsRelease(k)       \* worked on in Release, and only once a part of the epic is merged
    THEN T(k) \in Coding => E = "release" /\ HalfWay
    ELSE E = "in_progress" /\ (IF owner[k] = 0 THEN TRUE ELSE S(owner[k]) = "in_progress")
DependencyIsMerged == \A k \in Tasks : T(k) \in Coding => \A d \in DependsOn(k) : t[d] = "done"
TaskReviewedInOrder == \A k \in Tasks :
  /\ T(k) \in {"in_progress", "code_review"} => tPassed[k] = {}
  /\ T(k) = "qa_review" => tPassed[k] = {"dev"}
  /\ T(k) = "ci" => tPassed[k] = {"dev", "qa"}
  /\ T(k) \in {"release", "done"} /\ Kind[k] \in {"work", "change"} => tPassed[k] = {"dev", "qa"} \cup (IF k \in RequiresCI THEN {"ci"} ELSE {})
OneTaskPerWorktree == Cardinality({k \in Tasks : t[k] \in Coding}) <= 1
TaskReleaseIsUndisturbed == [][\A k \in Tasks : (t[k] = "release" /\ t'[k] # t[k]) => (TaskMerged(k) \/ TaskMergeFailed(k))]_vars
====
