# Design decision log

*Scratch space: decisions recorded and not yet carried through, trimmed once applied on main. Written only through
`just decisions`. Next: 41*

### 29 Epics get into `main` by a rebase, without a merge commit

**Context.** Asked how an epic gets into `main` on GitHub: by a merge commit that the swarm makes and pushes itself, or by GitHub's merge button. Neither: it should be simple, happen on the remote repository, and need nothing done locally with `main`.
**Decision.** The epic's branch is pushed, the merge request is created, and CI has to complete. If CI fails, the CI agent investigates and can send the epic back to the coder. If it passes, the epic is merged into `main` on the remote repository by a rebase, without a merge commit. Merge commits are a setting for those who want them.
**Automated.** false
**Affected.** R7.4-1
**Status.** recorded 2026-12-27 · applied 2026-12-27

### 30 The whole suite passes on your machine before the push, and then in the project's CI too

**Context.** Asked where the whole suite runs for a project on GitHub. R8.5-1 makes it one or the other: your machine, which is the default, or the project's own CI.
**Decision.** Check and verify must pass on your machine before the push, and are then expected to pass in the project's CI as well. A setting can turn off verify on your machine to reduce the load, especially with a busy swarm. Verify then runs only in the project's CI, where a push to the merge request triggers it. That is opt-in.
**Automated.** false
**Affected.** T8.5, R8.5-1, R7.3-1
**Status.** recorded 2026-12-27 · applied 2026-12-27

### 31 Only comments of people who may write to the repository count on a merge request

**Context.** R7.4-7 says "when somebody asks for changes on the merge request". In a public repository, anybody can comment there, so a stranger could hold up an epic, use up your plan or slip instructions to the agents.
**Decision.** On a merge request, only the comments and reviews of people who may write to the repository count. The swarm doesn't act on those of anybody else, or of other bots, and doesn't answer them.
**Automated.** false
**Affected.** R7.4-7
**Status.** recorded 2026-12-27 · applied 2026-12-27

### 32 The dev lead answers questions on a merge request

**Context.** A colleague can ask something on a merge request without asking for a change. No rule says who answers, and today nobody does.
**Decision.** The dev lead always answers a question on a merge request, right under the comment. A question alone doesn't hold up the merge: whoever wants the epic to wait has to request changes.
**Automated.** false
**Affected.** R5.1-5, R7.4-7
**Status.** recorded 2026-12-27 · applied 2026-12-27

### 33 Approvals on the merge request: as many as GitHub requires

**Context.** R7.4-4 says that a project can require your colleagues' approval on the merge request, but not how many. Asked whether the swarm waits for at least one, or for exactly what the repository's settings on GitHub require.
**Decision.** When a project requires approvals on the merge request, the swarm waits for as many as are needed there, which the settings of the repository on GitHub say.
**Automated.** false
**Affected.** R7.4-4
**Status.** recorded 2026-12-27 · applied 2026-12-27

### 34 With verify on your machine turned off, a Require CI task runs in the project's CI too

**Context.** Decision 27 lets a project turn off verify on your machine. A Require CI task is part of an unfinished epic and has no merge request, so it was open where its CI runs then.
**Decision.** When verify on your machine is turned off, a Require CI task runs in the project's CI through a draft merge request, which is marked as not for merging. Once CI is done, the draft is closed and the task's branch is deleted there.
**Automated.** false
**Affected.** R6.5-2
**Status.** recorded 2026-12-27 · applied 2026-12-27

### 35 An epic is always one commit in `main`

**Context.** Since decision 26, epics get into `main` by a rebase. GitHub refuses to rebase a branch into which `main` was merged after a conflict, which R7.4-2 asks for. Asked whether such an epic becomes a single commit, while the others keep one commit for each task.
**Decision.** An epic is always one commit in `main`, whether it had a conflict or not. So it can always be rebased, also after a conflict with `main` was solved in it.
**Automated.** false
**Affected.** R7.4-2, R7.4-3
**Status.** recorded 2026-12-27 · applied 2026-12-27

### 36 Somebody else's commits on a swarm branch block the epic, and you decide

