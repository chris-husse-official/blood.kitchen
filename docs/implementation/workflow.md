# The ticket workflow

*Draft. Every state and every transition of epics, stories and tasks. The ground rules for this document, and how the
machines run, are in [the workflow architecture](../architecture/workflow.md).*

## Shared transitions

All three machines have these. The diagrams leave them out.

| Transition | From | To | Type | Applies when |
|---|---|---|---|---|
| `cancel` | every state but Done and Cancelled | cancelled | code | the ticket, the one above it, or a task it builds on was cancelled, or all stories of an epic you agreed to were, and neither it nor anything below it is in Release |
| `ask` | every working state but Release | blocked | code | the state's work left a question that has to be answered first |
| `clash` | every working state but Release | blocked | code | several transitions apply, and no priority decides between them |
| `answered` | blocked | the state the ticket came from | llm | the ticket was blocked by `ask`, `clash` or `qa-findings-to-lead`, and the reply settles it |

- A working state is any state but Blocked, Done and Cancelled.
- A stuck ticket leaves a question for the dev lead. An epic leaves one for you after 3 failed tries to start it in Ready,
  and after 3 rounds of follow-ups. A clash asks the dev lead.
- In Release, every transition has a priority, so nothing can clash there, and nothing interrupts a merge.
- Priority: `cancel` before `ask` before everything else. Only what somebody else did to a merge request comes even before
  that, see "Epic: what somebody else does to its merge request" and "Task: what somebody else does to its merge request".
- While it's still open whether an LLM transition applies, no transition with a lower priority is taken.
- After `ask`, `answered` continues the same visit, so nothing done before is lost.
- After `clash`, it starts the state again with a new visit. What was handed in during the old one no longer counts, and
  neither do the findings of a review from it. Findings from earlier stay open. What the product manager says about a story
  belongs to the epic's review, so a new visit of the story doesn't lose it.
- After `qa-findings-to-lead`, it starts a new visit in In Progress, and the task is built again from the new plan.
- A blocked task gives up its epic's worktree. After the answer it goes back only once the worktree is free. Until then the
  answer is saved, and the task stays Blocked.
- A merge that is running is finished first. `cancel` applies after that.
- Cancelling a ticket cancels everything unfinished below it, and every task that builds on a cancelled one, all the way and
  in other stories too. A story that loses a task this way stays In Progress, and the dev lead plans what is missing.
- A task on its own is only cancelled by the dev lead, together with a new plan. Every rule and every finding it covered has to
  be covered by other tasks or by finished ones.
- Cancelled tickets no longer count: a story can be built and an epic reviewed without them.
- Once you've agreed to an epic, it's cancelled when its last story is. Before that nothing changes, and the product
  manager writes a new story.
- An epic that waits in Release for its merge, and was cancelled, goes back to CI first and is cancelled there. Once its
  merge has begun, that is finished first.

### How `answered` decides

- **Applies when** the reply comes from the one who was asked, or from you, and the work can go on with it. Whoever a
  question was passed on to is the one who is asked from then on.
- **Doesn't apply when** the reply asks something back, or only says that an answer will come. Passing a question on is no
  reply: the ticket stays Blocked, and the question never goes back to somebody who passed it on, except to you, or by
  you. After 3 failed tries to answer it, it's passed on to you.
- **Example, applies:** "Use the existing table, no new one."
- **Example, doesn't apply:** "Good question, let me check with Ada."

## Assumptions

Under every state, "Always true here" says what everyone may rely on while a ticket is in it. A blocked ticket keeps the
assumptions of the state it came from. The names are those of the [model](workflow.tla), which checks each of them. If one
can be broken, either the workflow is wrong or the assumption is, and one of the two has to change.

These hold for every ticket in every state:

- A done or cancelled ticket stays that way. `FinalStaysFinal`
- A blocked ticket knows the state it came from. `BlockedKnowsTheWayBack`
- Nothing below a cancelled ticket is open. `CancelledIsClosed`
- An epic can always still be finished, without anybody having to cancel anything. When all its stories were cancelled
  before you agreed to it, the product manager writes a new one first. When they were cancelled after that, being
  cancelled is how it finishes. `EpicNeverStuck`, `EpicFinishes`
