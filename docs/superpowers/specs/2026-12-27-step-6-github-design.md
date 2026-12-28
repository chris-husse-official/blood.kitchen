# Step 6: projects on GitHub

Brief: `tasks/step-6-github.md`. One branch builds all of it, with Git LFS last.

## 1. Intent

The swarm merges finished epics into a real `main` on GitHub, by itself. After this step it can work on this repository.

**Goals**

- A project can be an address on GitHub. Its epics are pull requests that are tested, reviewed and merged there.
- What passed on your machine passes again in the project's CI before it's merged.
- Colleagues approve, ask for changes and ask questions on GitHub, without knowing the swarm.
- A crash or an outage never merges twice, never opens a second pull request and never costs an epic its progress.

**Not in this step:** GitLab, other connectors, proposals for a faster CI (step 7), approving pictures (step 5b).

**It would be a failure if** a stranger's comment could reach an agent, if an outage counted as a failed try, or if a
setting about approvals did nothing without saying so.

## 2. Decisions taken in the brainstorm

In the log:

| Decision | What holds | Reaches |
|---|---|---|
| 29 | Epics get into `main` by a rebase on the remote repository. Merge commits are a setting. | R7.4-1 |
| 30 | Check and verify pass on your machine before the push, then in the project's CI too. Turning off the local verify is opt-in. | T8.5, R8.5-1, R7.3-1 |
| 31 | Only comments and reviews of people who may write to the repository count. | R7.4-7 |
| 32 | The dev lead answers questions on a merge request. A question alone doesn't hold up the merge. | R5.1-5, R7.4-7 |
| 33 | As many approvals as GitHub requires. | R7.4-4 |
| 34 | With the local verify off, a Require CI task runs in the project's CI through a draft merge request. | R6.5-2 |
| 35 | An epic is always one commit in `main`. Replaces the second sentence of R7.4-2. | R7.4-2, R7.4-3 |
| 36 | Somebody else's commits on a swarm branch block the epic, and you're pinged in the chat. You can have the swarm import them. | R9.1-7 |
| 37 | A repository that doesn't require up-to-date branches is accepted, and `check` recommends the setting. If `main` moves in the very moment of a merge, you're told. Confirmed by the owner. | R7.4-2 |
| 38 | You can also have somebody else's commits dropped from a swarm branch, but only those you were told about. Ruled by the run. | R9.1-7 |
| 39 | Overruled by 40. | R7.4-3 |
| 40 | There are no special files: when both an epic and a newer `main` changed a file, that's a conflict like any other. | R7.4-3 |

Chosen by the owner, without a rule: a GitHub App and your own account as two ways to sign in, one branch for the whole
step, a ready-made Python library, and `swarm-cafe/test-project` as the test repository.

What follows is marked **(call)** where the session chose it and the owner approved it with the design or can still object.

## Decisions and the pages they change

