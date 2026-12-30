# Step 6b: several projects in one swarm

**Goal:** one swarm works on all your projects, also on those of other teams, and you can add another one at any time.

## 1. Why

- The owner has several projects. Until now each needs a swarm of its own, set up by hand and started with a project.
- In a company they work on repositories of other teams, and can't commit files of their private harness there. That was a big
  downside of OMCv1 and OMCv2. So a project has to work without a trace of the swarm in its repository.
- Not every project is a mono-repo. One wish can need changes in several repositories, which are merged in a certain order.
- A used-up subscription is a common occurrence. It has to pause the work, not break it.

**Goals.** A swarm starts empty. Projects are added while it runs and are worked on at the same time. Nothing of one shows up in
another. A project's repository stays untouched until you adopt it. A used-up account loses nothing.

**Not goals.** The pages (step 5). GitLab and other services with merge requests. Creating a new repository. Providers other than Claude, and several accounts for one provider.

**What would make it a failure.** Something of the swarm lands in an imported repository. A project's employee sees another
project. Work is started over after a used-up account. Something of an epic is merged before all of it was reviewed.

## 2. What it builds on

- The branch starts from `main` with steps 4b and 6 in it.
- Kept from step 6: projects on GitHub over HTTPS, both ways to sign in, Git LFS, one commit for each epic in `main`, merge requests
  with their approvals, comments and CI, and somebody else's commits. This branch puts several projects and several repositories
  on top.
- Built here although it's about merge requests: which comments the swarm addresses without you (`decision 46`, section 11).
- A project in a folder, which step 6 kept, goes (`decision 52`).
- **The database changes only by a migration** made with `just migration`. Nothing saved is lost, and types and primary keys stay.
  So the commits of an epic's further repositories go into new tables and columns, and the table `project_folder` stays unused.
  - A branch has one migration. Version 2 is step 6's and in `main`, so this branch makes version 3.
  - The shared database has a schema of its own, with its own versions, snapshots and migrations. Its version 1 is made here. The
    same command and the same checks cover both.

**A swarm that has a project already** is taken over at the first start (R11.1-1):

1. Under the lock, its database is copied into `copies`, as for every migration.
2. It moves to `projects/<name>/` with its worktrees, runs and `github.db`, and is migrated there. `config.yaml` is split into the
   files of section 4 and kept beside them as `config.yaml.old`.
3. What the `Swarm-…` lines say about the commits of epics that aren't finished is read into the database once (section 9).
4. A repository on GitHub goes on at once. It keeps its `check` and `verify` in its own repository: until it has a `swarm.yaml`,
   `gates/` calls them.
5. A project in a folder can be read, but nothing of it runs until you name its remote. That has to contain the folder's `main`. Your
   folder is never touched again.

A start that is killed in between goes on where it stopped.

## 3. Approaches

| | What | Trade-off |
|---|---|---|
| **A, picked by the owner** | one process, a folder and a database for each project | what spans projects is put together from several databases. In return, separation, archiving and deleting are simple, and the tables hardly change |
| B | one database with a project in every table | single queries for everything, but every query, index and workflow rule has to name the project, and one forgotten place mixes two |
| C | a process for each project | crashes stay apart, but the processes have to agree on coders and accounts, and it needs more memory |

## 4. The folders

```text
~/.swarmcafe/default/
  shared.db             the list of projects, #help, accounts that wait
  copies/               copies of shared.db from before its migrations
  sign-ins.json         as today, never in the settings repository
  settings/             the settings repository
    shared.yaml         limits, slots of the gates, the assistant's and the import agent's model
    shop/
      project.yaml      its repositories with their branches and which others each needs, team, channels, approval,
                        protected files
      requirements.md   what has to be observed when merging and releasing
      gates/            what isn't in an adopted repository
        check, verify   scripts
        gates.yaml      the tools, and how long each gate may be silent
        support/        files that the two need
  projects/
    shop/               swarm.db and its copies, github.db, a central copy of each repository,
                        worktrees, caches, runs, gates
```

An epic's folder has a worktree of each repository beside each other, also when there is only one:

```text
  epic-12/
    web/  api/          worktrees of the project's repositories
    gates/              from the epic's worktree of the settings repository
```

- Only the project's own `gates/` is checked out in that worktree, because agents see the whole folder. The central copy of the
  settings repository is in no container.

- A project has one repository or several. Each has a name in the project, which is the name of its folder.
- A project has a name: that of its first repository, or one that you give. It's unique in the swarm and written in lower-case letters,
  digits and hyphens.
