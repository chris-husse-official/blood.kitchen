# One container per agent, and faster `check` and `verify`: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each agent lives in one container for its whole life, and the gates leave no core idle while work waits.

**Architecture:** `Containers.begin` starts a container that only waits, and jobs run in it with `docker exec`. A `Crew` lends the
containers of agent instances to runs and checks, and clears them afterwards. `checks/run.py` gets two lanes, one for tests and one for
computation at the lowest priority, with worker counts from the cores that are there.

**Tech Stack:** Python 3.15, Docker's command-line program, pytest with xdist, TLC, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-28-speed-up-check-and-verify-design.md`

## Global Constraints

- An agent instance has one container and never gets or starts another one. Shutting it down stops the agent (decision 27).
- There is no firewall (decision 28).
- Nothing of one job is left for the next one in the same container: processes, files, sign-in.
- Data of an existing swarm survives the update (R11.1-1).
- A gate uses all cores it may use but core 0. In CI it uses all.
- Everything tested today stays tested before the merge. Only the tests that the spec names under "Tests" go.
- A test is never repeated until it passes.
- `checks/`, `src/`, `migrations/`, `website/` are strict in pyright. Lines have at most 120 characters.
- Texts are in the style of the files around them: plain words, short sentences, no internals in what users read.
- Tests run with `uv run --frozen python -m pytest <paths> -q`; those with real containers also need `-m docker`.

## Review Focus

1. A container dies while its agent works, or while it's idle: the run fails and is tried again, and an idle one is replaced without a
   failed run (Task 6).
2. A job leaves files that can't be deleted at once, such as read-only folders of a package manager: the container is still clear
   for the next job (Task 5).
3. A swarm of the version before is updated while an epic is half built: the epic keeps its worktree and the unfinished work (Task 4).
4. Two agents answer at the same moment on the same commit: each has a reading worktree of its own (Task 4).
5. A machine with 1 or 2 cores runs a gate: every part still runs, with at least one worker (Task 7).

---

### Task 1: Apply decision 27

Complexity: medium

- [x] **Step 1:** `/apply-decision 27` in a fresh agent: T8.2, R8.3-3 and the vision in `docs/design/README.md`. R8.3-3 and the
  README say the same: when there's nothing to do, no agent works and nothing is spent. One commit.

### Task 2: Apply decision 28

Complexity: medium

- [x] **Step 1:** `/apply-decision 28` in a fresh agent: R8.2-2, with its first sentence. What stays: agents can't start programs on your
  machine, and the only files they can open are those of the project they work on. One commit.

### Task 3: The links

Complexity: simple

- [x] **Step 1:** `just links-check`, then `/reconcile-links` for what it reports. Commit when something changed.

### Task 4: Worktrees that stay, and that no agent can lead away

Complexity: high

**Files:**
- Modify: `src/swarm_cafe/repo/worktrees.py`, `src/swarm_cafe/repo/git.py`, `src/swarm_cafe/home.py`
- Modify (callers): `src/swarm_cafe/runner/roles/dev_lead.py`, `roles/shared.py`, `roles/chat.py`, `runner/swarm.py` (`_end_run_of_before`),
  `src/swarm_cafe/cli.py:713`, `checks/try_task.py:124`, `tests/support/swarms.py:133`, `tests/repo/conftest.py`
- Modify: `docs/architecture/repository.md` §2, §3
- Test: `tests/repo/test_worktrees.py`, `tests/repo/test_git.py`, `tests/runner/test_sessions.py:375`, `tests/runner/test_ci.py:78`

**Interfaces:**
- Produces:
  - `Home.owners -> Path`: `folder / "worktree-owners"`.
  - `Worktrees(repo: Path, folder: Path, project: str, main_branch: str, prefix: str, *, owners: Path)`.
  - `Worktrees.reading(commit: str, files_of: Path | None = None) -> Checkout`: a free reading worktree, `folder / f"read-{n}"`, on this
    commit. It's taken until `give_back(checkout: Checkout) -> None`.
  - `Worktrees.copy(path: Path) -> Checkout`: as before, but in a reading worktree.
  - `small`, `drop_small` and the removal of `small-<task>` in `drop_task` are gone.

