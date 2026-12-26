# Step 1: the workflow runs

Brief: `tasks/step-1-workflow.md`. Branch: `feature/step-1-workflow`.

## 1. Intent

swarm.cafe is meant to run without anyone watching it. That only works when tickets can't get lost, stuck or moved
wrongly. This step builds the part everything else relies on: the database and the workflow. It has to be shown, as far as
that is possible, that the code does what the model in TLA+ says, and that the database refuses what the model forbids.

**Goals**

- Scripted epics run from Backlog to Done, through every kind of detour in the ticket workflow.
- A crash at any point changes nothing about how an epic ends.
- The code is compared with the model step by step, not only by examples.
- The database protects its own integrity, even when the code is wrong.

**Not in this step:** agents, containers, a real repository, the chat, the website, real models, the agents' command-line
tool, the scheduler, migrations of the database (step 4b; until then the schema is simply changed). Commits, reviews and CI results are only records.

**It would be a failure if** a second description of the workflow existed that could drift from the model, or if a check
could be green while an assumption is broken.

## 2. Approaches

How the workflow is executed:

| | What it is | Trades off |
|---|---|---|
| **A, picked by the owner** | Python decides, SQLite guards. One transaction per transition. | Transitions are easy to read and test, and the plugin types fit. Some assumptions are written twice, in Python and as a constraint. That is intended: each catches mistakes in the other. |
| B | SQLite decides too, with queries and triggers. | Nothing can bypass it, but the logic is hard to read and test, and the guard is no longer independent. |

How the code is compared with the model: by TLC itself. A copy of the model in Python was turned down, because a mistake
in the copy would hide the same mistake in the code.

## 3. One step

Everything that moves a ticket is one **step**, and one step is one transaction.

1. A result comes in and is saved in a transaction of its own: a commit, a review, a CI result, an answer, a request to
   cancel.
2. The core opens a transaction with `BEGIN IMMEDIATE` and loads what is saved about the ticket's epic.
3. It asks every transition that leaves the ticket's state. One applies: it's taken. Several apply: priority decides,
   otherwise it's a clash. None applies: the transaction ends without a change.
4. It saves the new state, the new visit, a history line for each ticket that moved, and everything to be sent. The row
   of the step itself is written last.
5. SQLite checks the whole epic when that row is written, and refuses the step if an assumption is broken.
6. After the commit, the core asks the ticket again, then its parent, its children, the tasks that build on it, the other
   tasks of its epic, and the other epics in CI. It goes on until nothing moves. The order is fixed, so a run after a crash
   gives the same history.

After a restart, the core asks every open ticket. Step 6 therefore needs no record of its own.

- **Cancelling** is one step for the ticket and everything unfinished below it, and for the tasks that build on a cancelled
  task. The request is saved first. While something below is in Release, it waits, and applies right after the merge.
- **A task on its own** is only cancelled by the dev lead, because the plan changes: the task is stuck, was planned wrongly, or
  isn't needed any more. The cancelling and the new plan are saved together. The new plan has to cover every rule and every finding
  that the cancelled tasks covered, with other tasks or with ones that are already done. Otherwise it's refused. It's also refused,
  not saved for later, while one of these tasks is in Release.
- **When a cancelled story takes tasks of another story along**, that other story stays In Progress, and the dev lead plans
  what is missing there. A story is only built when tasks that weren't cancelled cover all its rules and findings.
- **LLM transitions** can't be decided inside a transaction. The core never asks a model. It saves the question, which then waits like
  any other work, and goes on with the other tickets. The answer is handed in and saved in another transaction. The step
  that uses the answer checks that it belongs to the current visit and to the current version of what was asked. An answer
  that comes too late is kept and never used. A plan that comes too late goes back to the dev lead.
- **An open LLM question holds back** every transition with a lower priority. So CI can't pass an epic while it's still
  being decided whether somebody asked for a change.
- **A change asked for on the merge request** belongs to the epic, not to a visit. It stays open until an answer says that it
  isn't one, or until it has become a finding.
