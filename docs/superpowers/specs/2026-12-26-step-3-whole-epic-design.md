# Step 3: a whole epic, built and merged locally

Brief: `tasks/step-3-whole-epic.md`. Builds on step 2 (`9b46f6b`).

## 1. Intent

You tell the product manager what you want, agree to the epic it writes, and the team builds, reviews, tests and merges it
into your project's `main` without help. The workflow can already take an epic from a yes to Done, but only when a test
plays the roles. In real use, only coders and task merges run. This step brings the scheduler, all roles but the
engineering manager, CI, the merge into `main`, and the few commands to use them before there is a chat.

**Goals**

- With scripted agents, `verify` takes several epics at once from your yes to a merged `main`, including every detour.
- With real agents, `e2e-tests` build one small epic from start to finish.
- Each role hands in a complete result in `e2e-tests`, and every LLM transition decides its examples correctly.
- Epics start until all coders are busy, and none starts after that.

**Not goals:** the chat, the website, GitHub or any other real merge request service, suites in a project's own CI, the
engineering manager as an agent, measuring and time limits per project, the role that decides whether a human must look
(step 5b), a second provider.

**It would be a failure if** something untested reached `main`, if uncommitted work in the project's folder was ever
overwritten, if you had to manage the repository or the capacity, or if an epic stopped without saying what it waits for.

## 2. Decisions taken in the brainstorm

| Id | Decision | Source |
|---|---|---|
| B1 | The whole CI agent is built now, against the local stand-in: rebase, whole suite, minor fixes, real problems sent back, merge. Step 6 keeps what needs GitHub. | owner, scope question 1 |
| B2 | The scheduler decides when there is room for the next epic. | owner, scope question 2, `decision 13` |
| B3 | A merged epic lands in the project's own `main`. Projects are folders only until step 6. | owner, scope question 3 |
| B4 | The project's folder holds the default branch from the settings and nothing else, and the swarm maintains it. Another branch, clean: it switches by itself. Uncommitted changes: no new epics, and the engineering manager tells you. | owner, in their own words, `decision 14` |
| B5 | You write a wish on the command line, and the product manager writes the epic. These commands are a stopgap without a rule, and go once the chat and the website replace them. | owner, scope question 4 |
| B6 | CI has its own worktree and package folders, kept between epics. Nothing built in a coder's container is used there. | owner, scope question 5 |
| B7 | Deferred decision 10 is taken in. No other open work is. | owner, question 6 |
| B8 | The whole path is built with scripted agents first, then each script is replaced by a real agent. | owner, approaches |
| B9 | ACPX is never installed on the machine. The CI agent runs in a container like every other agent, and only its commands run on the machine. | owner: "ACPX is not something that will be installed on this machine"; the form answered "ok" |
| B10 | The product manager also changes the protected files when a story changes in the epic's review. | owner, `decision 15` |
| B11 | The default team, the gate `verify`, the setting `approval`, and a small model for yes-or-no questions, as in section 10. | proposed in the playback, answered "ok" |
| B12 | While the project's folder has uncommitted changes, a finished epic waits in Release, and the others wait behind it in CI. | owner, approved with the design as a call of the session, `decision 16` |
| B13 | Planning, and the product manager's start of an epic, may take 30 minutes, which the settings can change. | owner, approved with the design as a call of the session, `decision 17` |
| B14 | Once a conflict with `main` was solved in an epic, later versions of `main` are merged into it instead of rebasing it. | owner, approved with the design as a call of the session, `decision 18` |

Everything else is a call of the session. The ones worth the owner's look are in section 15.

## Decisions and the pages they change

| Decision | Planned pages and rules | What it means for the code |
|---|---|---|
| `decision 10`: An epic whose stories are all cancelled is cancelled | T4.8 | section 9, "All stories cancelled" |
| `decision 13`: An epic starts when there's room for it | R4.6-1, design/README.md#The path of a wish | the scheduler hands in `RoomForEpic` (section 5) |
| `decision 14`: The project's folder always has the main branch checked out | T9.1 | section 8, "The project's folder" |
| `decision 15`: The protected files change with a story in the epic's review too | R9.2-3 | the product manager's commands (section 6) |
| `decision 16`: A finished epic waits in Release while the project's folder has uncommitted changes | R7.4-8 | the merge isn't tried, and it's no blocked merge (section 8, "The project's folder") |
| `decision 17`: Planning and starting an epic may take 30 minutes | R11.2-3 | `limits.plan_minutes` (sections 6 and 10) |
| `decision 18`: After a solved conflict, main is merged into the epic instead of rebasing it | R7.4-2, R7.4-3 | section 8, "Bringing in `main`" |

