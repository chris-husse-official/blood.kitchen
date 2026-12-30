---- MODULE epics ----
\* Several epics on their way into main: only one at a time goes through CI and Release (workflow.md, "Several epics").
\* What happens before CI is one state here, "building"; workflow.tla has the details, also of the release tasks.
\* Actions are named after the epic's transitions. `Work…` is what comes in from outside, the turn, and each repository's merge.
EXTENDS Naturals, FiniteSets
CONSTANT Changes  \* the repositories that each epic changes
VARIABLES
  st, from,     \* each epic's state, and the one it was blocked in
  why,          \* what an epic waits for: "answer", "approval", "explanation" or "interference" when it's blocked, and
                \* in Release "half_way", when something outside of the swarm has to happen between two merges, or you have to
                \* answer in a change, and "turn"
  turn,         \* the epic whose turn it is, 0 for none
  tested,       \* the repositories whose `main` is still the one that the epic passed the whole suite on. Its own merges count
  merged,       \* the repositories of each epic that are in `main`
  approved,     \* whether each epic has the approval that is required
  manual,       \* which one that is, for all of them: "none", "owner" or "merge_request"
  setbacks
vars == <<st, from, why, turn, tested, merged, approved, manual, setbacks>>
Epics == 1..3   \* in priority order
Repositories == {1, 2}
Final == {"done", "cancelled"}
\* the values of `Changes`: the first epic shares a repository with each of the others, or all have only one, the same
Apart == <<{1, 2}, {2}, {1}>>
Together == <<{1}, {1}, {1}>>

Init ==
  /\ st = [i \in Epics |-> "building"] /\ from = [i \in Epics |-> ""] /\ why = [i \in Epics |-> ""] /\ turn = 0
  /\ tested = [i \in Epics |-> {}] /\ merged = [i \in Epics |-> {}] /\ approved = [i \in Epics |-> FALSE]
  /\ manual \in {"none", "owner", "merge_request"} /\ setbacks = 0
Setback == setbacks < 3 /\ setbacks' = setbacks + 1
At(i) == IF st[i] = "blocked" THEN from[i] ELSE st[i]
Left(i) == Changes[i] \ merged[i]
\* from its first merge on, an epic stays in Release
HalfWay(i) == At(i) = "release" /\ merged[i] # {}
\* it has merged something, isn't finished, and lets others through meanwhile
Lets(i) == merged[i] # {} /\ st[i] \notin Final /\ turn # i
Go(i, a, b) == st[i] = a /\ st' = [st EXCEPT ![i] = b]
GiveUpTurn(i) == turn' = IF turn = i THEN 0 ELSE turn
LoseApproval(i) == approved' = [approved EXCEPT ![i] = FALSE]
Untested(i) == tested' = [tested EXCEPT ![i] = {}]
\* `main` of this repository has moved for all but one epic. 0: for all of them
Moves(r, but) == tested' = [j \in Epics |-> IF j = but THEN tested[j] ELSE tested[j] \ {r}]
Block(i, a, for) == Go(i, a, "blocked") /\ from' = [from EXCEPT ![i] = a] /\ why' = [why EXCEPT ![i] = for]
Leave(i, for, b) ==
  /\ why[i] \in for /\ Go(i, "blocked", b) /\ from' = [from EXCEPT ![i] = ""]
  /\ why' = [why EXCEPT ![i] = IF b = "release" THEN "turn" ELSE ""]
OnLatest(i) == Left(i) \subseteq tested[i]
IsApproved(i) == manual = "none" \/ approved[i]

QaApproved(i) == Go(i, "building", "ci") /\ UNCHANGED <<from, why, turn, tested, merged, approved, manual, setbacks>>
\* one that has to go on in Release comes first. One that changes what another one still has to merge waits for that
WorkTakeTurn(i) ==
  /\ turn = 0 /\ st[i] = "ci" /\ \A j \in Epics \ {i} : Lets(j) => Left(j) \cap Changes[i] = {}
  /\ \A j \in Epics : (st[j] = "ci" /\ \A l \in Epics \ {j} : Lets(l) => Left(l) \cap Changes[j] = {}) => i <= j
  /\ \A j \in Epics : why[j] # "turn"
  /\ turn' = i /\ UNCHANGED <<st, from, why, tested, merged, approved, manual, setbacks>>
