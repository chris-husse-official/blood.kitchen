# Step 2: a real agent builds one task

Brief: `tasks/step-2-one-task.md`. Builds on step 1 (`bbb746e`).

## 1. Intent

A real Claude coder takes a task, builds it in its epic's worktree, passes check and hands it in. Scripted reviews approve
it, plain code merges it into its epic's branch, and the next task starts in the same worktree with the build output still
there. Until now only scripted epics ran. This is the first step in which swarm.cafe does real work, and everything later
(all roles, the chat, the website, GitHub) stands on it.

**Goals**

- The brief's five points under "Done when", each shown by a test.
- The owner can try it on a repository of their own, with `just try-task`.
- Whatever stops, fails or is killed, the task still gets built and nothing keeps running.

**Not goals:** reviews by real agents, all roles but the coder, choosing what runs next, bringing in `main`, pushing, the
chat, the website, GitHub, a second provider.

**It would be a failure if** an agent could reach the owner's files or services, if a stop, a crash or a usage limit
pushed a task towards being stuck, or if check passed for the coder and failed at the merge for a reason other than the code.

## 2. Decisions taken in the brainstorm

| Id | Decision | Source |
|---|---|---|
| B1 | A task is created by tests and by a developer command, `just try-task`. No new product command for it. | owner, scope question 1 |
| B2 | A task goes as far as the merge into its epic's branch. The dev lead's and QA's approvals are scripted. | owner, scope question 2 |
| B3 | Check on merged code runs in a container of its own, without an agent and without a sign-in. | owner, scope question 3 |
| B4 | One new command, `swarmcafe remove`, removes a namespace with everything in it. | owner, scope question 4, `decision 11` |
| B5 | Claude is the only provider for now. | owner: "just one provider for now, i dont have any other" |
| B6 | The difficulty levels and their models are set in the config YAML. | owner: "these need to be settable in the project config YAML" |
| B7 | A model can carry its effort, as in `opus high`. | owner |
| B8 | The config YAML is per user, outside the project's repository. | owner: "for now we can make it per user settings" |
| B9 | A coder may work 60 minutes on a task, changeable in the YAML. | owner, scope question 8 |
| B10 | The maximum number of coders is enforced here. A coder's change to a protected file is refused at the hand-in. Any Git repository works, a local one too. | proposed with question 8, answered "ok" |
| B11 | No other open work is taken in. | owner, question 9 |
| B12 | A fresh container for every run and every gate. | owner, question 11 |

Everything else in this document is a call of the session. The ones worth the owner's look are in section 14.

## Decisions and the pages they change

| Decision | Planned pages and rules | What it means for the code |
|---|---|---|
| `decision 11`: `swarmcafe remove` removes a namespace and everything in it | T1.1 | the command `remove` of section 4 |

## 3. Approaches

- **A fresh container for every run and every gate (picked).** One way to run a gate, and one way to clean up: remove the
  container. Nothing carries over but the worktree and its build cache. It costs a container start each time.
- **One container per epic that stays.** No start-up time, but leftovers reach the next coder, against `agents.md` §1, and
  the sign-in is within reach of the project's tests.
- **A fresh container per run, with the coder's check inside it.** One container fewer, but check runs in two ways, and
  can pass only because of what the coder changed in its container.

## 4. The commands

`swarmcafe` is the entry point of the Python package. Every command takes `--namespace <name>`, `default` without it. A
name consists of letters, digits, `-`, `_` and `.`, and doesn't start with a `.`. `slots` is refused, since that folder
belongs to all namespaces (section 5).

| Command | What it does |
|---|---|
| `auth claude` | takes a long-lived token (the output of `claude setup-token`, pasted or through standard input), tries it with one short request in a container, and only then saves it |
| `check` | says for the settings, Docker, the image's settings, the project's repository and the sign-in whether they're ready. Exit 1 when one isn't |
| `serve` | starts the swarm: the same checks first, then recovery (section 11), then work |
| `remove` | removes the namespace and prints what went. Refused while the swarm runs |