## 3. Approaches

- **The whole path first, then real agents (picked).** Scripted agents take several epics from a wish to a merged `main`,
  then instructions replace the scripts role by role. Mistakes in the path show up in seconds and cost nothing, and when a
  real agent fails later, the cause is its instructions. Real agents work together only near the end.
- **One real role after the other.** Real results come early, but no epic gets through before the last role is there, and
  every change to the path means trying real agents again.
- **Two branches.** Two smaller reviews, but the first brings nothing you can use.

For the CI agent, running it directly on the machine was dropped: it would need ACPX there, a second way to start agents,
and it would meet your own Claude settings.

## 4. The parts

| Part | New or changed |
|---|---|
| `scheduler/` | new. Pure code: from a snapshot of what waits, runs and is allowed, it says what starts next and in which order slots are given |
| `runner/` | only carries out what the scheduler says. `CoderRun` becomes one run for all roles; a role adds its request, its commands, its workplace and its time limit |
| `runner/texts/` | one file of instructions for each role, and one for LLM transitions |
| `repo/` | bringing in `main`, the merge into `main`, the project's folder, the product manager's commits, CI's worktree, removing branches |
| `connectors/` | new. The interface for merge requests from `connectors.md` §5, and the stand-in |
| `core/` | messages, notes, passing a question on, runs without a ticket, commits in reviews |
| `cli.py` | `tell` and `tickets` |
| `workflow/`, `store/`, `settings.py` | the transitions of section 9, the tables for all of this, and the settings of section 10 |

The loop's thread stays the only one that uses the core.

## 5. The scheduler

**Interface.** One function takes a snapshot and gives back an ordered list of starts. It reads no clock, database or file
itself, so every rule in it is tested with plain values. The snapshot holds what waits, with its role, its epic's place in
the order and when its next try may start; what runs; the limits; which providers can't be used; and whether the project's
folder is in the way.

**Order.** As in `scheduling.md` §4: answers to you, LLM transitions, CI and Release, reviews, returned tasks, new tasks,
planning and starting epics. Within a group, the epic's place decides, then the ticket's number.

**Limits**

- Only coders count towards `limits.coders`. All other roles start as soon as there is work, however busy the coders are.
- An employee can have several runs at once, so more work never needs more employees (R2.1-7). With several employees of
  a role, the one with the fewest runs is taken.
- Work that changes or builds in an epic's worktree takes turns: tasks, their reviews, their merges, the product manager's
  start of the epic, bringing in `main` with its check, the epic's reviews. Planning and answers use a small worktree of their own and run beside it.

**The next epic.** `RoomForEpic` is handed in for the first Ready epic by priority when all of this holds:

- there are fewer tasks that a coder could take now than free coders
- no epic has got room without having started, and no started epic still waits for its first plan
- the project's folder has no uncommitted changes

`RoomForEpic` comes from the swarm itself, no longer from the engineering manager. An epic that is Blocked while it's being
started doesn't hold up the next one.

**Slots.** Within a swarm, no more runs of a gate compete for its slots than there are slots, and those are the first ones
in the order of the work. When a run that comes earlier in the order appears while a later one is still waiting, the later
one steps back. A run that has its slot is never interrupted for another. Between swarms nothing changes: whoever asks
first gets the slot.

## 6. The roles

Every run follows `agents.md`: an empty session, one request, a hand-in or a question, one reminder. It runs in a fresh
container with ACPX from the image.