- Only one task of an epic at a time is in any state from In Progress to Release. `OneTaskPerWorktree`

The model only knows states, not commits, plans or agents. These are kept by the code, and tests check them:

- Only one agent works on a ticket's step at a time. `OneAgentAtATime` (code)
- Only the coder working on a task changes its branch. In Code Review, QA Review, CI and Release nobody does.
  `BranchIsFixedAfterBuilding` (code)
- A task's plan only changes while the task is blocked in In Progress, after a question to the dev lead. `PlanIsFixed`
  (code)
- Every rule of a story belongs to at least one of its tasks before the first one starts. `PlanCoversTheStory` (code)
- Tasks never build on each other in a circle. `PlanHasNoCycle` (code)
- When a story is built, every rule of it names at least one test. `EveryRuleHasATest` (code)
- A review lists every existing test that was changed or removed. `ChangedTestsAreShown` (code)
- A story is built in exactly the version you agreed to. `YouAgreedToThisVersion` (code)
- Exactly the commit that passed CI is merged by the swarm. `MergedIsWhatPassed` (code)
- There are never more agents running than the limits allow. `WorkFitsTheMachine` (code)
- Every ticket nobody is working on says what it waits for, and since when. `EveryWaitHasAReason` (code)
- A review is complete before the ticket moves on. `FindingsAreComplete` (code)
- Everything the next agent needs is on the ticket or in the branch. `NothingIsOnlyInASession` (code)

The protected files only change in three places. Two are where stories change: before the epic starts and in the product
manager's review. No task is open then (`EpicNotStarted`, `NothingOpenInReview`). The third is In Progress, when they are in
conflict with the latest `main`: only the product manager solves that, before anybody plans or builds a follow-up for it.

What each role relies on most:

| Role | Relies on |
|---|---|
| coder | `StoryChangesOnlyInReview`, `DependencyIsMerged`, `OneTaskPerWorktree`, `TaskBuildsInItsStory`, `PlanIsFixed`, `FindingsAreComplete`, `NothingIsOnlyInASession` |
| dev lead | `StoryChangesOnlyInReview`, `StoryBuildsInItsEpic`, `BranchIsFixedAfterBuilding`, `NothingOpenInReview` |
| QA lead | `TaskReviewedInOrder`, `BranchIsFixedAfterBuilding`, `EveryRuleHasATest`, `ChangedTestsAreShown`, `NothingOpenInReview` |
| product manager | `YouAgreedToThisVersion`, `EpicNotStarted`, `StoriesBuiltForReview`, `NothingOpenInReview` |
| CI agent | `OneEpicAtATime`, `MergedOnLatestMain`, `MergedIsWhatPassed`, `EpicReviewedInOrder`, `EpicReleaseIsUndisturbed`, `TaskReleaseIsUndisturbed` |
| engineering manager | `EpicNeverStuck`, `WaitingHoldsUpNobody`, `WorkFitsTheMachine`, `EveryWaitHasAReason` |
| you | `YouAgreedToThisVersion`, `ManualNeedsApproval`, `StoriesSettledAfterReview`, `FinalStaysFinal` |

## Epic

```mermaid
stateDiagram-v2
    [*] --> backlog
    backlog --> ready : agreed, proposal-approved
    ready --> in_progress : started
    in_progress --> product_review : built
    product_review --> code_review : product-approved
    product_review --> in_progress : product-findings
    code_review --> qa_review : code-approved
    code_review --> in_progress : code-findings
    qa_review --> ci : qa-approved
    qa_review --> in_progress : qa-findings
    ci --> release : ci-passed
    ci --> in_progress : ci-failed, mr-findings, mr-changes-requested
    ci --> blocked : needs-explanation
    release --> ci : main-moved
    release --> done : merged
    release --> blocked : needs-approval
    blocked --> ci : approved, mr-approved, review-withdrawn
    blocked --> in_progress : changes-wanted, mr-findings-while-waiting, mr-changes-requested-while-waiting, findings-accepted, import-wanted
    done --> [*]
```