**Context.** Asked what happens when a colleague pushes to an epic's branch. Nobody is supposed to interfere manually in a swarm branch, mostly because such work stays outside of the specification and the tests.
**Decision.** When somebody else changes a branch of the swarm, the epic is blocked and you're pinged in the chat. You then have the option that the swarm imports that work. The epic goes through the entire review chain again in that case.
**Automated.** false
**Affected.** R9.1-7
**Status.** recorded 2026-12-27 · applied 2026-12-27

### 37 A repository that does not require up-to-date branches is accepted

**Context.** When a repository on GitHub doesn't require branches to be up to date before merging, `main` can still move in the moment between the swarm's comparison and GitHub's merge. Asked whether the swarm accepts such a repository. The two answers of `/answer-doubt` differ. The run's answer: accept it, recommend the setting, compare before and after each merge and tell the owner of a difference. The independent agent disagreed: `swarmcafe check` refuses the repository and says how to turn the setting on, since R7.4-2 has no exception.
**Decision.** A repository on GitHub that doesn't require branches to be up to date is accepted, and `swarmcafe check` recommends that setting. The swarm compares `main` right before each merge, and the epic goes back to CI if it has moved. If `main` moves in the very moment of the merge, the epic is merged all the same, and you're told that `main` isn't exactly what was tested.
**Automated.** false
**Affected.** R7.4-2
**Source.** [Q1](reviews/2026-12-27-step-6-github-1.md#Q1%20Repositories%20that%20don't%20require%20branches%20to%20be%20up%20to%20date)
**Status.** recorded 2026-12-27 · applied 2026-12-27

### 38 You can also have somebody else's commits dropped from a swarm branch

**Context.** Decision 33 says that you can have the swarm import somebody else's commits, but not what happens if you don't want them. This was ruled by the agreement of `/answer-doubt`'s two answers, not by the owner.
**Decision.** When an epic is blocked because somebody else changed its branch, you choose between importing that work and dropping it. With drop, the swarm puts its own last commit back on the branch and the epic goes on in CI. Nothing is dropped before you say so, and only the commits you were told about.
**Automated.** true
**Affected.** R9.1-7
**Source.** [Q2](reviews/2026-12-27-step-6-github-1.md#Q2%20Dropping%20somebody%20else's%20commits%20from%20a%20swarm%20branch)
**Status.** recorded 2026-12-27 · applied 2026-12-27

### 39 Two versions of a file that the suite writes are no conflict

**Context.** A file that the whole suite writes and that the project's settings name, such as `dvc.lock`, is changed both in an epic and in a newer `main`. Asked whether that is a conflict that sends the epic back to implementation (R7.4-3). The run's answer: no conflict, the version of `main` is taken and the suite writes the file anew; only for the named files, never for protected ones, and only where the suite runs on your machine. The independent agent of `/answer-doubt` gave no answer in two tries, because the title of a commit had already told it the run's answer. That counts as disagreed.
**Decision.** When `main` has a newer version of a file that the project's settings name as written by the suite, that is no conflict. The swarm takes the version of `main`, the suite runs again and writes the file anew, and the epic goes on in CI with the approval it has. This is only possible where the suite runs on your machine, and any other conflict still sends the epic back to implementation.
**Automated.** overruled by 40
**Affected.** R7.4-3
**Source.** [Q3](reviews/2026-12-27-step-6-github-1.md#Q3%20Two%20versions%20of%20a%20file%20that%20the%20suite%20writes)
**Status.** recorded 2026-12-28 · applied 2026-12-28

### 40 There are no special files: a conflict is a conflict

**Context.** Decision 39 made an exception for files that the whole suite writes itself, such as `dvc.lock`, which the project's settings had to name: two versions of one were no conflict. The owner overruled it: nobody puts files into the settings, and the owner does not even know which files the project has. There is no difference to any other conflict, and there are no special files: a file is in Git or it is not. This replaces decision 39.
**Decision.** There are no special files. If a file is in Git and both an epic and a newer `main` have changed it, that is a conflict like any other, and it has to be resolved. The settings name no files that the suite writes.
**Automated.** false
**Affected.** R7.4-3
**Source.** [Q3](reviews/2026-12-27-step-6-github-1.md#Q3%20Two%20versions%20of%20a%20file%20that%20the%20suite%20writes)
**Status.** recorded 2026-12-28 · applied 2026-12-28
