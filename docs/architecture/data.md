# Data

*Draft. What swarm.cafe saves. All of it is in one SQLite database, except the full records of runs. Only the core writes
to it (see [Overview](overview.md)).*

## 1. Tickets

Epics, stories and tasks are the same kind of record.

- Every ticket has a level, a parent, a title, a text, a state and comments.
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
  Three things aren't saved when they're late, but refused with the reason: a plan, since it would create tasks, the
  solution of a conflict in protected files, and a change of protected files whose work has ended.

## 4. Results

| Result | What is saved |
|---|---|
| commit | the branch, the commit, and what the coder says about it |
| check | the commit, the content it ran on, passed or failed, the output, and how long it took |
| CI | the commit, passed or failed, the output, and how long it took |
| `main` brought in | the version of `main`, whether it fitted, the commit the epic is afterwards, and what check said when it failed |
| review | the commit, the reviewer's role, approved or not, and the changed tests |
| finding | what is wrong, where, what would fix it, and what became of it: fixed by a task, solved by the product manager, or accepted by you. For a conflict with `main` also its files, which of them are protected, and the commit that solves those |
| question | who asks, who is asked, the text, the answer, and each time it was passed on: by whom, to whom and why |
| protected files changed | the files, the commit, the product manager's work it belongs to, and what check said when it failed |
| note | who found something out about the ticket, and what. It moves nothing |
| approval | who gave it, where, and for which commit |
| merge | the commit, what it was merged into, and for a task the commit it became on the epic's branch |

- **The commit of an epic** is the last one of these: `main` was brought in, the product manager changed protected files, a
  task was merged, or CI handed in its result. CI names the commit it tested, with the `main` it brought in and what it
  fixed. A review of any other commit is refused.
- **The project's folder:** the files with uncommitted changes are saved each time they are others than before, and so is
  what else is in the way, such as an unfinished merge. They belong to no ticket.
- **The content** is Git's ID of the whole tree. Two commits with the same files have the same one.
- A coder's commit and the check that passed on it are handed in together. A hand-in that check refused is saved as a
  failed check with its content and without a commit. A check that passed always has a commit.
- A result belongs to the piece of work it was started for. If that work has ended, the result is **late**, also when
  the ticket is still in the same visit, for example because somebody else has taken it since. A late result is saved
  with the visit of its work and marked as late. It moves nothing and counts for nothing.
  There is one exception: a late CI run that passed with small fixes still cancels the epic's approval, and its commit is
  the epic's. Its fixes are on the branch, and nobody has approved them.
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
- A message is either in a thread of a channel, which is named after its first message, or a comment on a ticket. Both
  are saved in the same way, whatever chat or board is connected.
- With each tag, whether it wakes up whom it names.
- Up to where you have read each thread and each ticket's comments, and what in Activity still waits for your answer.
- Who had to wake up for a message, by a tag or by which call to a model.
- For which messages it's settled who wakes up without a tag, by a call or because nobody could.
- What each call was about and each session got to read, and the threads that an open session holds.
- What an employee has handled, and in which run. A message is new until then.
- Something you say can settle what a ticket waits for: your agreement, your approval or your answer. That is saved
  together with the message, and a model decides what it means.
- From which message an epic comes. So a yes in that thread is found to be for that epic.
- A message never changes once it's saved, and neither do its tags and reactions. If it's changed or deleted in an external
  chat, our copy stays as it was.

## 7. The outside world

- Which ticket, message or merge request of ours belongs to which one outside.
- What still has to be sent. It's saved together with the change it comes from, with an ID of its own, so it's sent even
  after a crash and never twice. A merge that didn't succeed before its epic left Release is marked as given up.
- How far each connector has read: the number of the last news that was dealt with. It's saved together with what that news
  led to. News that was refused counts as read too, so it's never handed in again.

## 8. Runs

- Every run: the employee, the role, the provider and model, start and end, how it ended, and what it cost. It's about one
  piece of work on a ticket, about one decision of a model for a ticket, or about messages: a call that asks who has to
  wake up, or a session of an employee. Those messages can be in several threads and on several tickets.
- Every run of a gate: the ticket, the agent's run that asked for it, the gate and its command, the content it ran on,
  whether it passed, how long it waited for a slot, how long it took, and its file. A pass counts for the same gate,
  command and content.
- A gate run that was stopped, or broke off without a result, isn't saved, because it says nothing about the content.
  Neither is a check that passed while files changed. Only their log stays.
- When the whole suite passes while files change, it's saved as failed. The end of its log names the files.
- An agent's run is saved when it starts and once more when it ends, together with what its work ends with. A gate's run
  is saved when it ends. After that, neither changes.
- When a failed ticket may be tried again, and which providers can't be used, why and until when. Also when the last
  problem of a provider began.
- What happened during a run is a file of its own next to the database, because it can get large.
- Runs and their files are kept until you remove them.

## 9. Settings and sign-ins

- Everything of a namespace is in the folder `~/.swarmcafe/<namespace>`, outside the project's repository.
- Settings are a file there you can read and edit, `config.yaml`. The website changes the same file.
- A new namespace gets the file with all defaults. What you leave out of it has its default too.
- A list of your own replaces the default one. Nothing of the default list is added to it.
- It's read once, at the start. Everything wrong in it is reported together, each with its place and what is allowed.
- Sign-ins are kept apart from the settings, in `sign-ins.json`, which only you can read.
- `swarmcafe login claude` runs `claude setup-token` in a pseudo-terminal, which opens your browser. It takes the token
  out of what the program draws, tries it with a short request and saves it. The token is never shown.
- The program gets a settings folder of its own, which goes afterwards, and only the environment variables that it needs.
  So the sign-in that Claude Code has on this machine stays as it is.
- When no browser opens, `login` shows the link and takes the code that the page gives you. After 10 minutes it gives up.
- Without a terminal, `login` reads a token from standard input.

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
