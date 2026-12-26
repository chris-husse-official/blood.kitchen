# Full run and automatic release after the merge: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After each merge, one background run at a time tests `main` in full and releases it as `vYYYY.MM.DD.BuildNumber`.

**Architecture:** `release.yml` starts on a push to `main`, and its concurrency group is the queue. `ci.yml` keeps only the pull requests. `just merge` ends at the merge.

**Tech Stack:** GitHub Actions, Python (standard library only in `ci/release.py`), pytest.

**Spec:** `docs/superpowers/specs/2026-12-26-verify-after-merge-auto-release-design.md`

## Global Constraints

- The version is the UTC date at the time of the release and `github.run_number`: `v2026.12.26.43`.
- Concurrency of `release.yml`: group `release`, `cancel-in-progress: false`.
- Only the job `release` has `contents: write`. No `workflow_run`, no `workflow_dispatch`, no secrets. Every action stays pinned to
  the commit it has today.
- What runs on a pull request doesn't change. The job names `check` and `verify` in `ci.yml` stay, since `main` requires them.
- No file in `docs/design` changes, and no decision has to be applied.
- Tests run with `env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV uv run --frozen python -m pytest <files> -q`, called `PYTEST <files>`
  below.
- Comments and pages use the plain, short style of the files they are in. Commits end with the attribution trailer.

## Review Focus

- An old run is repeated after a newer release: nothing is created, and the run is green (Task 1).
- The build number is missing or no number: the script fails and creates nothing (Task 1).
- A tag that is no version is on the commit: it still gets released (Task 1).
- A push to `main` starts one full run, not one in each workflow (Task 2).
- `just merge` is started again on a branch that is merged already: it ends with 0 at once (Task 3).

---

### Task 1: The release starts after a merge and takes the run's number

Complexity: medium

**Files:**
- Modify: `ci/release.py`, `.github/workflows/release.yml`
- Test: `tests/ci/test_release.py`, `tests/ci/test_workflows.py`

**Interfaces:**
- Produces: `version(day: date, number: int) -> str`; `release(day: date, number: int, call: Call) -> str`, which raises
  `AlreadyReleased`; `main(arguments: Sequence[str] | None = None) -> int`; the command `python -m ci.release <run number>`.
- `next_version` goes. Nothing outside the tests uses it.

- [x] **Step 1: Rewrite `tests/ci/test_release.py`**

The stand-in `Commands(tags)` answers `git rev-parse HEAD`, `git tag --contains HEAD` (with `tags`) and `gh release create`, and
raises `AssertionError` for anything else. Tests:

```python
def test_the_version_is_the_day_and_the_number_of_the_run():
    assert version(date(2026, 12, 26), 43) == "v2026.12.26.43"
    assert version(date(2027, 1, 5), 1) == "v2027.01.05.1"

def test_the_tested_commit_is_released_as_the_latest_with_notes():
    commands = Commands([])
    assert release(DAY, 43, commands) == "v2026.12.26.43"
    created = ["gh", "release", "create", "v2026.12.26.43", "--target", "abc123", "--title", "swarm.cafe v2026.12.26.43"]
    assert commands.ran[-1] == [*created, "--generate-notes", "--latest"]

def test_a_commit_that_a_release_contains_isnt_released_again():
    commands = Commands(["v2026.12.26.41"])
    with pytest.raises(AlreadyReleased, match="v2026.12.26.41"):
        release(DAY, 43, commands)
    assert not any(command[0] == "gh" for command in commands.ran)

def test_a_tag_that_is_no_version_doesnt_count_as_released():
    assert release(DAY, 43, Commands(["something", "v2026.12.26.1-test"])) == "v2026.12.26.43"
```

Two more, with `ci.release.call` replaced by the stand-in through `monkeypatch`:
- `test_repeating_an_old_run_succeeds_and_says_why`: `main(["43"]) == 0` with the tag `v2026.12.26.41`, the tag is in the output, and
  no `gh` command ran.
- `test_without_a_number_nothing_is_released`: `main([])` and `main(["x"])` raise `SystemExit` with a code other than 0, and no
  command ran.

