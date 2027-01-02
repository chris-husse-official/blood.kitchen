# The other test suites

**Goal:** a project has more suites than check and verify, such as end-to-end and device tests, and each keeps to its limit of
runs at once.

**Builds on:** steps 1 to 4.

Today only check and verify exist, and only they have slots (`src/run/gates.blood`).

## What to build

- **The settings of a project name its other suites**, each with its command and its limit of how many runs of it may go on at
  once on your machine.
- **Slots for them**, as check and verify have them: what doesn't fit waits its turn, and the projects take turns.
- **The code that knows only check and verify:** `src/run/gates.blood`, `src/run/gates_there.blood`,
  `src/projects/settings*.blood` and the forms of the import. On the website: `src/site/pages/settings.blood`,
  `src/site/data.blood`, `web/src/settings/Limits.tsx`, `web/src/settings/Checks.tsx` and `web/src/data.ts`.
- **"Settings" on the website** shows and changes the other suites, each with its command and its limit.

## Not in this step

Time limits for the suites, which come with [step 7](step-7-engineering-manager.md).

## Documents

- `docs/architecture/scheduling.md`, `testing.md`, `website.md`
- Rules: R12.2-2, R8.3-1, R8.3-2, R10.12-1

## Done when

- A project with an end-to-end suite and a device suite runs both, and never more runs of one at once than its limit.
- A run that doesn't fit waits, and gets its slot when one is free, also when several projects wait.
- A suite can be added on the website, and its limit changed there.

## To settle in the design

- When each suite runs.
- Where it runs.
- What holds when two projects set different limits for the same suite: a limit counts for all projects together (R8.3-1).

The brief `verify-in-a-container` changes the same files. It is only on the branch
`feature/analyze-native-state-machine-structure` so far.