- **A constraint that refuses a step is a bug in the core.** The step is rolled back and the ticket stays where it was. In a
  transaction of its own, the core records the refusal: the assumption's name, the transition, and the facts it was
  decided on. The ticket is stuck then and says so as the reason it waits. It's tried again only after a restart, since only
  changed code can help. When something that is handed in is refused, the refusal is recorded too, but it goes back to the
  caller, and the ticket can still move. In tests a refusal always fails the test, unless the test is about it.
- python-statemachine holds the machines. A machine is created from the saved state for each step and thrown away after
  it, so a rolled back transaction leaves nothing wrong in memory. `allow_event_without_transition` is off.

**Whose turn it is** is saved: an epic has the turn in CI and Release or not. Which task has its epic's worktree follows from the
tasks' states. A task that was answered while the worktree is taken stays Blocked, with its answer saved. When the worktree
becomes free, answered tasks come first, then Ready ones, each in priority order.

**Stuck work** is counted from the saved results, never kept as a counter of its own: 3 failed tries at one step, 10 review
rounds or 10 failed checks in a row for a task, and 3 rounds of follow-ups for an epic. An answer starts the count
again.

- A failed try is a result of its own: the work ended without anything to hand in, with the reason.
- After too many review rounds, failed checks or follow-ups, the ticket first goes back to In Progress as usual, with its
  findings. The question is asked there.
- `ask` isn't possible in a task's Release. After 3 failed tries to merge, `merge-failed` applies, and the question is asked in In
  Progress.
- An epic that couldn't be merged in 3 tries goes back to CI with `main-moved`, as when the merge is blocked.
- Work that ends with a question hands in no result besides it. So a review never has both.

**An improvement you approved** counts as your agreement to the first version the product manager writes for it. Every later
version needs a new one.

## 4. The database

One SQLite file, `STRICT` tables, foreign keys on, WAL, `synchronous=FULL`. The tables follow `docs/architecture/data.md`,
sections 1 to 5, and "what still has to be sent" from section 7. Later sections come with their steps.

Every assumption that can be seen in saved data is enforced by the database, with the simplest tool that can do it:

| Kind | Tool | Assumptions |
|---|---|---|
| a single row | `CHECK` | `BlockedKnowsTheWayBack` |
| at most one | unique index with a condition | `OneTaskPerWorktree`, `OneEpicAtATime`, `OneAgentAtATime` |
| a move | trigger on the change of a state | `FinalStaysFinal`, `EpicReleaseIsUndisturbed`, `TaskReleaseIsUndisturbed` |
| several tickets | trigger on the row of the step | `CancelledIsClosed`, `EpicNotStarted`, `NothingOpenInReview`, `StoriesBuiltForReview`, `StoriesSettledAfterReview`, `StoryNotStarted`, `StoryBuildsInItsEpic`, `StoryBuiltIsClosed`, `TaskBuildsInItsStory`, `DependencyIsMerged`, `EpicReviewedInOrder`, `TaskReviewedInOrder`, `OldApprovalsAreGone`, `ManualNeedsApproval`, `PlanCoversTheStory`, `EveryRuleHasATest`, `YouAgreedToThisVersion`, `EveryWaitHasAReason` |
| a change of content | trigger on the content | `StoryChangesOnlyInReview`, `PlanIsFixed`, `PlanHasNoCycle`, `MergedIsWhatPassed`, `FindingsAreComplete` |

- A state only changes along a transition that is defined. The defined ones are a table that is filled from the machines
  in the code, and a trigger looks each change up in it.
- A changed ticket names its step through a foreign key that is only checked at the commit, and a trigger demands a new
  step for every change. So no state changes without its history, and the check of the whole epic can't be skipped.