| Role | Works on | Workplace | Hands in |
|---|---|---|---|
| product manager | your messages | small worktree on `main`, or on the epic's branch | an epic with stories, a changed one, an answer, an order, a cancellation |
| product manager | starting an epic | the epic's worktree | the protected files' changes, and "it still makes sense" or a question for you |
| product manager | an epic in Product Review | the epic's worktree | a review, changed stories after your yes, and the protected files that go with them |
| product manager | a conflict with `main` in protected files | the epic's worktree | those files, solved |
| dev lead | a story without tasks, or with findings; an epic's follow-ups | small worktree on the epic's branch | a plan |
| dev lead | Code Review of a task or an epic | the epic's worktree | a review |
| dev lead | a stuck or blocked task | small worktree on the task's branch | an answer, with a new plan where one is needed; or tasks that replace it |
| whoever is asked | any other question on a ticket, also a stuck epic or story | small worktree on the ticket's branch | an answer, or the question passed on |
| coder | a task | the epic's worktree | as today |
| QA lead | QA Review of a task or an epic | the epic's worktree | a review with the changed tests |
| CI agent | an epic whose suite failed in CI | CI's worktree | minor fixes, or real problems |

**Commands.** `swarm` in the container, checked by the core for each role:

| Who | Commands |
|---|---|
| everyone | `ticket`, `note`, `ask`, `answer` and `pass` (only when asked something) |
| product manager | `epic`, `order`, `cancel`, `say`, `protect`, `start`, `review`, `agreed` |
| dev lead | `plan`, `review`, `replace` |
| coder | `check`, `hand-in`, also with `--require-ci` |
| QA lead | `review`, `check` |
| CI agent | `verify`, `run`, `hand-in`, `problems` |

- Two runs have no `ask`: whoever answers a question passes it on instead, and the product manager uses `say` when it goes
  through your messages.
- What has parts, such as an epic, a plan or findings, is handed in as a JSON file. Each role's instructions show a
  complete example. A refusal names everything that is missing, and the agent goes on in the same session.
- `note` attaches what somebody found out to a ticket (R4.2-5). It's shown with the ticket and moves nothing.
- `protect` commits changes to protected files on the epic's branch, and refuses all others. Only the product manager has
  it, and only while starting an epic, reviewing it, or solving a conflict with `main` in them (section 8). Check runs on the result, but a failure doesn't refuse it: a new
  rule can fail check until a coder has written its test. The output goes to the dev lead with the request for a plan, and
  the first task of that plan has to make check pass again.
- A reviewer can change files to try things out, for example to break a rule and see its test fail (R6.1-4). That is
  removed afterwards, and never handed in.

**Reviews after a fix.** A review saves the commit it was made on, for tasks and epics. The next request to the same role
names that commit and lists what changed since, and says that only this is reviewed (R6.2-3, R7.2-2). The swarm keeps
reviewed commits reachable, also when the branch has been rebased since. An epic's review is refused unless it names the
epic's current commit.

**Instructions.** They're written anew, with the prototype's as a starting point. Each says what the role decides, what it
leaves to others, what it relies on (`docs/implementation/workflow.md`, "What each role relies on most"), and how to hand
in. The project's own instructions for a role are read from the repository's own instruction files only. `personality`
and `name` come first.
What matters most in each:

- product manager: ask only what changes the product, with a recommendation. A story says what it doesn't include. Tell
  apart a yes, a change and a new wish.
- dev lead: every rule and every finding has a task. Small tasks that pass check alone. In a review: does the code do what
  the plan says, and is it good code?
- QA lead: break each rule and see a test fail. List every existing test that was changed or removed.
- CI agent: fix only what is minor, never what the product does, never weaken a test. A real problem also says which fast
  check would have caught it (R7.3-3).

**Time limits.** `answer_minutes` (15) for reviews, answers and your messages, `coder_minutes` (60) for tasks,
`plan_minutes` (30) for plans, also when the dev lead decides about a stuck or blocked task, and for starting an epic
(`decision 17`), `ci_minutes` (180) for the CI agent. A conflict in protected files has `answer_minutes`. Waiting for a
slot doesn't count.

## 7. Questions, messages and models

**Questions between employees.** `ask` works for every role and names a role or you. The ticket is Blocked, and the
scheduler starts the one who is asked. It answers with `answer`, or passes the question on with `pass <role> "<why>"`,
which changes who is asked and is kept in the ticket's history. A question can't go back to a role that already passed it
on, only to you. When whoever is asked fails 3 times, the question goes to you with the reason.

