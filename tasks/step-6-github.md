# Step 6: GitHub, CI and Release

**Goal:** the swarm merges finished epics into a real `main` on GitHub.

**Builds on:** step 3 for the workflow, steps 4 and 5 for approving in the chat, and `ci-and-releases`.

## What to build

- **The GitHub connector** for merge requests: open, listen, reply and merge, with its sign-in through `swarmcafe auth`.
- **The CI agent on real projects:** rebasing, the whole suite on your machine or in the project's CI, minor fixes, and
  sending back real problems.
- **Projects with Git LFS, like this repository:** worktrees hold the real files and new ones are committed through Git LFS,
  although the swarm's Git ignores your settings. The containers of this repository's gates need Node, Nix and Git LFS.
- **Release:** only the commit that passed CI, only on the `main` it was tested with, or back to CI.
- **Reviews from outside:** requested changes become findings, questions are answered, and required approvals are waited
  for.
- **Outages:** work goes on where it can, and is brought up to date afterwards.

## Not in this step

GitLab, and the other connectors. Proposals for a faster CI are step 7.

## Documents

- `docs/architecture/connectors.md` (sections 5 and 7), `repository.md` (sections 7 to 9)
- `docs/implementation/workflow.md`, epic states `ci`, `release` and `blocked`, and "Several epics"
- Rules: T6.5, T7.3, T7.4, T8.2, T8.5, T9.1, T11.2

## Done when

- The connector passes the same tests as the local stand-in.
- On a test repository on GitHub, an epic is merged by itself, and another one after an approval there.
- When `main` moves between CI and the merge, the epic goes through CI again and nothing untested is merged.
- A requested change on the merge request sends the epic back, and it's merged after the fix.
- A crash at any point never opens a second merge request or merges twice.

## Try out first

- Whether GitHub can guarantee that a merge only happens while `main` is unchanged, and which settings of the repository
  that needs.
- How requested changes, approvals and CI results are noticed on a machine that can't be reached from the internet.

## To settle in the design

- Which test repository on GitHub is used, and when its tests run. You have to create it or agree to it.
