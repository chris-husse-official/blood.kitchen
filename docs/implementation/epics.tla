---- MODULE epics ----
\* Several epics on their way into main: only one at a time goes through CI and Release (workflow.md, "Several epics").
\* What happens before CI is one state here, "building"; workflow.tla has the details.
\* Actions are named after the epic's transitions. `Work…` is what comes in from outside, and the turn.
EXTENDS Naturals, FiniteSets
VARIABLES
  st, from,     \* each epic's state, and the one it was blocked in
  why,          \* what a blocked epic waits for: "answer", "approval", "explanation" or "interference"
  turn,         \* the epic whose turn it is, 0 for none
  main,         \* the version of main
  tested,       \* the version of main each epic passed CI on
  approved,     \* whether each epic has the approval that is required
  manual,       \* which one that is, for all of them: "none", "owner" or "merge_request"
  setbacks
vars == <<st, from, why, turn, main, tested, approved, manual, setbacks>>
Epics == 1..3   \* in priority order
Final == {"done", "cancelled"}

Init ==
  /\ st = [i \in Epics |-> "building"] /\ from = [i \in Epics |-> ""] /\ why = [i \in Epics |-> ""] /\ turn = 0 /\ main = 1
  /\ tested = [i \in Epics |-> 0] /\ approved = [i \in Epics |-> FALSE] /\ manual \in {"none", "owner", "merge_request"} /\ setbacks = 0
Setback == setbacks < 3 /\ setbacks' = setbacks + 1
Go(i, a, b) == st[i] = a /\ st' = [st EXCEPT ![i] = b]
GiveUpTurn(i) == turn' = IF turn = i THEN 0 ELSE turn
LoseApproval(i) == approved' = [approved EXCEPT ![i] = FALSE]
Block(i, a, for) == Go(i, a, "blocked") /\ from' = [from EXCEPT ![i] = a] /\ why' = [why EXCEPT ![i] = for]
Leave(i, for, b) ==
  /\ why[i] \in for /\ Go(i, "blocked", b) /\ from' = [from EXCEPT ![i] = ""] /\ why' = [why EXCEPT ![i] = ""]

QaApproved(i) == Go(i, "building", "ci") /\ UNCHANGED <<from, why, turn, main, tested, approved, manual, setbacks>>
WorkTakeTurn(i) ==
  /\ turn = 0 /\ st[i] = "ci" /\ \A j \in Epics : st[j] = "ci" => i <= j
  /\ turn' = i /\ UNCHANGED <<st, from, why, main, tested, approved, manual, setbacks>>
CiPassed(i) ==          \* the approval is lost when the CI agent had to fix something
  /\ turn = i /\ Go(i, "ci", "release") /\ tested' = [tested EXCEPT ![i] = main] /\ UNCHANGED <<from, why, turn, main, manual>>
  /\ \/ UNCHANGED <<approved, setbacks>>
     \/ approved[i] /\ LoseApproval(i) /\ Setback
CiFailed(i) ==
  /\ turn = i /\ Go(i, "ci", "building") /\ turn' = 0 /\ LoseApproval(i) /\ Setback
  /\ UNCHANGED <<from, why, main, tested, manual>>
MrFindings(i) ==        \* also while the epic waits for its turn
  /\ Go(i, "ci", "building") /\ GiveUpTurn(i) /\ LoseApproval(i) /\ Setback
  /\ UNCHANGED <<from, why, main, tested, manual>>
Stops(i) == (Block(i, "building", "answer") \/ Block(i, "ci", "answer")) /\ GiveUpTurn(i) /\ UNCHANGED <<main, tested, approved, manual>>
Ask(i) == Stops(i) /\ Setback
Clash(i) == Stops(i) /\ Setback
Answered(i) ==
  /\ Leave(i, {"answer"}, from[i])
  /\ UNCHANGED <<turn, main, tested, approved, manual, setbacks>>
FindingsAccepted(i) ==
  /\ from[i] = "building" /\ Leave(i, {"answer"}, "building")
  /\ UNCHANGED <<turn, main, tested, approved, manual, setbacks>>
