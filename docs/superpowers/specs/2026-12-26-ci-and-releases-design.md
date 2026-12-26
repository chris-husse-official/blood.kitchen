# CI, a protected main, and releases: design

Brief: `tasks/ci-and-releases.md`. Approved by the owner in the brainstorm on 2026-12-26.

> **Changed by the owner on 2026-12-26, after the first run on GitHub.** `check` ran out of its 5 minutes and `verify` out of
> its 30. The section "Heavy parts and dvc.lock" replaces everything below about limits, skip records and their cache.

> **Changed by the owner again on 2026-12-26, after the merge of #4.** This replaces everything below that says otherwise:
>
> - There is no merge queue. A pull request is merged with GitHub's normal merge button, as a merge commit, once both gates
>   have passed. It may be behind `main`. The merge commit fits section 8 of `docs/architecture/repository.md`.
> - Pull requests still rely on `dvc.lock`. Everything runs in full on `main` after the merge, so what only that run finds is
>   already in `main`. The first one took 8 and 21 minutes, against limits of 20 and 60.
> - `just ci-setup` also protects the tags of releases and turns on the security settings (`ci/setup.py` lists them).
>   Actions are pinned to commits, and Dependabot proposes newer ones once a month.

## Intent

Nothing gets into `main` without passing `check` and `verify`, and an official release is one click.

## Scope

**In:** the CI workflow, the protection of `main`, the release workflow, and their tests.

**Out:**

- The `e2e-tests` workflow. It was left to step 2, which has since built `just e2e-tests` without it. So this branch adds
  it to `tasks/step-3-whole-epic.md`.
- Everything of step 6, including its brief and `docs/architecture/repository.md`. Section 8 of that page keeps an epic's
  commits together with a merge commit, which a linear `main` doesn't allow. That conflict stays open for step 6.
- Deployment, and runners of our own. In a public repository, a stranger's pull request could run code on them.

## What the owner decided

| Question | Decision |
| --- | --- |
| Protection of `main` | The repository is public, so rulesets and the merge queue are available for free |
| How a change gets into `main` | GitHub's merge queue |
| Trial on GitHub's runners before the design | No |
| How the gates run | One standard runner per gate, with skip records kept between runs |
| Limits in CI | `check` 5 minutes, `verify` 30 (R12.4-2) |
| Versions | By date |
| `e2e-tests` workflow | Left to step 2. Moved to step 3 in the rebase, since step 2 was merged without it |
| Related open work | None |

No rule and no protected document changes.

## Approaches

- **The merge.** Considered: a `just merge` that moves `main` to the tested commit, GitHub's squash button, the merge
  queue, and merge commits. Picked: the queue. It tests each change on the latest `main` by itself, at the price of
  running the gates twice per change.
- **The gates.** Considered: splitting each gate across several runners, one runner per gate with skip records, larger paid
  runners, and an own runner. Picked: one runner with skip records. It has two simple jobs and is quick while nothing
  changes that the parts with a record read. The price is that such a change runs those parts in full on
  the few cores of a standard runner.

## CI workflow

`.github/workflows/ci.yml` and `.github/actions/setup/`, taken over from `origin/feature/ci` (pull request #1, closed
without a merge) and adapted. That branch is older than step 1, so its workflows have never run the gates as they are now.

- **When it runs:** on pull requests to `main`, in the merge queue (`merge_group`), and on every push to `main`.
- **Jobs:** `check` and `verify`, side by side, on `ubuntu-24.04` (4 cores, 16 GB). Their names are the same for every
  trigger, because the ruleset requires them by name.
- **What is tested:** on a pull request its head commit, in the queue the queue's commit, on `main` the pushed commit.
- **Limits:** 5 minutes for the step that runs `just check`, 30 for `just verify`. The job's own limit is higher, so that
  setting up the tools doesn't count.
- **Cores:** a gate gets 3 of the 4. `just omc gate run` leaves core 0 free on every machine (`gate_cores` in
  `omc/tools/done.py`).
- `verify` also runs `just design-integrity-check` on pull requests and in the queue. It compares with `origin/main`, so
  the checkout fetches the whole history. On `main` there is nothing to compare.
- A gate that changes a file fails, except for `dvc.lock`: a full run brings it up to date, and after a rebase onto a newer
  `main` it can be outdated. The logs in `.cache/omc/` are uploaded, also after a failure.