WorkTakeTurnAgain(i) ==
  /\ turn = 0 /\ why[i] = "turn" /\ \A j \in Epics : why[j] = "turn" => i <= j
  /\ turn' = i /\ why' = [why EXCEPT ![i] = ""] /\ UNCHANGED <<st, from, tested, merged, approved, manual, setbacks>>
WorkWaits(i) ==         \* for something outside of the swarm. It has only so many of these tasks, so it counts as a setback
  /\ st[i] = "release" /\ turn = i /\ Cardinality(Changes[i]) > 1 /\ Left(i) # {} /\ turn' = 0
  /\ why' = [why EXCEPT ![i] = "half_way"] /\ Setback /\ UNCHANGED <<st, from, tested, merged, approved, manual>>
WorkWaitsForApproval(i) ==
  /\ HalfWay(i) /\ st[i] = "release" /\ turn = i /\ manual = "merge_request" /\ ~approved[i] /\ OnLatest(i) /\ Left(i) # {}
  /\ turn' = 0 /\ why' = [why EXCEPT ![i] = "half_way"] /\ UNCHANGED <<st, from, tested, merged, approved, manual, setbacks>>
WorkWaitOver(i) ==      \* or `main` has moved meanwhile: then it's tested again before anybody approves it
  /\ why[i] = "half_way" /\ (HalfWay(i) /\ manual = "merge_request" /\ OnLatest(i) => approved[i]) /\ why' = [why EXCEPT ![i] = "turn"]
  /\ UNCHANGED <<st, from, turn, tested, merged, approved, manual, setbacks>>
WorkRepositoryMerged(i, r) ==
  /\ st[i] = "release" /\ turn = i /\ why[i] = "" /\ r \in Left(i) /\ Cardinality(Changes[i]) > 1
  /\ OnLatest(i) /\ IsApproved(i) /\ merged' = [merged EXCEPT ![i] = @ \cup {r}]
  /\ UNCHANGED <<st, from, why, turn, approved, manual>>
  /\ \/ Moves(r, i) /\ UNCHANGED setbacks
     \/ Moves(r, 0) /\ Setback          \* somebody else changed that `main` in the very moment of the merge
\* somebody else merged one of several. Once the epic is ready, that counts as merged, also without
\* its turn. Before that, it's blocked
WorkPartMergedByHand(i, r) ==
  /\ st[i] \notin Final /\ r \in Left(i) /\ Cardinality(Left(i)) > 1 /\ merged' = [merged EXCEPT ![i] = @ \cup {r}] /\ Setback
  /\ IF st[i] = "release" /\ OnLatest(i) /\ IsApproved(i)
       THEN Moves(r, i) /\ UNCHANGED <<st, from, why, turn>>
       ELSE /\ st' = [st EXCEPT ![i] = "blocked"] /\ why' = [why EXCEPT ![i] = "interference"] /\ GiveUpTurn(i)
            /\ from' = [from EXCEPT ![i] = IF At(i) = "release" /\ ~HalfWay(i) THEN "ci" ELSE At(i)] /\ Moves(r, 0)
  /\ UNCHANGED <<approved, manual>>
CiPassed(i) ==          \* the approval is lost when the CI agent had to fix something
  /\ turn = i /\ Go(i, "ci", "release") /\ tested' = [tested EXCEPT ![i] = Changes[i]]
  /\ UNCHANGED <<from, why, turn, merged, manual>>
  /\ \/ UNCHANGED <<approved, setbacks>>
     \/ approved[i] /\ LoseApproval(i) /\ Setback
CiFailed(i) ==
  /\ turn = i /\ Go(i, "ci", "building") /\ turn' = 0 /\ LoseApproval(i) /\ Setback
  /\ UNCHANGED <<from, why, tested, merged, manual>>
MrFindings(i) ==        \* also while the epic waits for its turn
  /\ Go(i, "ci", "building") /\ GiveUpTurn(i) /\ LoseApproval(i) /\ Setback
  /\ UNCHANGED <<from, why, tested, merged, manual>>
Stops(i) ==
  /\ GiveUpTurn(i) /\ UNCHANGED <<tested, merged, approved, manual>>
  /\ \/ Block(i, "building", "answer") \/ Block(i, "ci", "answer")
Clash(i) == Stops(i) /\ Setback
\* Before the first merge, one that was asked about in Release counts as being in CI from then on
AsksInRelease(i) ==
  /\ st[i] = "release" /\ st' = [st EXCEPT ![i] = "blocked"] /\ from' = [from EXCEPT ![i] = IF HalfWay(i) THEN "release" ELSE "ci"]
  /\ why' = [why EXCEPT ![i] = "answer"] /\ GiveUpTurn(i) /\ UNCHANGED <<tested, merged, approved, manual>>