- [x] **Step 1: Time what is there, before anything changes.** On a quiet machine, with `/usr/bin/time -v` and `--durations=0`, the pytest
  commands of the parts `pytest`, `pytest-all`, `docker`, `crashes-all` and `detours` as `checks/run.py` has them, one after the other. Keep the output
  in `.cache/gate-times/before/<part>.txt`. Tasks 7 and 8 read it. The times of whole gates from before are in the spec.

- [x] **Step 2: Write the failing tests** in `tests/repo/test_worktrees.py`:

```python
def test_an_epic_keeps_its_worktree_after_the_update(...):
    # as the version before left it: worktrees/1 with an unfinished change, and worktrees/1.epic
    ...
    manager.sync()
    assert not list(folder.glob("*.epic")) and (owners / "1.epic").read_text() == str(EPIC)
    assert manager.prepare(EPIC, 1).path == folder / "1"
    assert unfinished file is still there before `prepare`

def test_nothing_is_touched_when_a_worktree_is_a_link(...):
    # worktrees/1 is moved away and a link to another folder with a file is in its place
    with pytest.raises(GitFailed, match="isn't a folder of the swarm"):
        manager.prepare(EPIC, 1)
    # the same for put_back, tree, reading, and for a link in place of read-1
    assert the other folder is exactly as before

def test_a_changed_git_file_leads_the_swarm_nowhere(...):
    # .git of the worktree points to a repository with a hook and a setting `core.fsmonitor` that would write a file
    assert the file was never written, and .git is right again after `prepare`

def test_a_reading_worktree_is_used_again_and_only_changed_files_are_written(...):
    first = manager.reading(one); before = {file: stat.st_mtime_ns ...}; manager.give_back(first)
    second = manager.reading(two)       # differs in b.txt only
    assert second.path == first.path and only b.txt has another mtime

def test_two_readers_have_worktrees_of_their_own(...): assert first.path != second.path
def test_what_git_ignores_is_gone_for_the_next_reader(...)
def test_the_small_worktrees_of_before_are_removed(...): # `small-3` is there, `sync` removes it
```

  The tests of `small` (lines 160 to 202, 425) become tests of `reading` and `copy`, with the same assertions about the files.

- [x] **Step 3:** Run them: `uv run --frozen python -m pytest tests/repo -q`. The new ones fail.
- [x] **Step 4: Implement.** `Git.run` refuses with `GitFailed(f"{worktree} isn't a folder of the swarm any more")` when
  `worktree` is a link or no folder (`lstat`). `_put`, `_nested` and `_create` ask the same before they touch files themselves.
  `sync` first moves `<folder>/*.epic` to `owners` with `os.replace`, then removes `small-*`. Which reading worktrees are taken is
  only kept in memory, under `self._lock`. `reading` uses `_put` and then `git clean -ffdx`.
- [x] **Step 5:** Move the callers over. `over()` of `Plans`, `Answers` and `Chats` gives the checkout back. `_end_run_of_before` has nothing to
  drop any more, since a restart frees all.
- [x] **Step 6:** `docs/architecture/repository.md` §2 and §3: the reading worktrees, where the owner files are, and that the `.git` file
  can be changed by an agent and why that does no harm.
- [x] **Step 7:** Run `uv run --frozen python -m pytest tests/repo tests/runner tests/checks/test_try_task.py -q`: all pass. Commit.

### Task 5: Containers that stay

Complexity: high

**Files:**
- Create: `src/swarm_cafe/inside/live.py`, `src/swarm_cafe/inside/end.py`
- Modify: `src/swarm_cafe/runner/containers.py`, `src/swarm_cafe/runner/docker.py`, `src/swarm_cafe/runner/image.py`, `src/swarm_cafe/home.py`,
  `tests/support/containers.py`
- Test: `tests/runner/test_containers.py`, `tests/runner/test_image.py`, `tests/docker/test_containers.py` (new)

**Interfaces:**
- Produces, in `containers.py`:

