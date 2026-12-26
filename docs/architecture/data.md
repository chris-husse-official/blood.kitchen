# Data

*Draft. What swarm.cafe saves. All of it is in one SQLite database, except the full records of runs. Only the core writes
to it (see [Overview](overview.md)).*

## 1. Tickets

Epics, stories and tasks are the same kind of record.

- Every ticket has a level, a parent, a title, a text, a state and a thread.
- A blocked ticket also has the state it came from, and the question it waits for.
- An epic has a place in the order, and may have a source, such as `SHOP-412`.
- A task has a plan, the tasks it builds on, the rules of the story it covers, and whether it requires CI.
- A finding that became a task is linked to it.

## 2. Versions

- Every change to a story's text or a task's plan makes a new version. Old versions are kept.
- Your agreement belongs to one version. A new version needs a new agreement.
- A result names the version it was made for.

## 3. Visits

- Every time a ticket enters a state, a new visit starts. What is done there belongs to that visit.
- Transitions only look at the current visit. That is how old results never move a ticket again.
- After a question, coming back from Blocked continues the same visit, so nothing done before is lost.
- After a clash, or after findings that need a new plan, the answer starts a new visit. What was handed in before no longer
  counts.
- What is handed in for an earlier visit is saved with that visit and moves nothing.
  Only a late plan isn't saved: it would create tasks, so it goes back to the dev lead with the reason.

## 4. Results

| Result | What is saved |
|---|---|
| commit | the branch, the commit, and what the coder says about it |
| check | the commit, the content it ran on, passed or failed, the output, and how long it took |
| CI | the commit, passed or failed, the output, and how long it took |
| review | the commit, the reviewer's role, approved or not, and the changed tests |
| finding | what is wrong, where, what would fix it, and what became of it: fixed by a task, or accepted by you |
| question | who asks, who is asked, the text, and the answer |
| approval | who gave it, where, and for which commit |
| merge | the commit, what it was merged into, and for a task the commit it became on the epic's branch |

- **The content** is Git's ID of the whole tree. Two commits with the same files have the same one.
- A coder's commit and the check that passed on it are handed in together. A hand-in that check refused is saved as a
  failed check with its content and without a commit. A check that passed always has a commit.
- A result belongs to the piece of work it was started for. If that work has ended, the result is **late**, also when
  the ticket is still in the same visit, for example because somebody else has taken it since. A late result is saved
  with the visit of its work and marked as late. It moves nothing and counts for nothing.
  There is one exception: a late CI run that passed with small fixes still cancels the epic's approval. Its fixes are
  on the branch, and nobody has approved them.
- Work that was interrupted leaves no result.

## 5. History

- Everything that is saved is an **event** with a number that only grows: something handed in, a question to a model, its
  answer, an epic getting its turn, or a step. So all of it has one order.
- What is handed in carries an ID from its sender. When the same one comes twice, it's saved once.
- A **step** is one transition that was taken. It can move several tickets, such as a cancelled story with its tasks, and
  each of them gets its own line in the history.
- Every transition that was taken is saved: when, from where to where, which transitions were asked, what each answered,
  and why.
- For an LLM transition, that includes what the model was given and what it said.
- The history only grows. Nothing in it is changed or removed.
- The website draws a ticket's way from it, and `check --full` and `verify` compare it with the model of the workflow.

## 6. Conversations

- Channels, their employees, threads, messages, tags and reactions.
- Every ticket has one thread.
- What you have read, and what in Activity still waits for your answer.
- A message never changes once it's saved. If it's changed or deleted in an external chat, our copy stays as it was.

## 7. The outside world

- Which ticket, message or merge request of ours belongs to which one outside.
- What still has to be sent. It's saved together with the change it comes from, with an ID of its own, so it's sent even
  after a crash and never twice.
- How far each connector has read.

## 8. Runs

- Every run: the employee, the role, the ticket or thread, the provider and model, start and end, how it ended, and what
  it cost.
- Every run of a gate: the ticket, the agent's run that asked for it, the gate and its command, the content it ran on,
  whether it passed, how long it waited for a slot, how long it took, and its file. A pass counts for the same gate,
  command and content.
- Three kinds of gate runs aren't saved, because they say nothing about the content: one that was stopped, one whose
  container broke, and one that passed while files changed. Only their log stays.
- An agent's run is saved when it starts and once more when it ends, together with what its work ends with. A gate's run
  is saved when it ends. After that, neither changes.
- When a failed ticket may be tried again, and which providers can't be used, why and until when.
- What happened during a run is a file of its own next to the database, because it can get large.
- Runs and their files are kept until you remove them.

## 9. Settings and sign-ins

- Everything of a namespace is in the folder `~/.swarmcafe/<namespace>`, outside the project's repository.
- Settings are a file there you can read and edit, `config.yaml`. The website changes the same file.
- A new namespace gets the file with all defaults. What you leave out of it has its default too.
- A list of your own replaces the default one. Nothing of the default list is added to it.
- It's read once, at the start. Everything wrong in it is reported together, each with its place and what is allowed.
- Sign-ins are kept apart from the settings, in `sign-ins.json`, which only you can read.

## 10. What the database refuses

The database is the last protection: even a mistake in the core can't save something that must never be true.

- Every assumption of the [ticket workflow](../implementation/workflow.md) that the database can check is a constraint in
  the schema, with the assumption's name. When it refuses something, it says that name.

| What it protects | How |
|---|---|
| allowed values, and what belongs together in one row, such as a blocked ticket and the state it came from | `CHECK` |
| only one of something, such as one task in an epic's worktree, or one epic in Release | unique index with a condition |
| nothing points to something that doesn't exist | foreign key |
| every value has its type | `STRICT` tables |
| what never changes: history, messages, old versions, finished tickets | trigger |
| only defined transitions change a state, and never without a line in the history | trigger, and a table of the transitions, filled from the code at every start |
| what spans several tickets, such as "nothing below a cancelled ticket is open" | trigger on the step, which is saved last |

- If one of these isn't true, nothing of the change is saved.
- A refused change is a bug in the core. It's recorded with the name of the assumption, the transition and everything it was
  decided on.
- After a refused step, the ticket stays where it was and is stuck, with the bug as what it waits for. It's tried again
  after a restart, because only changed code can help. Other tickets go on.

## 11. Changing the schema

- Once the swarm is used for real, every change to the schema is a migration. Before that, the schema is simply changed.
- A migration is a list of allowed operations, such as adding a column or a table. It contains no SQL of its own. The SQL is
  generated from it.
- **CQL proves every migration for every possible old database:** nothing is lost or invented except what the migration
  itself declares, and the result satisfies all rules of the new schema. One that can't be proved isn't used.
- What CQL can't express, such as triggers, is tested by migrating example databases.
- The proof is saved next to the migration. `check` only compares whether it still belongs to the schema and the migration,
  and refuses any change of the schema without one.
- At the start, the swarm makes a copy of its database, then migrates it completely or not at all.