- A refusal says what's wrong and what to do about it, on standard error, exit 1.
- `serve` creates a new namespace's folder and settings, and then opens the database's lock before anything else. The lock
  file holds the process id, the machine's name and the folder it was started from, so a second `serve` can say where the first one runs.
- One Ctrl-C: no new work starts, running agents and gates are stopped, their work is saved as in section 11, the
  containers are removed, exit 0. A second Ctrl-C ends the process at once. The next start cleans up.
- `remove` takes away the namespace's folder (section 5), its containers, networks and image, which carry the label
  `cafe.swarm.namespace=<name>`. It touches nothing without that label or outside that folder.

## 5. Settings and sign-ins

```text
~/.swarmcafe/
  slots/<gate>/<n>.lock          the machine's slots, over all namespaces, each with <n>.holder: who has it
  <namespace>/
    config.yaml                  the settings
    sign-ins.json                mode 0600
    swarm.db                     and its lock
    runs/<run>.ndjson            what happened in a run
    gates/<gate run>.log
    repo.git/                    the central copy
    worktrees/<n>/               each with <n>.epic beside it: whose it is
    sockets/                     one for each run
    cache/<name>/                package folders, such as Cargo's
```

A new namespace gets a `config.yaml` with these defaults and comments:

```yaml
project: null                    # a path or an address of a Git repository
main_branch: main
branch_prefix: swarm/
protected: []                    # globs, such as docs/design/**

default_provider: claude
providers:
  claude:
    difficulties:                # any names; an employee's difficulty is looked up here
      high: fable high
      medium: opus high
      low: sonnet medium

employees:
  - name: coder
    role: coder
    difficulty: medium           # or: provider: claude, model: opus xhigh

limits:
  coders: 2                      # at once
  coder_minutes: 60
  answer_minutes: 15             # answers and reviews

gates:
  check:
    command: just check
    slots: 1                     # on this machine, over all swarms
    silence_minutes: 10

tools:
  base: debian:trixie-slim       # a Debian or Ubuntu image with the project's tools
  setup: []                      # shell lines, run as root when the image is built
  caches: {}                     # variable: name, such as CARGO_HOME: cargo

name_servers: []                 # for containers; empty: the machine's own when they're public, else 1.1.1.1 and 9.9.9.9
```

- A model is `<model>` or `<model> <effort>`. The provider says which models and efforts exist. For Claude those are
  `low`, `medium`, `high`, `xhigh` and `max`. Without an effort, the provider's own default applies.
- An employee has either `difficulty`, or `provider` and `model` together. Anything else is refused.
- An unknown key, difficulty, model or effort is refused with its place in the file and the values that exist.
- The file is read once, at the start.
- It's read with PyYAML, the only new Python dependency.
- When swarms set different numbers of slots for a gate, a swarm only takes one of the first `slots` lock files. So the
  machine never runs more than the largest number set, and no swarm starts a run beyond its own.

## 6. The worktree manager

Plain code on the machine, and the only one that runs a Git command that writes. Every Git command runs with hooks off,
without the user's or the system's settings, and with the central copy given explicitly, so that nothing in a worktree
decides what runs. A `.git` found below the top of a worktree is refused at the hand-in, except in what Git ignores: build
output may contain one, and it's never committed.