```python
@dataclass(frozen=True)
class Job:              # as today, and without `mounts` from Task 6 on
    name: str; command: tuple[str, ...]; folder: Path; variables: Mapping[str, str]; secrets: Mapping[str, str]

class Container(Protocol):
    name: str
    folder: Path        # of its own, on the machine. In the container it's /run/swarm
    def run(self, job: Job, on_line: Callable[[str], None]) -> Running: ...   # several at once are allowed
    def clear(self) -> None: ...      # nothing of its jobs is left. Raises `ContainersFailed`
    def is_there(self) -> bool: ...
    def stop(self) -> None: ...       # it's gone, with everything in it and its folders

class Containers(Protocol):           # besides problems, build, clean, remove_images
    def begin(self, name: str, folder: Path, mounts: tuple[Mount, ...]) -> Container: ...
```

  - `Home.agents -> Path`: `folder / "agents"`. `begin` gets `home.agents / name`, and makes `swarm/`, `home/`, `tmp/` and `var-tmp/` in it.
    `Container.folder` is the first one.
  - `image.LIVES = "/run/swarm"`, and `SOCKET` stays `/run/swarm/socket`.
- `Containers.start` and `Job.mounts` stay until Task 6, which removes them with their last callers.

- [x] **Step 1: Try a read-only system with real tools.** By hand, with the image of the tests' Rust project (`tests/support/rust.py`):
  `docker run --read-only` with folders of the machine on `/home/agent`, `/tmp` and `/var/tmp`, and in it `docker exec` of `just check`, `acpx --version`
  and `claude --version`. All have to work. When one needs another folder to be writable, that folder is added to the ones above and to
  what `clear` empties, and the commit message names it.
- [x] **Step 2: Write the failing tests** in `tests/docker/test_containers.py` (marker `docker`), on one container `there`:

```python
def test_many_jobs_run_in_one_container(...):      # 20 jobs; containers_of(namespace) == [the one] after each
def test_nothing_of_a_job_is_left_for_the_next_one(...):
    # leaves `setsid sleep 1000 &`, one with `env -i`, files in ~, /tmp, /var/tmp, /dev/shm, and a read-only folder with a file in ~
    there.clear()
    # the next job sees no process but live.py and itself, no such file, and no variable TOKEN
def test_the_system_cannot_be_changed(...):        # touch /usr/bin/mine and /opt/swarm/mine fail
def test_a_job_inside_another_ends_only_its_own(...):  # `kill()` of the second leaves the first and its child alone
def test_a_job_has_its_exit_code(...):             # exit 3 → 3
def test_a_container_that_dies_ends_its_job(...):  # `docker rm --force`; wait() isn't 0, is_there() is False
def test_stop_leaves_nothing(...):                 # no container, no folder
```

  In `tests/runner/test_containers.py` the same for the stand-in `Local`, as far as a program on the machine can show it: many jobs,
  processes left behind, home and temporary folder, a job inside another, `stop`.
- [x] **Step 3: Implement `inside/live.py`:** process 1. It collects ended children (`os.waitpid(-1, 0)`, and sleeps while there are none) until it's
  killed.
- [x] **Step 4: Implement `inside/end.py [<job>]`:** with a job, it kills all processes whose environment has `SWARM_JOB=<job>`. Without one,
  it kills every process but 1, itself and its own ancestors, and empties `/dev/shm`. Both repeat until none is left.
- [x] **Step 5: Implement `Docker.begin` and its container.** `docker run --detach --read-only --log-driver=none`, `_SAFE`, `--user`, the label, the
  mounts, and `live.py` as the command. No `--network`. `run` is `docker exec` with `--workdir`, `--env` and `SWARM_JOB=<name>`, secrets
  by name only as today, in a `Process` whose `end` calls `end.py <job>`. `clear` calls `end.py`, then empties `home/`, `tmp/`, `var-tmp/` and
  `swarm/` on the machine, making folders writable first as `Home.remove` does. The container name is `swarm-cafe-<namespace>-<name>`.
- [x] **Step 6:** The same interface in `Local`. Its container is a folder and a mark, and `translated` maps the mounts as today.
- [x] **Step 7:** Run `uv run --frozen python -m pytest tests/runner/test_containers.py tests/runner/test_image.py -q` and `… tests/docker/test_containers.py
  -m docker -q`: all pass. Commit.

### Task 6: Agents live in them, and the firewall goes

Complexity: high

