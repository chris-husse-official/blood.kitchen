# Step 3: a whole epic, built and merged locally

**Goal:** the team takes an epic you agreed to, and builds, reviews and merges it without help.

**Builds on:** step 2.

## What to build

- **The scheduler:** the order of work, and starting the next epic while coders have too
  little to do. The maximum number of coders is there already.
- **Who picks the work:** the runner never decides what is worked on (`overview.md`, section 1). Until now
  `Swarm._start` in `src/swarm_cafe/runner/swarm.py` picks the tasks and applies the limit of coders. The scheduler
  takes both over.
- **The order at the slots:** runs that wait for a slot get it in the order of the work (`scheduling.md`, section 4).
  Until now each gate asks for the lock once a second, and whichever asks first gets it
  (`src/swarm_cafe/inside/gate.py`).
- **All roles but the engineering manager**, with their instructions and commands: product manager, dev lead, coders, QA
  lead and CI agent.
- **LLM transitions with real models:** all that are possible at a moment in one call, and the answers saved.
- **Reviews and findings:** attached to the ticket, and turned into follow-ups.
- **Questions that block work**, asked and answered between employees.
- **Starting an epic:** checking it against `main`, and changing the protected files. The epic gets its worktree and its
  branch then. Until now it gets them when its first task is taken.
- **Bringing in `main`**, and conflicts as work for a coder.
- **A stand-in for GitHub** on the machine: a merge request can be opened, reviewed, approved and merged. It's the
  connector in memory that tests use from then on.
- **`e2e-tests` on demand in CI**, as a workflow of its own. `just e2e-tests` runs them, with Docker and the secret
  `CLAUDE_CODE_OAUTH_TOKEN`, which `check` and `verify` can't read.

## Not in this step

The role that decides whether a human has to look (step 5b), the chat and the website. You create an epic, agree to it and answer questions on the command line. Merging on GitHub
is step 6, and measuring times is step 7.

## Documents

- `docs/architecture/scheduling.md` (sections 1, 4 and 5), `agents.md`, `repository.md` (sections 6 to 8),
  `connectors.md` (sections 5 and 7)
- `docs/implementation/workflow.md`, for what each role does in each state
- Rules: T2.1, T4.2, T4.5, T4.6, T5.5, T6.2, T6.3, T6.4, T6.5, T6.6, T7.1, T7.2, T7.3, T7.4, T7.5, T9.1, T9.2, T12.2, and
  R6.1-4: the QA lead checks that a test fails when its rule is broken

## Done when

- With scripted agents, `verify` takes several epics at once from your yes to a merged `main`, including every detour.
- With real agents, `e2e-tests` build one small epic from start to finish.
- Each role hands in a complete result in `e2e-tests`, and every LLM transition decides its examples correctly.
- Epics start until all coders are busy, and none starts after that.

## To settle in the design

- The instructions of each role. The prototype's are a starting point (`prototype/spike/prototype`), but its roles work
  differently.
- Build output and package folders are written by a coder's container, and nobody reviews them. The CI agent would run
  them on the machine. Does it build from scratch there?