- History and steps can't be changed or removed.
- `MergedOnLatestMain` is checked against the version of `main` that the merge names.
- Every constraint carries the name of its assumption, and the error names it.
- Assumptions the database can't check are in the list of section 9, with the reason:
  - `EpicNeverStuck`, `EpicFinishes` and `WaitingHoldsUpNobody` say that something can or will happen. Only the models show
    that.
  - `ChangedTestsAreShown`: the database demands the list in every review, but can't know whether it's complete.
  - `BranchIsFixedAfterBuilding`, `NothingIsOnlyInASession` and `WorkFitsTheMachine` are about things outside the database.

## 5. The transitions

- Each type is a plugin that answers whether a transition applies: `fixed`, `code` and `llm`.
- A code transition is a function without side effects. It gets the loaded facts and answers yes or no with a reason.
- LLM transitions get their answers from a script. All that are possible at the same moment are one question.
- The workflow has no `fixed` transition yet. That type is tested with a small made-up machine.

## 6. What changes in the ticket workflow and the models

The document, the models and the code have to match exactly, so these gaps are closed first.

| Gap | How it's closed |
|---|---|
| `ask` has no priority against a state's own transitions | `ask` comes right after `cancel` and before everything else |
| nothing says how an answer settles a clash | `answered` starts the state again with a new visit; after `ask` it continues the same visit, as today. What the product manager says about a story belongs to the epic's review, so a story's new visit doesn't lose it |
| `answered` leaves out `qa-findings-to-lead` | it applies there too, and starts a new visit in In Progress, so the task is built again from the new plan |
| `changes-wanted` and `mr-findings-while-waiting` can clash in Blocked | `changes-wanted` comes first; the findings from both are kept |
| `clash` is only a comment in the model | it becomes an action of its own, for epics, stories and tasks |
| `mr-approved` and `mr-findings-while-waiting` are the same actions as their twins, so TLC reports the twin's name | they become actions of their own |
| a conflict when `main` comes in during In Progress isn't in the model | it becomes a step of the work that leaves a finding on the epic |
| nothing says that a cancelled epic gives up its turn | it does, in the document and in `epics.tla`, which gets `cancel` |
| one review can only have findings in one place in the model | it can have them on the epic and on any of its stories at once |
| a story or task that is cancelled only takes direct followers within its own story along in the model | tasks may build on tasks of other stories of the epic, and cancelling follows them all the way |
| a story counts as built without its cancelled tasks, though each of its rules needs a test | `built` also needs every rule and finding covered by a task that wasn't cancelled; in the model, cancelling a task can leave something to plan |
| `epics.tla` only lets the epic whose turn it is fail or ask | an epic in CI without the turn can also get a change request or a question |
| in `epics.tla`, Release only goes back to CI when `main` moved | also when the merge is blocked |
| in `epics.tla`, an approval survives a fix by the CI agent | it's lost, as in `workflow.tla` |
| `merge-failed` leaves out a merge that can't be carried out | it applies after 3 failed tries |
| the model's limits on findings and setbacks are mixed with its real conditions | they are kept apart, so the comparison knows which one refused a step |
| the model lets an epic be agreed on whose stories are all cancelled | `agreed` and `proposal-approved` need a story that isn't cancelled. In Backlog, the product manager has to write a new one, which the model can't show. So `EpicNeverStuck` and `EpicFinishes` leave out exactly this state |
| `findings-accepted` is only for findings of a review | you can accept any open finding, also from CI or `main`, but not work that was lost with a cancelled task. CI still has to pass |
| nothing says what an approval on the merge request is worth before the epic asks for it | it counts: `needs-approval` and `mr-approved` follow each other, and CI passes at once when nothing has changed |
| a task that isn't planned yet keeps its link to a cancelled one in the model | the link is dropped, so a later plan doesn't wait for something that is never merged |
| `WaitingHoldsUpNobody` only knows epics that are done | a cancelled one holds up nobody either |
| the shape of the epic is fixed in `workflow.tla` | stories, tasks, follow-ups, dependencies and Require CI become constants, as the number of findings (`MaxFindings`) already is |