| Decision | Pages and rules | What it means for the code |
|---|---|---|
| `decision 29`: Epics get into `main` by a rebase, without a merge commit | R7.4-1 | section 6: GitHub merges the pull request by rebase, and the setting `merge` has `rebase` as its default and `commit` beside it |
| `decision 30`: The whole suite passes on your machine before the push, and then in the project's CI too | T8.5, R8.5-1, R7.3-1 | sections 6 and 7: check and verify on your machine before the push, then the project's CI. `where: project` for the gate `verify` leaves only check on your machine |
| `decision 31`: Only comments of people who may write to the repository count on a merge request | R7.4-7 | section 8: GitHub is asked whether each author may write, and everybody else is skipped before anything is saved |
| `decision 32`: The dev lead answers questions on a merge request | R5.1-5, R7.4-7 | section 8: a question wakes the dev lead, and its answer goes under the comment. It doesn't hold up the merge |
| `decision 33`: Approvals on the merge request: as many as GitHub requires | R7.4-4 | section 8: `approval: merge_request` waits until GitHub's `reviewDecision` is `APPROVED` |
| `decision 34`: With verify on your machine turned off, a Require CI task runs in the project's CI too | R6.5-2 | section 7, "Require CI tasks": a branch of its own with a draft pull request, closed and deleted after CI |
| `decision 35`: An epic is always one commit in `main` | R7.4-2, R7.4-3 | section 6, step 1 and "After a conflict": the epic becomes one commit on the latest `main`, also for projects in a folder |
| `decision 36`: Somebody else's commits on a swarm branch block the epic, and you decide | R9.1-7 | section 9, "Commits on the branch": the epic is blocked, you're pinged, and an import sends it through the review chain and CI again |
| `decision 37`: A repository that does not require up-to-date branches is accepted | R7.4-2 | section 6, step 7 and "The remaining gap": `main` is compared before and after each merge, and a difference is told. Section 13: the exception to `MergedOnLatestMain`, in the model and in the database |
| `decision 38`: You can also have somebody else's commits dropped from a swarm branch | R9.1-7 | section 9, "Drop": the swarm's last commit goes back on the branch, only over the commits you were told about, and the epic goes on in CI |
| `decision 39`: Two versions of a file that the suite writes are no conflict | R7.4-3 | overruled by decision 40, and taken out again |
| `decision 40`: There are no special files: a conflict is a conflict | R7.4-3 | section 11: no setting names files that the suite writes, and a merge treats every file in Git the same |

## 3. Approaches

**The connection to GitHub**

- A small connector that talks to GitHub's web interface directly: no large dependency, but a dozen requests to write.
- Everything through the `gh` tool: `gh` for everybody, no sign-in as an app, errors as text.
- **A ready-made library (picked by the owner).** (call) It's PyGithub 2.11: 11 packages, stable, and it did everything in the
  trials. `githubkit` 0.18 is larger and still changing.

**The way into `main`**

- The swarm pushes its own merge commit: refused where `main` only takes pull requests.
- GitHub's merge queue: not available everywhere, and it does what the swarm's own queue does.
- **GitHub merges the pull request by rebase (picked by the owner).**

## 4. What the trials showed

On `swarm-cafe/test-project`, with a ruleset like this repository's:

| Tried | Result |
|---|---|
| Rebase merge | `main` gets the tested files in a commit with a new ID, without a merge commit |
| Two merges at once, "up to date" required | one goes in, the other gets HTTP 405 "Base branch was modified" |
| A pull request behind `main` | 405 with "up to date" required, merged without it |
| The same merge again | answers `merged: true` with the same commit |
| A branch with `main` merged in after a conflict | `rebaseable: false`, 405 "This branch can't be rebased" |
| Review of your own pull request | approving and requesting changes give 422, a comment works |
| App from a manifest | created and installed in the browser. Its key arrives in one request |
| App token limited to one repository | lasts an hour. Refused with 403 elsewhere |
| App pushes over HTTPS through a credential helper, with global and system Git settings off | works, Git LFS included |
| `reviewDecision` (GraphQL) | `null` when none is required, then `REVIEW_REQUIRED`, `CHANGES_REQUESTED`, `APPROVED` |
| `author_association` | says `CONTRIBUTOR` for an administrator, so it can't be used. The permission of a collaborator can |
| Repeated question with an `ETag`, nothing new | 304, doesn't count against the limit of 5,000 an hour |

Not covered: signing in with your own account through the product, the limits of company accounts, a missing or very slow
CI, and re-running a failed job.

## 5. Signing in

`swarmcafe login github` offers two ways, the app first:

- **App.** A page on `localhost`, on a free port, sends you to GitHub to sign in first and only then shows the button.
  Otherwise GitHub loses the manifest during its own sign-in. You confirm the app and choose its repositories.
  - Over SSH, the command prints the `ssh -L` line to run on your computer.
  - The app belongs to the owner of the project's repository. (call) Its name is `swarm-cafe-` and something unique, since names
    are unique on all of GitHub.
  - Rights: write for contents, pull requests, workflows and actions (to run a failed job again). Read for checks, statuses,
    metadata and administration. (call) The last one is needed to see what an older branch protection requires. Rulesets and
    older branch protection both work.
  - If the app isn't installed for the project's repository, `login` and `check` say so with the link.