- Tickets and messages are numbered in each project. Across projects, a ticket is called `shop 12`.
- Names of containers, gate runs and lock files contain the project, so that two projects never clash. An image belongs to one
  project. The assistant, the import agent and the trial of a new sign-in work before a project has an image. They get one with
  today's default tools, which belongs to no project.
- `limits` are shared, all of them. So are the slots of the gates. What a gate runs and how long it may be silent belongs to the
  project.
- A new project starts with today's default team and channels.
- These files replace `config.yaml`. What it has about models (the default provider, the difficulties, and the model that decides
  yes-or-no questions) belongs to the project's team, and so to `project.yaml`, as does the prefix of the branches. Where the whole suite runs
  (`where` of the gate `verify`) is there too and not in `gates.yaml`, which epics can change: only you change it (R8.5-2).
- `merge` is set for each repository, `approval` and `where` for the project. `where: project` needs a project with only one repository,
  on GitHub, because no repository's own CI has all of them together (`decision 71`).

**The settings repository**

- The swarm commits every change of it. Changes that you make by hand are committed when the swarm reads them.
- It's pushed after each commit once you've named a remote for it. A failed push stops nothing: you're told once in `#help`,
  and it's tried again with the next change and at the next start.
- Its documentation says that the remote has to be private.
- The swarm works on it like on a project's repository: a central copy, and a worktree for each epic of an imported project.

## 5. The process

- The class `Swarm` stays the loop of one project. A new outer loop owns the projects, and is the only thread that uses their
  cores. It goes through all of them, and waits only when none has anything to do.
- Shared by all, and given to each project's loop: how many coders it may still start, and which accounts wait.
- **Taking turns:** a free coder goes to the next project, round robin, that has work for one. The same holds for starting an
  epic when coders have too little to do, and for the slots of the gates. A project alone gets everything. Within a project,
  today's order holds.
- In each project one epic at a time goes through CI and Release, so two projects can merge at the same time. An epic that waits
  in the middle of its release is the exception (section 10).
- An error in one project's loop, such as an unreachable remote, never stops the others.
- An outage or a refused sign-in of a service that several projects use is told once, in `#help`, and once more when it's over. It's
  no longer told in each `#general`.
- An agent and its container belong to one project, since its worktrees are mounted there. Idle ones stay, as today, until the
  swarm stops or the project is archived. The container for questions to a model has no files of a project, so all share one.
- `#help` is a small chat of its own in the shared database, with the assistant as its only employee. It uses the same code
  as a project's chat, without `#general` and `#instructions`.

## 6. Starting

- `serve` refuses without Docker, and with a wrong `shared.yaml`. It starts without a project and without an account.
- `shared.db` is migrated first, and then each project's database on its own, with its own copy. One that can't be migrated, or is
  from a newer version, keeps only its own project from starting.
- A project whose settings are wrong doesn't start, and `#help` says what is wrong. The others do.
- New projects and new or removed accounts apply at once. Other settings apply from the next start.
- `swarmcafe check` looks at the shared settings and at each project, and says for each what is wrong. Without a project or an
  account it says so, and that is no failure.
- `swarmcafe login github` no longer needs a project first. Your own account covers every repository that it can reach. An app belongs
  to one owner of repositories, so there is one for each owner, and each of its tokens is for one repository. Both ways stay
  (`decision 66`).
- `swarmcafe login` works while the swarm runs. `swarmcafe logout <provider>` removes an account.

## 7. Adding a project

You give one address or several, each with its branch, to the assistant or with `swarmcafe projects add`. Then plain code checks, in this order:

| What | How | Refused with |
|---|---|---|
| it's a remote | no path and no `file:` address, no password in it | "a local folder can't be a project", or "leave the password out" |
| it's new | no other project has exactly these repositories and branches. One of them can be in several projects, such as a shared library | "it's there already as shop", or "shop is archived, unarchive it" |
| it can be read | `git ls-remote` | what Git said, in one line |
| the branch exists | the same answer | the branch's name |
| it can be written to | GitHub: the rights of the sign-in. Others: a dry run of pushing a new branch | "you can read it, but not push" |
| it can be merged | GitHub only: the way to merge is allowed, as `check` asks today | which setting has to change |

- **On GitHub**, the swarm uses its own sign-in over HTTPS, also for an address with SSH. When there is none for the owner yet, or
  the app isn't installed for the repository, adding says so, with the command or the link. What `main` requires is shown.
- **Any other remote** is reached with your machine's SSH access. Its Git LFS works over SSH too, if the server has
  `git-lfs-authenticate`. Proved with git-lfs 3.8.1 and an SSH server of our own: 5 MB went there and back unchanged. Without it, git-lfs
  tries HTTPS on the same machine and is refused. The newer `git-lfs-transfer` wasn't tried.
