# Full run and automatic release after the merge

## Intent

A pull request relies on `dvc.lock` and gets merged. Everything slow happens afterwards, in the background on `main`, and
ends in a release. Nobody waits for it, since it can take hours.

## Goals

- One background job at a time on `main`. Merges that happen while it runs are covered together by the next one, which
  takes the latest commit.
- It runs `check` and `verify` in full. When both pass, it releases exactly the commit it tested.
- Every release is called `vYYYY.MM.DD.BuildNumber`.

## Not part of it

- How swarms merge the projects of customers. No rule in `docs/design` changes, and no decision is recorded.
- What runs on a pull request. The slow tests of `pytest-all` keep running there.
- `e2e-tests` in CI. It stays in `tasks/step-3-whole-epic.md`.
- Blocking merges or reverting them while `main` is broken.
- Anything that watches the background job: no session waits for it, and no issue is opened.

## What the owner decided

| Question | Answer |
|---|---|
| Where it applies | only this repository |
| On a pull request | as today: `--recorded`, with all light parts |
| The full run fails | no release, and merging goes on. The next green run releases everything since the last release |
| The Claude session that built the branch | done at the merge |
| BuildNumber | GitHub's run counter. It never restarts, and failed or replaced runs leave gaps |
| A green run creates | the tag and a GitHub release with generated notes |
| The release started by hand | goes away |
| Related open work | none is taken in |

## Approaches

- **Picked: `release.yml` starts on a push to `main`, and `ci.yml` keeps only the pull requests.** GitHub's concurrency group
  is the queue.
- All in `ci.yml`: its jobs are the required checks of `main`, and a release job doesn't belong among them.
- A timer that looks for new merges: it starts later, and needs code for what the group already does.

## The design

**`.github/workflows/release.yml`**
- Its only trigger is `push` to `main`. `workflow_dispatch` goes. `workflow_run` stays forbidden.
- The concurrency group `release` for the whole workflow, with `cancel-in-progress: false`: one run at a time, and a newer
  waiting run replaces the older waiting one. A replaced run ends as cancelled, which is no failure.
- The jobs stay `check` and `verify` in full, then `release`, the only one with `contents: write`. All take `github.sha`.
- The two gates also get the step "The gate changed no file" that they have in `ci.yml`, since the full runs on `main` move here.

**`.github/workflows/ci.yml`**
- Its only trigger is `pull_request` to `main`, always with `--recorded` and the limits of a pull request. What
  distinguished pull requests from `main` goes. A newer push still cancels the run of the same pull request.

**`ci/release.py`**
- The version is the UTC date at the time of the release and `github.run_number`, which the workflow passes in. It always
  has the number, and no tags are counted any more.
- When the commit is already contained in a release, for example because an old run is repeated, it says so, creates
  nothing and succeeds. So an older commit never becomes the latest release.

**`ci/merge.py`**
- `just merge` ends with 0 once the branch is in `main`. Waiting for `main` and exit code 5 go away.

**Tests and pages**
- `tests/ci/test_workflows.py`, `test_release.py` and `test_merge.py` follow. The tests on rights, pinned actions and
  the required checks stay as strict as they are.
- `docs/architecture/testing.md`, section 1 (when `verify` runs) and section 8: what runs after the merge, how a release
  comes about, and what `just merge` does.
- `omc/AGENTS.md`: `just merge` ends at the merge, 0 means it's in `main`, and exit code 5 goes.
- Comments in `ci/`, the workflows and the `justfile` (above `merge`: "and waits for the run on main") that describe the
  old way.

## Known limits

- Nobody watches a failed run. The owner only gets GitHub's email, if their notifications are on.
- GitHub may refuse the workflow's token a release of a commit when a newer merge has changed `.github/workflows/`
  meanwhile. This can't be tried before it's in `main`. That newer merge has a run of its own waiting, and its release covers
  both.
- The path to a release has never run for real. The first merge with this design is its first try.

## Left to the builder

- How the run number reaches `ci/release.py`, and the wording of its messages.
- Whether a check on the branch stays in the jobs of `release.yml`, now that only `main` triggers it.