Ask(i) == (Stops(i) \/ AsksInRelease(i)) /\ Setback
Answered(i) ==
  /\ Leave(i, {"answer"}, from[i])
  /\ UNCHANGED <<turn, tested, merged, approved, manual, setbacks>>
FindingsAccepted(i) ==
  /\ from[i] = "building" /\ Leave(i, {"answer"}, "building")
  /\ UNCHANGED <<turn, tested, merged, approved, manual, setbacks>>
MainMoved(i) ==         \* `main` moved, or the merge is blocked
  /\ ~HalfWay(i) /\ Go(i, "release", "ci") /\ (IF OnLatest(i) THEN Setback ELSE UNCHANGED setbacks)
  /\ why' = [why EXCEPT ![i] = ""] /\ UNCHANGED <<from, turn, tested, merged, approved, manual>>
NeedsApproval(i) ==     \* half way only yours: the approvals on the merge request are waited for in Release
  /\ manual # "none" /\ ~approved[i] /\ OnLatest(i) /\ Left(i) # {} /\ (HalfWay(i) => manual = "owner")
  /\ why[i] = "" /\ turn = i /\ Block(i, "release", "approval") /\ turn' = 0
  /\ UNCHANGED <<tested, merged, approved, manual, setbacks>>
Approved(i) ==
  /\ manual = "owner" /\ ~HalfWay(i) /\ Leave(i, {"approval"}, "ci") /\ approved' = [approved EXCEPT ![i] = TRUE]
  /\ UNCHANGED <<turn, tested, merged, manual, setbacks>>
ChangesWanted(i) ==
  /\ manual = "owner" /\ ~HalfWay(i) /\ Leave(i, {"approval"}, "building") /\ Setback
  /\ UNCHANGED <<turn, tested, merged, approved, manual>>
\* the same steps, decided on the merge request. They have bodies of their own, or TLC would report their twins' names
MrApproved(i) ==
  /\ manual = "merge_request" /\ ~HalfWay(i) /\ Leave(i, {"approval"}, "ci") /\ approved' = [approved EXCEPT ![i] = TRUE]
  /\ UNCHANGED <<turn, tested, merged, manual, setbacks>>
MrFindingsWhileWaiting(i) ==
  /\ ~HalfWay(i) /\ Leave(i, {"approval", "explanation"}, "building") /\ LoseApproval(i) /\ Setback
  /\ UNCHANGED <<turn, tested, merged, manual>>
MrChangesRequested(i) ==
  /\ Go(i, "ci", "building") /\ GiveUpTurn(i) /\ LoseApproval(i) /\ Setback
  /\ UNCHANGED <<from, why, tested, merged, manual>>
MrChangesRequestedWhileWaiting(i) ==
  /\ ~HalfWay(i) /\ Leave(i, {"approval", "explanation"}, "building") /\ LoseApproval(i) /\ Setback
  /\ UNCHANGED <<turn, tested, merged, manual>>
NeedsExplanation(i) ==
  /\ Block(i, "ci", "explanation") /\ GiveUpTurn(i) /\ Setback /\ UNCHANGED <<tested, merged, approved, manual>>
ReviewWithdrawn(i) == Leave(i, {"explanation"}, "ci") /\ UNCHANGED <<turn, tested, merged, approved, manual, setbacks>>

\* ---- half way: the epic stays in Release. What has to change is done there, in a task, and tested and approved again ----
Stays(i) == HalfWay(i) /\ st[i] = "release" /\ Left(i) # {}
\* also after a `main` has moved that it has merged into already, since the whole suite looks at all of them
Tests(i) == Stays(i) /\ turn = i /\ tested[i] # Changes[i]
Changed(i) == Untested(i) /\ LoseApproval(i) /\ Setback /\ UNCHANGED <<merged, manual>>
CiPassedHalfWay(i) ==
  /\ Tests(i) /\ tested' = [tested EXCEPT ![i] = Changes[i]] /\ UNCHANGED <<st, from, why, turn, merged, manual>>
  /\ \/ UNCHANGED <<approved, setbacks>>
     \/ approved[i] /\ LoseApproval(i) /\ Setback