- **Your own account.** The token comes from `gh auth token` each time, and isn't saved. If `gh` isn't signed in, `login` runs
  its sign-in for you (R1.1-1). Without `gh`, it says how to install it. You can't approve these pull requests on GitHub yourself, and `login` says that too. If the account may not read the
  protection of `main`, `check` says that it can't tell what is required.

The app's key is kept with the other sign-ins (`home.py`). A token is requested for the project's repository only, and renewed
before it ends. Git gets it through a credential helper in its environment, never in an address, a log or a command line.
Only the connector and the worktree manager use it. No container gets it.

(call) The `project` setting is the HTTPS or SSH address. The swarm's own pushes and fetches on GitHub go over HTTPS with this
sign-in either way.

The swarm's own comments are recognized by the ID that was saved when they were written, not by their author.

## 6. An epic's way into `main`

1. It's the epic's turn. The latest `main` is fetched, the epic is rebased on it and becomes **one commit**. Its message has the
   epic's title and lists the tasks. The commits before that are kept beside the branches until the epic is over.
2. Check and verify pass on your machine on exactly this commit. With `where: project` only check does.
3. The branch is pushed (`--force-with-lease`), and the pull request is opened or updated.
4. The project's CI runs. **Which checks count (call):** those that GitHub requires for `main`. If it requires none, all that
   appear count, and CI is complete when there is at least one and none has been open or new for a minute. If none appears
   within 10 minutes, the pass on your machine is enough, and the epic says so.
5. **Red:** the CI agent gets the log of the failed job. It fixes it, runs the job again when it wasn't the epic's fault, or
   reports a real problem, as today. A fix goes into the epic's one commit (decision 35), and step 2 starts again.
   With `where: project`, the CI agent runs the failed tests on your machine first, and the push triggers the whole verify.
6. **Green:** the epic goes to Release. If approvals are needed, it waits for them and lets the next epic through.
7. Right before the merge, the swarm compares `main` with the one that was tested. If it has moved, the epic goes back to CI.
   Otherwise GitHub merges it, with the tested commit given as the expected one.
8. The epic's branch is deleted on GitHub and here.

- **The merge method.** The setting `merge: rebase` is the default, `merge: commit` the other. (call) If a repository allows only
  squash merging, `rebase` uses that, since one commit gives the same result. `check` refuses a method that the repository
  doesn't allow.
- **After a conflict** with `main`, a coder solves it as today, with `main` merged into the task's branch. Step 1 then makes one
  commit with the solved content on the latest `main`, so the conflict doesn't come back.
- **The remaining gap (decision 37).** If GitHub doesn't require branches to be up to date, `main` can move between the comparison and the
  merge, and the epic is merged all the same. `check` recommends that setting and doesn't insist. After each merge the swarm compares the content of `main` with what was tested, and
  tells you if they differ.
- **Projects in a folder** get one commit too, and `main` moves to it without a merge commit unless `merge: commit` is set.

## 7. The project's CI

- **No required checks (call):** `check` recommends requiring some, and says that otherwise your machine may be all that tests.
  `where: project` is refused then, since nothing would guarantee that verify ran at all.
- **Time (call):** when CI has taken longer than 30 minutes, you're told once and the epic goes on waiting. It's no red result: the
  project's CI has limits of its own.
- Waiting for the project's CI needs no slot on your machine. The epic keeps its turn.
- **Require CI tasks:** on your machine as today. With `where: project`, the task's commit is pushed to a branch of its own with a draft
  pull request against `main`, whose title says that it isn't for merging. The latest `main` is brought in for this first, only on that
  branch: the task's own commit stays as it is, and the result counts for it.
  (call) If that has conflicts, or no check starts within 10 minutes, this task runs on your machine and says so. After CI, or when the task is cancelled, the draft is closed and
  the branch deleted. It's no epic's merge request, and comments there don't count.

## 8. Approvals, requested changes and questions