- Nothing asks for input: SSH runs in its batch mode. Each check has a time limit of 30 seconds.
- **Files in Git LFS** are fetched when the import fetches the repository for the first time, not before: a large repository would run into the limit
  otherwise. That fetch ends when nothing has come for 30 seconds. If it fails, the project is refused as above, with how to install `git-lfs`
  or what the server said, and nothing is left behind.
- When one of several repositories is refused, the project isn't added.
- A repository can be added to a project later. It's checked in the same way, and the import runs again for the whole project.
  Until that is done, the project works on as before.
- A refused project leaves nothing behind, neither here nor on the remote.
- Outside of GitHub, a dry run doesn't show whether the branch is protected. If the first merge is refused for that, the epic is Blocked with that
  reason, and you're asked. This is the builder's call: a real push would be seen by a team whose repository it is.

## 8. The import

1. The swarm fetches all repositories. The project is listed as "importing".
2. The import agent gets a container with the worktrees, which it can't hand anything in from, and a folder for its results. It
   reads what the repositories run already: justfile, package scripts, CI, build files and README.
3. It hands in one `check` and one `verify` for the whole project, their support files, the tools (base image, setup, caches) and
   the project's requirements.
4. The swarm builds the image and runs `check` in a container, then `verify` on your machine. The agent gets the results and
   can correct its files, at most 5 times.
5. When both pass, the project is ready. You're told what each runs and how long it took.

- **The requirements** are found, not asked: how the repositories depend on each other, what has to be merged, published or
  deployed before what, who has to approve, how commits and merge requests are written. The sources are CI and release
  workflows, package files, `CODEOWNERS`, contribution guides and the history. For each it says where it found it. Only what it
  can't find and what matters for merging is asked, once, in the project's `#general`. The project doesn't wait for the answer.
- **They keep being learned:** when a merge is refused or somebody states a requirement, the dev lead adds it. The dev lead and
  the coders get the text with their work. You can read and change it.
- **It never leaves out, loosens or skips a test.** `check` is what is fast, and `verify` everything there is.
- **A failure of its own** is a missing tool, a wrong command or a missing service. It has to put that right itself.
- **`verify` uses the tools that your machine has**, as every whole suite does today. The agent can't install anything there. When
  something is missing, the import stops and says what you have to install.
- **Tests that fail on the branch itself** end the import too. They become the project's first epic, with one story that names
  them. It's Ready at once, and no other epic of the project starts until it's merged or cancelled (`decision 69`). What is
  saved says that it comes from the import, not from a yes of yours.
- **Without any tests**, the two run what there is, such as the build and the linter, and you're told.
- **When it can't get them to run**, the project stays in the list as "import failed". `#help` says what was tried and what is
  missing. You can answer there, and the import starts again with your answer.
- The worktrees' content is checked after each gate: neither the import nor a gate may change a file that is in Git. The suite of an epic
  fails when that happens, so the import agent has to have such a gate work on a copy.
- It's killed and restarted like any run. After a restart of the swarm, an unfinished import begins again.
- What a repository with a `swarm.yaml` has already (section 9) is used as it is.

**How gates run outside of the repository.** The working folder is the epic's folder, with all repositories and `gates/` in it,
so tests across repositories work. A pass counts for the same gate, command and content, and the content is that of all
repositories and of `gates/`. So a changed `verify` never counts as passed.

## 9. Imported and adopted

| | Imported | Adopted |
|---|---|---|
| `check`, `verify`, tools | settings repository | its own repository |
| `Swarm-…` lines in commits | none | yes |
| Protected files | no | yes |
| Team, models, channels, approval | settings repository | settings repository |

- **Adopting is for each repository.** In one project, yours can be adopted while your company's stays imported.
- **What makes a repository adopted is the file `swarm.yaml` in it**, with its gates and tools. It's looked up in the commit that is
  worked on. So adopting takes effect with the merge, and the adopting epic is already tested with its own gates. Coders change
  it like any other file, as they change `gates/` of an imported project.
- Which files are protected stays in `project.yaml` (R9.2-1), so no epic can change that. It can name only files of adopted
  repositories.
- A project's `check` is the `just check` of each adopted repository, and then the script in `gates/` for everything else. The same
  goes for `verify`. When a project's only repository is adopted, no script is left there.
- An agent keeps the image that its container started with. When an epic needs another one, because it changed the tools, it gets
  agents that start with that image. Idle ones with an image that nothing needs any more go.
- With several repositories, the base image comes from `gates.yaml`, and the setup lines of each adopted repository are added.
- **To adopt**, you tell the assistant or the project's product manager. That creates an epic with a fixed text, which
  names the repository, because this epic is about nothing else: move the
  repository's part of the gates and the tools into it as `just check`, `just verify` and `swarm.yaml`, and leave them doing
  the same. It's Ready at once and goes through every step.
