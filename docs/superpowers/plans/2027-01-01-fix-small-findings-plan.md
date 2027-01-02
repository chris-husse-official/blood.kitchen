# What the comparison of the docs with the code found: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** what the docs say about tests, limits and connectors is true, or has a brief that makes it true.

**Architecture:** `check` learns which constraints have no test, in `src/tools/rules.blood`. A new workflow runs `e2e-tests` for a label, and
`release.yml` gets them as a fourth job, which looks for an earlier pass on the same files through a small tool in Blood. The rest is text.

**Tech Stack:** Blood (`src/tools`, `src/tests`), GitHub Actions, Markdown.

**Spec:** `docs/superpowers/specs/2027-01-01-fix-small-findings-design.md`

## Global Constraints

- No rule, no file in `docs/design/` and no line of `src/store/sql/schema.sql` changes.
- `check` and `verify` never ask a model. `just check` stays under 10 seconds on an idle machine and starts no process for the new tests.
- No required pass of `e2e-tests` on a pull request, no list of files that needs one, no record of one.
- The sign-in is the secret `CLAUDE_CODE_OAUTH_TOKEN`. Only the step that runs `e2e-tests` in each of the two jobs gets it.
- Every action in a workflow is pinned to a commit, with its version behind it.
- The records of `e2e-tests` are never uploaded as an artifact: the repository is public, and they can hold details of the account.
- Comments and docs are in simple English, as in the files around them.
- "Already built on this branch" in the spec isn't built again.

## Review Focus

- A label other than `e2e-tests` is put on a pull request: nothing runs, and the release never takes that run for a pass (Tasks 2, 3).
- A pull request from a fork gets the label, or a fork has a workflow of the same name that passed: no sign-in, and no pass (Tasks 2, 3).
- GitHub doesn't answer when the release looks for an earlier pass: `e2e-tests` run, and the release doesn't fail for it (Task 3).
- The release is started by hand on another branch, with or without the checkbox: nothing is released (Task 3).
- Two `CHECK`s have texts that share a piece: a case with only that piece counts for neither (Task 1).

---

### Task 1: Every constraint that states a rule has a test

Complexity: medium

**Files:**
- Modify: `src/tools/rules.blood`, `docs/architecture/testing.md` §6
- Test: `src/tests/tools_rules.blood`, `src/tests/constraints_terms.blood`

**Interfaces:**
- Consumes: `tools.rules.refusals(schema)`, `tools.rules.constraints(schema)`
- Produces:
  - `pub struct Between { pub line: u64, pub text: str }`
  - `pub fn between(schema: str) -> Vec<Between>`: each `CHECK` without a name that stands beside the columns of its table and names at least
    two of them. `text` is what is between its brackets, without comments, each run of white space as one space.
  - `pub fn cases(text: str) -> Vec<str>`: of a file of tests, the first string of each case `("…", …`.
  - `pub fn missing_cases(schema: str, cases: Vec<str>) -> Vec<str>`: what is wrong, one line each.

- [x] **Step 1: Write the failing tests** in `src/tests/tools_rules.blood`, on a small schema in the test with the columns `a`, `b` and `kind`:
  - "a check between columns is read": `CHECK (a IS NULL OR b = 1)` and one over three lines with a `--` comment are found, each with its line.
    Not found: `CHECK (a IS NULL OR a > 1)`, `CHECK (kind IN ('a', 'b'))` (words in quotes are no columns), a `CHECK` in the line of a
    column, and one behind `CONSTRAINT Name`.
  - "a constraint without a case is found", one assertion for each kind:
    - `missing_cases` of `CONSTRAINT like-this CHECK (…)` without a case gives `line 3: like-this is a constraint, but no case expects it`
    - of a `CHECK` between columns without one: `line 4: no case expects the CHECK (a IS NULL OR b = 1)`
    - a name like `BigWord` is left to `missing_assumptions`, whose own test for that exists.
  - "a piece of a text counts when it fits only one": with `a IS NULL OR b = 1` and `a IS NULL OR b = 2`, the case `a IS NULL OR b` covers
    neither, and `b = 2` covers the second.