### Epic: what somebody else does to its merge request

Nobody but the swarm is supposed to change an epic's branch, or to merge or close its merge request. When somebody does
it all the same, these transitions apply. The diagram leaves them out.

| Transition | From | To | Type | Applies when |
|---|---|---|---|---|
| `merged-by-hand` | every state but Done and Cancelled | done | code | somebody else merged its merge request, and no task of the epic is in Release |
| `interfered` | every state from In Progress to Release, and Blocked after that | blocked | code | somebody else pushed commits to its branch, closed its merge request or deleted its branch, you haven't been asked about it yet, and no merge of the epic has begun |
| `drop-wanted` | blocked | the state the ticket came from | llm | it was blocked by commits, and you don't want them |
| `reopen-wanted` | blocked | the state the ticket came from | llm | its merge request was closed or its branch deleted, and you want to go on |

- Priority: `merged-by-hand` before `interfered` before everything else, since nothing else is true any more after them.
- `merged-by-hand` can't be undone, so the epic is done, perhaps without CI, an approval or finished follow-ups.
  Everything that is still open below it is cancelled. A task's merge that is running is finished first, and no new work
  starts meanwhile.
- After `interfered`, you're asked what should happen. Nothing is merged or overwritten until you've said it. If
  something newer comes in before or after your answer, you're asked again, about all of it.
- An epic that was in Release, or waited for its approval, counts as being in CI from then on, and its CI run no longer
  counts. So `drop-wanted` and `reopen-wanted` lead it through CI again. An approval that it has stays.
- `drop-wanted` and `reopen-wanted` start the state again with a new visit. What was handed in during the old one no longer
  counts, and neither do the findings of a review from it, just as after `clash`.

### Epic: backlog

The product manager writes the epic and its stories, and agrees on them with you.

Leaves behind: the epic, its stories, and your agreement.

Always true here:

- No task exists, and no story has started. `EpicNotStarted`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `agreed` | ready | llm | the epic doesn't come from an improvement you approved, you agreed to it and its stories, and at least one of them isn't cancelled |
| `proposal-approved` | ready | code | it comes from an improvement you approved, and the product manager has written it, with at least one story that isn't cancelled |

### Epic: ready

The epic waits until the swarm says there's room, which it doesn't while the project's folder has uncommitted changes. Plain
code then makes the epic's branch from the latest `main`, or brings it up to date with that. Afterwards the product manager
checks that the epic and its stories still make sense, and changes the protected files.

Leaves behind: the result of that check, and the epic's branch.

Always true here:

- No task exists, and no story has started. `EpicNotStarted`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `started` | in_progress | code | the swarm says there is room, and the product manager checked it against `main` without a problem |

### Epic: in_progress

The stories and follow-ups are built. When they're all done, the latest `main` is brought in. A conflict becomes a
follow-up, and so does a check that fails once `main` is in. After findings, the dev lead first turns them into follow-ups.

When protected files are in conflict, the product manager solves those first. If nothing else was in conflict, `main` is in
with that, and a check that fails on it becomes a follow-up too. Otherwise the dev lead plans the rest as a follow-up, which
starts from the product manager's solution.

Leaves behind: finished stories and follow-ups, and the epic's branch with the latest `main`.

Always true here:

- No approval from an earlier round counts any more, neither a review nor yours. `OldApprovalsAreGone`
- No story changes. `StoryChangesOnlyInReview`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `built` | product_review | code | all its stories are in `product_review`, done or cancelled, every finding is fixed by a finished task, solved by the product manager or accepted by you, and the latest `main` is in |

### Epic: product_review

The product manager reviews every story and checks that the epic does what it says, with all stories working together.
If a story has to change, this is where it happens, after your yes. After follow-ups, only what changed. The product
manager judges whether what you said is a yes, and only hands in a clear one. The same goes for a change in Ready, and in
Backlog for an epic that comes from an improvement.

Leaves behind: a review, and changed stories.

Always true here:

- No task of the epic is open, so its code only changes through this state's own work. `NothingOpenInReview`
- Every story is built: in Product Review, done or cancelled. `StoriesBuiltForReview`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `product-approved` | code_review | code | the product manager has no findings, and all stories are done or cancelled |
| `product-findings` | in_progress | code | the product manager has findings |