- One task adds all of it to the repository, so no commit has `swarm.yaml` without its gates. From then on the part in `gates/` isn't
  used for it any more, and a second task removes it there.
- Other epics that are under way keep the `gates/` folder in their own worktree, until `main` is brought into them. If `swarm.yaml`
  is ever taken out of `main` again, the import runs again for the project.
- An image belongs to the tools it was built from, and is built when a run first needs it. If the build fails because of what an
  epic changed, that counts as its failed check.
- **Without the `Swarm-…` lines**, the swarm keeps in its database what they say: which commit belongs to which ticket and
  work, whether it's unfinished, and what CI fixed with it. It's saved before the branch moves, because after a crash the swarm
  finds a commit that wasn't handed in yet by these lines today. It uses the database for adopted projects too, so there is one
  way. The lines are then only for people who read the history.
- **Commits are from you**, as author and as committer, in every project. The name and the address come from your machine's Git
  settings, and a project can have others. When there are none, adding a project asks for them. Which employee did it is in the
  database, and in adopted projects also in the `Swarm-…` lines. The code that reads the author back reads the database instead.
  This also holds for the epic's one commit in `main`. Whether a merge request, its answers and its merge are in your name or an
  app's depends on how you signed in.
- **Somebody else's commits** are told by what the swarm has pushed, never by the name in them, since both can be yours.
- The message of an epic's commit in an imported repository has no `Swarm-…` lines, `Swarm-Fix` included. It follows what the
  requirements say about messages.
- The branches of epics and of drafts are pushed, as in step 6. Their prefix is a setting of the project, and the import suggests one
  that fits the requirements. The hidden ID in what the swarm writes on GitHub stays, since it's not in the repository.
- Protected files of an imported repository can't be set. The settings say why.

## 10. An epic in several repositories

- An epic works in all repositories of its project and, unless all it needs is adopted, in the settings repository.
- **The epic and its stories name no repository.** They say what the product should do. **A task works in one repository**, and says
  in which (`decision 65`). `gates/` counts as one. An epic that needs three repositories has at least three tasks, and each moves
  through its steps on its own.
- **A version of an epic names one commit for each repository.** It has one ID, and one more for the content. The workflow and
  the database keep working with these two. A task's version changes the commit of its own repository only.
- Agents see only the project's `gates/` folder of the settings repository, never another project's settings, nor `project.yaml`.
  So no epic can change its own team or approval.
- A task's check runs with all repositories as the epic has them, and has to pass. So the dev lead orders the tasks for that: first
  `api` offers something new, then `web` uses it, then a gate tests it.
- The swarm refuses to hand in a task that changed another repository, and says which files.
- `main` of all is brought in together. A conflict is solved in a task of the repository that has it.
- **`web` is built against the `api` beside it**, before that is merged or published. The link between the two belongs into `gates/`
  and never into a commit of `web`.

**Nothing is merged before everything is ready.** The product manager, the dev lead and the QA lead review the epic as a whole, over
all repositories. The whole suite passes with all repositories together. Each repository that the epic changes has its merge request, and each
has the approvals that it requires.

**A repository's own CI** has to pass before that repository is merged, not before the first merge (`decision 67`). `web`'s CI may need the
new `api`, and is run again once that is merged. Until then, its failure is no finding. When a repository depends on no other one
of the epic, its CI is already awaited before the first merge.

**Then the epic is released:**

- Without anything special, the repositories are merged right after each other, those first that others depend on.
- When something has to happen in between, the dev lead plans it as **release tasks**, which belong to the epic and build on each
  other. Each works in one repository, like every task, only a wait in none. The dev lead does that before the epic's review ends, from the project's requirements, so the plan is reviewed too.

```text
  task 15   api   merge
  task 16         wait until @company/api 2.3 is published
  task 17   web   set the version to 2.3, update the lockfile
  task 18   web   merge
```

| Release task | Who | Done when |
|---|---|---|
| merge | the swarm | `main` of the repository has it |
| wait | the swarm | a command from the plan succeeds, or you say that it's there |
| change | a coder | it passed code review, QA review, check and the whole suite, and the merge request is approved again |

- The command of a wait runs every 5 minutes in the container of an idle coder, as a check without an agent does, and isn't given the
  sign-in either. It needs no slot.
- A change is only for what couldn't be prepared before. If it needs more than was planned, you're asked.
- The task of the wait says what it waits for. Meanwhile the epic gives up its turn, and other epics go through CI and Release, unless they
  change a repository that this one still has to merge (`decision 61`). Afterwards it takes the next turn that is free, before any epic that
  hasn't merged anything yet.