MainMoved(i) ==         \* `main` moved, or the merge is blocked
  /\ Go(i, "release", "ci") /\ (IF tested[i] # main THEN UNCHANGED setbacks ELSE Setback)
  /\ UNCHANGED <<from, why, turn, main, tested, approved, manual>>
NeedsApproval(i) ==
  /\ manual # "none" /\ ~approved[i] /\ tested[i] = main /\ Block(i, "release", "approval") /\ turn' = 0
  /\ UNCHANGED <<main, tested, approved, manual, setbacks>>
Approved(i) ==
  /\ manual = "owner" /\ Leave(i, {"approval"}, "ci") /\ approved' = [approved EXCEPT ![i] = TRUE]
  /\ UNCHANGED <<turn, main, tested, manual, setbacks>>
ChangesWanted(i) ==
  /\ manual = "owner" /\ Leave(i, {"approval"}, "building") /\ Setback
  /\ UNCHANGED <<turn, main, tested, approved, manual>>
\* the same steps, decided on the merge request. They have bodies of their own, or TLC would report their twins' names
MrApproved(i) ==
  /\ manual = "merge_request" /\ Leave(i, {"approval"}, "ci") /\ approved' = [approved EXCEPT ![i] = TRUE]
  /\ UNCHANGED <<turn, main, tested, manual, setbacks>>
MrFindingsWhileWaiting(i) ==
  /\ Leave(i, {"approval", "explanation"}, "building") /\ LoseApproval(i) /\ Setback
  /\ UNCHANGED <<turn, main, tested, manual>>
MrChangesRequested(i) ==
  /\ Go(i, "ci", "building") /\ GiveUpTurn(i) /\ LoseApproval(i) /\ Setback
  /\ UNCHANGED <<from, why, main, tested, manual>>
MrChangesRequestedWhileWaiting(i) ==
  /\ Leave(i, {"approval", "explanation"}, "building") /\ LoseApproval(i) /\ Setback
  /\ UNCHANGED <<turn, main, tested, manual>>
NeedsExplanation(i) ==
  /\ Block(i, "ci", "explanation") /\ GiveUpTurn(i) /\ Setback /\ UNCHANGED <<main, tested, approved, manual>>
ReviewWithdrawn(i) == Leave(i, {"explanation"}, "ci") /\ UNCHANGED <<turn, main, tested, approved, manual, setbacks>>
\* what somebody else does to its merge request, also when it's blocked already
Interfered(i) ==
  LET at == IF st[i] = "blocked" THEN from[i] ELSE st[i]
  IN /\ st[i] \notin Final /\ st' = [st EXCEPT ![i] = "blocked"] /\ why' = [why EXCEPT ![i] = "interference"]
     /\ from' = [from EXCEPT ![i] = IF at = "release" THEN "ci" ELSE at] /\ GiveUpTurn(i) /\ Setback
     /\ UNCHANGED <<main, tested, approved, manual>>
ImportWanted(i) ==
  /\ Leave(i, {"interference"}, "building") /\ LoseApproval(i) /\ UNCHANGED <<turn, main, tested, manual, setbacks>>
DropWanted(i) == Leave(i, {"interference"}, from[i]) /\ UNCHANGED <<turn, main, tested, approved, manual, setbacks>>
ReopenWanted(i) == Leave(i, {"interference"}, from[i]) /\ UNCHANGED <<turn, main, tested, approved, manual, setbacks>>
MergedByHand(i) ==
  /\ st[i] \notin Final /\ st' = [st EXCEPT ![i] = "done"] /\ from' = [from EXCEPT ![i] = ""] /\ why' = [why EXCEPT ![i] = ""]
  /\ main' = main + 1 /\ GiveUpTurn(i) /\ UNCHANGED <<tested, approved, manual, setbacks>>
Merged(i) ==
  /\ tested[i] = main /\ (manual # "none" => approved[i]) /\ Go(i, "release", "done") /\ turn' = 0
  /\ UNCHANGED <<from, why, tested, approved, manual>>
  /\ \/ main' = main + 1 /\ UNCHANGED setbacks
     \/ main' = main + 2 /\ Setback     \* somebody else changed `main` in the very moment of the merge
Cancel(i) ==
  /\ st[i] \notin Final \cup {"release"} /\ st' = [st EXCEPT ![i] = "cancelled"] /\ from' = [from EXCEPT ![i] = ""] /\ GiveUpTurn(i)
  /\ why' = [why EXCEPT ![i] = ""] /\ UNCHANGED <<main, tested, approved, manual, setbacks>>
\* the service needs approvals although the project needed none, or the owner's. For every epic, only those there count then
WorkApprovalsNeeded ==
  /\ manual # "merge_request" /\ manual' = "merge_request" /\ approved' = [i \in Epics |-> FALSE]
  /\ UNCHANGED <<st, from, why, turn, main, tested, setbacks>>
WorkMainMoves == main' = main + 1 /\ Setback /\ UNCHANGED <<st, from, why, turn, tested, approved, manual>>

Moves(i) ==
  \/ QaApproved(i) \/ WorkTakeTurn(i) \/ CiPassed(i) \/ Answered(i) \/ FindingsAccepted(i) \/ MainMoved(i)
  \/ NeedsApproval(i) \/ Merged(i)
Others(i) ==
  \/ CiFailed(i) \/ MrFindings(i) \/ Ask(i) \/ Clash(i) \/ Approved(i) \/ MrApproved(i) \/ ChangesWanted(i)
  \/ MrFindingsWhileWaiting(i) \/ MrChangesRequested(i) \/ MrChangesRequestedWhileWaiting(i) \/ NeedsExplanation(i)
  \/ ReviewWithdrawn(i) \/ Interfered(i) \/ ImportWanted(i) \/ DropWanted(i) \/ ReopenWanted(i) \/ MergedByHand(i) \/ Cancel(i)
Next ==
  \/ WorkMainMoves \/ WorkApprovalsNeeded \/ (\E i \in Epics : Moves(i)) \/ (\E i \in Epics : Others(i))
  \/ ((\A i \in Epics : st[i] \in Final) /\ UNCHANGED vars)
Safe == Init /\ [][Next]_vars
\* everybody goes on working; whether anybody ever approves, explains a review or says what should happen is left open
Spec == Safe /\ \A i \in Epics : WF_vars(Moves(i))

WaitingForPeople(i) == st[i] = "blocked" /\ why[i] \in {"approval", "explanation", "interference"}

\* ---- invariants -----------------------------------------------------------------------------------------------------
OneEpicAtATime ==
  /\ Cardinality({i \in Epics : st[i] = "release"}) <= 1
  /\ \A i \in Epics : st[i] = "release" => turn = i
  /\ turn # 0 => st[turn] \in {"ci", "release"}
\* up to the moment of the merge: in that moment `main` can move, which `Merged` has as a way of its own
MergedOnLatestMain == [][\A i \in Epics : (st[i] # "done" /\ st'[i] = "done") => (tested[i] = main \/ MergedByHand(i))]_vars
WaitingHoldsUpNobody == \A i \in Epics : []<>(st[i] \in Final \/ WaitingForPeople(i))
====