- **Safety:** read-only permissions, no secrets, no model, and no credentials left behind by the checkout.
- **Tools:** the setup action installs `just`, `uv`, Dart for the links check, and Java 21 for TLC. The gates download the
  rest themselves on a fresh runner, so they need the network there: Python 3.14 where the runner has none, the Python
  packages, the Dart packages of the links check, pyright, which its Python package installs with npm, and TLC's jar,
  which `checks/tlc.py` gets from GitHub into `.cache/checks/` and verifies by its checksum.
- **Docker:** since step 2, `verify` also builds an image and runs real containers. GitHub's `ubuntu-24.04` image has
  Docker, so the setup action installs nothing for it. That part has no skip record and runs every time.
- A newer push cancels the older run of the same pull request. Runs in the queue and on `main` are never cancelled.

### Skip records

- `.cache/checks/stamps` is restored before a gate and saved after it, also when the gate failed or ran out of time. Parts
  that passed are then skipped in a rerun.
- Only parts that name what they read keep a record (`checks/run.py`): the searches of the models, the comparisons of the
  code with the model, the replay and the crashes. The tests, `pyright`, `ruff` and the links check run every time.
- A record holds for the contents of what its part reads and for the checkout's path, which is part of the hash
  (`checks/stamp.py`). GitHub's runners check a repository out at the same path every time, so the records carry over.
- Each gate has its own cache. The key contains a hash of the setup action and of `.python-version`, so changing
  a tool's version there runs everything again.
- GitHub lets a run in the queue restore only what was saved on `main` (or in the same queue branch), never what a pull
  request saved. So a pull request can't fake a skip there, and the run on `main` after a merge is what keeps the records
  fresh.
- A change to what such a part reads (the code in `src`, `checks/`, the models in `docs/implementation`, the part's
  own tests and their support code, `uv.lock`) therefore runs it in full on the pull request and again in the
  queue. If `check` can't do that in 5 minutes, such a change can't be merged. See "Risks".

## Heavy parts and dvc.lock

**Measured on GitHub, with 3 cores and nothing recorded:** `check` was stopped after `pytest` 91 s, `crashes` 16 s, `models`
126 s and 60 s of `finishes`, with five parts still waiting. `verify` was stopped with the larger comparison at 88% after
930 s. A complete `check` takes 157 s on the owner's machine.

**What the owner decided:** `check` is a light gate that runs whenever you like. A pull request relies on DVC to show that
the heavy parts passed on a developer's machine. The full run happens at the merge, with larger limits. `check` gets 10
minutes locally, because a busy machine can take long.

- **Heavy parts** are those in `checks/run.py` that name what they read: `models`, `finishes`, `broken`, `compare`,
  `compare-larger`, `compare-tests`, `replay`, `replay-tests` and `crashes`, with the variants of `verify`.
- **Modes:** `just check` runs the light parts and names the outdated heavy ones. `just check --full` and `just verify --full`
  run everything. `just verify` skips the heavy parts that are current. `--recorded` runs the light parts, with Docker in
  `verify`, and fails when a heavy part is outdated.
- **Records** (`checks/records.py`): a part that passed is recorded in `dvc.lock`, which is committed. `dvc.yaml` is
  generated from the parts and ignored by Git, because DVC takes no globs. The names of the files are part of a stage's
  command, which DVC never runs, because DVC doesn't notice a removed file. `crashes-all` and `compare-tests-all` also record the smaller part.
- **In CI:** pull requests use `--recorded`, with 10 and 30 minutes. The queue, `main` and releases use `--full`, with 20 and
  60. The queue waits 90 minutes for a result. No results of the gates are kept between
  runs.
- **What it doesn't prove:** `dvc.lock` can be edited by hand. The full run in the queue finds that before `main` changes.
- **The limits** are above the general 5 minutes of R12.4-2. R12.4-7 lets the owner loosen a project's limit, so no rule
  changes.
- **The price:** a merge takes as long as the full `verify`, estimated at 35 to 40 minutes, one change at a time. After
  another change got into `main`, a branch that is rebased onto it may have to run its heavy parts again.

## Protection of main

`just ci-setup` sets everything below through `gh`, and can be repeated: it creates or updates, and says what it changed. It
needs an administrator's sign-in, so the owner runs it. It is modelled on `setup_ruleset` in apuntalo's
`src/tools/ci/ci.py`.

- **The ruleset** on `main`, active, with nobody who may bypass it:
  - changes only through pull requests, with no approval required
  - `check` and `verify` required, as reported by GitHub Actions. The branch itself needn't be up to date, because the
    queue tests on the latest `main`
  - a linear history, no force push, no deletion
  - the merge queue: rebase, one pull request built and merged at a time, no waiting for others, every entry has to pass,
    and 60 minutes until a missing result counts as failed
