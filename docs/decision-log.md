# Design decision log

*Scratch space: decisions recorded and not yet carried through, trimmed once applied on main. Written only through
`just decisions`. Next: 73*

### 41 Each project has a team of its own

**Context.** The rules give a swarm one team, one chat and one project. With several projects, the question was what each has of its own: one team set up once for all projects, a team per project, or one chat for everything.
**Decision.** Each project has a team of its own, with its own employees, models and channels, `#general` and `#instructions` included. Its messages, tickets, their order, its board and its project settings are its own too. The limits, the slots for test suites, the provider accounts and `#help` are shared by all projects.
**Automated.** false
**Affected.** R2.1-9, R2.2-2, R3.1-1, R3.1-2, R3.4-1, R3.6-1, R3.7-1, R4.3-1, R4.9-1, R8.1-1, R8.1-4, R8.3-1, R12.2-3, design/README.md
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 42 An assistant answers in #help and adds projects for you

**Context.** `#help` is shared by all projects and is there without any. Since each project has a team of its own, no employee was left to answer there. The choice was between an employee that can also act, one that only explains, and fixed messages.
**Decision.** A new employee outside the projects, the assistant, answers in `#help`. It explains swarm.cafe, says how your projects and provider accounts are doing, and adds a project when you ask for it. It never takes a password or token in the chat, but tells you where to sign in. While no provider is connected, `#help` says so with a fixed message, and how to connect one.
**Automated.** false
**Affected.** R2.1-10, R3.1-4, R5.1-5, design/README.md
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 43 A project is imported without changing it, or adopted

**Context.** Asked how far the import of a project goes without the owner, with every option merging `check` and `verify` into the project's repository. That isn't possible for all projects, and was a big downside of OMCv1 and OMCv2: in a company you work on projects of other teams, and can't commit files of your private coding harness into their repository.
**Decision.** There is "import" and "adopt". Importing a project makes no changes for the swarm in its repository: `check`, `verify` and everything else the swarm needs for it live outside of it. Adopting a project changes its repository and extends it to support the swarm. The more advanced features of the swarm are only there for projects that are adopted, or created from scratch with the swarm.
**Automated.** false
**Affected.** R8.4-1, R9.2-1, R9.3-1, R9.3-2, R9.3-3, design/README.md
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 44 Every project is imported first, and adopted later as a normal epic

**Context.** `decision 43` tells import and adopt apart. The question was how they relate: always importing first, choosing one of the two when a project is added, or building only the import for now.
**Decision.** Every project you add is imported first, which never touches its repository. Adopting it is a step you can take later. Then `check`, `verify` and everything else for the swarm move into its repository as a normal epic, with reviews, CI and a merge.
**Automated.** false
**Affected.** R9.3-1, R9.3-2, design/README.md
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 45 The projects' settings are kept in a repository of the swarm

**Context.** What an imported project needs for the swarm lives outside of its repository (`decision 43`), so it needs a place, and a backup.
**Decision.** The swarm manages one settings repository for all projects. It holds each project's settings and the support files that aren't in the project's own repository. Every change is committed there, and pushed by itself once you've named a private remote for it. Sign-ins are never in it.
**Automated.** false
**Affected.** R9.4-1, R9.4-2, R9.4-3, R10.12-1, design/README.md
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 46 Only small comments on a merge request are addressed without you

**Context.** Asked how finished work leaves an imported project, with a branch handed over to the owner as the proposal. That was turned down: the process stays the same for every project. But comments on a merge request are dangerous. The rules send an epic back to In Progress whenever somebody asks for changes, whatever the change is.
**Decision.** In every project, imported or adopted, the swarm opens the merge request, watches its CI, listens for comments, answers them and updates the merge request where needed. Only small things are addressed automatically. When the swarm is unsure about a comment, it asks you in the chat how to proceed. A comment that would need major rework or change the direction needs your approval, and may have to go through a new design. Once all approvals are there, given the way the connected service offers it, the swarm merges the merge request automatically.
**Automated.** false
**Affected.** R4.10-3, R7.4-1, R7.4-4, R7.4-7, R7.4-9, R7.4-10
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 47 Fixing tests that already fail is the first epic of an imported project

**Context.** Asked what happens when a project's tests already fail at its import, with the proposal that the import asks the owner whether to leave them out, fix them or run something else.
**Decision.** When tests of a project already fail at its import, fixing them is the project's first epic.
**Automated.** false
**Affected.** R4.2-2, R9.3-4
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 48 A used-up account halts its agents, and they continue as if nothing had happened

