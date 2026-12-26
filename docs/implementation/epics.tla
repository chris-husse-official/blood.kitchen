---- MODULE epics ----
\* Several epics on their way into main: only one at a time goes through CI and Release (workflow.md, "Several epics").
\* What happens before CI is one state here, "building"; workflow.tla has the details.
\* Actions are named after the epic's transitions. `Work…` is what comes in from outside, and the turn.
EXTENDS Naturals, FiniteSets
VARIABLES
  st, from,     \* each epic's state, and the one it was blocked in
  turn,         \* the epic whose turn it is, 0 for none
  main,         \* the version of main
  tested,       \* the version of main each epic passed CI on
  approved, manual, setbacks
vars == <<st, from, turn, main, tested, approved, manual, setbacks>>
Epics == 1..3   \* in priority order
Final == {"done", "cancelled"}

Init ==
  /\ st = [i \in Epics |-> "building"] /\ from = [i \in Epics |-> ""] /\ turn = 0 /\ main = 1
  /\ tested = [i \in Epics |-> 0] /\ approved = [i \in Epics |-> FALSE] /\ manual \in BOOLEAN /\ setbacks = 0
Setback == setbacks < 3 /\ setbacks' = setbacks + 1
Go(i, a, b) == st[i] = a /\ st' = [st EXCEPT ![i] = b]
GiveUpTurn(i) == turn' = IF turn = i THEN 0 ELSE turn
LoseApproval(i) == approved' = [approved EXCEPT ![i] = FALSE]
Block(i, a) == Go(i, a, "blocked") /\ from' = [from EXCEPT ![i] = a]

QaApproved(i) == Go(i, "building", "ci") /\ UNCHANGED <<from, turn, main, tested, approved, manual, setbacks>>
WorkTakeTurn(i) ==
  /\ turn = 0 /\ st[i] = "ci" /\ \A j \in Epics : st[j] = "ci" => i <= j
  /\ turn' = i /\ UNCHANGED <<st, from, main, tested, approved, manual, setbacks>>
CiPassed(i) ==          \* the approval is lost when the CI agent had to fix something
  /\ turn = i /\ Go(i, "ci", "release") /\ tested' = [tested EXCEPT ![i] = main] /\ UNCHANGED <<from, turn, main, manual>>
  /\ \/ UNCHANGED <<approved, setbacks>>
     \/ approved[i] /\ LoseApproval(i) /\ Setback
CiFailed(i) ==
  /\ turn = i /\ Go(i, "ci", "building") /\ turn' = 0 /\ LoseApproval(i) /\ Setback
  /\ UNCHANGED <<from, main, tested, manual>>
MrFindings(i) ==        \* also while the epic waits for its turn
  /\ Go(i, "ci", "building") /\ GiveUpTurn(i) /\ LoseApproval(i) /\ Setback
  /\ UNCHANGED <<from, main, tested, manual>>
Stops(i) == (Block(i, "building") \/ Block(i, "ci")) /\ GiveUpTurn(i) /\ UNCHANGED <<main, tested, approved, manual>>
Ask(i) == Stops(i) /\ Setback
Clash(i) == Stops(i) /\ Setback
Answered(i) ==
  /\ from[i] \in {"building", "ci"} /\ Go(i, "blocked", from[i]) /\ from' = [from EXCEPT ![i] = ""]
  /\ UNCHANGED <<turn, main, tested, approved, manual, setbacks>>
FindingsAccepted(i) ==
  /\ from[i] = "building" /\ Go(i, "blocked", "building") /\ from' = [from EXCEPT ![i] = ""]
  /\ UNCHANGED <<turn, main, tested, approved, manual, setbacks>>
MainMoved(i) ==         \* `main` moved, or the merge is blocked
  /\ Go(i, "release", "ci") /\ (IF tested[i] # main THEN UNCHANGED setbacks ELSE Setback)
  /\ UNCHANGED <<from, turn, main, tested, approved, manual>>
NeedsApproval(i) ==
  /\ manual /\ ~approved[i] /\ tested[i] = main /\ Block(i, "release") /\ turn' = 0
  /\ UNCHANGED <<main, tested, approved, manual, setbacks>>
Approved(i) ==
  /\ from[i] = "release" /\ Go(i, "blocked", "ci") /\ from' = [from EXCEPT ![i] = ""] /\ approved' = [approved EXCEPT ![i] = TRUE]
  /\ UNCHANGED <<turn, main, tested, manual, setbacks>>
ChangesWanted(i) ==
  /\ from[i] = "release" /\ Go(i, "blocked", "building") /\ from' = [from EXCEPT ![i] = ""] /\ Setback
  /\ UNCHANGED <<turn, main, tested, approved, manual>>
\* the same steps, decided on the merge request. They have bodies of their own, or TLC would report their twins' names
MrApproved(i) ==
  /\ from[i] = "release" /\ Go(i, "blocked", "ci") /\ from' = [from EXCEPT ![i] = ""] /\ approved' = [approved EXCEPT ![i] = TRUE]
  /\ UNCHANGED <<turn, main, tested, manual, setbacks>>
MrFindingsWhileWaiting(i) ==
  /\ from[i] = "release" /\ Go(i, "blocked", "building") /\ from' = [from EXCEPT ![i] = ""] /\ Setback
  /\ UNCHANGED <<turn, main, tested, approved, manual>>
Merged(i) ==
  /\ tested[i] = main /\ (manual => approved[i]) /\ Go(i, "release", "done") /\ main' = main + 1 /\ turn' = 0
  /\ UNCHANGED <<from, tested, approved, manual, setbacks>>
Cancel(i) ==
  /\ st[i] \notin Final \cup {"release"} /\ st' = [st EXCEPT ![i] = "cancelled"] /\ from' = [from EXCEPT ![i] = ""] /\ GiveUpTurn(i)
  /\ UNCHANGED <<main, tested, approved, manual, setbacks>>
WorkMainMoves == main' = main + 1 /\ Setback /\ UNCHANGED <<st, from, turn, tested, approved, manual>>

Moves(i) ==
  \/ QaApproved(i) \/ WorkTakeTurn(i) \/ CiPassed(i) \/ Answered(i) \/ FindingsAccepted(i) \/ MainMoved(i)
  \/ NeedsApproval(i) \/ Merged(i)
Others(i) ==
  \/ CiFailed(i) \/ MrFindings(i) \/ Ask(i) \/ Clash(i) \/ Approved(i) \/ MrApproved(i) \/ ChangesWanted(i)
  \/ MrFindingsWhileWaiting(i) \/ Cancel(i)
Next ==
  \/ WorkMainMoves \/ (\E i \in Epics : Moves(i)) \/ (\E i \in Epics : Others(i))
  \/ ((\A i \in Epics : st[i] \in Final) /\ UNCHANGED vars)
Safe == Init /\ [][Next]_vars
\* everybody goes on working; whether the owner ever approves is left open
Spec == Safe /\ \A i \in Epics : WF_vars(Moves(i))

WaitingForApproval(i) == st[i] = "blocked" /\ from[i] = "release"

\* ---- invariants -----------------------------------------------------------------------------------------------------
OneEpicAtATime ==
  /\ Cardinality({i \in Epics : st[i] = "release"}) <= 1
  /\ \A i \in Epics : st[i] = "release" => turn = i
  /\ turn # 0 => st[turn] \in {"ci", "release"}
MergedOnLatestMain == [][\A i \in Epics : (st[i] # "done" /\ st'[i] = "done") => tested[i] = main]_vars
WaitingHoldsUpNobody == \A i \in Epics : []<>(st[i] \in Final \/ WaitingForApproval(i))
====