**Your messages.** `swarmcafe tell` writes a file into the namespace's `inbox/`, so it works whether or not `serve` runs.
`serve` takes each file in once, by its ID, then removes it. A message without a number is a new wish or anything else for
the product manager. The number can be that of any epic, story or task:

1. The ticket waits for your agreement, your approval or your answer: the message counts as that, and a model decides.
2. It's an epic that waits for nothing, but exactly one ticket below it waits for your answer: it counts for that one.
   When several do, `tell` names them and asks for the right number.
3. The product manager gets every message, also one that was used already, and is told what it was used for. So "Merge
   it. Next I'd like a dark theme." approves the merge and starts a new epic. When nothing is left to do, it says nothing.

One run of the product manager handles all messages that are new, and sees the conversation so far. It answers with
`say`, and you see the answer in `tickets` and in the output of `serve`. Messages are saved in a table with an optional
ticket.

**Beside the chat's core.** `tasks/step-4-chat-core.md` can be built at the same time as this step, and also adds
conversations to the database and a short model request. So this step's messages have a table and a module of their own,
which nothing but `tell`, `say` and `tickets` uses, and the second part of step 4 replaces them. The short model request
is a module of its own too, which knows nothing about transitions. Whichever branch is merged second uses what the first
one built.

**LLM transitions.** For each of `Core.questions()`, one short request in a container without a ticket's files, as
`trial` does it: the definitions of all open transitions with their examples, what was said, and the answer as JSON with
a yes or no for each. An answer in any other form is a failed try. After 3 failed tries you're told, and it's tried again
at the next start or after something new was said. The definitions ship with the package in a file of their own, and
`check` fails when that file and `workflow.md` differ.

**Runs without a ticket's work.** A run belongs to a piece of work, a model's question, or messages: exactly one of the
three. All have a record, a cost and an end.

**What you're told.** Until step 4, a line in the output of `serve`, and the same in `swarmcafe tickets` for as long as it
holds: a question for you, an epic that is merged, a problem the team can't solve, a usage limit, and uncommitted changes
in the project's folder. Each once.

## 8. The repository

**When an epic starts.** With room, the swarm fetches `main`, makes the epic's branch from it, and gives the epic its
worktree. If the product manager asks you something and `main` moves until you answer, the branch is brought up to date
before the check goes on. When what the product manager has changed already doesn't fit on the newer `main`, the branch
stays on the older one, the product manager is told which files don't fit, and the conflict is solved when `main` is
brought in.

**Bringing in `main`.** One operation, by plain code, when everything is built and again in CI if `main` has moved:

- The epic's commits are replayed on the latest `main`, one commit for each task as before. The branch only moves when all
  of them fit.
- With a conflict, the branch stays as it was, and the conflict becomes a finding with the files in it. Its follow-up task
  starts with `main` merged into the task's branch and the conflict in the files, as a coder finds it today when the epic
  has moved. When that task is merged, `main` is part of the epic's branch. What came from `main` or was on the epic's
  branch before isn't the coder's change, so a hand-in isn't refused because of protected files that changed there.
- When protected files are in the conflict, the product manager solves those first, since nobody else may change them
  (R9.2-2). It works in In Progress, before the dev lead plans the follow-up, and `protect` takes exactly those files
  there. Its solution is kept with the finding, and the follow-up starts with it. When nothing else is in conflict, no
  coder is needed: `main` comes in with the product manager's solution, and the finding is settled with it.
- An epic whose branch has such a merge in it isn't replayed any more. A later `main` is merged into it instead, and a
  conflict goes the same way (`decision 18`). In CI too, a conflict sends the epic back to In Progress.
- Check runs on the result before the reviews begin. If it fails, the branch keeps the new `main`, so that the next coder
  has the code that fails, and the output becomes a finding. That is not a conflict, and it's saved as something else.

**CI's worktree.** There is one, with package folders of its own that no container but the CI agent's gets. It's created
from Git, never from an epic's worktree, and keeps its build output between epics.

