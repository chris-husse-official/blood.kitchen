# Questions: feature/step-6b-projects run 1

*The questions of this run that the docs did not settle, each with the answer the AI picked and an independent agent's;
`/pose-questions` takes them to the owner, and the file stays on the branch as the record of what the AI did on its own and why.*

### Q1 Whether a project's employees see #help
**Where.** design, harden, `docs/superpowers/specs/2026-12-27-step-6b-projects-design.md` (section 13)
**Question.** Can the employees of a project see and search the messages in `#help`, the channel that all projects share?
**Options.** (1) They neither see nor search it: only you and the assistant read `#help`, and R3.6-1 is narrowed to the channels of the employee's own project (2) They can search it: what is said there about other projects can reach every project's employees
**Picked.** (1): `#help` names your other projects and their states, and `decision 41` gives each project messages of its own.
**Subagent.** (1), agree.
**Acted on.** yes
**Status.** decision 60

### Q2 Other epics while one waits in the middle of its release
**Where.** design, harden, `docs/superpowers/specs/2026-12-27-step-6b-projects-design.md` (section 10)
**Question.** When an epic that changed several repositories waits in the middle of its release, such as for a package to be published, do other epics of the project go through CI and Release meanwhile?
**Options.** (1) They go through, unless they change a repository that the waiting epic still has to merge (2) They wait until the epic is merged completely, however long that takes (3) All go through, and the waiting epic's unmerged part is brought up to date and tested again
**Picked.** (1): such a wait can last days, like one for an approval, which lets the next epic through in R7.4-6. The exception keeps what was tested valid.
**Subagent.** (1), agree.
**Acted on.** yes
**Status.** decision 61

### Q3 `main` moves while an epic is half merged
**Where.** design, harden, `docs/superpowers/specs/2026-12-27-step-6b-projects-design.md` (section 10)
**Question.** When an epic has already merged one of its repositories, and `main` of another one has moved, does the epic stay in Release or go back to CI?
**Options.** (1) It stays in Release: only what isn't merged yet is brought up to date and tested again there, and R7.4-2 gets this exception (2) It goes back to CI as R7.4-2 says: the card shows CI although a part is in `main`, and from there it can also be sent back to In Progress
**Picked.** (1): the epic can't be undone any more, and a card shows what has really happened (R4.4-6). The approved design says it so.
**Subagent.** (2), disagree.
**Acted on.** yes
**Status.** decision 63

### Q4 A merge that the remote refuses for good
**Where.** design, harden, `docs/superpowers/specs/2026-12-27-step-6b-projects-design.md` (sections 7 and 10)
**Question.** When the remote refuses a merge for a reason that another CI run can't change, such as a protected branch, is the epic Blocked with a question to you, or does it go back to CI?
**Options.** (1) Blocked, and you're asked (2) Back to CI: it passes again on the same content, and the merge is refused again
**Picked.** (1): only you can change the protection or the access, and that is what Blocked means (R4.4-4).
**Subagent.** (1), agree.
**Acted on.** yes
**Status.** decision 64