### Epic: code_review

The dev lead reviews the epic as one change. After follow-ups, only what changed.

Leaves behind: a review.

Always true here:

- No task of the epic is open, so its code only changes through this state's own work. `NothingOpenInReview`
- All stories are done or cancelled, and every finding is settled. `StoriesSettledAfterReview`
- The product manager has approved the epic. `EpicReviewedInOrder`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `code-approved` | qa_review | code | the dev lead has no findings |
| `code-findings` | in_progress | code | the dev lead has findings |

### Epic: qa_review

The QA lead checks that every rule is really tested. After follow-ups, only what changed.

Leaves behind: a review.

Always true here:

- No task of the epic is open, so its code only changes through this state's own work. `NothingOpenInReview`
- All stories are done or cancelled, and every finding is settled. `StoriesSettledAfterReview`
- The product manager and the dev lead have approved the epic. `EpicReviewedInOrder`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `qa-approved` | ci | code | the QA lead has no findings |
| `qa-findings` | in_progress | code | the QA lead has findings |

### Epic: ci

The epic waits for its turn (see "Several epics"). Plain code then rebases it on `main` if needed, opens the merge request
and runs the whole suite. Only when the suite fails does the CI agent start. It fixes minor issues itself, and the suite
runs again.

Once a conflict with `main` was solved in the epic, a later `main` is merged into it instead of rebasing it, since a rebase
would bring the same conflict up again. A conflict sends the epic back to In Progress either way.

Leaves behind: the suite's result for the commit, the minor fixes, and any real problems.

Always true here:

- No task of the epic is open, so its code only changes through this state's own work. `NothingOpenInReview`
- All stories are done or cancelled, and every finding is settled. `StoriesSettledAfterReview`
- All three reviewers have approved the epic. `EpicReviewedInOrder`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `ci-passed` | release | code | it's the epic's turn, and the whole suite passed on the commit, on top of the latest `main` |
| `ci-failed` | in_progress | code | the CI agent found a real problem, or bringing in `main` has conflicts |
| `mr-findings` | in_progress | llm | somebody asks for a change on the merge request |
| `mr-changes-requested` | in_progress | code | a review on the merge request requests changes, and says which |
| `needs-explanation` | blocked | code | a review on the merge request requests changes, and says nothing |

Priority: `mr-changes-requested` before `mr-findings` before `ci-failed` before `needs-explanation` before `ci-passed`,
so that nothing is merged while a change is asked for.

No model has to decide whether a review that requests changes asks for one. If it says nothing, the reviewer is asked what
should change. Meanwhile the epic gives up its turn, so it holds up no other one.

A change asked for on the merge request belongs to the epic, not to a visit. It stays open until an answer says that it
isn't one, or until it has become a finding. In Release it doesn't interrupt the merge. If the merge doesn't go through,
it's taken up in CI or while the epic waits for its approval. The same goes for a review that requests changes, which
also stays open until it's withdrawn. Once its author has said what should change, in another review or in a comment, a
review without a text is settled with that.

### Epic: release

Plain code merges the merge request into `main`. If the project requires an approval, it waits for that first. While the
project's folder has uncommitted changes, the epic waits here and says which files they are.

Leaves behind: the merge, or the reason it was blocked.

Always true here:

- No task of the epic is open, so its code only changes through this state's own work. `NothingOpenInReview`
- All stories are done or cancelled, and every finding is settled. `StoriesSettledAfterReview`
- All three reviewers have approved the epic, and CI has passed. `EpicReviewedInOrder`
- Only the merge, `main` having moved, the question for your approval, or what somebody else did to the merge request
  takes the epic out of here. `EpicReleaseIsUndisturbed`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `main-moved` | ci | code | `main` moved, the merge is blocked, 3 tries to merge failed, or the epic was cancelled and no merge has begun |
| `merged` | done | code | the epic is merged into `main` |
| `needs-approval` | blocked | code | the project requires an approval, yours or one on the merge request, and the epic hasn't got one yet that still counts |

