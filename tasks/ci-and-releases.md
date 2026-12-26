# CI, a protected main, and releases

**Goal:** nothing gets into `main` without passing check and verify, and an official release is one click.

**Builds on:** nothing. Can be built while step 1 is running.

## Decided already

- Every pull request runs `check` and `verify` in CI, and both have to pass before it's merged. Same as in apuntalo.
- `main` is protected: changes only come in from branches, through pull requests.
- There is no deployment. An official release is a workflow started from `main`. It creates a tag, and GitHub shows it as
  the current release.

## What to build

- **The CI workflow:** `check` and `verify` side by side on the pull request's head commit, each with its time limit. No job
  asks a model or reads a secret. A gate that changes a file fails. `verify` needs Docker and the internet.
- **The protection of `main`**, as apuntalo's ruleset has it: only pull requests, both checks required and run on the latest
  `main`, a linear history, no force push, no deletion, and no exceptions for anyone.
- **The release workflow:** both gates once more on the commit, then the next version's tag and the release with its notes.
- **`e2e-tests` on demand** as a workflow of its own. `just e2e-tests` runs them, with Docker and the secret
  `CLAUDE_CODE_OAUTH_TOKEN`.

## What is there already

Pull request #1 (`feature/ci`) has a first version of both workflows. Its checks passed in about 40 seconds each. The
release has only been tried locally, up to the version number. Take it over or replace it.

## What to take over

apuntalo's `.github/workflows/ci.yml`, `.github/actions/setup/`, `src/tools/ci/merge.py`, and the ruleset set up by
`src/tools/ci/ci.py`. Not its own runners on EC2, unless GitHub's become too slow.

## Done when

- A pull request with a failing test can't be merged, and neither can one that is behind `main`.
- A direct push to `main` is refused, also for owners of the repository.
- A release started from `main` creates the tag and is shown as the current one. Started from another branch, it does
  nothing.

## To settle in the design

- **GitHub doesn't offer protection for a private repository on the free plan**, which `swarm-cafe` has. It needs a paid
  plan, a public repository, or a place in an organization that has one. You decide that.
- `docs/architecture/repository.md` keeps an epic's commits together with a merge commit. A linear history doesn't allow
  that. One of the two has to change before the swarm builds itself (step 6).
- How versions are counted.