CiFailedHalfWay(i) == Tests(i) /\ Changed(i) /\ UNCHANGED <<st, from, why, turn>>
WorkChangesHalfWay(i) == Stays(i) /\ Changed(i) /\ UNCHANGED <<st, from, why, turn>>     \* what was planned for there
MrFindingsHalfWay(i) == Stays(i) /\ Changed(i) /\ UNCHANGED <<st, from, why, turn>>
MrChangesRequestedHalfWay(i) == Stays(i) /\ Changed(i) /\ UNCHANGED <<st, from, why, turn>>
MrApprovedHalfWay(i) == \* also when you were asked, and approvals are needed on the merge request since then
  /\ manual = "merge_request" /\ HalfWay(i) /\ ~approved[i] /\ approved' = [approved EXCEPT ![i] = TRUE]
  /\ IF st[i] = "release" THEN UNCHANGED <<st, from>> /\ why' = [why EXCEPT ![i] = IF turn = i THEN "" ELSE "turn"]
                          ELSE Leave(i, {"approval"}, "release")
  /\ UNCHANGED <<turn, tested, merged, manual, setbacks>>
ApprovedHalfWay(i) ==
  /\ manual = "owner" /\ HalfWay(i) /\ Leave(i, {"approval"}, "release") /\ approved' = [approved EXCEPT ![i] = TRUE]
  /\ UNCHANGED <<turn, tested, merged, manual, setbacks>>
ChangesWantedHalfWay(i) ==
  /\ manual = "owner" /\ HalfWay(i) /\ Leave(i, {"approval"}, "release") /\ Changed(i) /\ UNCHANGED turn
ImportWantedHalfWay(i) ==
  /\ HalfWay(i) /\ Leave(i, {"interference"}, "release") /\ Untested(i) /\ LoseApproval(i)
  /\ UNCHANGED <<turn, merged, manual, setbacks>>

\* what somebody else does to its merge request, also when it's blocked already
Interfered(i) ==
  /\ st[i] \notin Final /\ Left(i) # {} /\ st' = [st EXCEPT ![i] = "blocked"] /\ why' = [why EXCEPT ![i] = "interference"]
  /\ from' = [from EXCEPT ![i] = IF At(i) = "release" /\ ~HalfWay(i) THEN "ci" ELSE At(i)] /\ GiveUpTurn(i) /\ Setback
  /\ Untested(i) /\ UNCHANGED <<merged, approved, manual>>
ImportWanted(i) ==
  /\ ~HalfWay(i) /\ Leave(i, {"interference"}, "building") /\ LoseApproval(i)
  /\ UNCHANGED <<turn, tested, merged, manual, setbacks>>
DropWanted(i) == Leave(i, {"interference"}, from[i]) /\ UNCHANGED <<turn, tested, merged, approved, manual, setbacks>>
ReopenWanted(i) == Leave(i, {"interference"}, from[i]) /\ UNCHANGED <<turn, tested, merged, approved, manual, setbacks>>
MergedByHand(i) ==      \* the only one that it changes, or the last one
  /\ st[i] \notin Final /\ Cardinality(Left(i)) = 1 /\ st' = [st EXCEPT ![i] = "done"] /\ from' = [from EXCEPT ![i] = ""]
  /\ why' = [why EXCEPT ![i] = ""] /\ merged' = [merged EXCEPT ![i] = Changes[i]] /\ GiveUpTurn(i)
  /\ tested' = [j \in Epics |-> tested[j] \ Left(i)] /\ UNCHANGED <<approved, manual, setbacks>>
\* with the last repository, or with the only one, whose merge this is
Merged(i) ==
  /\ Cardinality(Left(i)) = (IF Cardinality(Changes[i]) = 1 THEN 1 ELSE 0) /\ turn = i
  /\ OnLatest(i) /\ IsApproved(i) /\ Go(i, "release", "done") /\ turn' = 0
  /\ merged' = [merged EXCEPT ![i] = Changes[i]] /\ UNCHANGED <<from, why, approved, manual>>
  /\ tested' = [j \in Epics |-> tested[j] \ Left(i)]
  /\ \/ UNCHANGED setbacks
     \/ Left(i) # {} /\ Setback         \* somebody else changed `main` in the very moment of the merge
Cancel(i) ==            \* what is merged stays in `main`
  /\ st[i] \notin Final /\ (st[i] = "release" => HalfWay(i)) /\ st' = [st EXCEPT ![i] = "cancelled"]
  /\ from' = [from EXCEPT ![i] = ""] /\ GiveUpTurn(i)
  /\ why' = [why EXCEPT ![i] = ""] /\ UNCHANGED <<tested, merged, approved, manual, setbacks>>
