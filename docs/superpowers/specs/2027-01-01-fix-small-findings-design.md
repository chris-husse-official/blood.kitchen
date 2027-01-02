# What the comparison of the docs with the code found

*Approved by the owner on 2027-01-01.*

**Goal:** what the docs say about tests, limits and connectors is true, or has a brief that makes it true.

**Comes from:** `tasks/small-findings.md`, which is only on the branch `feature/analyze-native-state-machine-structure`
(commit 041cf13). When that branch gets into `main`, that brief is done already and has to be deleted there.

## Scope

In this branch: when `e2e-tests` run, tests for constraints, the rule for unread lines of the outbox, one wrong comment, and a
brief for the other test suites.

Not in it:

- Building the other test suites. They get a brief (section 4).
- `step-7-engineering-manager.md` and `step-8-connectors.md`. Only their text changes.
- A required pass of `e2e-tests` on a pull request, a list of files that needs one, or a record of one. The owner:
  "E2E tests are optional".

No rule and no protected document changes. `schema.sql` doesn't change, so there is no migration.

## Already built on this branch

The owner asked for this before `/design`: run `e2e-tests`, and make them faster, cheaper and more correct, in at most 20 minutes.
It's committed, so the plan doesn't build it again.

- **`e2e-tests` take about 13 minutes** and about $4 at list prices for all 76 cases. They took more than an hour. The cases run
  side by side, up to 14 programs at once, and share the images of their containers. Go and Rust come from Nix when the
  machine has none. A short question without any answer is asked once more, and a wrong answer counts at once.
- **How sure a pass is:** of the last three complete runs, one was all right, and two had one case wrong. Both causes are fixed
  since then. No complete run has been made after the last fix.
- **In the product:** a container gives up a connection without an answer after 7 seconds. A comment that doesn't say what has to
  change counts as unclear. A short question to a model goes without the instructions for coding. An agent may run every
  command in its container without Claude Code's own check, which the owner decided.
- `docs/architecture/testing.md` §2, `docs/architecture/agents.md` §7 and `docs/implementation/workflow.md` say so.

## Found while it was checked

`just verify` and the reviews brought these up, and they are fixed here:

- **When the swarm itself can't do something, its agent still hears that** and ends its turn before its container is stopped
  (`src/run/agent.blood`). Before, the container could be gone before the answer arrived.
- **Tests that failed on a busy machine** wait long enough now: for news from GitHub, for an import to be ready, for each of two
  epics, and for slow builds. They test the same as before.
- **Two tests accept more than before**, because what they compare depends on the moment:
  - In the detour with three rounds of follow-ups, the product manager can read the epic's state as "in progress" or as
    "product review" (`tests/said/allowed.toml`).
  - The test that kills the swarm in the chat goes up to three ways until each point was reached, since a kill beside it can
    take a point away. It still fails when a point is never reached (`src/tests/survives_kills.blood`).
- **CI keeps what it got from Nix for each job separately**, since `e2e-tests` need Go and Rust, and the other jobs the
  browser.
- **The imports of `e2e-tests` need no name and address for Git on the machine any more.** In their first run on a CI machine all
  six failed, since it has none. They now commit as a made-up owner, like the other cases (`src/manual/importing.blood`).

## 1. When `e2e-tests` run

**On a pull request**, only when the owner approves them there.

- A new workflow has a job that waits for an approval, which GitHub shows on the pull request ("Review deployments"). After a
  new push it waits again, for the new commit, and the run of the commit before ends.
- The result shows on the pull request. It's no required check, so it never stops a merge.
- A pull request from a fork or of Dependabot never runs them and never gets the sign-in.
- `just ci-setup` creates the environment `e2e-tests` with the repository's owner as its reviewer. Without it, they would start
  with each push.

**In the release**, `release.yml` gets a job `e2e-tests` beside `check`, `verify` and `migrations`.

- It runs nothing when they have already passed in the workflow above on exactly the same files: the Git tree of that
  commit is the one of the commit to be released. All cases have to have run there.
- **When it fails, there is no release**, like with the other three. GitHub can repeat this job alone, and the release follows when
  it passes.
- **The override:** the release workflow can also be started by hand, with a checkbox "Release without e2e-tests".
  - It only works on `main` and releases the newest commit there. On any other branch it releases nothing, and never takes
    the place of a release of `main` that waits.
  - `e2e-tests` don't run then. `check`, `verify` and `migrations` run in full and have to pass.
  - The release notes say that it was released without `e2e-tests`.
  - Only the owner uses it. An agent never does on its own.