- [x] **Step 2: Change the release tests in `tests/ci/test_workflows.py`**

- Replace `test_a_release_is_started_by_hand_with_nothing_to_choose` by
  `test_every_merge_starts_a_release_and_only_the_newest_waits`: `on == {"push": {"branches": ["main"]}}` and
  `concurrency == {"group": "release", "cancel-in-progress": False}`.
- Delete `test_a_release_does_nothing_outside_main`: only `main` starts it now. Its assertion on the three jobs moves to
  `test_a_release_runs_both_gates_in_full_first`, together with `"if" not in job` for every job, `"continue-on-error"` in none of
  the gates' steps, and the step's limit being below the job's.
- In `test_only_the_job_that_releases_may_write_and_it_takes_the_tested_commit` the command is
  `uv run --no-project --python 3.14 python -m ci.release ${{ github.run_number }}`.
- `test_a_gate_that_changes_a_file_fails` goes through the jobs of `ci` and the jobs `check` and `verify` of `release`.

- [x] **Step 3: See them fail**

Run: `PYTEST tests/ci/test_release.py tests/ci/test_workflows.py`. Expected: an import error for `version`, and failures of the
changed workflow tests.

- [x] **Step 4: Change `ci/release.py`**

`VERSION` becomes `v\d{4}\.\d{2}\.\d{2}\.\d+`. `release` asks `git tag --contains HEAD`, so a later release that contains the commit
counts too. `main` reads the number with `argparse` (`type=int`), prints the version, and on `AlreadyReleased` prints the
reason and returns 0.

- [x] **Step 5: Change `.github/workflows/release.yml`**

The trigger, the command with `${{ github.run_number }}`, and no `if` on the jobs. Both gates get the step
"The gate changed no file" from `ci.yml`, with its comments, right after the gate. The comment at the top says: it
starts after every merge into `main`, one run at a time, only the newest waits and covers all merges before it, and a green run
releases exactly the commit it tested. The comment on `fetch-depth: 0` in the job `release` says that the tags show whether the
commit is released already.

- [x] **Step 6: See them pass, and commit**

Run: `PYTEST tests/ci/test_release.py tests/ci/test_workflows.py`. Expected: all pass.
Commit the four files: `ci: release main after every merge that passes in full`.

### Task 2: CI only runs on pull requests

Complexity: simple

**Files:**
- Modify: `.github/workflows/ci.yml`
- Test: `tests/ci/test_workflows.py`

- [x] **Step 1: Change the tests**

- `test_ci_runs_for_pull_requests_and_main` becomes `test_ci_runs_only_for_pull_requests`:
  `on == {"pull_request": {"branches": ["main"]}}`.
- `test_only_a_newer_push_to_a_pull_request_cancels_a_run`: `{"group": "ci-${{ github.ref }}", "cancel-in-progress": True}`.
- `test_the_jobs_are_the_two_gates_with_their_limits`: the step `just <gate> --recorded` with the limit `short` (10 and 30), below
  the job's own limit. The assertions on names, `if`, `needs` and `continue-on-error` stay.
- `test_the_commit_that_was_pushed_is_tested_not_githubs_own_merge`: `ref` is `${{ github.event.pull_request.head.sha }}`.
- `test_verify_checks_the_design_except_on_main` becomes `test_verify_checks_the_design`: the step has no `if`.
- New, `test_only_the_release_runs_on_main`: of all files in `workflows/`, only `release` has `push` in `on`.

- [x] **Step 2: See them fail**

Run: `PYTEST tests/ci/test_workflows.py`. Expected: these six fail.

- [x] **Step 3: Change `.github/workflows/ci.yml`**

As the tests say. The jobs' limits become 20 minutes for `check` and 40 for `verify`. `CHECK_MINUTES` and the step
"The gate changed no file" stay as they are. The comments no longer speak of runs on `main`: the one at the top says that
`release.yml` runs everything in full after the merge.

- [x] **Step 4: See them pass, and commit**

