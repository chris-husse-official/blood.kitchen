## T9 The repository

### T9.1 The swarm runs the repository

- [R9.1-1] The swarm does all the work in the repository: branches, merge requests, conflicts, merges and cleanup.
- [R9.1-2] `main` changes only by merging an epic that has passed CI.
- [R9.1-3] The swarm works on its own branches and never changes anyone else's. It removes its own once they're merged.

### T9.2 Protected files

- [R9.2-1] A project's settings say which files are protected. They describe what the product should be.
- [R9.2-2] Only the product manager changes them. Everyone else builds to match them.
- [R9.2-3] The epic says what will change in the protected files, and why. The product manager makes those changes on
  the epic's branch when starting it, so they reach `main` together with the code.