\* the service needs approvals although the project needed none, or the owner's. For every epic, only those there count then.
\* One that has merged everything needs none any more
WorkApprovalsNeeded ==
  /\ manual # "merge_request" /\ manual' = "merge_request" /\ approved' = [i \in Epics |-> Left(i) = {}]
  /\ UNCHANGED <<st, from, why, turn, tested, merged, setbacks>>
WorkMainMoves(r) == Moves(r, 0) /\ Setback /\ UNCHANGED <<st, from, why, turn, merged, approved, manual>>

Goes(i) ==
  \/ QaApproved(i) \/ WorkTakeTurn(i) \/ CiPassed(i) \/ Answered(i) \/ FindingsAccepted(i) \/ MainMoved(i)
  \/ NeedsApproval(i) \/ Merged(i) \/ WorkTakeTurnAgain(i) \/ WorkWaitsForApproval(i) \/ CiPassedHalfWay(i)
  \/ (\E r \in Repositories : WorkRepositoryMerged(i, r))
Others(i) ==
  \/ CiFailed(i) \/ MrFindings(i) \/ Ask(i) \/ Clash(i) \/ Approved(i) \/ MrApproved(i) \/ ChangesWanted(i)
  \/ MrFindingsWhileWaiting(i) \/ MrChangesRequested(i) \/ MrChangesRequestedWhileWaiting(i) \/ NeedsExplanation(i)
  \/ ReviewWithdrawn(i) \/ Interfered(i) \/ ImportWanted(i) \/ DropWanted(i) \/ ReopenWanted(i) \/ MergedByHand(i) \/ Cancel(i)
  \/ CiFailedHalfWay(i) \/ MrFindingsHalfWay(i) \/ MrChangesRequestedHalfWay(i) \/ MrApprovedHalfWay(i)
  \/ ApprovedHalfWay(i) \/ ChangesWantedHalfWay(i) \/ ImportWantedHalfWay(i) \/ WorkChangesHalfWay(i) \/ WorkWaits(i) \/ WorkWaitOver(i)
  \/ (\E r \in Repositories : WorkPartMergedByHand(i, r))
Next ==
  \/ (\E r \in Repositories : WorkMainMoves(r)) \/ WorkApprovalsNeeded
  \/ (\E i \in Epics : Goes(i)) \/ (\E i \in Epics : Others(i))
  \/ ((\A i \in Epics : st[i] \in Final) /\ UNCHANGED vars)
Safe == Init /\ [][Next]_vars
\* everybody goes on working; whether anybody ever approves, explains a review, says what should happen or publishes what an
\* epic waits for is left open
Spec == Safe /\ \A i \in Epics : WF_vars(Goes(i))

WaitingForPeople(i) ==
  \/ st[i] = "blocked" /\ why[i] \in {"approval", "explanation", "interference"}
  \/ why[i] = "half_way"
\* only by one that has merged a part, and still has to merge a repository that this one changes too
HeldUp(i) == \E j \in Epics \ {i} : merged[j] # {} /\ WaitingForPeople(j) /\ Left(j) \cap Changes[i] # {}

\* ---- invariants -----------------------------------------------------------------------------------------------------
\* one that waits in the middle of its release is there without its turn
OneEpicAtATime ==
  /\ Cardinality({i \in Epics : st[i] = "release" /\ turn = i}) <= 1
  /\ \A i \in Epics : st[i] = "release" => turn = i \/ why[i] \in {"half_way", "turn"}
  /\ turn # 0 => st[turn] \in {"ci", "release"} /\ why[turn] = ""
\* up to the moment of the merge: in that moment `main` can move, which has a way of its own
MergedOnLatestMain == [][\A i \in Epics : \A r \in merged'[i] \ merged[i] :
  \/ r \in tested[i] /\ turn = i
  \/ MergedByHand(i) \/ WorkPartMergedByHand(i, r)]_vars
\* the reviews are what `building` stands for: an epic in Release has them, and whatever changes there gets its own
NothingMergedBeforeReady == [][\A i \in Epics : \A r \in merged'[i] \ merged[i] :
  \/ st[i] = "release" /\ Left(i) \subseteq tested[i] /\ (manual = "none" \/ approved[i])
  \/ MergedByHand(i) \/ WorkPartMergedByHand(i, r)]_vars
WaitingHoldsUpNobody == \A i \in Epics : []<>(st[i] \in Final \/ WaitingForPeople(i) \/ HeldUp(i))
====