- **The central copy** is a bare clone of `project`. It fetches the project's main branch at the start and when an epic
  starts. Nothing is ever pushed in this step. It can be a local path, a public address, or one over SSH with the owner's
  own keys. A private address over HTTPS is refused with that explanation, because signing in to GitHub or GitLab is step
  6. So is an address with a password or token in it, because agents can read the central copy's settings. `swarmcafe
  check` says so too, and also when `main_branch` doesn't exist there.
- **An epic's worktree** is taken when its first task is taken, a free one first, otherwise a new one. The epic's branch
  starts from `main` then. `repository.md` §2 and §4 have both happen when the epic is started. That comes with step 3,
  where the product manager checks an epic against `main` and changes the protected files on its branch. The worktree is
  free again when the epic is Done or Cancelled. What Git ignores stays in it for the next epic.
- **A small worktree** has the source and no build output, for runs that only read. In this step only tests use it.
- **Before every run** the ticket's branch is checked out, and changed and untracked files are removed, but not ignored
  ones.
- **Branches:** `swarm/epic-<id>` and `swarm/task-<id>`. A task's branch starts from its epic's branch when a coder takes
  it, or goes on where it was. It's removed once it's merged. No branch without the prefix is ever changed.
- **When the epic's branch has moved** since the task's branch left it, because another task was merged while this one was
  blocked, the manager merges it into the task's branch before the coder starts. A conflict is left in the files with both
  sides marked, and the coder is told which files. A hand-in with such marks left is refused. So a task already contains
  the epic's branch when it's reviewed, and a conflict at the merge itself is the exception.
- **Commits** carry the name of the coder whose work it is (`swarm` when one only brings the epic's branch in), an address
  that doesn't exist, and the line `Swarm-Ticket: <id>`. A coder's own also have `Swarm-Work: <id>`, and unfinished work
  has `Swarm-Unfinished: yes`. The commit that merges a task and the one that brings the epic's branch into it belong to
  no piece of work, so they have neither. By these lines the manager recognises after a crash what it had already done.

## 7. Containers

Each run and each gate has two containers:

1. **The network's owner:** its only process sets the firewall rules in its own network and then sleeps. It alone has the
   right to change them (`NET_ADMIN`).
2. **The agent or the gate**, which joins that network. It only starts once the rules are set. If they can't be set, it
   doesn't start.

The rules refuse every address of the machine (read when the container starts), the private, link-local, carrier-grade
and multicast ranges, and IPv6. Everything else is allowed. So agents reach the internet, but no service of the machine,
of its containers or of its local network. Nothing on the machine changes.

Names are looked up at `name_servers`. A name server with a private address, such as a home router, is behind these rules,
so the machine's own servers are only used when they're public. A private one in the settings is refused with that reason.
The machine's own are those in `/etc/resolv.conf`, or in `/run/systemd/resolve/resolv.conf` when the first one only names
systemd's local server, as on this machine.

The second container has: the owner's user and group ids, no capabilities, no new privileges, an empty home folder of its
own, the worktree at the machine's path, read-only the central copy and the worktree's `.git` file, the cache folders of
`tools.caches` at the machine's path with their variables set, and the swarm's tool. An agent also gets the socket of its
run and its provider's sign-in as an environment variable. A gate gets neither.

**The image** is built from `tools.base` and `tools.setup`, plus Node, ACPX and Claude at pinned versions and the swarm's
tool. Its name is the namespace and a hash of all that, so it's only built again when one of them changes, and `remove`
never takes away the image of another namespace with the same tools. When building fails, `serve` doesn't start and shows
the end of the output.

## 8. Agents

The runner starts `acpx` in the container: a new session, the effort, then the request. Its output, one JSON message per
line, goes to the run's file as it arrives, together with the swarm's own lines (reminders, waiting, the end). The sign-in
is blanked out if it ever appears.

- **A provider** is a small adapter: how ACPX starts it, its models and efforts, how its sign-in is passed and tried, and
  how its errors read (a usage limit and when it resets, a wrong sign-in, a passing problem). `claude` is the only real
  one. `scripted` is only in tests: an ACP agent that follows a script and uses the same tool as a real one.
- **A coder is given** its role's instructions, the project's `AGENTS.md` or `CLAUDE.md` through its provider, the task
  with its plan, story, reviews, answers and the last check's output, and what it has to hand in.
- **It ends** when the hand-in or a question was accepted. An agent that stops without either is reminded once in the
  same session. Then the run has failed.

### The tool

`swarm` in the container talks over the run's Unix socket. Each run has a socket of its own, and that's how the swarm knows
who is asking: there is no name or key an agent could give.

| Command | Who | What it does |
|---|---|---|
| `swarm ticket [<id>]` | everyone | shows a ticket of the epic, without an id the run's own |
| `swarm ask <role> <text>` | everyone | hands in unfinished work and ends with a question |
| `swarm check` | coder | runs check on the worktree as it is, and shows its output |
| `swarm hand-in --message <text> --test <rule>=<test> …` | coder | section 9 |

Every other command of `agents.md` §5 is refused with "your role can't do that" or, for the chat's, "this comes later".
The scripted reviews in tests use the core directly, since the reviewers' commands belong to step 3.

## 9. From the hand-in to the merge

**Handing in:** the worktree manager looks at everything that changed since the epic's branch. It refuses a protected
file, a nested `.git`, conflict marks left from section 6, a missing message, a rule without a test or a hand-in without
any change, and says which.
Then check runs on it. If check fails, the hand-in is refused with its output, nothing is committed, and the coder goes on
in the same session. If it passes, the manager commits exactly what was checked, and the core gets the commit and the
result of check together. So work never reaches review without a passed check, and a red check costs no new session.

A hand-in that check refused is saved as a failed check of the task, with the content it ran on and without a commit. Ten
in a row make the task stuck (R6.6-1), as today, and the coder's run ends there (section 11). A red
`swarm check` doesn't count, since that's a coder at work.

If files changed while check ran, the hand-in is refused and says which, and a pass isn't saved, since nobody knows what it
passed on.

**A pass is saved for the content**, Git's id of the whole tree, together with the gate and its command, and not for one
commit. So `swarm check` right before the
hand-in isn't run twice, and neither is check at a merge into an epic's branch that hasn't moved.

**Merging a task:** the manager computes the merge without touching the worktree. A conflict is a failed merge. Otherwise
it makes one commit on top of the epic's branch, checks it out in the epic's worktree, runs check on it, moves the epic's
branch only if it's still where it was, and hands the result to the core. When check fails, or files changed while it ran,
the branch stays and the task goes back to a coder, with the output or the names of the files.

## 10. Gates and slots

- A gate's container starts with a small program that takes the first free of the allowed lock files, and then starts the
  gate's command. It holds the lock until the container ends. So a slot is free exactly when its gate is gone, also when
  the swarm was killed and the gate went on without it.
- While it waits, it says so once a second. The swarm writes who holds each slot into a file beside the lock, and the
  waiting agent and the run's file see it.
- Waiting is measured apart. It counts neither for the gate nor for the coder's 60 minutes.
- A gate without output for `silence_minutes` is stopped and counts as failed.
- The lock files are mounted read-only.

## 11. Stops, crashes and failures

| What happened | What is done | Counts as a try |
|---|---|---|
| the time was up, the agent ended without a result, its container broke | tried again after 1 minute, then after 5. The third time the task is stuck | yes |
| a lost connection, a busy provider | the same, once ACPX has given up by itself | yes |
| a usage limit | all work for that provider waits until the reset, or 15 minutes if it doesn't say when. `serve` prints what waits and until when | no |
| a sign-in that is refused | work for that provider waits until the next start. `serve` prints how to sign in again | no |
| the swarm was stopped or killed | it goes on at the next start | no |

**Unfinished work isn't lost.** Whenever a coder's run ends without a hand-in, the manager commits what changed to the
task's branch, marked as unfinished. The next coder finds it there, with a note that says how the last run ended. After a
crash, the next start does this first. Since a task becomes one commit at the merge, none of it shows later. What a
reviewer changed is thrown away.

**When the ticket moves on while an agent works on it**, because it was cancelled or is stuck after ten failed checks,
the agent is stopped before anybody else gets the worktree. That isn't a failed try either.

**Recovery** at the start, before any work: remove all containers and networks of the namespace, finish or undo what the
manager was doing (it finds the lines `Swarm-Work` and `Swarm-Ticket` and tells the core), save unfinished work, and end
the runs that were open as interrupted.

**What runs** in this step: tasks that wait for a coder, in the order of their ids, up to `limits.coders`, and the merges.
Everything else waits. When nothing is to do, no container runs.

## 12. What changes in the core

| Today | Then |
|---|---|
| a result belongs to a visit, and to an employee's name | it belongs to the piece of work it was started for, by its id. If that has ended or the ticket has moved on, the result is saved with its old visit and moves nothing. When a coder takes a Ready task, `take` ends that work and starts a new one in In Progress, and the run belongs to the new one |
| work ends with what is handed in (a result, a question, an answer or a failed try), or when the ticket moves | also `Interrupted`, with its reason: stopped, crashed, usage limit or sign-in. It isn't a try |
| a coder's commit, and later the result of check | they're handed in together, and a failed check can come without a commit. The workflow's transitions stay as they are, and the model isn't touched |
| a merge names the commit that passed | a task's merge also names the commit it became on the epic's branch |
| nothing about runs | the tables `run` and `gate_run` (below), a time before which a failed ticket isn't tried again, and until when a provider waits |

`run`: the work, employee, role, ticket, provider, model, effort, start, end, how it ended, cost, and its file. `gate_run`:
the gate, the ticket, the content's id, whether it passed, how long it waited and ran, and its file. As before, only the
core writes, in one transaction with what caused it. All times come from a clock that tests can move.

The schema is simply changed, since the swarm isn't used for real yet (`data.md` §11).

## 13. Tests

**`check`**, without Docker, with a stand-in for containers: settings and their refusals, the worktree manager on real Git
repositories in temporary folders, the core's changes, failures and pauses with a moved clock, slots with real locks and
killed processes, the tool's permissions.

**`verify`**, with real containers and scripted agents:

- two tasks in one worktree, merged, the second without building everything again (a small Rust project whose build output
  is counted)
- from inside: the owner's files, the machine's services on each of its addresses, writing Git's files, changing the
  firewall, another role's command, another run's socket. Every attempt fails, and the internet is reachable. Each probe is
  first shown to succeed without the protection, because a probe that can't fail proves nothing
- the swarm is killed while an agent works, while a gate runs, and at each step of a hand-in and a merge. The next start
  leaves no container, and the task is built. With real containers that's four points: an agent works, a gate runs, the work
  is committed, the epic's branch has moved. Every other step is tried with the stand-in, which `verify` runs too
- two swarms share a gate's slots, also after one is killed while its gate runs on
- `auth`, `check`, `serve`, `remove` and Ctrl-C, whose second press is tried with the stand-in. `auth` is tried with the
  scripted provider, since `verify` never asks a model (`testing.md` §1)

**`just e2e-tests`**, only on demand: a real coder builds a small task in a sample project, on Sonnet with medium effort,
through the hand-in to the merge. It takes its sign-in from the namespace `e2e` or from `CLAUDE_CODE_OAUTH_TOKEN`.

**`just try-task <repository> <task-file>`** runs the same script by hand. The first line of the
file is the title, the rest the description. The model is the coder's of that namespace's settings, and check's command
too. At the end it prints how it went, the run's file, and the command that fetches the epic's branch into the repository.
It never changes the repository itself.

- The core only takes a yes to an epic whose stories have rules (`unwritten` in `workflow/epic.py`). So the script writes an epic
  with one story, whose only rule is the task's title, and one task that covers it. The coder names a test for that rule
  when it hands in. The script also plays your yes to the epic, and that there is room for it and it fits `main`.
- Each repository gets a namespace of its own, `try-<folder>`, with its own settings file. The first run writes that file,
  says where it is, and stops when check's command isn't there in the project. When the namespace already belongs to
  another repository with the same folder name, it says so and stops.
- It uses `CLAUDE_CODE_OAUTH_TOKEN`, or else copies the sign-in of the namespace `default`. Only this developer command
  does that. The product's namespaces share nothing.
- When the coder asks something or the task is stuck, it prints the question and takes an answer from the terminal. The
  script plays the yes that the answer settles it, and the task goes on. In `e2e-tests` a question fails the test and is
  shown. In `serve` the task stays blocked until step 3 brings the ones who answer.

**Rules:** those that `checks/untested.toml` lists for step 2 get a test here and leave it. Those it lists for a later step
stay there, also when the brief names their section. The two assumptions it lists for step 2 get a test here too:
`BranchIsFixedAfterBuilding` (only the worktree manager writes to a branch, and only for the coder that has the task,
sections 6 and 9) and `NothingIsOnlyInASession` (unfinished work is on the task's branch, section 11). They stay on the
list, because neither is a constraint in the database (`testing.md` §6), but lose their step, and their reason then says
why the database can't check them. Two rules move to a later step:

| Rule | Why not yet | Step |
|---|---|---|
| R6.1-4 | whether a test fails when its rule is broken is what the QA lead checks | 3 |
| R11.2-2 | the waiting is built and tested, but there is no chat that says so | 4 |

R2.2-1 is shown with the scripted provider beside Claude. No real second provider is proved.

## 14. Calls the owner should look at

1. Check runs before the commit, and a red check refuses the hand-in, so the coder fixes it in the same session.
2. A passed check counts for the same content everywhere. A merge into an epic's branch that hasn't moved doesn't run it
   again.
3. Unfinished work of a stopped or failed run is kept on the task's branch for the next coder.
4. Agents can't reach the local network either, only the internet.
5. At a usage limit or a refused sign-in, nothing counts as a failed try.
6. Only refused hand-ins count towards the 10 failed checks, not every red check while a coder works.
7. Defaults: 2 coders, 1 slot for check, 10 minutes of silence, pauses of 1 and 5 minutes.

## 15. What the spikes showed

On 2026-12-26, with ACPX 0.27.4, Claude Code 2.1.358 and Docker 29.9.2, on this machine:

- **ACPX** starts Claude in a container with only the token in the environment, sets model and effort, refuses an unknown
  effort, and remembers the session for a reminder. Its output holds the model, the commands, the tokens and the cost. A
  wrong sign-in ends with exit 1 and "Authentication required". A kill keeps what was recorded and leaves nothing running.
- **The worktree** mounted at the same path with the owner's ids: files belong to the owner. Commits, settings, hooks,
  switching branches and removing `.git` all failed, but only with the worktree's `.git` file mounted read-only as well.
- **Rust** output is reused in both directions between container and machine when Cargo's package folder has the same path.
  With different paths, all 12 packages were built again at each switch.
- **The network:** an ordinary container reached the machine's SSH. With the rules of section 7 it didn't, the internet
  worked, the socket worked, and the agent couldn't remove the rules.
- **Slots:** a lock taken inside a container on a read-only file is seen by the machine and other containers, and is free
  when the container is killed.

**Not covered:** a real usage limit and how it reads, a token that expires during a run, a token from `claude setup-token`,
a second provider, IPv6, build caches of other languages, a machine whose name server has a private address (this one's are
public). The first two are built from the documentation and corrected when they happen. An error that isn't recognised counts as a failed try, so nothing runs on forever.

## 16. Documents

- `docs/architecture/repository.md`: §1 the project can be any Git repository, and when `main` is fetched, §3 the `.git`
  file and the package folders, §5 the order of check and commit, and unfinished work, §6 the container for check
- `docs/architecture/agents.md`: §6 the hand-in with check, §7 the network and gates in containers of their own
- `docs/architecture/scheduling.md`: §3 a pass is saved for the content, and who holds a slot, §6 what doesn't count as a try
- `docs/architecture/data.md`: §4 a check without a commit, the content it ran on, and what a task's merge became, §8 gate
  runs, §9 where the settings are
- `docs/architecture/overview.md` §5: the local network, and that an agent also sees the project's history and the package
  folders; §6: PyYAML
- `docs/architecture/testing.md`: §1 and §2 what `verify` needs, where `e2e-tests` takes its sign-in, and `try-task`
- `omc/AGENTS.md`: `just e2e-tests` and `just try-task`
- `docs/implementation/workflow.md`: only where it names check after the commit
- `tasks/step-3-whole-epic.md`: the maximum number of coders is there already, the worktree and the epic's branch move to
  the epic's start (section 6), R6.1-4, and the open question of build output below
- `tasks/step-4-chat.md`: R11.2-2
- `tasks/ci-and-releases.md`: `verify` needs Docker, and `just e2e-tests` exists

**Open for step 3:** build output and package folders are written by a coder's container and aren't reviewed. The CI agent
would run them on the machine. That step has to decide whether it builds from scratch there. In this step nothing an agent
built runs on the machine.

## 17. Left to the builder

The modules and their names, the socket's protocol, the texts of refusals and of the coder's instructions, how the image is
layered, the sample project, and the order of the work.
