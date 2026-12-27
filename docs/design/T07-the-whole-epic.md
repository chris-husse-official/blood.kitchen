## T7 The whole epic

### T7.1 Review

- [R7.1-1] When all stories of an epic are built, the latest `main` comes in and the epic is reviewed.
- [R7.1-2] The product manager reviews first: does the code do what the epic and its stories say, with all stories working
  together? If a story has to change, it changes here.
- [R7.1-3] The dev lead and then the QA lead review the epic as one change.
- [R7.1-4] These reviews are attached to the epic, in the same form as a task's (T6.3).

### T7.2 Follow-ups

- [R7.2-1] Findings become tasks that start without asking you, because you've already agreed to the epic.
- [R7.2-2] Only the follow-ups are reviewed, never the whole epic again.

### T7.3 CI

- [R7.3-1] An approved epic is pushed as a merge request, and CI runs the whole suite on it.
- [R7.3-2] The CI agent fixes minor issues itself, without a review. It never changes what the product does or weakens a
  test, and every fix is listed on the epic.
- [R7.3-3] Real problems become tasks and go back through implementation and review. The fix also adds a fast check that
  would have caught the problem.
- [R7.3-4] While something is being fixed, only the tests that failed, changed or were added run. The whole suite passes
  once more before the merge.

### T7.4 Release

- [R7.4-1] When CI has passed, the epic is merged into `main` automatically.
- [R7.4-2] If `main` has moved or the merge is blocked, the epic goes back to CI, which rebases it and runs again. Once a
  conflict with `main` was solved in the epic, later versions of `main` are merged into it instead.
  (owner 2026-12-26)
- [R7.4-3] If the rebase or the merge of `main` has conflicts, the epic goes back to implementation and through every step
  after it again.
  (owner 2026-12-26)
- [R7.4-4] A project can require an approval before the merge: yours in the chat or on the epic, or your colleagues' on
  the merge request.
  (owner 2026-12-27)
- [R7.4-5] When an epic is merged, the product manager tells you in the chat or on the epic. The epic is closed, and
  what you want next is a new epic.
  (owner 2026-12-27)
- [R7.4-6] One epic at a time goes through CI and Release, in priority order. An epic that waits for an approval lets
  the next one through.
- [R7.4-7] When somebody asks for changes on the merge request, the epic goes back to In Progress.
- [R7.4-8] While there are uncommitted changes in the project's folder (T9.1), a finished epic isn't merged. It waits in
  Release, and the other epics wait behind it in CI. This is not a blocked merge that sends it back to CI.
  (owner 2026-12-26)

### T7.5 When it keeps failing

- [R7.5-1] After 3 rounds of follow-ups, the product manager asks you how to go on.
- [R7.5-2] You can accept the open findings. The whole suite still has to pass.