- A merge is refused when `main` of its repository isn't the one that was tested. What the epic itself has merged before counts
  as expected. If `main` moves in the very moment of the merge, step 6's exception holds: it's merged, and you're told.
- **Before the first merge**, everything is as in step 6: the epic goes back to CI, or to In Progress for a conflict or requested changes.
- **After the first merge**, the epic stays in Release (`decision 63`, `decision 68`). Only what isn't merged yet is brought up to date and
  tested again. A conflict, a requested change or a real problem in CI becomes a further change task of that repository, with
  everything the table asks of one. Somebody else's commits block the epic and you're asked, as always. Imported ones become such
  a task too, and after a drop the repository's CI runs again.
- **Merged by hand:** once the epic is ready, a repository that somebody else merged counts as merged, and the epic is done with the
  last one. Before it's ready, the epic is Blocked, and you're told that a part of it is in `main` without the full review.
- **A merge that GitHub or the remote refuses:** for a reason that neither the team nor CI can change, such as a protected branch, a
  missing right or a way to merge that isn't allowed, the epic is Blocked and you're asked (`decision 64`). After your answer it's
  tried again. For any other reason, such as an open conversation, the swarm tries again by itself, as in step 6.
- Nothing is taken back by itself. When it can't go on half way, the epic is Blocked, and you're told what is merged and what isn't.
- Cancelling an epic that has merged something already leaves that in `main`, and you're told so first.
- The settings repository is on this machine. What the epic changed in `gates/` is merged right after its first repository, so that
  other epics are never tested with old gates against the new `main`. The dev lead plans the epic so that the gates pass at each
  point where it waits.
- A crash at any point is finished by the next start.

## 11. Merge requests

**On GitHub**, step 6's connector stays. Each project has its own `github.db`, and an epic has a pull request in each repository
that it changes, with a link to the others.

**Comments** (`decision 46`). Who counts stays as in step 6, and the dev lead still answers every question. New is what happens with a
comment or a review that wants something changed. A model sorts it before the epic moves:

| It is | Such as | What happens |
|---|---|---|
| small | a name, a missing test, a clear mistake | it becomes a finding, and the epic goes back as today |
| unclear | it can be meant in two ways, or contradicts another one | you're asked in the chat what to do |
| large | it needs much rework, or changes the direction | you're asked. If you agree, the product manager changes the stories with you first (`decision 70`), and then the dev lead plans anew |

- When the model isn't sure, it's not small.
- The epic waits while you're asked, and isn't merged. The one who commented gets an answer that it's being looked at, and later
  what was decided.
- A review that requests changes without saying which is still asked about on the pull request, since there is nothing to sort yet.

**On any other remote** there is no service that the swarm knows. `main` is fetched from there, and a finished epic is pushed to it.

- The push names the version of `main` it was tested with, so it's refused if `main` has moved.
- The local stand-in keeps the merge requests, in one file for each project. Approvals are given in the chat.
- After a crash, the next start fetches `main` and sees whether it has the epic.
- One project can have repositories of both kinds.

Everything about the project's folder goes: `repo/folder.py`, `FolderSeen`, "in the way", and the texts about it.

## 12. A used-up account

- When one agent hits the limit of an account, all agents that work with it are halted at once, in all projects. So is a
  question for a model. Nothing counts as failed, and no try is used up.
- **Halted** means: the run ends without a result. The session's files are kept on the machine before the container's home is
  emptied, and the worktree and the open work stay. The agent is idle then, as after any run. The time of the pause
  doesn't count towards the run's limit. A halted coder doesn't take a coder's place, but its worktree stays its own.
- A gate that is running for it goes on, and its result is there afterwards.
- `#help` gets one message for all projects: which account, since when, until when, and what you can do. If you're needed for
  nothing else, there is no other message.
- **It goes on** when the limit resets, when you sign in with a different account, or when the account works again because you
  loaded it up. The swarm notices the last one by a small request every 15 minutes, to the model that was refused. A limit
  always counts for the whole account, also when only one model has reached it.
- Then the same session continues, in the container of any free agent of that employee, or of a new one. It's told that it was paused, that its last command may have stopped half
  way, and to go on without repeating what is done. Halted agents come before new work.
- A halted agent survives a restart of the swarm. If its session can't be continued, the work starts over from what is in the
  worktree, as after a crash today, and the run's record says so.
- If its work has moved on meanwhile, such as by cancelling, it's ended instead.
- A refused sign-in is handled the same way, but only a new sign-in ends it.
- There is one account for each provider. A new sign-in replaces it.