**Files:**
- Create: `src/swarm_cafe/runner/crew.py`, `tests/runner/test_crew.py`
- Modify: `src/swarm_cafe/runner/agent.py` (`_work_on_it`, `gate`), `desk.py` (`Shop`), `gates.py`, `ask_model.py`, `trial.py`, `swarm.py`,
  `epic_work.py` (`_check`), `src/swarm_cafe/inside/gate.py`, `runner/image.py`, `runner/docker.py`, `src/swarm_cafe/settings.py`, `src/swarm_cafe/cli.py`,
  `checks/try_task.py`, `src/swarm_cafe/runner/texts/*.md`
- Delete: `src/swarm_cafe/runner/network.py`, `src/swarm_cafe/inside/firewall.sh`, `tests/runner/test_network.py`
- Modify: `docs/architecture/agents.md` §7, `overview.md` §5, `scheduling.md` §2 to §4, `repository.md` §6, `testing.md` §5
- Test: `tests/runner/`, `tests/settings/test_settings.py`, `tests/support/{commands,gates,swarms}.py`, `tests/docker/*`, `tests/e2e/test_a_real_coder.py`,
  `tests/e2e/conftest.py`

**Interfaces:**
- Consumes: `Containers.begin`, `Container` (Task 5), `Worktrees.reading` (Task 4).
- Produces, in `crew.py`:

```python
class Crew:
    def __init__(self, containers: Containers, home: Home, settings: Settings): ...
    def agent(self, employee: str, *, ci: bool = False) -> AbstractContextManager[Container]: ...
    def coder(self) -> AbstractContextManager[Container]: ...    # for a check that no agent runs
    def thinker(self) -> Container: ...                          # the one for questions to a model
    def stop(self) -> None: ...                                  # all of them
```

  - `Shop.crew: Crew` replaces `Shop.containers`.
  - `Shop.check(..., container: Container | None = None)`, the same for `gate` and `Gates.run`. None: `crew.coder()`, taken only when
    the gate really runs. `verify` needs none.
  - `ask_model(..., container: Container, ...)` in place of `containers`.
  - `Home.holders -> Path`: `root / ".holders"`, which can't be the name of a namespace.
  - `inside/gate.py <allowed> <folder of the slots> <file to step back> -- <command>…`.

- [x] **Step 1: Write the failing tests** in `tests/runner/test_crew.py`, with `Local`:

```python
def test_an_idle_instance_is_taken_again(...):          # one after the other: the same container
def test_a_busy_employee_gets_another_instance(...):    # two at once: two containers; a third after both: one of them
def test_an_instance_is_cleared_before_it_is_taken_again(...)
def test_one_that_died_while_idle_is_replaced(...):     # and nobody hears of a failure
def test_one_that_cannot_be_cleared_is_stopped(...)
def test_a_check_without_an_agent_gets_an_idle_coder(...):   # else a new instance of the first coder in the settings
def test_the_thinker_is_there_once(...):                # two threads: one container
def test_nobody_gets_the_socket_or_the_folder_of_another_one(...)   # the mounts
def test_only_ci_gets_its_worktree_and_its_package_folders(...)
def test_no_container_sees_who_holds_a_slot(...):       # `.holders` is in no mount, the folder of the slots only has `*.lock`
```

- [x] **Step 2: Implement `Crew`.** Instances are kept per `(employee, ci)`, named `<employee's role>-<n>`, or `thinker`. The mounts of an
  instance: `home.worktrees` (writable), `home.repo`, the package folders, `home.slots`. With `ci`: `home.ci_worktree` (writable), `home.repo`,
  `home.ci_caches`' folders. The thinker only has the package folders. All of it is thread-safe, and starting a container doesn't block
  others.
- [x] **Step 3: Runs.** `AgentRun._work_on_it` takes its instance for the whole run and gives it to its checks. The socket is
  `container.folder / "socket"`. A run that is to stop before it began takes none. What ends a run stays as it is.
- [x] **Step 4: Gates.** The back file is in `container.folder` for check, and in `home.gates` for the whole suite. The holder files are in
  `home.holders / gate`. `Suite` in `tests/support/gates.py` gives a container of its own.