**The merge.** When the suite has passed on the epic's commit, on top of the latest `main`:

- `main` gets one merge commit, with `main` and the epic's commit as parents and exactly the content that passed.
- It only happens while `main` in the project's folder is still the one that was tested. Otherwise the epic goes back to CI.
- Afterwards the epic's branches are removed, its worktree is free, and the reviewed commits are let go.

**The project's folder**

- A project that is an address is refused by `check` and `serve`: merging there comes with step 6.
- When the swarm starts, before it starts an epic, and before it merges one, it looks at the folder. Another branch checked out,
  without uncommitted changes: it switches to the default branch. The other branch stays.
- Uncommitted changes, also new files that Git doesn't ignore: no epic gets room, and no epic is merged. Epics that have
  started are still built and reviewed. You're told in the engineering manager's name which files are in the way. It's
  looked at again regularly, and work goes on by itself once they're gone.
- The same holds for whatever else keeps the swarm from using the folder: an unfinished merge or rebase, a commit that is
  on no branch, a leftover lock of Git, ignored files that would be overwritten, or a folder that can't be read.
- An epic that can't be merged for this reason waits in Release, after its approval if it needs one, and says why. The
  merge isn't tried, so it's no failed try and the epic doesn't go back to CI. It keeps its turn, since no other epic could
  be merged either. This is `decision 16`: it isn't the blocked merge of R7.4-2.
- You can still cancel an epic that waits there, since only a running merge is finished first (R4.8-1). As no merge has
  begun, `main-moved` takes it to CI, where it's cancelled at once, before anything runs. Nothing interrupts a merge that
  has begun.
- A merge moves the branch and the files together. If the swarm is killed in between, the next start finishes it. The
  swarm's own half-done update is never taken for your changes, and your changes are never overwritten.
- The swarm runs no Git hooks of the project there.
- A commit you make on `main` yourself counts as `main` having moved.

**`just try-task`** uses the same loop on a repository of yours, which stays as it is (`testing.md` §2), and its script plays
all roles but the coder. So there, the swarm only starts coders and merges tasks. It doesn't look after the folder, and
neither other employees nor the gate `verify` are needed.

## 9. CI, the stand-in and the workflow

**CI, step by step.** When it's an epic's turn:

1. Plain code brings in `main` if needed, checks the epic's commit out in CI's worktree, and opens the merge request.
2. The swarm runs the whole suite with the gate `verify`, on the machine, in a slot. If it passes, the epic goes to
   Release, and no agent is started.
3. If it fails, the CI agent starts, with the output. It works in its container on CI's worktree. `swarm run "<command>"`
   runs a command there on your machine, such as one failed test, and `swarm verify` runs the whole suite.
4. **Minor:** it hands in its fixes, each with a line that says what it was. The swarm commits them on the epic's branch,
   without protected files, and runs the whole suite on that commit. Fixes are listed on the epic and end an approval. If
   the suite fails again, the agent goes on in the same session. After the third time, what is left is a real problem.
5. **Real:** it hands in problems. They become follow-ups, and the epic goes back to In Progress. Fixes it has handed in
   before stay on the branch, and the next reviews see them as part of what changed.

- Only a pass the swarm saw itself counts, on exactly the content that is merged. An agent can't report one.
- While follow-ups are built, only check and the tests that failed, changed or were added run (R7.3-4). A finding names the
  tests that failed, and the coder and the QA lead are told to run those in their container. One that needs the machine
  runs when the epic is back in CI, together with the whole suite.
- A tagged task (Require CI) is tested by plain code alone, on its own commit, in the same worktree and in turn with the
  epics. A failure goes back to its coder with the output. No CI agent is started for it. It only waits while an epic uses
  that worktree, never for one that waits in Release.

**Commands on the machine.** Only the CI agent and the gate `verify` have them. They run as your user, in CI's worktree,
with CI's package folders and without any of the swarm's sign-ins. Each is recorded with its output. When a run ends or is
stopped, everything it started on the machine ends too, also what it left in the background. After the swarm was killed,
the next start ends what is still there.