**The sign-in** is the secret `CLAUDE_CODE_OAUTH_TOKEN`, from `claude setup-token`. The repository is public, so only the two jobs
that run `e2e-tests` can read it, and the job that publishes still gets no secret. The owner adds it **before this branch is merged**.
Without it, the release of this branch is blocked.

**Tried out before the merge:** `e2e-tests` run on this branch's own pull request, which the owner approves, since it uses
their Claude plan. The first run showed that the machine is suited, that they take 11 minutes and that the sign-in works,
but all six imports failed (see above). In the second one, 75 of 76 cases were right. Only the import with Rust failed,
since the machine had none. Now it comes from Nix. The owner then decided that the merge doesn't wait for a third run: the
release runs them.

## 2. Constraints have tests

`check` (`src/tools/rules.blood`) fails when one of these in `src/store/sql/schema.sql` has no test that writes to the database
directly and is refused. The same holds for `src/store/shared/shared.sql`, the schema that all projects share. The numbers are
those of `schema.sql`.

| Constraint | How `check` finds its test |
|---|---|
| named after an assumption, 33 today | `test_<Name>_is_refused`, as now |
| any other name, 27 today | the name is a case in a test |
| a `CHECK` between columns without a name, 37 today | its text, as SQLite reports it, is in a test |

- The 27 already appear in tests. How many of the 37 don't is found out first, and those tests are written.
- 38 `CHECK`s without a name stand beside the columns of their table. One of them, on `ticket.came_from`, is about a single
  column, so it isn't among the 37.
- The failure names the constraint and its line in the schema.
- What both schemas say alike needs only one case for `check`, which can't tell which database a case writes to. The tests
  still try those in both.
- A `CHECK` on a single column, foreign keys, `NOT NULL` and plain `UNIQUE` need no test. `testing.md` §6 gets that.

## 3. Lines in the outbox that nobody reads

The code stays as it is: `moved` and `question` are still written. `connectors.md` gets this rule, and `step-8-connectors.md` has
to build it:

- A connector starts at the moment when it's connected.
- A new board first gets every epic, story and task once, as it is now, also the finished ones (R4.9-2).
- A new chat first gets the questions that are still open.
- After that, both get only what comes later. Older lines stay saved and are never sent.

## 4. A brief for the other test suites

`tasks/test-suites.md`: a project's settings name its other suites, such as end-to-end and device tests, each with its command
and its limit of runs at once.

- It makes R12.2-2, R8.3-1 and R8.3-2 true for them. Today only check and verify exist: in `src/run/gates.blood`,
  `src/run/gates_there.blood`, `src/projects/settings*.blood`, the forms of the import and the website's "Settings" (R10.12-1).
- To settle there: when each suite runs, and where.
- It warns that the brief `verify-in-a-container` changes the same files. That brief is only on the branch
  `feature/analyze-native-state-machine-structure` so far.
- `step-7-engineering-manager.md` builds on it, since a time limit for a suite (R12.4-1, R12.4-5) needs the suite.

## 5. A wrong comment

The comment on `Home.slots` in `src/sys/places.blood` says that containers see the slots. None does, and
`src/tests/crew.blood` tests that. The comments in the two files of the website that the brief names are right already.

## Documents

- `docs/architecture/testing.md`: §1 and §2, when `e2e-tests` run. §6, which constraints need a test. §8, the fourth job of
  the release and the override.
- `docs/architecture/connectors.md` §7.
- `omc/AGENTS.md`: when `e2e-tests` run, and that only the owner releases without them.
- The header of `.github/workflows/ci.yml`, which says that no job asks a model or reads a secret, and the one of `release.yml`.
- `tasks/test-suites.md`, `tasks/step-7-engineering-manager.md`, `tasks/step-8-connectors.md`.

## Decisions and the pages they change

None.

## Approaches

| Question | Chosen | Turned down |
|---|---|---|
| a required pass of `e2e-tests` | none | a committed record with hashes, for all cases or for those that a change concerns; a required job in CI |
| how a pull request starts them | a job that waits for the owner's approval, on the pull request itself | a label, which was built first and replaced on the owner's word; a button on GitHub's Actions page |
| a failure in the release | blocks it, with an override | always blocks; never blocks |
| the override | the release workflow by hand, which runs the other gates again | a job that waits for an approval: it would hold up every later release, since only one runs at a time |
| which constraints need a test | the named ones and those between columns | only the named ones; every single one |
| unread lines of the outbox | a new connector starts when it's connected | not writing them; marking them as given up at once |

## Done when

- The owner's approval starts `e2e-tests` on a pull request, and a failure there doesn't stop the merge.
- A release needs them to pass, unless the owner starts one without them.
- `check` fails when a constraint of section 2 loses its test, and a test of `check` shows that for each of the three kinds.
- The documents above say what the code does.