- The full search keeps today's shape: 2 stories, 3 planned tasks, 2 follow-ups.
- A change asked for on the merge request while an epic is in Release doesn't interrupt the merge. If the merge doesn't go
  through, the epic is in CI or waits for its approval, and both take the change up, because it stays open. If the merge does go
  through, it's a wish for a new epic, like anything else after a merge (R7.4-5).
- The state space grows with these changes. The full search is measured again. If it no longer fits, its shape gets smaller, never
  its assumptions.
- Priorities are compared between the document and the code only. The model allows every order, so its assumptions also hold when a
  priority is wrong.

## 7. How the code is proved against the model

**Every step compared.** TLC writes out every state of a small epic with every step that leaves it. For each state, a test

1. puts the state into the database, with the records that belong to it
2. for every step the model allows there, adds the result that causes it, lets the core run one step, and compares the new
   state with the model's
3. for every other transition that leaves the current state of a ticket, adds the result that would cause it, and expects that
   the ticket doesn't take it; for all transitions from other states, one attempt per state is enough
4. rolls everything back

- One state of the model can stand for several in the database, such as an epic with and without an improvement behind it.
  Then each is tried, and together they have to give every step the model allows.
- A step is left out only when nothing but a limit of the model refused it. The model says so itself. There is no list of exceptions.
- `clash` can't happen while every priority is there. It's tested by taking one priority away from the real machines, and
  those runs are replayed by TLC too.

Model states and database are translated in one place, in both directions. Steps named `Work…` in the model are the saving of
results and plans, and are compared the same way.

- `check` uses 1 story, 2 planned tasks and 1 follow-up: 9,580 states and about 31,000 steps today.
- `verify` uses 2 stories, 2 planned tasks and 1 follow-up: 114,130 states today.

**Recorded histories.** Every scripted epic in the tests writes down its steps. TLC replays them in one run for each
shape and names the history and the step that isn't possible. This finds what the comparison can't: something left over
from earlier that the model doesn't know about. The scripted epics share a few shapes.

**Several epics** are compared with `epics.tla` through their recorded histories.

**Broken workflows.** For each assumption there is one deliberate change to the model that breaks it, and TLC has to
report exactly that assumption. They run on the small epic, or on the smallest one that shows the problem.

**Broken data.** For each constraint, a test writes data that breaks it and expects that assumption's name.

**Crashes.** After each saved transaction, a process holding a copy of the database files is really killed, and the epic is played on from
that copy. It has to end with the same tickets, the same history apart from times, and nothing to be sent twice. A transaction
that changed nothing in the files is not played again. Some crashes, also a second one during the recovery, are done with the
whole process. `check` does this for the main epic, `verify` for every detour.

**No gaps.** The lists in `docs/architecture/workflow.md`, sections 6 and 7, are each a check that fails on its own, and each
has a test that shows it failing.

## 8. The scripted team

- It plays every role: product manager, dev lead, QA lead, coder, CI agent, engineering manager, and the owner.
- A script says what each does at each point: findings, questions, failed checks, failed CI, a moved `main`, approvals,
  changes on the merge request, cancelling. Without a line in the script, the work succeeds.
- It calls the functions of the core that the command-line tool of step 2 will call.
- Time is passed in, so tests can move it.

The main epic has two stories and five tasks: three planned ones, and two follow-ups from the reviews.

## 9. Rules and assumptions without a test

One file lists every rule of `docs/design` without a test, with the reason and the step that will cover it. `check` fails
when a rule is neither tested nor listed, and when a listed rule has a test. A second part of it lists every assumption that is no
constraint, with the reason (section 4), and is checked against the schema in the same way.

Assumptions marked "(code)":

| Tested now, on the saved records | Listed for later |
|---|---|
| `OneAgentAtATime`, `PlanIsFixed`, `PlanCoversTheStory`, `PlanHasNoCycle`, `EveryRuleHasATest`, `ChangedTestsAreShown`, `YouAgreedToThisVersion`, `MergedIsWhatPassed`, `EveryWaitHasAReason`, `FindingsAreComplete` | `BranchIsFixedAfterBuilding` (step 2), `NothingIsOnlyInASession` (step 2), `WorkFitsTheMachine` (step 3) |