- [x] **Step 2: Run** `./tools.sh tests tools_rules --quick`. Expected: it doesn't compile, since `between` isn't there.
- [x] **Step 3: Implement** the three functions, and call `missing_cases` in `check` with the cases of `src/tests/constraints*.blood`. SQLite
  reports the raw text, so a case may only hold a piece that is in one line of the schema. Compare after the same change of white space.
- [x] **Step 4: Run** `./tools.sh tests tools_rules`. Expected: the new tests pass, and "every rule and every assumption has a test or is listed"
  fails with the list of constraints that have no case.
- [x] **Step 5: Write those cases** in `src/tests/constraints_terms.blood`, in tests grouped by table as there. Each is a write that only this
  `CHECK` refuses, followed by the nearest one that is right, with `""`. Use the helpers of that file.
- [x] **Step 6: Run** `./tools.sh tests tools_rules` and `./tools.sh tests constraints`. Expected: all pass.
- [x] **Step 7: Change `testing.md` §6.** In place of "For every constraint in the database, a test …": for every constraint with a name and for
  every one between several columns, a test writes to the database directly and has to be refused, and `check` fails without it. A `CHECK` on
  a single column, foreign keys, `NOT NULL` and plain `UNIQUE` need none.
- [x] **Step 8: Commit** `Every constraint that states a rule has a test, and check sees to it`.

### Task 2: A label runs `e2e-tests` on a pull request

Complexity: medium

**Files:**
- Create: `.github/workflows/e2e-tests.yml`
- Modify: `.github/workflows/ci.yml` (header), `src/tools/setup.blood`, `docs/architecture/testing.md` §1 and §2, `omc/AGENTS.md`
- Test: `src/tests/tools_workflows.blood`, `src/tests/tools_setup.blood`

**Interfaces:**
- Produces: the workflow `e2e-tests` in `e2e-tests.yml` with the one job `e2e-tests`. Task 3 looks for its passed runs.

- [x] **Step 1: Write the failing tests** in `src/tests/tools_workflows.blood`:
  - "a label runs the e2e-tests of a pull request": `on` is `{pull_request: {types: [labeled], branches: [main]}}`; the job's `if` is
    `github.event.label.name == 'e2e-tests' && github.event.pull_request.head.repo.full_name == github.repository`; the checkout's `ref` is the
    pushed commit, as in `ci.yml`; the command is `just e2e-tests`, without a part of a name.
  - "only the steps that run the e2e-tests read the sign-in" replaces the first assertion of "no workflow reads a secret or may write by
    itself". Over all files: the word `secrets` only appears as `${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}`, and only in the `env` of a step whose
    `run` is `just e2e-tests`. `ci.yml` has none. The loop over the permissions gets `e2e-tests` too.
  - "the records of the e2e-tests stay private": no job `e2e-tests` has a step that uses `actions/upload-artifact`.
  - In `src/tests/tools_setup.blood`: the first setup creates the label, and the second changes nothing.
- [x] **Step 2: Run** `./tools.sh tests tools_workflows --quick`. Expected: it fails, since the file isn't there.
- [x] **Step 3: Write `e2e-tests.yml`.** `permissions: {contents: read}`; `concurrency` group `e2e-tests-${{ github.event.pull_request.number }}-${{ github.event.label.name }}`
  with `cancel-in-progress: false`; `runs-on: [self-hosted, linux, x64, ec2-16]`, as `verify` in `release.yml`, since each case has containers;
  `timeout-minutes: 45`, and 30 for the command; then checkout and `./.github/actions/setup` as in `ci.yml`. Its header says what starts it, that a later
  push doesn't, that taking the label off and putting it back runs them again, and that it never stops a merge.