- `approval: merge_request` waits until GitHub's `reviewDecision` is `APPROVED`. If GitHub requires none, `check` refuses the setting
  and says how to require them.
- (call) If GitHub requires approvals although the setting is `none`, the swarm waits for them all the same, as with `merge_request`, and
  `check` says so. With `owner`, `check` refuses that combination, so an epic never needs two kinds of approval. If the requirement is
  added later, epics that are already there wait for GitHub's, and only for those: also the ones that waited for yours.
- When an approval stops counting stays as in `docs/implementation/workflow.md` ("Epic: blocked"): after In Progress, and after a fix by the CI agent, but not after a rebase
  alone. (call) GitHub may still count it then. So the swarm withdraws it there with a reason and asks the same people for a new
  review. If it may not withdraw it, it says so in a comment and counts only later approvals. If GitHub itself withdraws
  approvals after every push, they are needed again after a rebase too, and `check` points that out.
- A review that requests changes is a requested change without asking a model. With an ordinary comment, a model decides as today
  whether it asks for a change. New is that it also decides whether the comment asks a question.
- (call) What the review and its comments on lines say becomes the finding. If it says nothing at all, the swarm asks there what should
  change, and the epic waits until that is answered or the review is withdrawn. Meanwhile it gives up its turn, so it holds up no other epic.
- (call) After the fix, the swarm asks that person for a new review. If GitHub doesn't require it, the epic is merged without waiting for it.
- A question wakes the dev lead, who gets the comment, the lines it's about and the epic. Its answer goes under the comment.
- Whether somebody may write is asked of GitHub for each author of something new. Other people and bots are skipped before
  anything is saved for an agent or a model.

## 9. When somebody interferes

Nobody is supposed to change a swarm branch by hand, since that work is outside of the specification and the tests.

- **Commits on the branch.** The epic is blocked, and you're pinged in the chat with who pushed what. Nothing is merged or overwritten
  meanwhile, and the next epic gets its turn. You can choose:
  - **Import:** the commits become part of the epic, which goes through the entire review chain and CI again.
    (call) Changes to protected files are left out, since only the product manager makes those (R9.2-2). It's shown them in its review and
    makes the ones that fit the epic itself. You're told which files these are.
  - **Drop** (decision 38): the swarm puts its own commit back on the branch, and the epic goes on in CI. Only the commits you were told
    about are dropped. If there are newer ones, you're asked again. (call) An epic that was back in In Progress goes on there.
    One that was waiting for an approval asks for it again after CI, if it has none that counts.
  - (call) The same goes for the branch of a Require CI draft (section 7). Imported commits become part of that task, which is
    reviewed again.
- (call) **The pull request is closed or its branch deleted:** the epic is blocked in the same way, and you choose between opening the same pull request
  again and cancelling the epic.
- (call) **The pull request is merged by hand:** that can't be undone, so the epic is done. You're told who merged it, and whether it had passed CI.
  Stories and tasks that are still open are cancelled, and you're told which. A task's merge that is running is finished first (R4.8-1).

The push uses the swarm's last commit as the expected one, so it can't overwrite somebody's commit that hasn't been noticed yet.

## 10. News and outages

- A thread of its own asks for news about every 30 seconds while a pull request is open. The main loop only reads what it has saved.
- The connector gives news its own growing numbers and saves which of GitHub's IDs each one belongs to, together with how far it
  has read. CI results are no news: the thread saves them beside it, and the CI step reads them for its commit.
- Before every write after a crash, the connector looks at what is there: the pull request of the branch, a reply with our
  hidden ID in its text, the merge.
- **Unreachable** (no connection, HTTP 5xx, a limit reached) is an outcome of its own. It's tried again with growing pauses, and never
  counts as one of the 3 tries. Refusals (403, 404, 405, 422) are answers and handled as such, except a 403 that says a limit is reached.
- (call) If the epic is cancelled in the swarm, its pull request is closed and its branch on GitHub deleted. A branch with
  somebody else's commits stays.
- Epics in work go on. `serve` starts with the `main` it has. (call) You're told once if an outage lasts longer than 10 minutes, and once
  when it's over.