Priority: `merged` before `main-moved` before `needs-approval`, so you only approve what has passed CI on the latest
`main`.

If the service requires approvals on the merge request although the project requires none, or yours, the epic waits for
those on the merge request, and only for them. So it never needs two kinds. That also goes for an epic that is there
already when the requirement is added:

- If it waits for your approval, it stays blocked and waits for your colleagues instead. You aren't asked any more, and
  what you said counts only if a model had decided on it before.
- If you've approved it already, that no longer counts, and it needs the approval on the merge request.
- If its merge has begun, that is finished first. Only when it doesn't go through does the epic need the approval.

`main` can move in the very moment of a merge, if the service doesn't prevent it. The epic is merged then, and you're
told that `main` isn't exactly what was tested.

An approval given on the merge request before the epic asks for it counts too. `mr-approved` then follows right after
`needs-approval`, and CI passes at once when nothing has changed.

### Epic: blocked

Somebody has been asked and hasn't settled it yet. The epic remembers the state it came from and what was asked.

Leaves behind: the reply.

| Transition | To | Type | Applies when |
|---|---|---|---|
| `approved` | ci | llm | the epic waits for your approval, and you gave it |
| `mr-approved` | ci | code | the epic waits for approval on the merge request, and all that are needed are there |
| `changes-wanted` | in_progress | llm | the epic waits for your approval, and you want something changed first |
| `mr-findings-while-waiting` | in_progress | llm | the epic waits for an approval or for what should change, and somebody asks for a change on the merge request |
| `mr-changes-requested-while-waiting` | in_progress | code | the epic waits for an approval or for what should change, and a review on the merge request requests changes and says which |
| `review-withdrawn` | ci | code | the epic waits for what should change, and no review without a text requests changes any more |
| `findings-accepted` | in_progress | llm | it was blocked after 3 rounds of follow-ups, and you accept the open findings. They can come from a review, from CI or from `main`, but none may stand for work that was lost with a cancelled task |
| `import-wanted` | in_progress | llm | it was blocked by commits, and you want them in the epic |

An approval no longer counts once the epic went back to In Progress, or when the CI agent had to fix something after it.
Yours also doesn't once the service requires approvals on the merge request.

After `import-wanted`, the epic goes through all three reviews and CI again, and no earlier approval counts.

Priority: `changes-wanted` before `mr-changes-requested-while-waiting` before `mr-findings-while-waiting` before
`approved` and `mr-approved` and `review-withdrawn`, so nothing somebody still wants changed is merged. When several
changes are asked for, the findings from all are kept.

Priority: `answered` before `findings-accepted`, so a finding you want fixed isn't dropped.

Priority: `import-wanted` before `drop-wanted`, so nobody's work is lost by mistake.

### Epic: done

The product manager tells you that the epic is merged.

Always true here:

- All stories are done or cancelled, and every finding is settled. `StoriesSettledAfterReview`
- It was reviewed by all three and passed CI. `EpicReviewedInOrder`
- If the project requires an approval, it was given. `ManualNeedsApproval`

After `merged-by-hand`, all stories are still done or cancelled. But findings can be open, the reviews, CI and the
approval can be missing, and the epic or a story can have changed since you agreed. So `YouAgreedToThisVersion` and
`MergedIsWhatPassed` don't hold then either.

### Epic: cancelled

Nothing more happens. The epic stays readable.

### Epic: how the LLM transitions decide

#### Epic: `agreed`

- **Applies when** you clearly said yes to the epic and its stories as they are now.
- **Doesn't apply when** you agreed to only a part, asked for a change, or the epic changed after your yes.
- **Example, applies:** "Yes, build it like that."
- **Example, doesn't apply:** "Looks good, but drop the second story."

#### Epic: `approved`

- **Applies when** you clearly approved merging this epic.
- **Doesn't apply when** you asked a question or set a condition that isn't met yet.
- **Example, applies:** "Ok, merge it."
- **Example, doesn't apply:** "What happens to the old settings?"

#### Epic: `changes-wanted`

