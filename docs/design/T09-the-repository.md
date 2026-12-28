## T9 The repository

### T9.1 The swarm runs the repository

- [R9.1-1] The swarm does all the work in the repository: branches, merge requests, conflicts, merges and cleanup.
- [R9.1-2] `main` changes only by merging an epic that has passed CI.
- [R9.1-3] The swarm works on its own branches and never changes anyone else's. It removes its own once they're merged.
- [R9.1-4] A project's folder has the repository's default branch checked out and nothing else in it. The project's
  settings name that branch.
  (owner 2026-12-26)
- [R9.1-5] The swarm keeps the folder that way. When another branch is checked out there without uncommitted changes,
  it switches to the default branch.
  (owner 2026-12-26)
- [R9.1-6] While there are uncommitted changes in the folder, the swarm picks up no new epics, and the engineering
  manager tells you.
  (owner 2026-12-26)
- [R9.1-7] When somebody else changes one of the swarm's branches, the epic is Blocked and you're pinged in the chat.
  You choose whether the swarm imports that work or drops it. With import, the epic goes through the whole chain of
  reviews again. With drop, the swarm puts its own last commit back on the branch and the epic goes on in CI. Nothing
  is dropped before you say so, and only the commits you were told about.
  (owner 2026-12-27)

### T9.2 Protected files

- [R9.2-1] A project's settings say which files are protected. They describe what the product should be.
- [R9.2-2] Only the product manager changes them. Everyone else builds to match them.
- [R9.2-3] The epic says what will change in the protected files, and why. The product manager makes those changes on
  the epic's branch when starting it, so they reach `main` together with the code. When a story changes in the product
  manager's review of the finished epic, the product manager changes the protected files with it, on the epic's branch.
  (owner 2026-12-26)
