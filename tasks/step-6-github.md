# Step 6: projects on GitHub

**Goal:** the swarm merges finished epics into a real `main` on GitHub.

**Builds on:** step 3 for CI and Release, steps 4 and 5 for approving in the chat, and `ci-and-releases`.

## What is there already

Step 3 has built all of this for a project that is a folder: bringing in `main`, the whole suite on your machine, the CI
agent with its minor fixes and real problems, the merge of exactly the commit that passed, and going back to CI when
`main` has moved. The core already takes in comments, requested changes and approvals of a merge request. A local
stand-in takes the place of GitHub.

## What to build

- **The GitHub connector** for merge requests, with its sign-in through `swarmcafe login`. It has to do what the stand-in
  does: `open`, `listen`, `reply`, `merge` and `merged`. The last one takes note that `main` has the epic already, when
  the swarm was killed during `merge`.
- **Projects that are an address**, which `check` and `serve` refuse until now: fetching `main` from there, pushing an
  epic's branch when it goes into CI, and merging there. Nothing in this concerns a project's folder.
- **Projects with Git LFS, like this repository:** worktrees hold the real files and new ones are committed through Git LFS,
  although the swarm's Git ignores your settings. The containers of this repository's gates need Node, Nix and Git LFS.
- **The setting `approval: merge_request`**, refused until now: required approvals on GitHub are waited for.
- **The whole suite in the project's own CI**, with `where: project` for the gate `verify`, also refused until now. The
  results come through `listen`.
- **Reviews from outside:** requested changes become findings, and questions are answered on the merge request.
- **Outages:** work goes on where it can, and is brought up to date afterwards.

## Not in this step

GitLab, and the other connectors. Proposals for a faster CI are step 7.

## Documents

- `docs/architecture/connectors.md` (sections 5 and 7), `repository.md` (sections 1 and 7 to 9)
- `docs/implementation/workflow.md`, epic states `ci`, `release` and `blocked`, and "Several epics"
- Rules: T7.3, T7.4, T8.2, T8.5, T9.1, T11.2

## Done when

- The connector passes the same tests as the local stand-in (`tests/connectors/suite.py`).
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
- How the CI agent runs a single failed test when the suite runs in the project's own CI.