- **Applies when** you want something changed before the epic is merged.
- **Doesn't apply when** you approved it and want something else as a new epic.
- **Example, applies:** "Not yet, the button has to go first."
- **Example, doesn't apply:** "Merge it. Next I'd like a dark theme."

#### Epic: `mr-findings` and `mr-findings-while-waiting`

- **Applies when** somebody asks for a change on the merge request, in a review or in a comment.
- **Doesn't apply when** the comment only asks something, or praises the work, or the change it asks for is already in.
- **Example, applies:** "This breaks for empty carts, please handle that."
- **Example, doesn't apply:** "Why did you choose a queue here?"

#### Epic: `findings-accepted`

- **Applies when** you said that the open findings may stay as they are. The stories and the epic are then built
  without them, and every review runs again. CI still has to pass.
- **Doesn't apply when** you said how to fix any of them. That is `answered`.
- **Example, applies:** "Leave those, they don't matter."
- **Example, doesn't apply:** "Leave the first one, but fix the second."

#### Epic: `import-wanted`

- **Applies when** you want the commits that somebody else pushed to become part of the work.
- **Doesn't apply when** you want them gone, ask something about them, or haven't decided yet.
- **Example, applies:** "Keep them, that fix is right."
- **Example, doesn't apply:** "What did Ben change there?"

#### Epic: `drop-wanted`

- **Applies when** you clearly don't want the commits that somebody else pushed, so that the work goes on without them.
- **Doesn't apply when** you want to keep any of them, ask something about them, or want to cancel the epic.
- **Example, applies:** "Throw them away and go on."
- **Example, doesn't apply:** "Keep the first one, the rest can go."

#### Epic: `reopen-wanted`

- **Applies when** you want the work to go on although somebody else closed its merge request or deleted its branch.
- **Doesn't apply when** you ask something about it, haven't decided yet, or want to cancel the epic.
- **Example, applies:** "That was a mistake, open it again."
- **Example, doesn't apply:** "Then we don't need this epic any more."

## Several epics

Any number of epics can be In Progress or in review. Only one at a time goes through CI and Release.

- When it's no epic's turn, the first epic in CI by priority gets it. It keeps it until it's merged, goes back to In
  Progress, is Blocked or is cancelled.
- An epic that waits for an approval, for what a review wants changed or for your answer about what somebody else did
  gives up its turn. After that it goes through CI again, which passes at once if neither the epic nor `main` has
  changed.
- So while it's an epic's turn, `main` only moves when somebody outside the swarm changes it.

Always true, checked by a [model of three epics](epics.tla):

- Only the epic whose turn it is can be in Release. `OneEpicAtATime`
- An epic is merged into the version of `main` it passed CI on, unless `main` moved in the very moment of the merge or
  somebody else merged it. `MergedOnLatestMain`
- Every epic that isn't cancelled gets through, also while another one waits for an approval, for what a review wants
  changed, or for your answer about what somebody else did. `WaitingHoldsUpNobody`

## Story

A story is built, then reviewed by the product manager together with the rest of its epic. Stories only change before their
epic starts and in that review, so never while a coder is working on them.

```mermaid
stateDiagram-v2
    [*] --> backlog
    backlog --> ready : agreed
    ready --> in_progress : started
    in_progress --> product_review : built
    product_review --> done : product-approved
    product_review --> in_progress : product-findings
    done --> [*]
```

### Story: backlog

The story is written and agreed on as part of its epic.

Always true here:

- The story has no tasks. `StoryNotStarted`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `agreed` | ready | code | its epic is Ready |

### Story: ready

The story waits for its epic to start.

Always true here:

- The story has no tasks. `StoryNotStarted`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `started` | in_progress | code | its epic has started |

### Story: in_progress

The dev lead creates the tasks, and the coders build and test them. A test that needs several tasks together is a task
of its own. A plan with a circle, or
with a rule that has no task, is refused when it's saved. After findings, only the new
tasks.

Leaves behind: tasks merged into the epic's branch.

Always true here:

- Its epic is In Progress. `StoryBuildsInItsEpic`
- The story doesn't change. `StoryChangesOnlyInReview`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `built` | product_review | code | the dev lead has finished planning, all tasks are done or cancelled, and every rule and every finding is covered by a task that wasn't cancelled, or the finding was accepted by you |