Run: `PYTEST tests/ci`. Expected: all pass. Commit both files: `ci: run ci.yml only on pull requests`.

### Task 3: `just merge` ends at the merge, and the pages say so

Complexity: medium

**Files:**
- Modify: `ci/merge.py`, `justfile` (the comment above `merge`), `omc/AGENTS.md`, `docs/architecture/testing.md` (sections 1 and 8)
- Test: `tests/ci/test_merge.py`

**Interfaces:**
- Produces: `merge(call, say, sleep) -> int` returns `MERGED` (0), `CONFLICT` (3) or `FAILED` (4). `BROKEN_MAIN` and `_wait_for_main`
  go.

- [x] **Step 1: Change `tests/ci/test_merge.py`**

- The stand-in `GitHub` loses `main`, `GREEN` and the case `gh run list`, so asking for a run on `main` raises `AssertionError`.
- `test_it_opens_the_pull_request_and_merges_when_the_gates_have_passed` also asserts `said[-1] == f"Merged: {URL}"`.
- `test_a_branch_that_is_merged_already_only_waits_for_main` becomes `test_a_branch_that_is_merged_already_is_done`, and also asserts
  `github.slept == 0` and `github.stopped == 0`.
- `test_a_failure_on_main_after_the_merge_is_told` goes.
- `test_each_end_has_a_code_of_its_own`: `len({MERGED, CONFLICT, FAILED, 1, 2}) == 5`.

- [x] **Step 2: See them fail**

Run: `PYTEST tests/ci/test_merge.py`. Expected: failures with `AssertionError` for `gh run list`.

- [x] **Step 3: Change `ci/merge.py`**

`_wait_for_the_merge` and `_Waiting.decide` return the exit code instead of the commit, and GitHub is told to stop merging for every
code but `MERGED`. `mergeCommit` leaves `FIELDS` and the stand-in's pull requests. The docstring at the top says that it waits until the
branch is in `main`, and that the full run and the release follow by themselves.

- [x] **Step 4: See them pass**

Run: `PYTEST tests/ci`. Expected: all pass.

- [x] **Step 5: Change the pages and the comment**

- `justfile`: `# Brings the pushed branch into main: opens the pull request, and has GitHub merge it when CI has passed`
- `omc/AGENTS.md`: `just merge` opens the pull request and has GitHub merge it once `check` and `verify` have passed. It still runs in the
  background, but no longer "over an hour" and no longer waits for `main`. Code 0: it's in `main`; tell the owner, say that the
  full run and the release follow by themselves, don't wait for them, and offer what `/audit` offers after a push. Code 5 goes.
  One new line: a failed full run means no release, and is fixed on a new branch from `main` when the owner asks for it.
- `testing.md`, section 1: `verify` also runs after each merge in swarm.cafe's own repository.
- `testing.md`, section 8:
  - After the merge, `release.yml` runs everything in full on `main`, whatever `dvc.lock` says, one run at a time. Of the waiting ones only
    the newest stays, and it covers all merges before it.
  - When both gates pass, the tested commit gets a tag and a GitHub release, `vYYYY.MM.DD.BuildNumber`: the UTC date and the number of
    the run. Failed and replaced runs leave gaps.
  - When one fails, there is no release, merging goes on, and the next green run releases everything since the last release.
  - Repeating an old run whose commit is in a release creates nothing. Don't repeat one while another is waiting, since it takes
    the waiting one's place.
  - `just merge` ends when the branch is in `main`.
  - The sentence that a made-up record, or two changes that don't fit together, are only found in `main` stays.

- [x] **Step 6: Look for what still tells the old way**

Run: `grep -rnE 'BROKEN_MAIN|next_version|started by hand|waits for the (full )?run' ci .github tests/ci justfile omc/AGENTS.md docs/architecture`
Expected: no line about the release or `just merge`. Also read the comments on `main` in `ci/setup.py`, `checks/run.py` and
`checks/records.py`, and correct one only when it's wrong now.

- [x] **Step 7: Commit**

The changed files by name: `ci: just merge ends at the merge`.
