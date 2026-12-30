## T12 Keeping work flowing

### T12.1 The engineering manager

- [R12.1-1] The engineering manager keeps the team busy without overloading it, and keeps work moving from the first
  task to the merge.
- [R12.1-2] Product decisions stay with the product manager, and technical ones with the dev lead.
- [R12.1-3] Starting epics when there's room and getting stuck work moving happen without you. Improvements need your
  approval.

### T12.2 When new work starts

- [R12.2-1] A new epic starts only when the coders don't have enough to do.
- [R12.2-2] The settings limit how many coders work at once, and how many runs of check, verify and the other test suites go on
  at once on the machine.
- [R12.2-3] The next epic of a project is always the first one in its priority order.
  (owner 2026-12-27)

### T12.3 Work that's stuck

- [R12.3-1] The engineering manager watches every epic, story and task in every state, across all roles.
- [R12.3-2] When something stops moving or keeps going back and forth, the engineering manager gets the employee who can
  move it to act.

### T12.4 Time limits

- [R12.4-1] Every project has its own time limits, one for each thing worth measuring there. Typical ones are cycle
  time, check, verify, end-to-end tests, and device tests for each platform.
- [R12.4-2] These general limits apply to every project:

| What | Limit | Goal |
|---|---|---|
| Check | 5 minutes | 1 minute |
| Verify | 30 minutes | 5 minutes |
| End-to-end tests, in CI | 30 minutes | 10 minutes |
| Device tests, in CI, per platform | 30 minutes | 10 minutes |

- [R12.4-3] Faster is always better. A project that can be faster gets tighter limits than these.
- [R12.4-4] The goal is what to aim for. Not every project can reach it, and missing it isn't a problem in itself.
- [R12.4-5] End-to-end and device tests that run on your machine may take longer than in CI, so they have their own
  limits there.
- [R12.4-6] The engineering manager proposes a project's limit for cycle time after its first few epics.
- [R12.4-7] The engineering manager tightens limits without asking. Loosening one needs your approval.

### T12.5 Staying fast

- [R12.5-1] The engineering manager follows every time that has a limit, and how often and why CI and reviews fail.
- [R12.5-2] When a limit is exceeded, or times keep rising towards it, the engineering manager proposes an improvement.

### T12.6 Proposing an improvement

- [R12.6-1] Each proposal is a thread of its own, in `#general` unless the settings name another channel. It says what's
  slow or failing, the numbers behind it, what the engineering manager suggests, and what it should gain.
- [R12.6-2] A proposal says where the work would go in the order: ahead of your tickets only when the problem is holding
  those up.
- [R12.6-3] You approve or deny it by answering in the thread. You can also ask questions or change it there first.
- [R12.6-4] An approved proposal becomes an epic, written by the product manager, and is Ready without a second
  agreement.
- [R12.6-5] A denied proposal comes back only if the problem has become clearly worse, and then says what changed.
- [R12.6-6] The rest of the work carries on until you answer.
- [R12.6-7] A problem has one open proposal at a time. New numbers go in the same thread.
