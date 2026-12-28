# One container per agent, and faster `check` and `verify`

## Why

`check` takes 152 to 181 s and `verify` 17.5 to 19.5 min, and both leave most of the machine (8 cores, 16 threads) idle. The search
for the reason found something worse in the product. The swarm starts two new containers for every run of an agent, every
check and every question to a model, 494 in one run of the Docker tests. Plans, answers and chat replies also check out all files anew
each time. In real use, such as with a 1 GB repository, that doesn't scale.

## Goals

1. The number of containers is the number of agents, never the amount of work.
2. No work checks out the whole repository anew when a worktree is already there.
3. The gates waste no time: no core is idle while work could run on it, nothing waits for a lock it doesn't need, no heavy part
   runs again when nothing it depends on has changed, and no test repeats work that proves nothing more.

There is no target in minutes. The aims stay those of R12.4-2 (`check` 1 min, `verify` 5 min). Both gates are timed before and
after, and the owner sees both.

**Not in scope:** testing less before a merge, several CI jobs for `verify`, a core budget shared by several gates, and why the full
runs on `main` fail, unless they run out of time.

**A failure even if it's fast:** something one task left behind changes the next one, tests fail now and then, or a mistake is found
later than today.

## Decided by the owner

| # | Decision | Source |
|---|---|---|
| 1 | Better scheduling, and no wasted work. Everything tested today is still tested before the merge | "ok" to the proposal |
| 2 | No target in minutes, but no time may be wasted | "let's not go wild, but you gotta make sure that no time is wasted" |
| 3 | A gate takes 15 of the 16 threads. Core 0 stays free | "ok" to the proposal |
| 4 | Gates that overlap each use all 15, and Linux shares them out | "ok" to the proposal |
| 5 | Worker counts follow the machine, in CI too | "ok" to the proposal |
| 6 | Computation fills the gaps between the tests | "ok" to the proposal |
| 7 | Each agent instance has one container, lives in it, and never gets or starts another one. Shutting it down stops the agent | decision 27 |
| 8 | There is no firewall | decision 28 |
| 9 | Short questions to a model are answered by one extra agent that only does this | "ok" to the proposal |

Roles still scale by themselves (R2.1-7). The owner had first wanted a fixed number of agents and withdrew that.

## Decisions and the pages they change

| Decision | Planned pages and rules | What it means for the code |
|---|---|---|
| `decision 27`: Each agent lives in one container of its own | T8.2, R8.3-3, design/README.md#Vision | Part A |
| `decision 28`: No firewall around the agents | R8.2-2, also its first sentence | Part A, "No firewall" |

R8.3-3 says that no agent runs when there's nothing to do, and the README's vision that nothing runs then. An agent now waits in its
container and costs no tokens. Both pages say the same afterwards: no agent works, and nothing is spent.

## Approaches

