## T6 From task to merge

### T6.1 Building

- [R6.1-1] Coders take Ready tasks in priority order.
- [R6.1-2] A task that builds on another one waits in Ready until that one is merged.
- [R6.1-3] Unfinished work on one task never affects another.
- [R6.1-4] Every rule of the story that the task touches gets a test that fails when the rule is broken.
- [R6.1-5] Check passes before review. Slow tests wait for the epic's CI (T7.3).
- [R6.1-6] A task that comes back is taken by any free coder, before new tasks.
- [R6.1-7] The tasks of an epic are built one after another. Several epics are built at the same time.

### T6.2 Reviews

- [R6.2-1] The dev lead reviews first: does the code do what the plan says, and is it good code?
- [R6.2-2] The QA lead reviews next: is every rule the task touches really tested, and was a test changed only to make it
  pass?
- [R6.2-3] A task with findings goes back to In Progress. After the fix, reviewers look only at what changed.
- [R6.2-4] The QA lead sends simple findings to a coder, and findings that need a new plan to the dev lead.

### T6.3 Findings

- [R6.3-1] A review is attached to the task, with its result and its list of findings.
- [R6.3-2] Each finding says what is wrong, where, and what would fix it.
- [R6.3-3] The task's comments are for talking. They don't repeat the findings.
  (owner 2026-12-27)

### T6.4 Merging

- [R6.4-1] Approved tasks are merged into the epic's branch one at a time, if check passes on the merged code.
- [R6.4-2] If there's a conflict or check fails, the task goes back to a coder.

### T6.5 Require CI

- [R6.5-1] An employee can tag the task it's working on as Require CI. This is how it asks for a CI run, and it's meant
  for work that can't be judged without one.
- [R6.5-2] A tagged task goes through CI after its reviews and is merged only when CI passes. When verify on your
  machine is turned off (T8.5), it runs in the project's CI through a draft merge request that's marked as not for
  merging. Once CI is done, the draft is closed and the task's branch is deleted from the remote repository.
  (owner 2026-12-27)
- [R6.5-3] If CI fails, the task goes back to In Progress, with the results attached.

### T6.6 Stuck tasks

- [R6.6-1] A task is stuck after 3 failed tries at one step, 10 rounds of review, or 10 failed checks in a row.
- [R6.6-2] The dev lead decides how it goes on, and asks you only if it can't settle it.