**The stand-in.** It implements `open`, `listen`, `reply`, `merge` and `merged`, which notes a merge that
`main` turns out to have already after a kill. Its merge requests, comments and approvals are in
a small SQLite file of its own in the namespace, or in memory for tests. The core treats it like an outside service: what
has to be sent goes through the outbox with an ID, so nothing is opened or merged twice. Its test suite is written for any
connector, so that GitHub's has to pass the same one in step 6. Comments, requested changes and approvals on it are made
by tests. There is no command for them.

**All stories cancelled** (`decision 10`). Once you've agreed to an epic, it's cancelled when its last story is cancelled.
Before that, nothing changes: the product manager writes a new story. `cancel` of the epic applies then too, in
`workflow.md`, `workflow.tla` and the machine.

**Other changes to the workflow's page:** `started` and Ready name the swarm instead of the engineering manager. In
Progress says that a check that fails after `main` came in becomes a follow-up too, and that the product manager solves
conflicts in protected files there. "Assumptions" names that as the third place where protected files change. `ci` says when a rebase becomes a
merge, and what plain code does there and for a tagged task. Release says that plain code merges, and that an epic waits
there while the project's folder has uncommitted changes. `main-moved` also applies when an epic that waits there was
cancelled and no merge has begun, on the page and in the machine. Both models allow that step already, since their
`main-moved` asks for no reason. `answered` knows a question that was passed on. The model is checked again after each.

## 10. Settings and commands

New in `config.yaml`:

```yaml
approval: none                   # or: owner. You approve every merge
transitions: sonnet low          # the model that decides yes-or-no questions

employees:                       # one for each role
  - name: product manager
    role: product_manager
    difficulty: high
    personality: ""              # any text
  # … dev lead: high, coder: medium, QA lead: high, CI agent: medium

limits:
  plan_minutes: 30
  ci_minutes: 180

gates:
  verify:
    command: null                # the whole suite. Has to be set
    slots: 1
    silence_minutes: 30
    where: machine               # the project's own CI comes with step 6
```

- `check` and `serve` name every role but the engineering manager that has no employee, and a missing `verify` command, with what to add.
- `approval: merge_request` and `where: project` are refused with "comes with step 6".
- The approval that holds for an epic is the one from the settings when it was created.

Stopgap commands, left out of T1.1 and marked as such in their help:

```
swarmcafe tell "<wish>"          swarmcafe tell 12 "<anything about epic 12>"
swarmcafe tickets                swarmcafe tickets 12
```

`tickets` only reads, also while `serve` runs. It lists each open epic with its state, how many tasks are merged and what it
waits for, then what you've been told. With a number it shows one ticket with its text, stories, reviews, notes and conversation.

## 11. Crashes and failures

- Every action outside the database can be repeated: it first looks whether it's done already, as the task merge does now.
  That holds for bringing in `main`, the merge request, the CI agent's fixes, the merge into `main` and the product
  manager's commits.
- `recover` handles runs of every role. A hand-in that was committed but not saved is found again. All other work is
  started again and doesn't count as a try.
- A failed run counts as a try, with the pauses of `scheduling.md` §6. After 3, the dev lead is asked as today, or you for
  what the dev lead can't settle: your messages, starting an epic, and a question that whoever was asked didn't answer.
- A merge into `main` that fails for a passing reason is tried again. After 3 tries the epic goes back to CI.

## 12. Tests

**`check`** (no Docker, no model)

- the scheduler with plain values: order, limits, the next epic, slots
- each command of each role, and that every other role is refused
- bringing in `main`, the merge, and each case of the project's folder, on real repositories
- the connector suite against the stand-in
- one epic from `tell` to `main` through the real loop with scripted agents, killed at two points. `verify` kills it
  after everything it saves

**`verify`** (Docker, no model)

- three epics at once with scripted agents in real containers, with a moved `main`, a conflict, findings at every stage, a
  passed-on question, a stuck task, a minor fix, a real problem in CI, an approval, a cancelled epic and a Require CI task
- every detour killed after everything it saves
- that everything the CI agent started on the machine is gone after a stop and after a kill
- that no other role reaches `run` or `verify`, or CI's worktree and package folders