- [x] **Step 4: The label.** `setup()` in `src/tools/setup.blood` makes sure that the label `e2e-tests` is there, with the description
  `Runs e2e-tests once, with real models`: it asks for `repos/$name/labels/e2e-tests` and creates it when GitHub says it isn't there.
- [x] **Step 5: The texts.** The header of `ci.yml`: no job *there* asks a model or reads a secret. `testing.md` §1, the row of `e2e-tests`: "on a pull
  request with the label `e2e-tests`, before each release, and on demand". §2: its first two bullets, about an epic that has to pass them,
  make way for what the spec's section 1 says about the label and the release; "as in CI" stays true. `omc/AGENTS.md`, `just e2e-tests`: when they
  run, and that an agent starts them or sets the label only when the owner asks for it.
- [x] **Step 6: Run** `./tools.sh tests tools_workflows --quick` and `./tools.sh tests tools_setup --quick`. Expected: all pass.
- [x] **Step 7: Commit** `A label runs e2e-tests on a pull request`.

### Task 3: A release needs `e2e-tests`, unless the owner says otherwise

Complexity: high

**Files:**
- Create: `src/tools/e2e.blood`, `src/tests/tools_e2e.blood`
- Modify: `.github/workflows/release.yml`, `src/tools/main/main.blood`, `src/tools/release.blood`, `docs/architecture/testing.md` §8, `omc/AGENTS.md`
- Test: `src/tests/tools_workflows.blood`, `src/tests/tools_release.blood`

**Interfaces:**
- Consumes: the workflow file `e2e-tests.yml` of Task 2, `tools.github.Outside`, `tools.github.repository()`
- Produces:
  - `pub fn tools.e2e.needed() -> bool needs { tools.github.Outside }`
  - `./tools.sh e2e-needed <file>` writes `needed=true` or `needed=false` and a line break into the file
  - `./tools.sh publish <number> [--without-e2e-tests]`, and `tools.release.release(day, number, folder, without_e2e: bool)`

- [x] **Step 1: Write the failing tests** in `src/tests/tools_e2e.blood`, with a stand-in for `Outside` as in `tools_release.blood`. `needed()` is false only when
  `gh api "repos/<name>/actions/workflows/e2e-tests.yml/runs?event=pull_request&status=success&per_page=100"` has a run with `conclusion` `success`,
  `head_repository.full_name` this repository and `head_commit.tree_id` the answer of `git rev-parse HEAD^{tree}`. It's true for: another tree, a run
  of a fork, `conclusion` `skipped`, no run at all, and a call that fails.
- [x] **Step 2: Write the failing tests** in `src/tests/tools_workflows.blood`:
  - "a release needs the e2e-tests": the jobs are `check`, `e2e-tests`, `migrations`, `release`, `verify`. `check`, `verify` and `migrations` have the `if`
    `github.ref == 'refs/heads/main'`, and `e2e-tests` has `github.ref == 'refs/heads/main' && !inputs.without_e2e_tests`.
  - Its step `before` runs `./tools.sh e2e-needed "$GITHUB_OUTPUT"` with only `GH_TOKEN`. The step `just e2e-tests` has the `if`
    `steps.before.outputs.needed == 'true'` and only the sign-in. The job's `permissions` are `{contents: read, actions: read}`.
  - `release` needs all four, and its `if` is, in one line: `!cancelled() && github.ref == 'refs/heads/main' && needs.check.result == 'success' &&
    needs.verify.result == 'success' && needs.migrations.result == 'success' && (needs.e2e-tests.result == 'success' || inputs.without_e2e_tests &&
    needs.e2e-tests.result == 'skipped')`. It still reads no secret.
  - `on` is a push to `main` and `workflow_dispatch` with the one input `without_e2e_tests`: `type: boolean`, `default: false`, described as
    `Release without e2e-tests`.
  - The tests that compare the jobs, their `if`, `release.needs`, the permissions and `RELEASES` are changed to this, and "every merge starts a release …" allows the
    start by hand.
