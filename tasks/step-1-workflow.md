# Step 1: the workflow runs

**Goal:** scripted epics run from Backlog to Done, survive a crash at any point, and never do anything the model forbids.

**Builds on:** nothing.

## What to build

- **The database:** tickets, versions, visits, results, questions, history and what still has to be sent. A change is
  saved completely or not at all, and only the core writes.
- **Constraints in the database:** every assumption SQLite can check is one, with the assumption's name. What spans
  several tickets is checked before saving.
- **The three state machines** for epics, stories and tasks, with every transition and priority of the ticket workflow,
  and the way back from Blocked.
- **The types of transitions** as plugins: fixed, code and LLM. An LLM transition gets its answer from a script for now,
  and the answer is saved before it's used.
- **The core:** takes in results, asks the transitions, saves the new state, and asks related tickets again. It knows which
  epic's turn it is in CI and Release, and which task has its epic's worktree.
- **A scripted team** that plays every role: findings, questions, failed checks, failed CI, a moved `main`, approvals and
  cancelling.
- **The comparison** of the ticket workflow, the models and the code: same states, transitions, priorities and
  assumptions. Histories recorded by the tests have to be possible in the model.
- **The gates:** `check` runs lint, types, tests and TLC. TLC and the deliberately broken workflows only run when the
  workflow or its models have changed.
- **The list of rules without a test**, each with the step that will cover it.

## Not in this step

Agents, containers, a real repository, the chat, the website, and real models. Commits, reviews and CI results are only
records here. Migrations are step 4b: until then the schema is simply changed.

## Documents

- `docs/implementation/workflow.md` with its models
- `docs/architecture/workflow.md`, `data.md`, `overview.md` (sections 1 to 3), `testing.md`
- Rules: T4.1, T4.3, T4.4, T4.8, T6.2, T6.4, T6.5, T6.6, T7.1, T7.2, T7.4, T7.5, T11.1

## Done when

- A scripted epic with two stories and five tasks reaches Done, and so does every kind of detour in the ticket workflow.
- The process is killed after every saved step and started again, and the epic ends the same way each time.
- Several epics go through CI and Release one at a time, and one that waits for an approval holds up nobody.
- Everything under "No gaps" and "Assumptions" in `docs/architecture/workflow.md` makes `check` fail when it's broken.
- Writing to the database directly, a test tries to break every constraint, and each attempt is refused.
- Each assumption marked "(code)" has a test that names it, or is on the list with its step.

## To settle in the design

- How a recorded history is checked against the model: by TLC itself, or by code that follows the model.
- How `check` stays within its time limit when the workflow has changed. The two workflow models alone took 28 and 47
  seconds, side by side.