- A sign-in that no longer works is no outage: you're told at once, with the command that fixes it.

## 11. Git LFS and this repository

- The swarm's Git gets the LFS filters on its own command line, since it ignores your settings. `git-lfs` is needed only for projects that
  use it, and `check` says when it's missing.
- LFS files are fetched before a worktree is made and pushed before the branch.
- **Files that the suite changes** (decision 40). `just verify` here updates `dvc.lock`. There are no special files and no setting for them.
  A suite that changes files counts as failed, as before. The CI agent finds out why: what the suite writes on purpose, it hands in like
  any other small fix, and the suite runs again on that. Two versions of such a file are a conflict like any other.
  (call) A Require CI task has no CI agent. There, a suite that passed and only changed files counts as passed, and what it changed is
  left out: the epic's own suite decides before anything gets into `main`.
- Node, Nix and Git LFS come into the containers through the swarm's settings (R8.4-1), not as something built in.
- `ci/setup.py` allows rebasing beside merge commits. Everything else about the protection stays, and `just merge` works as before.
- An epic that changes pictures can't pass `verify` here until step 5b.

## 12. Tests

- `check` and `verify` use a fake GitHub: a local web server that PyGithub is pointed at. It passes `tests/connectors/suite.py`
  together with the stand-in. The suite uses real commits instead of made-up names.
- The fake can be unreachable, slow, move `main` at the last moment and refuse, each as seen in section 4.
- `just github-tests` runs the same suite and four small epics on `swarm-cafe/test-project`. It asks no model and is part of
  no gate, and no secret is stored in CI. Whoever changes the connector runs it on this machine before the push, with the trial app as the swarm
  and the owner's `gh` account as the colleague. The owner has allowed
  unattended runs to use that account for this, only on `swarm-cafe/test-project`: to comment, request changes and approve.
- The trial app `swarm-cafe-trial` is used while this is built, and deleted by the owner afterwards.
- `checks/untested.toml` loses R8.5-1, R8.5-2 and R11.2-5. The last one is tested with GitHub only until step 8 brings a chat and
  a board.

## 13. Changes to the workflow

`docs/implementation/workflow.md` and its two TLA+ models (`workflow.tla`, and `epics.tla` for several epics) change with sections 6 to 9:
the epic as one commit on the latest `main`, also after a conflict, the merge request that is opened only after the pass on your machine, requested changes that no model decides, GitHub's approval as the one that
counts when the setting is `none`, a review without text, and what people do to the pull request themselves. `MergedOnLatestMain`
gets the exception of decision 37: `main` can move in the moment of a merge if GitHub doesn't prevent it. It's a constraint in
`src/swarm_cafe/store/schema.sql` too, which today refuses a merge into any other `main` than the tested one.

An epic that somebody merged by hand is done from any state after its pull request was opened, perhaps without CI, an approval or
finished follow-ups. So `EpicReviewedInOrder`, `ManualNeedsApproval`, `MergedIsWhatPassed`, `MergedOnLatestMain`,
`YouAgreedToThisVersion` and `StoriesSettledAfterReview` get an exception for it, in the document, the models and the constraints. `EpicReleaseIsUndisturbed` gets
one for everything that people do to the pull request while the epic is in Release. For `WaitingHoldsUpNobody`, an epic that waits for
an answer to a review without text counts like one that waits for its approval.

## 14. Left to the builder

- How the news is stored. If step 4b is merged first, the change of the schema is a migration.
- The names of branches, the pauses between tries, and the wording of messages.
- How PyGithub's own retries are turned off, so that ours are the only ones.
- Pages to bring up to date: in `docs/architecture`, `connectors.md`, `repository.md`, `scheduling.md`, `data.md`, `testing.md`, `chat.md`
  (what you're told, and who answers questions), `agents.md` (what the dev lead and the CI agent can do), `workflow.md` and `overview.md`.
  In `docs/implementation`, `workflow.md` with its models, and `build-order.md` (the settings for this repository).