**Containers**
1. **One per agent instance (the owner's).** Few containers, and a job starts at once. What a job leaves behind has to be cleared away.
2. **One per epic.** Agents of several epics would move between containers, and several agents would share one.
3. **One per run (today).** Nothing is left behind, but the number grows with the work.

**Gates**
1. **Computation fills the gaps (picked).** It runs at the lowest priority beside the tests and takes what is idle.
2. **The scheduler plans everything.** A running part can't grow, so cores idle in every tail.
3. **One big pytest run.** `dvc.lock` records each heavy part on its own, and the computation doesn't fit in.

## Part A: one container per agent

### Agents and their containers

- An **agent instance** belongs to one employee of the settings and does one thing at a time: a task, a review, a plan, an answer or a
  session in the chat.
- When there is work for an employee, an idle instance of it takes it. When all are busy, a new instance starts, with its container.
  So you can still talk to an employee who is busy.
- The limits stay: at most `limits.coders` instances build at once. No other limit is added.
- An instance stays until the swarm stops. So there are never more containers than things that once went on at the same time.
- When the swarm stops, it removes all containers. The next start removes those that a killed swarm left, and begins with new ones.
- When a container is gone although nobody stopped it, its run has failed and is tried again as today. A new instance replaces it.

### What runs in it

- The container's own process only waits. Every job is started in it with `docker exec`: a run of the agent, and a check.
- **Check** runs in the container of the coder that hands in. A coder could pass because of what it installed there. The whole suite
  before the merge, which runs elsewhere, still finds that.
- Every other agent that runs check does so in its own container too.
- A check that no agent runs, for a merge or after `main` was brought into an epic, runs in the container of an idle coder. When none
  is idle, it starts an instance. It never counts towards `limits.coders`, so merges and coders can't block each other.
- The CI agent has a container too. What it runs on the machine, and the whole suite, stay on the machine.
- **Questions to a model** go to one extra agent without any project files. It answers several at once, each in a session of its own.
  It isn't in the settings.
- `swarmcafe login` tries a sign-in with one question, also when no swarm runs (`runner/trial.py`). It starts a container for that
  and removes it afterwards.

### After each job

A job is one run of an agent, with the checks it starts, or one check that no agent runs. Before the next one starts in that
container, nothing of the last one is left:

- Every process but the container's own is ended, also one that left its group or session. A check inside a run only ends what
  it started itself, since the agent waits for it.
- The container's system is read-only. Only the home, `/tmp`, `/var/tmp` and `/dev/shm` can be written, beside the files below. All
  are emptied after each job. They are on the disk, except `/dev/shm`, because memory is limited. So each agent begins with an empty
  context.
- The sign-in is only in the environment of the run that needs it. A check inside a run doesn't get it, but could read it from
  the agent's process, as every command of the agent already can today. `agents.md` says so.
- The worktree is put in order as today (`Worktrees.prepare`, `put_back`).

The extra agent for questions runs no commands. Each of its sessions has a folder of its own, which goes with it.

### Files

- A container's mounts can't change while it lives. So it gets the folder with all worktrees (writable), the central copy
  (read-only), the package folders, the slots (read-only) and a folder of its own for its socket. No agent gets another one's socket.
- **The slots say nothing about other swarms.** Today the folder also has the files that say who holds a slot, with the names of other
  swarms, and those that make a run step back. Only check saw them so far. R8.2-2 lets agents open only files of their project, so
  the first kind moves to a folder that no container sees, and the second to the container's own folder. Only the empty lock files
  are left.
- CI's agent gets CI's worktree and package folders instead of the shared ones.
- An agent can therefore also change files in the worktree of another epic of the same project, which R8.2-2 allows. It can change the
  `.git` file of a worktree too. That does no harm, since the swarm always names Git's folder itself.
- **No agent can lead the swarm out of the worktrees.** The files that say which epic has which worktree move to a folder that no
  container sees. The first start with this version moves those that are there (`worktrees/<number>.epic`). Otherwise an epic would
  get a new worktree in place of its own, and a coder's unfinished work would be lost (R11.1-1). Whenever the swarm works in a
  worktree on the machine, it makes sure that this is still the folder it created, and not a link to another place, such as your home.
  If it isn't, nothing there is touched, and the run has failed. Tests show both.
- **Reading worktrees:** plans, answers and the chat take a free one from a pool and give it back. It moves to the wanted commit, so only
  files that differ are written. A new one is only created when none is free. They replace the `small-` ones. What Git ignores is
  removed there too, so that they still have nothing built in them.

### No firewall

- The second container, `firewall.sh`, `network.py`, `nftables` in the image and the setting `name_servers` go. A settings file that
  still has it is read without an error. Today a name that isn't a setting is refused (`settings.py`, `group`), so this one name is
  still accepted, and ignored.
- `Docker` no longer takes name servers. Besides `cli.py`, `checks/try_task.py` and the tests' helpers pass them today.
- The container uses Docker's usual network and name servers.
- What stays of R8.2-2: no program starts on the machine, Docker's socket isn't there, and the only files are those of the project.

### Tests

- `tests/docker/test_isolation.py` loses what is about the firewall: the three tests of its rules, and of `test_a_job_cannot` the
  attempts to reach a service of the machine, Docker's gateway and another container. It also loses the two attempts on a worktree's
  `.git` file, which an agent can now change (see Files). A new test shows that this leads the swarm nowhere. The rest stays: your
  files, the central copy, its hooks, Docker's socket.
- The tests that expect a job's containers by name, or that they're gone after it, get the new behaviour: in `test_isolation.py`
  `test_a_killed_job_leaves_nothing` and `test_a_job_that_ends_leaves_nothing_and_has_its_code`, and two in
  `tests/docker/test_slots.py`.
- `tests/runner/test_network.py` goes with `network.py`. In `tests/settings/test_settings.py`, the tests of `name_servers` become one
  that shows a file with it is still read.
- New ones show: the number of containers after many tasks, that nothing of a job is left for the next one (processes, files,
  sign-in), a worktree that was replaced by a link, that an epic keeps its worktree after the update, that no container sees who holds
  a slot, a container that dies, a kill and a restart of the swarm, a busy employee that answers in the chat, and that a second plan
  writes only the files that differ.
- The stand-in for the containers (`tests/support/containers.py`) gets the same interface.

## Part B: the gates

### Two lanes (`checks/run.py`)

- **Tests:** `pytest`, `pytest-all`, `crashes`, `crashes-all`, `detours`, `docker`. As today, together never more than the available
  cores. The longest part starts first. `gaps` still comes after `pytest`.
- **Computation:** `compare`, `compare-larger`, `compare-tests`, `compare-tests-all`, `models`, `finishes`, `broken`, and the two parts
  that replay on TLC, `replay` and `replay-tests`. A lane beside the tests, with a budget of its own as large as the available cores,
  started with `nice -n 19`. Longest first too. `replay` still waits for `pytest`, which leaves the histories it reads. This budget
  also limits its memory: each model search may take 4 GB (`-Xmx4g` in `checks/tlc.py`).
- The short parts (`pyright`, `web-types`, `web-lint`, `web-tests`, `links`, `definitions`, `ruff-check`, `ruff-format`, `pictures`,
  `approvals`, and `migrations`, the look at the migrations) start at once and count in no budget. They are done within about half a
  minute.
- `CORES = 12` goes. The gate plans with the cores it may use. Started without `just omc gate run`, it leaves core 0 free too,
  except in CI.
- A gate that a shell started with `&` hears Ctrl+C again, and so do its parts. Otherwise the tests that press it wait forever.
- What stays: `after`, `covers`, the records in `dvc.lock`, the output, and that all parts run even when one fails.
- `migrations/prove_all.py` uses the same scheduler and gets its worker counts the same way.

Starting values, which the timings may correct:

| Part | 15 cores | Fewer than 8 cores |
|---|---|---|
| `pytest` | 15 | all |
| `docker` | 8 workers, counted as 4 cores, since they mostly wait | at most 4 |
| `pytest-all` | 11, beside `docker` | all |
| `crashes-all`, `detours` | 7 and 8, side by side | all, one after the other |
| `compare`, `compare-larger` | 15 processes | all |
| each model search | 4 | 4, as today |

### The part `docker`

It took 398 s in the last run: about 50 s for the image, since the machine's weekly `docker-prune` had just emptied the cache, 200 s
with 4 tests at a time, and 160 s with one test alone, `test_three_epics_at_once` by its run and task numbers. That one ran one job after
the other, each in two new containers, which part A ends.

- `test_three_epics_at_once` stays in real containers and starts first.
- All tests use one image, built once before them. Only the tests about building an image build one of their own.

### Less waste

- **Drawing lock:** `website/pictures.py` locks the folder it draws into, by its whole path. Today all folders called `different`
  share one lock.
- **Ten drawings:** the test still draws every story ten times and fails on any difference, but in one Playwright run with
  `--repeat-each 10`. The browser starts less often than ten times.
- **Inputs of heavy parts:** each names the files of `checks/` it uses, not `checks/*.py`. `run.py` is no input: the number of
  workers changes no result. A test follows the imports, so that no file can be forgotten. `src/**/*.sh` goes from the inputs of the
  crashes, since `firewall.sh` is the only such file and `test_every_input_of_a_part_exists` refuses a pattern without one.
- **Comparison:** its two model searches run side by side.
- **Long tests:** only one that holds up the end of a gate is changed. It's split into shares, as `tests/crash` does, or starts
  first when it can't be split.
- **Tests under load:** one that only fails because the machine is busy gets a longer time limit, or waits for the event instead of a
  time. It's never repeated until it passes.

## Documents

- `docs/design/T08` through decisions 27 and 28, and the vision in `docs/design/README.md` through decision 27.
- `docs/architecture/agents.md` §7, `overview.md` §5, `scheduling.md` §2 and §3, `repository.md` §2, §3 and §6: the containers, the
  instances, the reading worktrees, the `.git` file that is no longer read-only, and where the check of a merge runs.
- `docs/architecture/testing.md` §1, §5, §7, §8 and §9. §5 no longer says that tests fail to reach your services or the `.git` file.
  On the owner's machine `verify` ends itself after the 30 min of R12.4-2, and `check` after 10 min, as before. Planned were its
  5 min, but two checks and a `verify` may run at once there, and green checks took 326 and 339 s beside other work. CI's limits
  stay. `omc/bin/verify` has no limit today, so `release.yml` then gives it CI's 60 min, as it already does for `check` with
  `CHECK_MINUTES`.
- The roles' instructions in `src/swarm_cafe/runner/texts/`. Five of them say that the agent works "in a fresh container", and
  `coder.md` that its container goes away afterwards. All five then say "in your own
  container" and to stay in the project's folder, and `coder.md` that everything outside of it is removed.

## Order of the work

1. Time both gates as they are, every part and every test, on an otherwise quiet machine. Keep the numbers.
2. Part A.
3. Part B: the lanes and worker counts, then the waste, the long tests last, by the timings.
4. Time again, with the use of the cores over time.

## How it's proved

- The tests of part A pass, and the `docker` part's number of containers is counted before and after.
- `tests/checks/test_run.py` shows the two lanes, longest first, the priority, the short parts, and the counts for 4, 15 and 16
  cores.
- No test is gone but those about the firewall, the two attempts on the `.git` file, and those that a test of the new behaviour
  replaces. The description of the branch lists them.
- Three full runs of `verify` in a row are green, and one with a `check` beside it.
- The use of the cores shows no stretch in which cores idle while work waits. What is left is named with its reason.
- CI on the pull request is green and no slower than PR #11 (`check` 6 min, `verify` 21.5 min).

## Left to the builder

The final worker counts, which tests are split, how the lanes and the instances look in the code, how a job's processes are found and
ended, and how a worktree is recognised as the swarm's own.

## Risks

- **`feature/step-6-github`, not pushed yet, changes `swarm.py`, `ci.py` and the CI agent a lot,** and `worktrees.py`, `agent.py` and
  `checks/run.py` a little. Whichever branch comes second has a hard rebase. `feature/e-in-lfs` is in `main`, and this branch starts
  from it.
- **`feature/step-6b-projects` is only a design so far, and it counts on a container for each run:** a halted session goes on in a new
  one. It has to follow decision 27 when it's built.
- An agent that leaves its own folder could change another epic's unfinished work (R6.1-3), or the project while it only answers
  (R5.3-1). The owner has accepted that every agent sees all worktrees. The roles' instructions say that an agent stays in its folder.
- Without the firewall, an agent can use any service of the machine and the local network that asks for no password.
- A tool of a project may not work with a read-only system. The first task of part A tries it with the Rust project of the tests.
- What a job leaves behind is now cleared by our code and no longer by Docker. That is what the new tests are for.