### Story: product_review

The story waits until all stories of its epic are here or done. The product manager then reviews it with the whole epic.
If the story itself has to change, the product manager changes it now, after your yes.

Leaves behind: the product manager's findings on the story, and the changed story.

Always true here:

- All its tasks are done or cancelled. `StoryBuiltIsClosed`
- The story only changes during the product manager's review, while no task is open. `StoryChangesOnlyInReview`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `product-approved` | done | code | the product manager reviewed the epic and has no findings on this story |
| `product-findings` | in_progress | code | the product manager has findings on this story or changed it, and the epic is back in In Progress |

### Story: blocked

Somebody has been asked and hasn't settled it yet. The story remembers the state it came from and what was asked.

Leaves behind: the reply.

### Story: done

Nothing more happens. Later follow-ups belong to the epic.

Always true here:

- All its tasks are done or cancelled. `StoryBuiltIsClosed`

### Story: cancelled

Nothing more happens. The story stays readable.

## Task

```mermaid
stateDiagram-v2
    [*] --> ready
    ready --> in_progress : take
    in_progress --> code_review : built
    code_review --> qa_review : code-approved
    code_review --> in_progress : code-findings
    qa_review --> release : qa-approved
    qa_review --> ci : qa-approved-to-ci
    qa_review --> in_progress : qa-findings
    qa_review --> blocked : qa-findings-to-lead
    blocked --> in_progress : import-wanted
    ci --> release : ci-passed
    ci --> in_progress : ci-failed
    release --> done : merged
    release --> in_progress : merge-failed
    done --> [*]
```

### Task: what somebody else does to its merge request

A task that is tagged Require CI can be on the project's service as a draft, only so that CI runs there. Nobody but the
swarm is supposed to change that one either. The diagram leaves these transitions out.

| Transition | From | To | Type | Applies when |
|---|---|---|---|---|
| `interfered` | ci, and Blocked after that | blocked | code | somebody else pushed commits to the branch of its draft, closed the draft or deleted the branch, and you haven't been asked about it yet |
| `drop-wanted` | blocked | the state the ticket came from | llm | it was blocked by commits, you don't want them, and no other task has the epic's worktree |
| `reopen-wanted` | blocked | the state the ticket came from | llm | its draft was closed or its branch deleted, you want to go on, and no other task has the epic's worktree |

- Priority: `interfered` before everything else, since what CI says is no longer about the task alone.
- It's the same as for an epic: you're asked, nothing is overwritten until you've said what should happen, and the task's
  CI starts again with a new visit.
- Outside of CI, a task needs no draft. When somebody has pushed to it all the same, you're told, and the commits stay where
  they are. You're only asked about them once the task is in CI again.

### Task: ready

The task waits for a coder.

Always true here:

- Its story and its epic are In Progress. `TaskBuildsInItsStory`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `take` | in_progress | code | a coder is free, every task it builds on is merged, and no other task has the epic's worktree |

### Task: in_progress

A coder builds the task or fixes what came back. Check runs when it hands in, and only what passes is committed. A task
that came back waits here for any free coder, who takes it before new tasks.

Leaves behind: a commit with the check it passed, a failed check, or a question.

Always true here:

- Its story and its epic are In Progress. `TaskBuildsInItsStory`
- Its story doesn't change. `StoryChangesOnlyInReview`
- Every task it builds on is merged. `DependencyIsMerged`
- No earlier review of the task counts any more. `TaskReviewedInOrder`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `built` | code_review | code | the coder is finished, and check passes on the commit |

### Task: code_review

The dev lead checks the code against the plan. After a fix, only what changed.

Leaves behind: a review.

Always true here:

- Its story and its epic are In Progress. `TaskBuildsInItsStory`
- Its story doesn't change. `StoryChangesOnlyInReview`
- Every task it builds on is merged. `DependencyIsMerged`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `code-approved` | qa_review | code | the dev lead reviewed the commit without findings |
| `code-findings` | in_progress | code | the dev lead has findings |

### Task: qa_review