- **Repository settings:** no merge commits, rebase merges allowed for the queue, merged branches are deleted, secret
  scanning and its push protection are on.

"One that is behind `main` can't be merged" in the brief becomes: it can be queued, but lands only after passing on top of
the latest `main`.

## Release workflow

`.github/workflows/release.yml`, started by hand, with nothing to choose.

- Started from any branch but `main`, it does nothing.
- `check` and `verify` run in full on the commit, without skip records, with the same limits as in CI. Each has a job of
  its own, as in CI: in one job, `verify` would skip what `check` has just recorded.
- Then exactly that commit gets the tag and a GitHub release, marked as the latest, with notes generated by GitHub. This
  also holds if `main` has moved in the meantime.
- **Version:** the date in UTC, `v2026.12.26`. Further releases that day are `v2026.12.26.2`, `.3`, and so on.
- A commit that already has a release tag is refused, with a message naming the tag.
- One release runs at a time. Only the job that creates the tag may write to the repository.
- `pyproject.toml` stays at `0.0.0`: the version exists only as the tag and the release.

The version is worked out in Python, replacing `.github/release.sh`, so that it can be tested without GitHub.

## Tests

All of them run in `check` and need no network:

- **Version:** the first of a day, the second, the tenth after the ninth, a new day, and a commit already released.
- **Ruleset:** its content, and that the setup creates it when missing and updates it when there, against a stand-in for
  `gh`.
- **Workflows:** the triggers, the job names the ruleset requires, the limits, no secrets, the permissions, skip records
  absent from the release, and the release only from `main`.

The workflow tests read the YAML with PyYAML, which the project has as a dependency since step 2.

Two tests from step 2 looked for the message about who holds a gate's slot as soon as the wait began, although it comes just
after. `check` failed on that once after the rebase, so both now wait for the message (`tests/runner/test_gates.py`,
`tests/docker/test_slots.py`).

## Documentation

- `docs/architecture/testing.md` says how the gates run in CI, and what `dvc.lock` is for. `overview.md`, `workflow.md` and
  `data.md` beside it say which checks only run in `check --full` and `verify`.
- `docs/implementation/build-order.md` no longer lists this brief. Its two rows for step 4 are numbered `4` again: `main` had
  named them "4, first part" and "4, second part", which `checks/rules.py` can't read, so `check` failed.
- `omc/AGENTS.md` tells agents to commit `dvc.lock`, and `omc/config.yaml` lists it under `baselines`, so that the pipeline
  commits it after `verify`.

## Going live

After the push, in this order:

1. The branch's pull request runs CI for the first time, without any records. If a gate misses its limit, the owner gets
   the measured times and decides before anything else happens.
2. The owner merges it with GitHub's rebase button, then runs `just ci-setup`.
3. The protection is proved on GitHub: a pull request with a failing test isn't merged, one behind `main` lands only after
   passing on the latest `main`, and a direct push by an owner is refused.
4. The first release is started from `main`, and once from another branch, where it does nothing.

Steps 2 to 4 change the public repository, so they happen on the owner's word.

## Risks

- **Speed is unmeasured.** The gates were laid out for 12 cores and get 3. `checks/run.py` plans with those it gets, so
  the big parts run one after another. `compare`, `crashes-all` and
  the first run without records are the likeliest to be slow. If `check` misses its limit, the ways out are splitting it
  across several runners, making the slow part faster, or a longer limit, which needs the owner (R12.4-7).
- **The release never has records**, so it always runs both gates in full. It is the first to miss a limit, and it can
  miss one while CI still passes.
- **Memory is unmeasured too.** Every search of a model starts a Java process that may take up to 4 GB (`checks/tlc.py`),
  and the gates start several side by side. The runner has 16 GB.
- **The merge queue is untested here** until step 3 of going live. The owner declined a trial. If it misbehaves, the ruleset
  can be switched off by an administrator.

## Left to the builder

- Where the Python for the setup and the version lives, and how it's split. In `src` or `checks/`, every change to it would
  also run the comparisons and the crashes again, because they read all of both.
- How `checks/run.py` deals with 3 cores where it plans for 12: as it is, or with fewer parts side by side. Every part has
  to run either way. Lowering `CORES` alone isn't enough: `run` refuses a part that needs more than `CORES`, some need 6 or
  8, and `tests/checks/test_run.py` expects 12. Settled: `run` plans with the cores there are, and a part that wants more
  runs alone.
- The exact cache keys, and the job limits around the gates' own.
