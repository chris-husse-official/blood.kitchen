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
- Going to Blocked and coming back continues the same visit.

## 4. Results

| Result | What is saved |
|---|---|
| commit | the branch, the commit, and what the coder says about it |
| check, CI | the commit, passed or failed, the output, and how long it took |
| review | the commit, the reviewer's role, approved or not, and the changed tests |
| finding | what is wrong, where, what would fix it, and what became of it: fixed by a task, or accepted by you |
| question | who asks, who is asked, the text, and the answer |
| approval | who gave it, where, and for which commit |
| merge | the commit, and what it was merged into |

## 5. History

- Every transition that was taken is saved: when, from where to where, which transitions were asked, what each answered,
  and why.
- For an LLM transition, that includes what the model was given and what it said.
- The history only grows. Nothing in it is changed or removed.
- The website draws a ticket's way from it, and `check` compares it with the model of the workflow.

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
- What happened during a run is a file of its own next to the database, because it can get large.
- Runs and their files are kept until you remove them.

## 9. Settings and sign-ins

- Settings are a file you can read and edit. The website changes the same file.
- Sign-ins are kept apart from the settings, and never in the project's repository.
