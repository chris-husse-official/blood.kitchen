# The workflow without SQL

**Goal:** everything that decides something about a ticket is code that can't reach a database, so that the build itself refuses it.

**Builds on:** the native version (`feature/native-state-machine-rules`), which has to be in `main` first.

## What is there

The search runs the product's own code: what is refused, what a transition needs and changes, plans, reviews, merges in parts,
and whose turn it is. It does so over the storage in memory, and random epics show that a state of the search says enough
(`src/proof/through.blood`). A fuzz test compares the storage in memory with SQLite (`src/tests/storage.blood`).

## What is missing

- **`src/core/` still contains both.** The code without SQL is there beside code with SQL, so the search has to be built with
  SQLite, although it never opens a database.
- **A crash between a merge and saving it** is only tried in tests, not by the search.

## What to build

- One package that decides everything about a ticket over the rows of an epic, and one that reads, saves and sends.
- New kinds of changes come into the storage in both implementations, and into the fuzz test.

## Not in this step

- New rules, or a workflow that behaves differently.
- Git, Docker and the agents. They have their tests.

## Done when

- The package of the search depends on neither `lite` nor `store`, also not through another one.
- Everything that the search shows today, it still shows, with examples that are at least as large.
- The recordings in `tests/said` and all tests give the same results as before.