- [x] **Step 5: Questions.** Each has the folder `container.folder / name` with its socket, home, temporary and work folder, and the variables
  `SWARM_SOCKET`, `HOME` and `TMPDIR` for them. It's deleted at its end. When the thinker is gone, the next question gets a new one.
  `trial` begins a container named after itself and stops it at the end.
- [x] **Step 6: The swarm.** `recover` cleans the containers and removes `home.agents` and `home.sockets`. `stop` ends with `crew.stop()`. In
  `tests/runner/test_swarm.py` and `test_sessions.py`:

```python
def test_many_tasks_need_no_more_containers(...):       # 6 tasks of one epic, 1 coder: at most one container of a coder
def test_a_busy_employee_still_answers_in_the_chat(...)
def test_a_run_whose_container_dies_is_tried_again_in_a_new_one(...)
def test_merges_and_coders_do_not_wait_for_each_other(...):   # limits.coders = 1, a merge while a coder builds
```

- [x] **Step 6b: Two leftovers that Task 5's review found.** Each with a test in `tests/docker/test_containers.py` that fails first. An image whose
  base declares a `VOLUME` gets a writable place there that `clear` doesn't know: each such place gets a folder of its own that's emptied like the
  home. And `end.py` without a job also removes System V shared memory, semaphores and message queues (`/proc/sysvipc`).
- [x] **Step 7: The firewall goes:** the two files, `nftables` and `firewall.sh` in the image, `_own_network`, `Containers.start`, `Job.mounts`, the
  parameter `name_servers` of `Docker` and all who give it (`cli.py`, `checks/try_task.py`, `tests/docker/conftest.py`, `tests/docker/test_slots.py`,
  `tests/support/commands.py`, `tests/e2e/test_a_real_coder.py`), and the setting. `settings.py` accepts and ignores a top-level `name_servers`:

```python
def test_a_file_with_the_name_servers_of_before_is_still_read():
    assert read("name_servers: ['192.168.1.1']", REAL) == read("", REAL)
```

  `"src/**/*.sh"` leaves `CRASHED` in `checks/run.py`.
- [x] **Step 8: `tests/docker`.** In `test_isolation.py` go `test_the_firewall_cannot_be_changed_from_inside`, `test_without_its_rules_no_job_starts`,
  `test_rules_that_nftables_refuses_start_no_job`, and of `test_a_job_cannot` the attempts `service_on_each_address`, `docker_gateway`,
  `another_container`, `write_git_file`, `replace_git_file`, with the fixture `service`. The numbers of containers in `test_crashes.py`, `test_commands.py`,
  `test_slots.py`, `test_chat.py` and `test_one_task.py` follow the new behaviour: one for each instance that has worked, none after a stop. Every other
  assertion stays.
- [x] **Step 9: Texts.** In the five files of `runner/texts/`, "in a fresh container" becomes "in your own container", and each says once: "Stay in
  the project's folder. The folders beside it belong to others." `coder.md:43` begins: "Everything outside the project's folder is removed
  afterwards." The architecture pages say what the spec's part A says, and `agents.md` that check could read the agent's sign-in.
  `test_many_tasks_need_no_more_containers` is marked `@pytest.mark.rule("R8.2-4")`, and that rule leaves `checks/untested.toml`.
- [x] **Step 10:** Run `uv run --frozen python -m pytest tests -q`, then `… tests/docker -m docker -n 4 -q`, `… tests/crash tests/chat/test_crashes.py
  tests/runner/test_whole_epic.py -m crash -n 8 -q` and `… tests/docker/test_whole_epic.py -m detours -n 8 -q`: all pass. Count the containers that the
  Docker tests start (`docker events --filter event=create`), and name the number beside the old 494 in the commit message. Commit.

### Task 7: The two lanes

Complexity: high

**Files:**
- Modify: `checks/run.py`, `migrations/prove_all.py`, `checks/compare.py` (`PROCESSES`, `graph`), `website/__main__.py` (default of `--workers`)
- Create: `tests/docker/image.py`
- Modify: `tests/docker/conftest.py`, `tests/docker/test_whole_epic.py`, `tests/conftest.py`
- Modify: `docs/architecture/testing.md` §1, §7
- Test: `tests/checks/test_run.py`, `tests/checks/test_compare.py`

**Interfaces:**
- Produces, in `checks/run.py`:

```python
type Lane = Literal["tests", "computation", "short"]
WORKERS = "{workers}"   # in a command: the number of workers

@dataclass(frozen=True)
class Part:
    command: list[str] | Callable[[], int]
    lane: Lane
    seconds: int                                  # about how long it takes. The longest starts first
    inputs: list[str] | None
    gates: set[str]
    cores: Callable[[int], int] = lambda there: there       # of those that are there
    workers: Callable[[int], int] | None = None             # None: as many as cores
    after / covers / first: as before

def available_cores() -> int                      # all this process may use
def leave_core_0() -> None                        # not in CI (variable CI), and not when it's the only one
```

- [x] **Step 1: Write the failing tests** in `tests/checks/test_run.py`. They replace `test_never_more_cores_than_allowed`,
  `test_a_part_that_needs_too_many_cores_is_refused` and the numbers of `test_the_gates_plan_with_the_cores_they_may_use`:

```python
def test_each_lane_keeps_to_the_cores_on_its_own(...)       # both lanes are full at the same time, neither is over
def test_the_longest_part_starts_first(...)
def test_short_parts_start_at_once_and_count_nowhere(...)
def test_computation_has_the_lowest_priority(...):          # its command prints os.nice(0): 19; one of the tests prints 0
def test_a_part_that_waits_for_another_lane_starts_after_it(...)     # replay after pytest

@pytest.mark.parametrize(("cores", "wanted"), [
    (16, {"pytest": 16, "pytest-all": 12, "docker": 8, "crashes-all": 7, "detours": 8, "compare": 16}),
    (15, {"pytest": 15, "pytest-all": 11, "docker": 8, "crashes-all": 7, "detours": 8, "compare": 15}),
    (4,  {"pytest": 4, "pytest-all": 4, "docker": 4, "crashes-all": 4, "detours": 4, "compare": 4}),
    (1,  {"pytest": 1, "pytest-all": 1, "docker": 1, "crashes-all": 1, "detours": 1, "compare": 1}),
])
def test_the_workers_follow_the_machine(...)
def test_core_0_stays_free_but_not_in_ci(...)               # 16 allowed → 15; with CI → 16; only core 0 → 1
```

- [x] **Step 2: Implement.** Lanes and their parts as in the spec, "Two lanes". `docker` counts as 4 cores. From 8 cores on, `pytest-all` counts as what
  is left beside `docker`, `crashes-all` as 7 and `detours` as 8 of 15, in proportion and rounded down for other numbers. Below 8, each gets all. Computation
  starts with `nice -n 19` before its command. `seconds` comes from the logs of whole gates, as
  `.cache/gate-times/before/README.md` says: `pytest` 157, `pytest-all` 436, `docker` 398, `detours` 159, `crashes-all` 102, `compare-larger` 397, `compare-tests-all` 113, `models` 105, `finishes` 68, `compare` 57,
  `broken` 17, `replay-tests` 13, `replay` 5.
  `prove_all.PARTS`: both in the lane `tests`.
- [x] **Step 3: The comparison.** `PROCESSES` becomes the cores that are there. `graph` runs its two searches at the same time, in two threads.
  A failure of either one is raised.
- [x] **Step 4: One image for the Docker tests.** `python -m tests.docker.image` builds the image of `TOOLS` in the namespace `tests` under a lock, and
  removes those of this namespace that are older than a day. It's the `first` of the part `docker`. `real`, `own_namespace` and `real_swarm` use it.
  Without the gate, the fixture builds it when it isn't there. The tests about building, tagging and removing an image, and the one with Rust, still build
  their own.
- [x] **Step 5: Long tests first.** A marker `long`, registered in `pyproject.toml`. `pytest_collection_modifyitems` in `tests/conftest.py`
  spreads tests with it so that each worker begins with one, given how xdist's `worksteal` hands out its first blocks. `test_three_epics_at_once` gets it. A test
  of the order with 3 long ones, 20 others and 4 workers is in `tests/checks/test_run.py`.
