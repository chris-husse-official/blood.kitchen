---- MODULE epics ----
\* Several epics on their way into main: only one at a time goes through CI and Release (workflow.md, "Several epics").
\* What happens before CI is one state here, "building"; workflow.tla has the details.
EXTENDS Naturals, FiniteSets
VARIABLES
  st, from,     \* each epic's state, and the one it was blocked in
  turn,         \* the epic whose turn it is, 0 for none
  main,         \* the version of main
  tested,       \* the version of main each epic passed CI on
  approved, manual, setbacks
vars == <<st, from, turn, main, tested, approved, manual, setbacks>>
Epics == 1..3   \* in priority order

Init ==
  /\ st = [i \in Epics |-> "building"] /\ from = [i \in Epics |-> ""] /\ turn = 0 /\ main = 1
  /\ tested = [i \in Epics |-> 0] /\ approved = [i \in Epics |-> FALSE] /\ manual \in BOOLEAN /\ setbacks = 0
Setback == setbacks < 3 /\ setbacks' = setbacks + 1
Go(i, a, b) == st[i] = a /\ st' = [st EXCEPT ![i] = b]
Block(i, a) == Go(i, a, "blocked") /\ from' = [from EXCEPT ![i] = a]

QaApproved(i) == Go(i, "building", "ci") /\ UNCHANGED <<from, turn, main, tested, approved, manual, setbacks>>
WorkTakeTurn(i) ==
  /\ turn = 0 /\ st[i] = "ci" /\ \A j \in Epics : st[j] = "ci" => i <= j
  /\ turn' = i /\ UNCHANGED <<st, from, main, tested, approved, manual, setbacks>>
CiPassed(i) ==
  /\ turn = i /\ Go(i, "ci", "release") /\ tested' = [tested EXCEPT ![i] = main]
  /\ UNCHANGED <<from, turn, main, approved, manual, setbacks>>
CiFailed(i) ==
  /\ turn = i /\ Go(i, "ci", "building") /\ turn' = 0 /\ approved' = [approved EXCEPT ![i] = FALSE] /\ Setback
  /\ UNCHANGED <<from, main, tested, manual>>
Ask(i) == turn = i /\ Block(i, "ci") /\ turn' = 0 /\ Setback /\ UNCHANGED <<main, tested, approved, manual>>
Answered(i) == from[i] = "ci" /\ Go(i, "blocked", "ci") /\ from' = [from EXCEPT ![i] = ""] /\ UNCHANGED <<turn, main, tested, approved, manual, setbacks>>
MainMoved(i) == tested[i] # main /\ Go(i, "release", "ci") /\ UNCHANGED <<from, turn, main, tested, approved, manual, setbacks>>
NeedsApproval(i) ==
  /\ manual /\ ~approved[i] /\ tested[i] = main /\ Block(i, "release") /\ turn' = 0
  /\ UNCHANGED <<main, tested, approved, manual, setbacks>>
Approved(i) ==
  /\ from[i] = "release" /\ Go(i, "blocked", "ci") /\ from' = [from EXCEPT ![i] = ""] /\ approved' = [approved EXCEPT ![i] = TRUE]
  /\ UNCHANGED <<turn, main, tested, manual, setbacks>>
ChangesWanted(i) ==
  /\ from[i] = "release" /\ Go(i, "blocked", "building") /\ from' = [from EXCEPT ![i] = ""] /\ Setback
  /\ UNCHANGED <<turn, main, tested, approved, manual>>
Merged(i) ==
  /\ tested[i] = main /\ (manual => approved[i]) /\ Go(i, "release", "done") /\ main' = main + 1 /\ turn' = 0
  /\ UNCHANGED <<from, tested, approved, manual, setbacks>>
OutsideMoves == main' = main + 1 /\ Setback /\ UNCHANGED <<st, from, turn, tested, approved, manual>>

Moves(i) == QaApproved(i) \/ WorkTakeTurn(i) \/ CiPassed(i) \/ Answered(i) \/ MainMoved(i) \/ NeedsApproval(i) \/ Merged(i)
Next == OutsideMoves \/ (\E i \in Epics : Moves(i) \/ CiFailed(i) \/ Ask(i) \/ Approved(i) \/ ChangesWanted(i)) \/ ((\A i \in Epics : st[i] = "done") /\ UNCHANGED vars)
Safe == Init /\ [][Next]_vars
\* everybody goes on working; whether the owner ever approves is left open
Spec == Safe /\ \A i \in Epics : WF_vars(Moves(i))

OneEpicAtATime ==
  /\ Cardinality({i \in Epics : st[i] = "release"}) <= 1
  /\ \A i \in Epics : st[i] = "release" => turn = i
  /\ turn # 0 => st[turn] \in {"ci", "release"}
MergedOnLatestMain == [][\A i \in Epics : (st[i] # "done" /\ st'[i] = "done") => tested[i] = main]_vars
WaitingForApproval(i) == st[i] = "blocked" /\ from[i] = "release"
WaitingHoldsUpNobody == \A i \in Epics : []<>(st[i] = "done" \/ WaitingForApproval(i))
====