**`e2e-tests`** (real models, Sonnet with medium effort at most, only when the owner asks)

- every LLM transition with all its examples
- each role once, with a complete result. The QA lead gets a test that passes although its rule is broken, and has to find
  it. The CI agent gets one minor and one real problem, and has to tell them apart
- one small epic from a wish to `main`

To stay within check's time limit, tests keep their files in memory where the machine has such a folder, and only what
failed is kept. A step of the build order can have parts.

`checks/untested.toml` loses the rules of step 3, and R7.3-1 to -4, R8.2-1, R9.1-1 and R9.1-2, which this step can test
now. The assumption `WorkFitsTheMachine` gets a test and loses its step there, but stays on the list with its reason, since
it's no constraint in the database. R8.5-1, R8.5-2 and what needs a thread stay for their steps. A rule that depends on instructions is named by its
`e2e-tests` test.

## 13. Order of the build

1. The schema, `decision 10` and `decision 13` in the workflow and its model.
2. The scheduler, and the runner carrying it out, still with coders only.
3. One run for all roles, with commands, workplaces and scripts instead of agents.
4. The repository: starting, bringing in `main`, the project's folder, the merge.
5. CI on the machine, and the stand-in. From here on, scripted epics reach `main`.
6. `tell`, `tickets`, messages, and LLM transitions.
7. Every detour, and the crashes.
8. The instructions, role by role, each with its `e2e-tests` test. They're written in the run, but asking a real model
   needs the owner's word and a sign-in, from `CLAUDE_CODE_OAUTH_TOKEN` or the namespace `e2e`.

## 14. Documents that change

- Protected, through the decisions: T4.6, T4.8, T7.4, T9.1, T9.2, T11.2 and `docs/design/README.md`.
- `scheduling.md`: §1, §3 to §5: who starts epics, how slots are given within a swarm, the folder in the way.
- `agents.md` §5 and §7: the commands, and the CI agent in a container.
- `overview.md` §5 and `testing.md`: what runs on the machine.
- `repository.md` §1 to §3 and §7 to §9: folders only, CI's worktree, replaying and merging, plain code merges.
- `connectors.md` §5 and §7: the stand-in. `data.md` §4, §6 and §8: notes and
  passed-on questions, messages, and runs without a ticket.
- `docs/architecture/workflow.md` §6: `check` also compares the definitions that models read with the ticket workflow.
- `docs/implementation/build-order.md`: CI and Release come with step 3, and step 6 keeps what needs GitHub.
- `docs/implementation/workflow.md`, `workflow.tla`: section 9.
- `tasks/step-6-github.md`: without what is built here. `tasks/step-7-engineering-manager.md`: takes over the message about
  uncommitted changes. `tasks/step-4-chat.md` and `tasks/step-5-website.md`: remove `tell` and `tickets`.
  `tasks/step-4-chat-core.md`: where the short model request is.
- `omc/AGENTS.md`: `just e2e-tests` runs every role and a small epic, not only a coder.

## 15. Calls of the session worth a look

1. The CI agent is only started when the suite fails. Plain code runs the suite and merges in its name, so an epic that
   passes at once costs no model call in CI.
2. Your messages work while the swarm is stopped, and are handled at the next start.
3. The product manager's planning of a start, and the dev lead's plans, may take 30 minutes (ruled since, `decision 17`). CI
   may take 3 hours.
4. After a solved conflict with `main`, later versions of `main` are merged into the epic instead of rebasing it, since a
   rebase would bring the same conflict back (ruled since, `decision 18`).
5. New files that Git doesn't ignore count as uncommitted changes in the project's folder.
6. Merge requests in the stand-in are only commented on and approved by tests. You approve with `tell`.
7. The product manager's changes to protected files are committed even when check fails on them, because a new rule has no
   test yet. The first task has to make check pass again.
8. While uncommitted changes are in the project's folder, a finished epic waits in Release and holds up CI for the others
   (ruled since, `decision 16`).

## 16. Left to the builder

Names of modules, tables and options where this document gives none, the form of the JSON files, how background processes on
the machine are found and ended, how an interrupted update of the project's folder is recognised, how often the folder is
looked at, and the wording of all instructions within section 6.