**Context.** Asked whether work goes on by itself when a usage limit resets before the owner has answered. Reaching a limit is a common occurrence, and it must not make everything fail.
**Decision.** When the limit of a provider account is reached, all agents that work with it are halted, and nothing fails because of it. The chat pings you to refresh the account. Work goes on by itself when the limit resets, or sooner once you've refreshed the account. Then everything continues as if nothing had happened.
**Automated.** false
**Affected.** R11.2-2
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 49 Projects take turns when they wait for the same thing

**Context.** Each project has its own order of epics, but the maximum number of coders and the slots for test suites are shared. The rules say only that the next epic is the first one in priority order, not which project goes first when several have work.
**Decision.** When several projects have work, they take turns, round robin, for free coders and for the slots of test suites. When only one has work, it gets everything. Within a project, its own order holds.
**Automated.** false
**Affected.** R8.3-2
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 50 A project can be archived, and an archived one permanently deleted

**Context.** The rules only know the removal of a whole namespace. Asked whether a project can be removed, and what is kept.
**Decision.** You can archive a project. It moves to the archived projects, which are hidden by default and reached through the settings, where you can unarchive it. There you can also permanently delete it. That deletes the local repository and branches that the swarm keeps for it, with all its data.
**Automated.** false
**Affected.** R9.5-1, R9.5-2, design/README.md
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 51 One website for all your projects, and it opens without any

**Context.** The rules give a swarm one project, and `serve` refuses to start without one. A setup flow was proposed for that, which treated setting up a project as something you do once. It isn't, and you don't need a project to open the website.
**Decision.** The website opens without a project. The sidebar has "Projects" with a (+), as in Slack: it lists your projects, and you add new ones there. The channel #help is shared by all projects, and without a project it's the only place where you can chat.
**Automated.** false
**Affected.** R1.2-5, R3.1-4, R10.1-7, R10.3-1
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 52 A project is a Git repository on a remote, never a folder on your machine

**Context.** Until now a project is a folder with a Git repository on your machine, and an address is refused. The swarm manages the code itself and keeps it hidden, and you aren't supposed to interfere with it.
**Decision.** To add a project, you give its Git repository and select the branch. You can't add a local folder. That the remote works is properly proven when you add it. The swarm's own copy of the code is hidden from you.
**Automated.** false
**Affected.** R9.1-8, R9.3-5, T9.1, T7.4
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 53 Provider accounts are managed in Settings, and the chat tells you when one is missing or used up

**Context.** Signing in to Claude was proposed as a part of a setup. But a missing connection or a used-up subscription can come up at any time, and with any provider.
**Decision.** When a provider has no connection or its subscription ran out, the chat tells you so. When it ran out while in use, the chat asks you to load it up or to connect a different account. Settings has a page for provider connections, where you add providers and manage the ones you have.
**Automated.** false
**Affected.** R1.2-5, R10.12-3, R11.2-2, R11.2-6
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 54 `serve` refuses to start without Docker

**Context.** The question was what `serve` does when something it needs is missing. The website opens without a project, but not without Docker.
**Decision.** Docker is required to start the swarm. Without it, `swarmcafe serve` refuses.
**Automated.** false
**Affected.** R1.2-6
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 55 An epic can work in several repositories, the settings repository included

**Context.** `check` and `verify` of an imported project live in the settings repository, where its team could not change them. But an epic often needs that, such as for a new kind of test. Asked who changes them after the import. Not every project is a mono-repo either.
**Decision.** An epic gets a worktree of the settings repository too, and changes `check` and `verify` there as a part of the epic. Work in several repositories has to be supported anyway, because not every project has only one.
**Automated.** false
**Affected.** R4.1-5, R9.4-4
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 56 What goes into a project's repository is in your name

**Context.** Asked who the commits in an imported project are from. Until now each is from an employee, with an address of swarm.cafe, which colleagues would see and some servers refuse.
**Decision.** What the swarm does in the actual repository of a project and its connected service is in your name.
**Automated.** false
**Affected.** R9.1-1
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 57 A project can have several repositories from the start

**Context.** The design built only the ground for projects with several repositories and left them to a later step. Then projects would not be set up properly.
**Decision.** A project can have several repositories. That is supported from the step that brings several projects, not later.
**Automated.** false
**Affected.** R4.10-3, R7.3-1, R7.4-2, R9.1-1, R9.3-1, R9.3-5, R9.4-1, R9.5-2, design/README.md
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 58 An epic is merged only when all of it is reviewed and ready, then in the order that its repositories need

**Context.** Asked how an epic is merged that changed several repositories. Sometimes you have to wait for the official external merge of one repository before the commit for the next one can even be fully prepared. Epics with stages were proposed for that, and then tasks that are merged into `main` ahead of the epic. Both were turned down.
**Decision.** Nothing of an epic is merged before all of it went through the full review and everything is ready. Then its repositories are merged in the order of their dependencies, and as the specific requirements of the company and the infrastructure demand. What has to happen in between, such as waiting for the external merge of one repository before the commit for the next can be completed, is expressed by the epic's tasks. An epic has no stages.
**Automated.** false
**Affected.** R4.1-2, R4.4-2, R4.4-5, R7.4-11, R7.4-12
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 59 A project's requirements for merging and releasing are found by the import

