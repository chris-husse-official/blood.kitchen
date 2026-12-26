# Design decision log

*Scratch space: decisions recorded and not yet carried through, trimmed once applied on main. Written only through
`just decisions`. Next: 19*

### 10 An epic whose stories are all cancelled is cancelled

**Context.** When all stories of an epic are cancelled after you agreed to them, the epic can still reach Done with nothing built.
**Decision.** When all stories of an epic are cancelled after you agreed to them, the epic is cancelled too, instead of reaching Done.
**Automated.** false
**Affected.** R4.8-3
**Status.** recorded 2026-12-26 · deferred 2026-12-26 · applied 2026-12-26

### 13 An epic starts when there's room for it

**Context.** R4.6-1 and the design README say the engineering manager says when there's room for the next epic. The architecture gives that to the scheduler, which is plain code, and T12.2 already fixes when a new epic starts and which one.
**Decision.** An epic is started when there's room for it (T12.2). R4.6-1 and "The path of a wish" no longer say that the engineering manager decides it. The scheduler does.
**Automated.** false
**Affected.** R4.6-1, design/README.md
**Status.** recorded 2026-12-26 · applied 2026-12-26

### 14 The project's folder always has the main branch checked out

**Context.** From step 3 on, the swarm merges epics into the main branch of a project that is a folder on the machine. No rule says what has to be checked out in that folder, or who keeps it that way. There is no case in which anything else should be in it.
**Decision.** A project's folder has nothing else in it than the repository's default branch, the one named in the project's settings, checked out. The swarm maintains the folder: when another branch is checked out there without uncommitted changes, it switches to the default branch automatically. While there are uncommitted changes, it picks up no new epics, and the engineering manager tells you.
**Automated.** false
**Affected.** R9.1-4, R9.1-5, R9.1-6
**Status.** recorded 2026-12-26 · applied 2026-12-26

### 15 The protected files change with a story in the epic's review too

**Context.** R9.2-3 says the product manager changes the protected files when starting the epic. A story can also change later, when the product manager reviews the finished epic (R7.1-2). The protected files would then still describe the old story.
**Decision.** When a story changes in the product manager's review of the finished epic, the product manager changes the protected files with it, on the epic's branch.
**Automated.** false
**Affected.** R9.2-3
**Status.** recorded 2026-12-26 · applied 2026-12-26

### 16 A finished epic waits in Release while the project's folder has uncommitted changes

**Context.** R7.4-2 sends an epic whose merge is blocked back to CI. While the project's folder has uncommitted changes, no epic can be merged, and going back would only run the whole suite again. The owner approved this with the design, where it was named as a call of the session.
**Decision.** While the project's folder has uncommitted changes, a finished epic isn't merged. It waits in Release, and the others wait behind it in CI. This is not a blocked merge that sends it back to CI.
**Automated.** false
**Affected.** R7.4-8
**Status.** recorded 2026-12-26 · applied 2026-12-26

### 17 Planning and starting an epic may take 30 minutes

**Context.** R11.2-3 allows 15 minutes for a single answer or a review, and names only building a task and CI as allowed to take longer. It says nothing about planning, and starting an epic. The owner approved 30 minutes for both with the design, where it was named as a call of the session.
**Decision.** Planning, and the product manager's start of an epic, may take longer than an answer or a review: 30 minutes, which the settings can change.
**Automated.** false
**Affected.** R11.2-3
**Status.** recorded 2026-12-26 · applied 2026-12-26

### 18 After a solved conflict, main is merged into the epic instead of rebasing it

**Context.** R7.4-2 and R7.4-3 say that CI rebases an epic when main has moved. Once a coder has solved a conflict with main, a rebase would bring the same conflict back every time. The owner approved this with the design, where it was named as a call of the session.
**Decision.** When main has moved, CI brings the epic up to date with it and runs again. It rebases the epic, but once a conflict with main was solved in it, later versions of main are merged into it instead. A conflict sends the epic back to implementation either way.
**Automated.** false
**Affected.** R7.4-2, R7.4-3
**Status.** recorded 2026-12-26 · applied 2026-12-26