- [x] **Step 6:** `docs/architecture/testing.md` §1 and §7: the two lanes, the short parts, the worker counts, core 0.
- [x] **Step 7:** Run `uv run --frozen python -m pytest tests/checks/test_run.py tests/checks/test_compare.py -q`, the slow ones of `test_compare.py` with `-m tlc`,
  and `python -m checks.compare small`: all pass, and the last one still says `0 differences in 7,148 states`. Commit.

### Task 8: Less waste, and the long tests

Complexity: medium

**Files:**
- Modify: `website/pictures.py`, `tests/website/test_pictures.py`, `checks/run.py` (inputs), `omc/bin/check`, `omc/bin/verify`, `.github/workflows/release.yml`
- Modify: `docs/architecture/testing.md` §8, §9
- Modify: the long tests that Step 5 finds
- Test: `tests/website/test_pictures.py`, `tests/checks/test_run.py`, `tests/ci/test_workflows.py`

**Interfaces:**
- Produces: `pictures.check(storybook, pictures, *, into=DIFFERENT, workers=4, times: int = 1) -> Result`, and `draw(..., times: int = 1)`, which adds
  `--repeat-each <times>`.

- [x] **Step 1: The lock.** Test: two calls of `check` with folders of the same name in different places are inside `draw` at the same time, and
  two with the same folder aren't. The lock's name is `draw-` and the first 16 digits of the SHA-256 of `into.absolute()`.
- [x] **Step 2: Ten drawings.** `test_drawing_ten_times_gives_the_same_pictures` asserts `check(..., times=10) == NONE`, with as many workers as there are
  cores, at most 8. A new test with the stand-in for the browser shows that a story that differs in only one of the ten is reported.
- [x] **Step 3: Inputs.** `CODE` names `checks/{compare,document,download,names,shapes,tlc,translate,__init__}.py`. `replay.py` is added where the replay or its
  tests run, `stamp.py` where the tests or their support import it, `broken.py` stays in `MODELS`. `imported` in `tests/checks/test_run.py` also follows
  `from checks…`, and starts for `python -m checks.<name>` at that file:

```python
def test_a_heavy_part_reads_every_file_of_checks_that_it_imports(): ...
def test_the_scheduler_is_no_input_of_a_heavy_part():
    assert all("checks/run.py" not in stamp.files(part.inputs) for part in run.PARTS.values() if part.inputs)
```

- [x] **Step 4: Limits.** `omc/bin/check`: 5 minutes, and 10 with `--full`, unless `CHECK_MINUTES` is set. `omc/bin/verify`: `timeout --kill-after=10
  "${VERIFY_MINUTES:-30}m"`. `release.yml` sets `VERIFY_MINUTES: 60` and `ci.yml` keeps its 30. The table in `testing.md` §8 says the same,
  and `tests/ci/test_workflows.py` checks it.
- [x] **Step 5: Time again.** The commands of Task 4, Step 1, now with the new worker counts, into `.cache/gate-times/after/`
  (`.cache/gate-times/time_parts.py`). The totals from before are those in `.cache/gate-times/before/README.md`, not those of the files there. A test that still
  runs 20 s or more after all others of its part have ended is split into shares as in `tests/crash/test_crash.py`, or gets the marker
  `long` when it can't be split. Each split test still covers the same cases, which its own assertion on the count shows. A test that fails
  only beside others gets a longer limit or waits for the event.
- [x] **Step 6:** `docs/architecture/testing.md` §8 and §9: which files make a heavy part outdated, the limits, the ten drawings.
- [x] **Step 7:** Run `uv run --frozen python -m pytest tests/website tests/checks/test_run.py tests/ci -q` and the slow ones of `tests/website`: all pass.
  Commit, with the times before and after of every part in the message.

## For the audit

These need whole gates, so they aren't steps of a task:

- Three full runs of `verify` in a row are green, and one with a `check` beside it.
- During one of them, the use of each core is written down every second (`/proc/stat`). A stretch of 10 s or more in which cores idle
  while a part waits is a finding.
- The times after of `compare-larger`, `compare-tests-all`, `models`, `finishes`, `compare` and `broken` come from these runs, where they
  share the machine with the tests as they will from now on. Task 8 didn't time them.
- CI on the pull request is green and no slower than on PR #11: `check` 6 min, `verify` 21.5 min.
- The description of the branch has the times of both gates before and after, the number of containers before and after, and the tests
  that are gone.