- [x] **Step 3: Write the failing test** in `src/tests/tools_release.blood`: with `without_e2e`, the notes end with `It was released without e2e-tests.`
  in a paragraph of its own. Without it, they're as before.
- [x] **Step 4: Run** `./tools.sh tests tools_ --quick`. Expected: it doesn't compile, since `tools.e2e` isn't there.
- [x] **Step 5: Implement** `src/tools/e2e.blood`, the two commands in `main.blood`, and the notes in `release.blood`.
- [x] **Step 6: Change `release.yml`.** The job `e2e-tests` has the machine, limits and checkout of Task 2's job, with `ref: ${{ github.sha }}`. The last step is
  `./tools.sh publish ${{ github.run_number }} ${{ inputs.without_e2e_tests && '--without-e2e-tests' || '' }}`. The header says what the fourth job
  does, when it runs nothing, and what the checkbox is for.
- [x] **Step 7: Run** `./tools.sh tests tools_ --quick`. Expected: all pass.
- [x] **Step 8: The texts.** `testing.md` §8: the release needs four jobs; `e2e-tests` run nothing there when they passed on a pull request with exactly the same files;
  GitHub can repeat this job alone; the override as in the spec's section 1. `omc/AGENTS.md`: a failed `e2e-tests` means no release, and only the owner releases
  without them, never an agent on its own.
- [x] **Step 9: Commit** `A release needs e2e-tests, with an override for the owner`.

### Task 4: The connectors' start, the other test suites, and a wrong comment

Complexity: simple

**Files:**
- Create: `tasks/test-suites.md`
- Modify: `docs/architecture/connectors.md` §7, `tasks/step-7-engineering-manager.md`, `tasks/step-8-connectors.md`, `src/sys/places.blood:71`

- [x] **Step 1: `connectors.md` §7** gets the rule **Starts when it's connected**, with the four points of the spec's section 3: it starts at that
  moment; a new board first gets every epic, story and task once, as it is now, also the finished ones (R4.9-2); a new chat first gets the
  questions that are still open; after that only what comes later, and older lines stay saved and are never sent.
- [x] **Step 2: `step-8-connectors.md`**: "What to build" gets that start, and "Done when": a connector that is connected late shows each ticket once as it is
  then, and sends no older line of the outbox.
- [x] **Step 3: `tasks/test-suites.md`**, in the form of the other briefs (Goal, Builds on, What to build, Not in this step, Documents, Done when, To settle
  in the design), with the content of the spec's section 4: a project's settings name its other suites, each with its command and its limit
  of runs at once; rules R12.2-2, R8.3-1 and R8.3-2; the code `src/run/gates.blood`, `src/run/gates_there.blood`, `src/projects/settings*.blood` and the forms of the
  import; to settle: when each suite runs, and where. It warns that the brief `verify-in-a-container` changes the same files.
- [x] **Step 4: `step-7-engineering-manager.md`**: "Builds on" names `test-suites.md`, since a time limit for a suite (R12.4-1, R12.4-5) needs the suite.
- [x] **Step 5: The comment** on `Home.slots`: `/// The machine's, which all namespaces share. No container sees them.`
- [x] **Step 6: Run** `just links-check`. Expected: no problem. Fix what it names with `/reconcile-links`.
- [x] **Step 7: Commit** `Where a new connector starts, a brief for the other test suites, and who sees the slots`.

---

## After the push, before the merge

The label of task 2 was built, and then replaced on the owner's word by a job that waits for their approval. This belongs to `/audit` and not
to a task, since it needs the pull request and the owner:

1. Ask the owner to add the secret `CLAUDE_CODE_OAUTH_TOKEN`, from `claude setup-token`. Without it, the release of this branch is blocked.
2. Run `just ci-setup` before the push, since `e2e-tests` would start without an approval otherwise.
3. Ask the owner to approve `e2e-tests` on this branch's pull request, about $4 at list prices. The first run took 11 minutes, so the machine is suited.
4. When they have passed, `just merge`.