The QA lead checks that the rules the task touches are really tested. After a fix, only what changed.

Leaves behind: a review.

Always true here:

- Its story and its epic are In Progress. `TaskBuildsInItsStory`
- Its story doesn't change. `StoryChangesOnlyInReview`
- Every task it builds on is merged. `DependencyIsMerged`
- The dev lead has approved this version. `TaskReviewedInOrder`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `qa-approved` | release | code | the QA lead reviewed the commit without findings, and the task is not tagged Require CI |
| `qa-approved-to-ci` | ci | code | the QA lead reviewed the commit without findings, and the task is tagged Require CI |
| `qa-findings` | in_progress | code | the QA lead has findings, and a coder can fix them all within the plan |
| `qa-findings-to-lead` | blocked | code | the QA lead has findings, and at least one needs a new plan |

After `qa-findings-to-lead`, the dev lead changes the plan. The task counts as blocked in In Progress, so `answered` leads
there.

### Task: ci

Plain code runs the whole suite on the task's commit. No CI agent is started: a failure goes back to the coder, with the
output.

Leaves behind: the suite's result for the commit.

Always true here:

- Its story and its epic are In Progress. `TaskBuildsInItsStory`
- Its story doesn't change. `StoryChangesOnlyInReview`
- Every task it builds on is merged. `DependencyIsMerged`
- The dev lead and the QA lead have approved this version. `TaskReviewedInOrder`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `ci-passed` | release | code | CI passed on the commit |
| `ci-failed` | in_progress | code | CI failed on the commit |

### Task: release

The task is merged into the epic's branch, one task at a time, and check runs on the merged code.

Leaves behind: the merge, a conflict, or a failed check.

Always true here:

- Its story and its epic are In Progress. `TaskBuildsInItsStory`
- Its story doesn't change. `StoryChangesOnlyInReview`
- Every task it builds on is merged. `DependencyIsMerged`
- The dev lead and the QA lead have approved this version. If the task requires CI, that has passed too. `TaskReviewedInOrder`
- Only the result of the merge takes the task out of here. `TaskReleaseIsUndisturbed`

| Transition | To | Type | Applies when |
|---|---|---|---|
| `merged` | done | code | the task is merged into the epic's branch |
| `merge-failed` | in_progress | code | there was a conflict, check failed on the merged code, or the merge failed 3 times |

Priority: `merged` before `merge-failed`.

### Task: blocked

Somebody has been asked and hasn't settled it yet. The task remembers the state it came from and what was asked.

Leaves behind: the reply.

| Transition | To | Type | Applies when |
|---|---|---|---|
| `import-wanted` | in_progress | llm | it was blocked by commits, you want them in the task, and no other task has the epic's worktree |

After `import-wanted`, a coder goes on from these commits, and both reviews and CI run again.

Priority: `import-wanted` before `drop-wanted`, so nobody's work is lost by mistake.

### Task: done

Nothing more happens.

Always true here:

- It was approved by the dev lead and the QA lead, and by CI if it requires it. `TaskReviewedInOrder`

### Task: cancelled

Nothing more happens. The task stays readable.

### Task: how the LLM transitions decide

#### Task: `import-wanted`

- **Applies when** you want the commits that somebody else pushed to become part of the work.
- **Doesn't apply when** you want them gone, ask something about them, or haven't decided yet.
- **Example, applies:** "Keep them, that fix is right."
- **Example, doesn't apply:** "What did Ben change there?"

#### Task: `drop-wanted`

- **Applies when** you clearly don't want the commits that somebody else pushed, so that the work goes on without them.
- **Doesn't apply when** you want to keep any of them, ask something about them, or want to cancel the epic.
- **Example, applies:** "Throw them away and go on."
- **Example, doesn't apply:** "Keep the first one, the rest can go."

#### Task: `reopen-wanted`

- **Applies when** you want the work to go on although somebody else closed its merge request or deleted its branch.
- **Doesn't apply when** you ask something about it, haven't decided yet, or want to cancel the epic.
- **Example, applies:** "That was a mistake, open it again."
- **Example, doesn't apply:** "Then we don't need this epic any more."
