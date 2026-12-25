# Design decision log

*Scratch space: decisions recorded and not yet carried through, trimmed once applied on main. Written only through
`just decisions`. Next: 10*

### 1 The design rules live in docs/design

**Context.** The design was spread over old specs that contradict each other and the code. Specs are historic artifacts and say nothing about why something was decided. swarm.cafe is meant to be fully automated: the owner only creates tickets, has no checkout and does not know the code.
**Decision.** The design rules of swarm.cafe are in docs/design: a README with the vision, the vocabulary and the rules for the rules, and twelve theme files. They are product requirements that say what the product should be. Where the code falls short, the rule stands and the code gets a brief in tasks/.
**Automated.** false
**Affected.** design/README.md, T1, T2, T3, T4, T5, T6, T7, T8, T9, T10, T11, T12
**Status.** recorded 2026-12-25 · applied 2026-12-25

### 2 Any free agent takes the work

**Context.** The design sent a task back to the same coder when its CI failed. There is no same coder: an agent clears its context after each request and goes on with other tasks. Continuing an earlier session is an optimization that needs its own design later.
**Decision.** Any free coder takes a task that comes back, before new tasks. No agent waits for a review.
**Automated.** false
**Affected.** T5, T6
**Status.** recorded 2026-12-25 · applied 2026-12-25

### 3 The QA lead only reviews

**Context.** The design had the QA lead write test tasks. It is a supervisor specialized in testing: it validates the testing approach and the coverage, and does not add or change tests itself.
**Decision.** There are no test tasks of the QA lead. Its findings go back to a coder or to the dev lead, depending on how complex they are.
**Automated.** false
**Affected.** T2, T4, T6
**Status.** recorded 2026-12-25 · applied 2026-12-25

### 4 One epic at a time through CI and Release

**Context.** Every merge moves main and sends the other epics in Release back to CI. With long runs an epic could keep losing that race.
**Decision.** Only one epic at a time goes through CI and Release, in priority order. An epic that waits for the owner's approval lets the next one through and goes through CI again after the approval if main has moved.
**Automated.** false
**Affected.** T7
**Status.** recorded 2026-12-25 · applied 2026-12-25

### 5 Others can review the merge request

**Context.** At a company, colleagues review the merge request, which is created through a connector for GitLab, GitHub or whatever the team uses. The design only knew the owner's approval in the chat. Changes that come in there send the epic back.
**Decision.** The merge request is opened when the epic goes into CI. A project can require the approval of colleagues on it. When they ask for changes, the epic goes back to In Progress.
**Automated.** false
**Affected.** T7, T8
**Status.** recorded 2026-12-25 · applied 2026-12-25

### 6 Chat and board can be the owner's own

**Context.** The design described a chat and a board of our own. There are good products for both, and the owner works at a company with its own Jira.
**Decision.** The swarm has its own chat and board on the website, or uses products the owner chooses, reached through connectors. Everything is mirrored, so the website always shows the chat, the board, the activity and the workflow. The chat or board there is read-only when an external one is connected. Other places can get notifications. A ticket from another system can be the source of an epic and follows it.
**Automated.** false
**Affected.** design/README.md, T1, T3, T4, T10, T11
**Status.** recorded 2026-12-25 · applied 2026-12-25

### 7 Coders and gates have their own limits

**Context.** The design made the number of agents depend on how busy the machine is. Coders barely need resources. The hard part is running check, verify, the end-to-end tests and so on, and OMCv2 already limits these.
**Decision.** New coders are limited by the settings, not by what the machine is doing. The gates are limited by slots for the whole machine, taken over from OMCv2.
**Automated.** false
**Affected.** T8, T12
**Status.** recorded 2026-12-25 · applied 2026-12-25

### 8 One worktree for each epic

**Context.** Parallel tasks need a built worktree each. In projects with large builds, such as Rust, that takes far too much space and time, and inside a container every worktree would have to be cloned as well. Building an epic's tasks in parallel may not be worth that.
**Decision.** The tasks of an epic are built one after another in the epic's one worktree. Several epics are built at the same time, as many as keep the coders busy. Worktrees are on the machine, managed outside the containers, and ready before an agent starts. Parallel tasks within an epic can come later if they turn out to be useful.
**Automated.** false
**Affected.** T6, T8
**Status.** recorded 2026-12-25 · applied 2026-12-25

### 9 Changes are asked for in the chat

**Context.** The design let you move cards as a request to the workflow, and left open what happens when a message is corrected after somebody answered it.
**Decision.** Messages can't be changed. A new message links to the old one and says that it replaces it. Cards can't be moved by hand. You ask the product manager to move a ticket.
**Automated.** false
**Affected.** T3, T4, T10
**Status.** recorded 2026-12-25 · applied 2026-12-25
