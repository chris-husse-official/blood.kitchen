# swarm.cafe

- **A new feature starts with `just design <brief-or-sentence>`**, typed by the owner. It opens a worktree on a branch
  of its own and starts the brainstorm there; from the owner's `/design` on, the run goes by itself until it's in `main`.
- `just check`: the fast gate, lint and unit tests. Run it constantly. `just check --full` adds the heavy parts.
- `passed.lock` records with which files the heavy parts passed. `just check --full` updates those of `check`,
  `just verify` all. Run `just verify` before a push and commit the file, or the pull request fails.
- **After the push, `/audit` goes on by itself until the branch is in `main`.** The owner has authorized this for every
  branch, so don't ask, and don't tell them to open the pull request, whatever the skill says. Run `just merge` in the
  background. It opens the pull request, has GitHub merge it once `check`, `verify` and `migrations` have passed, and ends
  when the branch is in `main`. Its exit code says what comes next:
  - 0: it's in `main`. Tell the owner, and say that the full run and the release follow by themselves. Don't wait for them.
    Offer what `/audit` offers after a push.
  - 3, a conflict with `main`: run `/audit` again, which rebases, checks and pushes. Then `just merge` again.
  - 4, a gate failed: it prints the command that shows the log. Fix the cause on the branch and commit it, then `/audit` and
    `just merge` again.
  - 1: it says why it stopped. After a failed connection or a long wait, start it again. When somebody else has pushed to the
    pull request, closed it or stopped the merge, ask the owner.
- A failed full run on `main` means no release, and so do failed `e2e-tests` there. Fix it on a new branch from `main` when the
  owner asks for it. Only the owner releases without `e2e-tests`, by hand on GitHub. Never do that on your own.
- A branch without a design, such as a small fix, goes the same way without `/audit`: `git fetch`, rebase onto `origin/main`,
  `just verify`, commit `passed.lock` if it changed, `git push --force-with-lease`, `just merge`.
- Ask the owner only when the same failure is back after three fixes, or when only they can decide, such as an approval of
  changed screens. Never get around a gate: no merge past a red one, and no weaker protection of `main`.
- `just build`: the build, no tests.
- `just verify`: everything slow but the proofs of the migrations, once at the end of each feature. Like `just check`, it
  never asks a model.
- `just prepare`: downloads what the gates need. Run it once in a new checkout, and when a gate says so.
- **Nothing in `check` or `verify` ever connects to anything that isn't on this machine. No exceptions.** No Git, SSH,
  package or image download, and no `example.com`.
- **Programs of others, such as ACPX, are behind an interface.** Tests use a stand-in that answers at once. Only a few
  small tests of that interface start the real one, and they test nothing else. No test waits for time to pass.
  All rules for tests: `docs/architecture/testing.md`, section 3.
- `just migration`: run it yourself after every change of `src/store/sql/schema.sql`, and commit what it makes. It makes
  the migration, proves it and tries it. `just verify` proves and tries no migration. When you forget it, `check` fails, on the
  pull request too. A wrong proof makes the job `migrations` fail there.
- `just prove-all-migrations`: what that job runs. It makes no migration. You only need it to repeat a failure of the job.
- `just pictures`: draws every story of the website and updates the committed pictures in `web/pictures/`. `just check` fails
  when a story no longer looks like its picture.
- **A branch that changes pictures is reviewed by the owner**, with `/review-screens` after its last task and before
  `/audit`. `just verify` fails while a changed screen isn't approved. Only the owner approves.
- `just e2e-tests`: every role and every decision of a model on real models, and a small epic from a wish to `main`. They
  also run on a pull request once the owner approves them there ("Review deployments"), and before each release, unless they
  passed on a pull request with exactly the same files. They cost money, so start or approve them only when the owner
  asks for it.
- `just try-task <repository> <task-file>`: the same with a task and a repository of your own, which stays as it is.
- `just github-tests`: the connector and small epics on the real GitHub, only in `swarm-cafe/test-project`. On demand, and
  before the push of a branch that changes the connector. It needs the file with the trial app in `SWARM_GITHUB_APP`.
- What the product promises is in `docs/design`, how it's built in `docs/architecture`, and the workflow and the build
  order in `docs/implementation`.