## 10. The gates

- `check`: `ruff`, `pyright`, `pytest`, the links, the comparison of document, models and code, and the TLC runs from section 7. Independent
  parts run side by side.
- `verify`: everything in `check`, the comparison with the larger epic, and the crashes of every detour.
- `build`: builds the Python package.
- A TLC run is skipped when the content of everything it reads is unchanged since it last passed: the models, their
  settings, and the histories for the replay. The comparison with the code and the crashes also depend on the code.
- TLC is downloaded in a fixed version and verified by its checksum. Java has to be on the machine. When it's missing,
  `check` fails and says so.
- TLC's progress is passed on, so the gate's limit for silence is never reached.
- `verify` has to stay under 30 minutes.
- `check` has to stay under 5 minutes when the workflow has changed, and should stay under 1 minute when it hasn't.

## 11. What the spike showed

It is in `.cache/spike/` and isn't committed. Measured on 2026-12-25, on a machine that was busy.

| Tried | Result |
|---|---|
| the small epic, written out with the names of its steps | 9,580 states in 3 seconds |
| the larger one for `verify`, searched without writing it out | 114,130 states in 4 seconds |
| today's full search, with the shape as constants | 1,707,648 states in 49 seconds |
| 200 histories with 24,000 steps, in one run | 3 seconds; a history with a missing step was named, with the place |
| constraints in SQLite 3.54 | 7 of 7 broken changes refused, a correct cancel accepted |
| changes of a state in SQLite, in memory | about 19,500 a second |
| python-statemachine 3.2.2 on Python 3.14 | refuses impossible events, starts from a saved state |

The comparison is built first for a few transitions and measured, before the rest is built on it.

Not covered: the time the comparison with the real code takes, and the time of the liveness check with the new actions. If the
comparison doesn't fit into `check`, its states are split over several processes before anything is left out.

## 12. Documents that change

- `docs/implementation/workflow.md`, `workflow.tla`, `epics.tla` and their settings: section 6.
- `docs/architecture/workflow.md`: how a clash is settled, one transaction per step, and the comparison of every step.
- `docs/architecture/data.md`: the constraints, the step, and when an answer starts a new visit.
- `docs/architecture/testing.md`: what runs in `check` and in `verify`, and the reason and the step in the list of rules.
- `tasks/step-1-workflow.md` is done with this branch.

Nothing in `docs/design` changes.

## Decisions taken during the brainstorm

| Id | Decision | Source |
|---|---|---|
| 1 | TLC checks recorded histories, all in one run where possible | owner, "ok" to the recommendation |
| 2 | One transaction per transition, so that the code moves in the same steps as the model | the owner's idea |
| 3 | Every step is compared with the model for a small epic | owner, "right" |
| 4 | Checks and triggers in the tables catch broken assumptions | the owner's requirement |
| 5 | The shape of the model becomes a setting; the full search keeps today's shape | owner, "ok" to the recommendation |
| 6 | Python decides, SQLite guards | owner, "ok" to the recommendation |
| 7 | Answers to the reviewer's questions: open LLM questions hold back lower priorities, change requests stay open, failed tries, cancelling across stories, the additions to `epics.tla` | the session's calls |
| 8 | How the gaps close (section 6), what runs in `check` and `verify`, the scripted team calls the core directly, the tools | proposed by the session, approved with the design |

## Decisions and the pages they change

No protected document changes in this step.

| Decision | Page |
|---|---|
| decision 10: an epic whose stories are all cancelled is cancelled too, instead of reaching Done | T4.8, deferred to a later branch |

## Left to the builder

The names and files of the package, the exact tables and columns, the form of the scripts, how the document is read, which
change breaks which assumption, and how the tests are split over processes.