**Context.** The order in which the repositories of an epic are merged depends on requirements of the company and the infrastructure (`decision 58`), so the dev lead has to know them. A text in the settings, completed by the owner, was proposed.
**Decision.** The specific requirements of a project, such as those of the company and the infrastructure for merging and releasing, are usually discovered automatically or learned during the import.
**Automated.** false
**Affected.** R9.3-6, R7.4-11
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 60 A project's employees don't see #help

**Context.** `#help` is shared by all projects, and the assistant says there how each of them is doing. R3.6-1 lets the employees search every message in every channel. Asked whether that includes `#help`. This was ruled by the agreement of `/answer-doubt`'s two answers, not by the owner.
**Decision.** A project's employees see and search only the channels of their own project. Only you and the assistant read `#help`. You can search everything.
**Automated.** true
**Affected.** R3.1-4, R3.2-2, R3.2-3
**Source.** [Q1](reviews/2026-12-27-step-6b-projects-1.md#Q1%20Whether%20a%20project's%20employees%20see%20#help)
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 61 An epic that waits in the middle of its release lets others through

**Context.** R7.4-6 lets one epic at a time go through CI and Release, and names only an approval as a wait that lets the next one through. An epic with several repositories can also wait for something outside, between two merges (`decision 58`). This was ruled by the agreement of `/answer-doubt`'s two answers, not by the owner.
**Decision.** While an epic waits in the middle of its release for something outside of the swarm, other epics of the project go through CI and Release, in priority order. Only those that change a repository which the waiting epic still has to merge wait for it.
**Automated.** true
**Affected.** R7.4-6
**Source.** [Q2](reviews/2026-12-27-step-6b-projects-1.md#Q2%20Other%20epics%20while%20one%20waits%20in%20the%20middle%20of%20its%20release)
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 62 The epic that adopts a repository is Ready at once

**Context.** An epic is Ready once you have agreed to it with the product manager (R4.2-3). The approved design has adopting a project start with your word alone, also when you say it to the assistant.
**Decision.** You adopt a project by saying so. That becomes an epic, which is Ready at once.
**Automated.** false
**Affected.** R4.2-2, R4.2-3, R8.4-1, R9.2-1, R9.3-2, R9.3-3, design/README.md
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 63 A half-merged epic stays in Release when `main` moves

**Context.** R7.4-2 sends an epic back to CI when `main` has moved. An epic with several repositories can have merged one of them already. Asked whether it stays in Release then. The two answers of `/answer-doubt` differ. The run's answer: it stays in Release, since it can't be undone any more and the card shows what has really happened. The independent agent disagreed: it goes back to CI as R7.4-2 says for every epic, only with what isn't merged yet, and the card says which repositories are merged.
**Decision.** When `main` of a repository has moved and the epic has already merged another one, the epic stays in Release. Only what isn't merged yet is brought up to date and tested again there. Before its first merge, an epic goes back to CI.
**Automated.** false
**Affected.** R7.4-2
**Source.** [Q3](reviews/2026-12-27-step-6b-projects-1.md#Q3%20%60main%60%20moves%20while%20an%20epic%20is%20half%20merged)
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 64 A merge that is refused for good blocks the epic

**Context.** R7.4-2 sends an epic back to CI when its merge is blocked. When the remote refuses it for a reason that another run can't change, such as a protected branch or missing access, that would go round without end. This was ruled by the agreement of `/answer-doubt`'s two answers, not by the owner.
**Decision.** When a merge is refused for a reason that neither the team nor another CI run can change, such as a protected branch or missing access, the epic is Blocked and you're asked. After your answer, the merge is tried again.
**Automated.** true
**Affected.** R7.4-2, R7.4-13
**Source.** [Q4](reviews/2026-12-27-step-6b-projects-1.md#Q4%20A%20merge%20that%20the%20remote%20refuses%20for%20good)
**Status.** recorded 2026-12-27 · applied 2026-12-28

### 65 A task works in one repository, and epics and stories name none

**Context.** Asked what happens to a half-merged epic when the rest of it needs more work, it was proposed that its card says which repositories are merged. The record also let one task change several repositories.
**Decision.** The epic is a product ticket, like its stories, and neither cares which repository something is in. Tasks are the level where you see the repository, and each focuses on one. An epic that needs several repositories has several tasks for them, which move individually.
**Automated.** false
**Affected.** R4.1-6
**Status.** recorded 2026-12-28 · applied 2026-12-28

### 66 You sign in to GitHub with an app or with your own account

**Context.** Replaces `decision 56` for the sign-in: it was read as if everything in the connected service always has to be in your name, and removing the sign-in with an app was proposed. The owner had only said that companies may require it.
**Decision.** Both ways to sign in to GitHub stay, with an app and with your own account. A company may require that the swarm works in your name, and that's what your own account is for.
**Automated.** false
**Affected.** R9.1-9
**Status.** recorded 2026-12-28 · applied 2026-12-28

### 67 A repository's own CI has to pass before that repository is merged, not before the first merge

**Context.** `decision 58` merges nothing before everything is ready. But the CI of `web` can't pass before `api` is merged when it needs the new `api`, so an epic that waited for every CI first could never be merged.
**Decision.** An epic is ready to be merged when all its reviews and approvals are there and the whole suite passed with all its repositories together. The CI of a repository has to pass before that repository is merged. Those it depends on are merged first and don't wait for it.
**Automated.** false
**Affected.** R7.4-1, R7.4-11
**Status.** recorded 2026-12-28 · applied 2026-12-28

### 68 After its first merge, an epic stays in Release whatever comes up

**Context.** `decision 63` only covers a `main` that has moved. A conflict, requested changes, commits of somebody else or a real problem in CI send an epic back to an earlier step, also when a part of it is merged already. Asked about all of these, the owner said that this is the business of the tasks, which move individually, and not of the epic.
**Decision.** Once a part of an epic is merged, it stays in Release. A conflict, a requested change, imported commits of somebody else or a real problem in CI become further tasks of the repository concerned. Each goes through the reviews, check and the whole suite before that repository is merged.
**Automated.** false
**Affected.** R7.4-3, R7.4-7, R7.4-14, R9.1-7
**Status.** recorded 2026-12-28 · applied 2026-12-28

### 69 The epic that fixes failing tests is Ready at once and comes before all others

**Context.** `decision 47` makes fixing the tests the first epic of an imported project, but an epic is only Ready once you have agreed to it. From the approved design.
**Decision.** The epic that fixes the tests which already fail in an imported project is Ready without your yes. No other epic of the project starts until it's merged or cancelled.
**Automated.** false
**Affected.** R4.2-3, R9.3-4
**Status.** recorded 2026-12-28 · applied 2026-12-28

### 70 A large change that is asked for on the merge request changes the stories first, with your yes

**Context.** Stories change only before their epic starts, or when the product manager reviews the finished epic. But the owner said that a comment which changes the direction needs their approval and may have to go through a new design (`decision 46`).
**Decision.** When you agree to a large change that somebody asked for on the merge request, the product manager changes the stories with you first. Then the dev lead plans the tasks from them.
**Automated.** false
**Affected.** R4.2-7, R7.4-9
**Status.** recorded 2026-12-28 · applied 2026-12-28

### 71 Only a project with one repository can turn off verify on your machine

**Context.** A project with its own CI can turn off verify on your machine. But with several repositories, the whole suite has to pass with all of them together (`decision 67`), and no repository's own CI has them all. Settled by `decision 67`.
**Decision.** Verify on your machine can only be turned off for a project with one repository. With several, it always runs there.
**Automated.** true
**Affected.** R8.5-1, R8.5-3
**Status.** recorded 2026-12-28 · applied 2026-12-28

### 72 The older rules follow what several repositories, importing and adopting changed

**Context.** Settled from the docs, by the review of the finished branch: five rules still say what held before the decisions of this step. R4.4-1 sends every task through Code Review, QA Review and Release, but the tasks for between the merges of an epic (R4.4-2, R7.4-12) include merges and waits, which nobody writes code for. R4.2-8 has every epic come from a thread in `#product`, but R4.2-2 names epics that come from an import, an adoption or an improvement. R4.1-6 says that epics are about the product whatever repository something is in, but the epic of R9.3-2 is about one repository. R2.1-10 lists what the assistant does without the adoption that R9.3-2 lets you ask it for. R9.2-3 has the protected files change with a story only in the review of the finished epic, but stories also change after a large change that you agreed to (R4.2-7, R7.4-9).
**Decision.** A merge or a wait between an epic's merges goes from Ready For Implementation to Done, without Code Review and QA Review. Only an epic that you agree on with the product manager is created from a thread in `#product`. The epic that adopts a repository names it. The assistant also starts the adoption of a repository when you ask for it. When a story changes after a large change that you agreed to, the product manager changes the protected files with it, as in the review of the finished epic.
**Automated.** true
**Affected.** R4.4-1, R4.2-8, R4.1-6, R2.1-10, R9.2-3
**Status.** recorded 2026-12-30 · applied 2026-12-30