**What the trial showed** (`.cache/spike/session-resume/`, ACPX 0.27.4, adapter 0.119.2, Claude Code 2.1.357): an agent was
killed in the middle of its second of three commands. A prompt with a made-up token was refused and did no harm. With the real
sign-in, the same session continued through `session/resume`, knew what it had been told, repeated nothing that was finished,
and ran the interrupted command again.

**What the proof in the build showed** (`.cache/spike/other-container/`, the swarm's own image, Sonnet with low effort): a session that was stopped in one
container continued with `session/resume` in a second one. Two folders are kept for that, `~/.acpx/sessions/` without its lock files and
`~/.claude/projects/`, and put back at the same paths, with the same working directory. The agent knew what it had been told, repeated nothing that was
finished, and ran only what was left of the interrupted command.

**Not covered:** a real usage limit and a second real account. They can't be tested without waiting for them, so their messages are scripted.

## 13. The assistant and `#help`

- It answers every message in `#help`. It knows the documentation of swarm.cafe, the list of projects with their states, what each
  waits for, and the accounts.
- It can add a project and start an adoption. It can't archive, delete, change settings, or read a project's code or chat.
- It never takes a token or a password. When a message looks like one, it says that it should be replaced, and where to sign in.
- Without an account, code answers with a fixed text: what is missing, and how to sign in.
- Employees of a project neither see nor search `#help`, because it names other projects (`decision 60`). You can search everything.

## 14. Archiving and deleting

- **Archive:** a merge that is running is finished. Everything else is halted as in section 12, and nothing new starts. The project is
  hidden from the list, and still readable. Its containers, images and caches go.
- **Unarchive:** the remote is checked again as in section 7, and work continues.
- **Delete permanently:** only an archived project, and only with its name typed as a confirmation. The database with all its copies, the copy of the
  code with all branches, runs, caches and its folder in the settings repository go. The remote isn't touched. Older versions of its
  settings stay in the settings repository's history, and you're told so.
- A deletion that breaks off is finished by the next start.

## 15. Until the website is there

```text
swarmcafe projects                              all of them, with their states
swarmcafe projects add <address>#main [<address>#develop …] [--name shop]
swarmcafe projects add-repository shop <address>#main
swarmcafe projects adopt shop [web]
swarmcafe projects archive|unarchive|delete shop
swarmcafe projects backup <address>             the remote of the settings repository
swarmcafe chat --project shop …                 without it: #help
swarmcafe tickets --project shop …
```

- They work while the swarm runs, in the way that `swarmcafe chat` does. Step 5 removes them.
- Behind each is a function that the website will use, also for: the state of an import, the accounts, and signing in without a
  terminal, by showing a link and taking the code.

## 16. How it's tested

- `check` and `verify` never ask a model. A scripted agent plays the import agent and the assistant.
- Repositories on GitHub are played by step 6's fake GitHub, with several repositories. Other remotes are served by `git daemon` on
  the machine, because a folder is refused.
- Databases are recorded for the new versions, and a namespace of step 6 is recorded and taken over (section 2), once on GitHub
  and once in a folder.
- `just github-tests` was to run before the push, because the connector changes. The owner decided to push without it.
- `just try-task <repository> <task-file>` (`checks/try_task.py`) keeps taking a folder of yours, which it gives to its namespace as
  the project today. It serves a copy of it in the same way, so the repository still stays as it is.
- Crashes are tried at every point where something is saved: adding, importing, pushing `main`, halting, continuing, archiving and
  deleting, and between the merges of an epic.
- The tests have a Git identity of their own, because GitHub's machines have none.
- `check` is ended after 30 minutes instead of 15, and `verify` after 120 instead of 60. The owner asked for higher limits after
  GitHub had stopped `check`: its machines have only a few cores, and this step adds many tests that start whole swarms.
- `e2e-tests`, only when the owner asks for them: the import on small repositories of different kinds (Node, Python, Rust, one without
  tests, one with failing tests), and a halted session in real containers.

## 17. Done when

- A swarm without a project starts, and you get an answer in `#help`. Without an account you get the fixed text.
- Two projects are added while it runs, and a scripted epic is merged in each at the same time. Nothing of one shows up in the
  other: messages, tickets, search, prompts and files.
- An epic that changes two repositories is reviewed as a whole and merged in the planned order, with a wait and a change in between.
  Before the review is through, neither `main` has anything of it. Each task changed one repository. Killed at any point, it's finished after the restart.
- The requirements of a repository with a release workflow are found by the import, in `e2e-tests`.
- After an import and a merged epic, the imported repository contains nothing of the swarm, in files and in commits, and the
  commits are from you.
- An epic of an imported project that changes the code and `check` together is reviewed, tested and merged with both. Cancelled, it
  leaves neither.
- Each address that is refused in section 7 gives its reason and leaves nothing behind.
- A repository without `check` and `verify` has both after the import, and they run. One with failing tests has its first epic.
- An adopted project runs with the gates in its own repository.
- With a used-up account all its agents halt, one message comes, and after another sign-in the same sessions finish their work.
- A namespace from before this step goes on as the first project, with every message, ticket and review.
- A comment that wants a large change on a pull request changes nothing until you've agreed.
- An archived project can be continued, and a deleted one leaves only what section 14 names.

## Decisions and the pages they change

The pages and rules are those that applying the decisions really changed. They differ from what was planned where another rule already carries a
decision, where a rule changed with another decision, or where a decision got a rule of its own.

| Decision | Pages and rules | What it means for the code |
|---|---|---|
| `decision 41`: Each project has a team of its own | R2.1-9, R2.2-2, R3.1-1, R3.1-2, R3.4-1, R3.6-1, R3.7-1, R4.3-1, R4.9-1, R8.1-1, R8.1-4, R8.3-1, R12.2-3, design/README.md | sections 4 and 5 |
| `decision 42`: An assistant answers in #help and adds projects for you | R2.1-10, R3.1-4, R5.1-5, design/README.md | section 13 |
| `decision 43`: A project is imported without changing it, or adopted | R8.4-1, R9.2-1, R9.3-1, R9.3-2, R9.3-3, design/README.md | sections 8 and 9 |
| `decision 44`: Every project is imported first, and adopted later as a normal epic | R9.3-1, R9.3-2, design/README.md | section 9 |
| `decision 45`: The projects' settings are kept in a repository of the swarm | R9.4-1, R9.4-2, R9.4-3, R10.12-1, design/README.md | section 4 |
| `decision 46`: Only small comments on a merge request are addressed without you | R4.10-3, R7.4-1, R7.4-4, R7.4-7, R7.4-9, R7.4-10 | section 11 |
| `decision 47`: Fixing tests that already fail is the first epic of an imported project | R4.2-2, R9.3-4 | section 8 |
| `decision 48`: A used-up account halts its agents, and they continue as if nothing had happened | R11.2-2 | section 12 |
| `decision 49`: Projects take turns when they wait for the same thing | R8.3-2 | section 5 |
| `decision 50`: A project can be archived, and an archived one permanently deleted | R9.5-1, R9.5-2, design/README.md | section 14 |
| `decision 51`: One website for all your projects, and it opens without any | R1.2-5, R3.1-4, R10.1-7, R10.3-1 | section 6. The pages are step 5 |
| `decision 52`: A project is a Git repository on a remote, never a folder on your machine | R9.1-8, R9.3-5, T9.1, T7.4 | sections 7 and 11 |
| `decision 53`: Provider accounts are managed in Settings, and the chat tells you when one is missing or used up | R1.2-5, R10.12-3, R11.2-2, R11.2-6 | sections 6 and 12. The page is step 5 |
| `decision 54`: `serve` refuses to start without Docker | R1.2-6 | section 6 |
| `decision 55`: An epic can work in several repositories, the settings repository included | R4.1-5, R9.4-4 | section 10 |
| `decision 56`: What goes into a project's repository is in your name | replaced for the sign-in by `decision 66`. For commits: R9.1-1 | section 9 |
| `decision 57`: A project can have several repositories from the start | R4.10-3, R7.3-1, R7.4-2, R9.1-1, R9.3-1, R9.3-5, R9.4-1, R9.5-2, design/README.md | sections 4, 7 and 10 |
| `decision 58`: An epic is merged only when all of it is reviewed and ready, then in the order that its repositories need | R4.1-2, R4.4-2, R4.4-5, R7.4-11, R7.4-12 | section 10 |
| `decision 59`: A project's requirements for merging and releasing are found by the import | R9.3-6, R7.4-11 | section 8 |
| `decision 60`: A project's employees don't see #help | R3.1-4, R3.2-2, R3.2-3 | section 13 |
| `decision 61`: An epic that waits in the middle of its release lets others through | R7.4-6 | section 10 |
| `decision 62`: The epic that adopts a repository is Ready at once | R4.2-2, R4.2-3, R8.4-1, R9.2-1, R9.3-2, R9.3-3, design/README.md | section 9 |
| `decision 63`: A half-merged epic stays in Release when `main` moves | R7.4-2 | section 10 |
| `decision 64`: A merge that is refused for good blocks the epic | R7.4-2, R7.4-13 | sections 7 and 10 |
| `decision 65`: A task works in one repository, and epics and stories name none | R4.1-6 | section 10 |
| `decision 66`: You sign in to GitHub with an app or with your own account | R9.1-9 | section 6 |
| `decision 67`: A repository's own CI has to pass before that repository is merged, not before the first merge | R7.4-1, R7.4-11 | section 10 |
| `decision 68`: After its first merge, an epic stays in Release whatever comes up | R7.4-3, R7.4-7, R7.4-14, R9.1-7 | section 10 |
| `decision 69`: The epic that fixes failing tests is Ready at once and comes before all others | R4.2-3, R9.3-4 | section 8 |
| `decision 70`: A large change that is asked for on the merge request changes the stories first, with your yes | R4.2-7, R7.4-9 | section 11 |
| `decision 71`: Only a project with one repository can turn off verify on your machine | R8.5-1, R8.5-3 | section 4 |
| `decision 72`: The older rules follow what several repositories, importing and adopting changed | R4.4-1, R4.2-8, R4.1-6, R2.1-10, R9.2-3 | none, the code follows them already |

With `decision 41`, R7.4-6 ("One epic at a time goes through CI and Release") is meant for each project. Applying `decision 61` says so in the rule.

## 18. Other documents

- **Architecture:** `overview.md` ("One process, one database"), `data.md`, `repository.md`, `agents.md`, `scheduling.md`, `chat.md`,
  `connectors.md`, `workflow.md` (section 7, the models) and `testing.md` (what `e2e-tests` test, and `try-task`).
- **`docs/implementation/`:** the build order, and `workflow.md` with its models `workflow.tla` and `epics.tla`, which hold for each
  project. Section 10 changes all three, and the constraints in `src/swarm_cafe/store/schema.sql` with the same names:
  - Release tasks are open from their planning in the epic's review until the epic is merged, and are worked on in Release.
    `NothingOpenInReview` and `TaskBuildsInItsStory` refuse both today.
  - An epic that waits in the middle of its release is in Release without having the turn, which `OneEpicAtATime` refuses today.
  - `MergedOnLatestMain` holds for each repository, and what the epic itself has merged before counts as expected. So does
    `MergedIsWhatPassed`, also for what is tested again in Release. The exceptions that step 6 gave them hold for each repository.
  - `epics.tla` gets one more reason why an epic waits: the middle of its release.
  - From Release, an epic can be Blocked with a question (`decision 64`, or when it can't go on half way), and a half-merged one can be
    cancelled without going back to CI. `EpicReleaseIsUndisturbed` and the transitions `ask` and `cancel` refuse that today.
- **Epics that are Ready at once** (sections 8 and 9) have no way out of Backlog today: `agreed` needs your yes to the text, and
  `proposal-approved` an approved improvement. They get one in the same documents and the machine. Your yes is saved together with
  the epic, as for an improvement, because `YouAgreedToThisVersion` needs it.
- **`checks/untested.toml`:** the rules whose pages come with step 5, such as those of `decision 50`, `decision 51` and `decision 53`.
- The example of the settings in the build order ("This repository as a project") is replaced by the new files.
- **Briefs:** `tasks/step-5-website.md` gets
  the removal of `swarmcafe projects`. `tasks/step-7-engineering-manager.md` loses the message about uncommitted changes in the
  project's folder, and T9.1 with it. The worktree of step 5 has edits of the same briefs and of the build order that
  aren't committed, so its rebase has to bring the two together, and drop the decisions that are recorded here.

## 19. Calls that the owner hasn't ruled

They were shown to the owner in the approved design: which features need adopting, that team and models stay in the settings
repository, and the temporary commands. The following were made while writing it:

- Release tasks, their three kinds, and that the dev lead plans them before the epic's review ends (section 10).
- The project doesn't wait for your answers about its requirements (section 8).
- `swarm.yaml` marks an adopted repository (section 9).
- A CI that needs no other repository of the epic is awaited before the first merge already (section 10).
- A model sorts the comments, and what it isn't sure about goes to you (section 11).
- How a swarm that has a project already is taken over (section 2).
- A limit of one model halts the whole account (section 12).
- Outside of GitHub, the write access is only proved by a dry run (section 7).
- The swarm notices a loaded-up account by a small request every 15 minutes (section 12).
- The assistant can't archive or delete (section 13), and deleting needs the project's name (section 14).
- The import corrects itself at most 5 times (section 8).

## 20. Left to the builder

The tables and names in the code, how the outer loop wakes up, the texts, the order of the tasks. A sensible order: the two
proofs (a session in another container, Git LFS over SSH), remotes without the folder, versions with several repositories, comments,
then folders, databases and the takeover, the outer loop with turns, `#help`, adding and importing, halting accounts,
adopting, archiving.
