# Step 2: a real agent builds one task, Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A real Claude coder builds a task in a container, check passes, and the task is merged into its epic's branch, whatever stops or crashes in between.

**Architecture:** One Python process owns the database and runs a loop. Git work is plain code on the machine (`repo/`). Every agent and every gate is a fresh pair of Docker containers (`runner/`), and an agent talks back only over the Unix socket of its run. Everything Docker does is behind one protocol, so `check` tests the whole loop with a stand-in and `verify` repeats it for real.

**Tech Stack:** Python 3.14 standard library, PyYAML, Git, Docker, ACPX 0.27.4, `@agentclientprotocol/claude-agent-acp`, Claude Code 2.1.358, nftables, pytest.

**Spec:** `docs/superpowers/specs/2026-12-26-step-2-one-task-design.md` ("the record"). Where this plan and the record disagree, the record wins.

## Global Constraints

- Only the core writes to the database. Every change is one transaction, together with what caused it.
- Time comes from a clock that is passed in. Nothing in `src/` but `cli.py` reads the real one.
- `check` needs no Docker, and neither `check` nor `verify` asks a model. Tests that need Docker carry the marker `docker`, tests that ask a model the marker `e2e`.
- `docs/design/**` is protected: only task 1 changes it, through `/apply-decision`.
- The workflow's transitions, `docs/implementation/*.tla` and `checks/broken.py` stay as they are.
- Everything a namespace makes in Docker carries the label `cafe.swarm.namespace=<name>`. Nothing without it is ever removed. The containers `swarmcafe-default-*` on this machine belong to the prototype and stay.
- A sign-in is never on a command line, in a log, in an image or in an error text.
- A refusal says what's wrong and what to do about it (R1.1-5).
- What runs inside a container is in `src/swarm_cafe/inside/` and only uses Python's standard library.
- A rule that gets a test leaves `checks/untested.toml` in the same commit, since `check` fails otherwise.
- `pyright` is strict for `src` and `checks`. Lines have at most 120 characters.
- Before a plain `uv`: `unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV;`. `<pytest>` below means `unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV; uv run --frozen python -m pytest`.
- Tests put their folders under pytest's `tmp_path`, never in `~/.swarmcafe`. `Home` takes its root as an argument for that.
- Every commit names its files (`git add -- <path>…`) and ends with the attribution trailer the harness gives.

## Review Focus

- **A hand-in without any change:** refused with "nothing changed; ask if there is nothing to do", never an empty commit. Test in Task 5.
- **File names with spaces, line breaks or letters outside ASCII:** they are committed and named correctly in refusals (`-z` everywhere). Test in Task 5.
- **Check prints a hundred thousand lines:** the log has all of them, the agent gets the last 200 and where the rest is counted. Test in Task 7.
- **Docker isn't running, or stops while agents work:** `check` and `serve` say so. During the work, runs end as failed and are tried again. Nothing hangs. Tests in Tasks 7 and 8.
- **Numbers that make no sense in the settings** (`coders: 0`, `slots: -1`, `coder_minutes: "sixty"`): refused with their place and what is allowed. Test in Task 4.

## Files

| Path under `src/swarm_cafe/` | What it's for |
|---|---|
| `core/inputs.py`, `core/handin.py`, `core/core.py`, `core/runs.py` | work with an id, interruptions, runs, gate runs, waiting providers |
| `store/schema.sql`, `store/facts.py`, `store/db.py` | their tables, late results, who has the lock |
| `settings.py`, `home.py` | the YAML file, and the folders and sign-ins of a namespace |
| `providers/__init__.py`, `providers/claude.py` | what the swarm has to know about a provider |
| `repo/git.py`, `repo/worktrees.py` | running Git safely, and the worktree manager |
| `runner/containers.py`, `runner/docker.py`, `runner/image.py`, `runner/network.py` | starting containers, the image, the firewall and name servers |
| `runner/gates.py`, `runner/agent.py`, `runner/tool.py`, `runner/swarm.py` | a gate run, an agent's run, the tool's other end, the loop |
| `inside/gate.py`, `inside/agent.py`, `inside/swarm.py`, `inside/firewall.sh` | what runs in the containers |
| `cli.py` | `swarmcafe` |

---

### Task 1: Apply decision 11

Complexity: simple
Conducted by the main session.

**Files:**
- Modify: `docs/design/T01-running-a-swarm.md`, `docs/decision-log.md` (both by `/apply-decision`), `checks/untested.toml`

- [x] **Step 1:** Run `/apply-decision 11` in a fresh agent. It adds one rule to T1.1, expected as `R1.1-6`: "`swarmcafe remove` removes a namespace and everything in it." That a separate command for records doesn't exist stays out of the page (README, "Rules for the rules", 3).
- [x] **Step 2:** Add to `[rules]` of `checks/untested.toml`, below R1.1-5: `"R1.1-6" = { step = "2", reason = "There are no commands yet" }`. Use the id the page really has.
- [x] **Step 3:** Run `<pytest> tests/checks/test_rules.py -q`. Expected: all pass.
- [x] **Step 4:** Commit `checks/untested.toml`: `checks: the rule for remove waits for its test`.

### Task 2: The links

Complexity: simple

- [x] **Step 1:** Run `just links-check`. Expected: no problem.
- [x] **Step 2:** If it reports one, run `/reconcile-links` and commit what it changed.

### Task 3: Work with an id, runs and waiting in the core

Complexity: high

**Files:**
- Create: `src/swarm_cafe/core/runs.py`, `tests/core/test_runs.py`, `tests/core/test_late.py`
- Modify: `core/inputs.py`, `core/handin.py`, `core/core.py`, `store/schema.sql`, `store/facts.py`, `store/db.py`; the callers that merge a task: `tests/support/team.py:192`, `checks/translate.py:885`, `tests/checks/test_no_gaps.py`, `tests/core/test_handin.py`, `tests/core/test_step.py`, `tests/workflow/test_transitions.py`; `docs/architecture/data.md` §4 and §8, `docs/architecture/scheduling.md` §6

**Interfaces:**
- Produces, in `core/inputs.py` (all `frozen=True, kw_only=True`):
  - `_Work.work: int | None = None`: the id of the work it was started for. `None`: the open one, as today.
  - `Checked(tree: str, output: str | None = None, seconds: float | None = None)`, and `Commit.check: Checked | None = None`: check passed on exactly this commit.
  - `CheckResult.sha: str | None` (default `None`), `CheckResult.tree: str | None = None`. Without a `sha` it needs a `tree`, and `ok` must be `False`.
  - `MergeResult.merged: str | None = None`: what a task became on the epic's branch. A task's successful merge without it is refused.
  - `Interrupted(_Work)` with `reason: Literal["stopped", "crashed", "usage_limit", "sign_in", "moved_on"]` and `text: str = ""`.
  - `RunStarted(_Input)`: `ticket: int`, `work: int`, `provider: str`, `model: str`, `effort: str | None`, `file: str`.
  - `RunEnded(_Input)`: `ticket: int`, `run: int`, `how: Literal["handed_in", "asked", "failed", "interrupted"]`, `cost: float | None = None`, `then: FailedTry | Interrupted | None = None`, `provider_until: datetime | None = None`.
  - `GateEnded(_Input)`: `ticket: int`, `gate: str`, `command: str`, `tree: str`, `ok: bool`, `waited: float`, `seconds: float`, `file: str`, `run: int | None = None`.
  - `ProviderReady(_Input)`: `provider: str`.
- Produces, in `core/core.py`:
  - `Core.work(ticket: int) -> Work | None`, with `Work(id: int, ticket: int, role: str, employee: str)`: the open one.
  - `Core.open_runs() -> list[Run]`, with `Run(id: int, work: int, ticket: int, employee: str, provider: str, file: str)`.
  - `Core.passed(gate: str, command: str, tree: str) -> bool`.
  - `Core.providers_waiting() -> dict[str, ProviderWait]`, with `ProviderWait(reason: Literal["usage_limit", "sign_in"], until: datetime | None)`. One whose time is over isn't in it.
  - `Waiting.not_before: datetime | None`: a failed ticket's next try.
- Produces, in `store/db.py`: `StoreInUse.holder: str`, and `Store.open(path, *, on_commit=…, holder: str = "")`, which writes `holder` into the lock file once it has the lock.

- [x] **Step 1: Write the failing tests for work with an id** in `tests/core/test_late.py`, with `Running` and the worlds of `tests/support`:

```python
def test_a_result_of_ended_work_moves_nothing_in_the_same_visit(running):
    # Ada's run failed, Ada took the task again, and then her first run hands in after all
    ...
    first, second = ...
    running.hand(Commit, task, role="coder", employee="Ada", work=first, sha="c1", branch="b", tests=TESTS,
                 check=Checked(tree="t1"))
    running.run()
    assert running.state(task) == "in_progress"
    assert running.one("SELECT late FROM result WHERE sha = 'c1' AND kind = 'commit'") == 1
    assert running.core.work(task).id == second

def test_the_work_after_take_is_the_one_a_run_belongs_to(running): ...      # Core.work before and after `take` differ
def test_work_that_never_existed_is_refused(running): ...                    # "there is no work 999 on task"
def test_a_late_failed_try_isnt_counted(running): ...                        # facts(task).counts.tries == 0
```

- [x] **Step 2: Write the failing tests for the rest** in `tests/core/test_runs.py`:

```python
def test_an_interruption_ends_the_work_and_is_no_try(running, reason): ...   # for each reason: work is None, tries == 0, no pause
def test_commit_and_check_come_together(running): ...                        # one hand-in, then the task is in code_review
def test_a_failed_check_without_a_commit_counts(running): ...                # 9: in_progress, the 10th: blocked; the work stays open until then
def test_a_failed_check_without_a_commit_after_an_old_commit(running): ...   # `built` doesn't apply, waiting() names the coder
def test_a_passed_check_without_a_commit_is_refused(running): ...
def test_a_tasks_merge_says_what_it_became(running): ...                     # refused without `merged`, saved with it
def test_pauses_grow(running): ...                                          # not_before is 1, then 5 minutes later; the third blocks
def test_a_run_and_what_ended_it_are_saved_together(running): ...            # RunEnded(then=FailedTry): both rows or none
def test_a_usage_limit_holds_up_the_provider(running): ...                   # until = provider_until, else now + 15 minutes; gone when it's over
def test_a_refused_sign_in_waits_until_the_provider_is_ready(running): ...
def test_a_pass_counts_for_the_same_gate_command_and_tree_only(running): ...
def test_the_lock_says_who_has_it(tmp_path): ...                             # StoreInUse.holder == "process 12 on box in /work"
```

- [x] **Step 3:** Run `<pytest> tests/core/test_late.py tests/core/test_runs.py -q`. Expected: they fail on the missing names.
- [x] **Step 4: Change the schema.**
  - `result`: `tree TEXT`, `merged TEXT`, `late INTEGER NOT NULL DEFAULT 0 CHECK (late IN (0, 1))`. The `CHECK` on `sha` lets a failed `check` have a `tree` instead.
  - `run (id, work, ticket, employee, role, provider, model, effort, file, started, ended, how, cost)`, at most one open run for each work (unique index).
  - `gate_run (id, ticket, run, gate, command, tree, ok, waited, seconds, file)`.
  - `pause (ticket PRIMARY KEY, until)` and `provider_wait (provider PRIMARY KEY, reason, until)`. These two can change. `run` only changes from open to ended, `gate_run` never, each by a trigger like `result_u`.
- [x] **Step 5: Implement.**
  - A result whose `work` has ended or belongs to an older visit goes through `_too_late`, which now takes the visit from the work and sets `late = 1`. Every query in `facts.py`, `handin.py` and the schema's views and triggers that reads the results of the current visit, or looks for a passed check, a tested rule or a mergeable commit, leaves out `late = 1`.
  - A `Commit` with `check` saves its rule tests first, then takes a second event for the check's result, since `what-was-handed-in-stays` only accepts rule tests of the newest event.
  - `Interrupted` ends the work and writes no result. `FailedTry` sets the pause: 1 minute after the first, 5 after the second. Any other result of the ticket removes it.
  - `RunEnded.then` goes through the same code as when it's handed in alone.
- [x] **Step 6:** Update the callers named above: a task's `MergeResult` gets `merged="m-" + sha`, or a fixed `"m1"` where there is none.
- [x] **Step 7:** Run `<pytest> tests/core tests/store tests/workflow tests/epics -q`. Expected: all pass.
- [x] **Step 8:** Write down in `data.md` §4 (a check without a commit, the tree, what a merge became, late results) and §8 (gate runs), and in `scheduling.md` §6 the table of record section 11, "Counts as a try". Run `just links-check`.
- [x] **Step 9:** Commit: `core: results belong to a piece of work, and runs are saved`.

### Task 4: Settings, namespaces and providers

Complexity: medium

**Files:**
- Create: `src/swarm_cafe/settings.py`, `home.py`, `providers/__init__.py`, `providers/claude.py`, `tests/settings/test_settings.py`, `tests/settings/test_home.py`, `tests/settings/test_claude.py`
- Modify: `pyproject.toml` (PyYAML pinned, `types-PyYAML` for development), `uv.lock`, `checks/untested.toml`, `docs/architecture/data.md` §9, `docs/architecture/overview.md` §6

**Interfaces:**
- Produces, in `settings.py`:
  - `class Wrong(Exception)` with `problems: tuple[str, ...]`: everything wrong with the file, not only the first.
  - `Model(provider: str, name: str, effort: str | None)`, `Employee(name: str, role: str, model: Model)`, `Gate(command: str, slots: int, silence: timedelta)`, `Limits(coders: int, coder: timedelta, answer: timedelta)`, `Tools(base: str, setup: tuple[str, ...], caches: Mapping[str, str])`.
  - `Settings(project: str | None, main_branch: str, branch_prefix: str, protected: tuple[str, ...], employees: tuple[Employee, ...], limits: Limits, gates: Mapping[str, Gate], tools: Tools, name_servers: tuple[str, ...])`.
  - `read(text: str, providers: Mapping[str, Provider]) -> Settings`, and `DEFAULT: str`, the file of record section 5 with its comments.
- Produces, in `home.py`: `Home(root: Path, namespace: str)`, which refuses a wrong name with `BadName`; the properties `folder`, `config`, `database`, `runs`, `gates`, `repo`, `worktrees`, `caches`, `slots`; `create() -> bool` (writes `DEFAULT` when there is no file); `sign_in(provider: str) -> str | None`; `save_sign_in(provider: str, secret: str) -> None`.
- Produces, in `providers/__init__.py`:
  - `Provider` (Protocol): `name: str`, `models: tuple[str, ...]`, `efforts: tuple[str, ...]`, `secret_variable: str`, `agent(model: Model) -> list[str]` (the arguments that go between `acpx --approve-all --format json --json-strict` and the verb), `trouble(line: Mapping[str, Any]) -> Trouble | None`.
  - `Trouble(kind: Literal["usage_limit", "sign_in", "passing"], text: str, until: datetime | None)`.
  - `REAL: dict[str, Provider] = {"claude": Claude()}`.

- [x] **Step 1: Write the failing tests.** Those with a rule carry `@pytest.mark.rule(…)`:

```python
def test_the_default_file_is_valid(): ...                       # R8.1-2: read(DEFAULT) gives 2 coders, 60 and 15 minutes, 1 slot, 10 minutes of silence
def test_a_difficulty_picks_the_default_providers_model(): ...  # R2.2-2, R2.2-3: medium → Model("claude", "opus", "high")
def test_difficulties_can_be_renamed(): ...                     # {"quick": "sonnet"} and difficulty: quick → effort None
def test_a_model_needs_its_provider(): ...                      # R2.2-4: "employees[0]: model needs provider beside it"
def test_any_provider_and_model(): ...                          # R2.2-1: with {"claude": …, "scripted": …}, an employee of each
def test_protected_files_come_from_the_settings(): ...          # R9.2-1
@pytest.mark.parametrize(("change", "says"), [
    ("limits.coders=0", "limits.coders: 0 isn't allowed, it has to be 1 or more"),
    ("gates.check.slots=-1", "gates.check.slots: -1 isn't allowed, it has to be 1 or more"),
    ("limits.coder_minutes='sixty'", "limits.coder_minutes: 'sixty' isn't a number"),
    ("employees.0.difficulty='hard'", "employees[0].difficulty: there is no 'hard', only high, medium, low"),
    ("providers.claude.difficulties.high='opus huge'", "claude has no effort 'huge', only low, medium, high, xhigh, max"),
    ("colour='red'", "colour: there is no such setting"),
    ("name_servers=['192.168.1.1']", "192.168.1.1 is a private address, and containers can't reach those"),
    ("project='https://me:secret@example.com/x'", "the address of the project has a password in it"),
])
def test_what_is_wrong_says_where_and_what_would_be_right(change, says): ...   # and "secret" is in no message
def test_all_problems_come_at_once(): ...
def test_broken_yaml_says_the_line(): ...
def test_a_namespace_has_a_name_that_is_a_folder(name): ...     # refused: "", "..", "a/b", ".x", "slots"
def test_sign_ins_are_only_readable_by_you(tmp_path): ...       # mode 0600, also when the file existed with 0644
def test_what_claude_says_when(): ...                           # -32000 "Authentication required" → sign_in; a usage limit with its reset → until; "overloaded" → passing; other errors → None
```

- [x] **Step 2:** Run `<pytest> tests/settings -q`. Expected: import errors.
- [x] **Step 3:** Implement. Claude: models `fable`, `opus`, `sonnet`, `haiku`; efforts `low`, `medium`, `high`, `xhigh`, `max`; variable `CLAUDE_CODE_OAUTH_TOKEN`; agent `["--model", name, "claude"]`. Look up in Claude Code's documentation how a usage limit and its reset time read, and note the source in a comment: the spike couldn't show it.
- [x] **Step 4:** Run the tests again. Expected: all pass. Remove R2.2-1 to -4, R8.1-2 and R9.2-1 from `checks/untested.toml`.
- [x] **Step 5:** `data.md` §9: where the settings are. `overview.md` §6: PyYAML.
- [x] **Step 6:** Commit: `settings: the file of a namespace, its models and sign-ins`.

### Task 5: The worktree manager

Complexity: high

**Files:**
- Create: `src/swarm_cafe/repo/__init__.py`, `repo/git.py`, `repo/worktrees.py`, `tests/repo/conftest.py` (a project with a few commits, as a local path), `tests/repo/test_git.py`, `tests/repo/test_worktrees.py`, `tests/repo/test_merging.py`
- Modify: `checks/untested.toml`, `docs/architecture/repository.md` §1, §3, §5

**Interfaces:**
- Produces, in `repo/git.py`: `Git(repo: Path)`, `run(*args: str, worktree: Path | None = None, index: Path | None = None, input: bytes | None = None, ok: tuple[int, ...] = (0,)) -> bytes`, `class GitFailed(Exception)`. Each call sets `GIT_DIR` (for a worktree its own folder below `repo.git/worktrees/`), `GIT_WORK_TREE`, `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`, `GIT_TERMINAL_PROMPT=0`, and `-c core.hooksPath=/dev/null -c core.fsmonitor=false`.
- Produces, in `repo/worktrees.py`: `Worktrees(repo: Path, folder: Path, project: str, main_branch: str, prefix: str)` with
  - `problems() -> list[str]`: whether the project can be used, without changing anything.
  - `sync() -> None`: the bare clone, or a fetch of `main_branch`.
  - `prepare(epic: int, task: int) -> Checkout`, with `Checkout(path: Path, git_file: Path, conflicts: tuple[str, ...])`.
  - `tree(epic: int) -> str`: the id of what's in the worktree now, without what's ignored.
  - `refusals(epic: int, task: int, protected: tuple[str, ...]) -> list[str]`.
  - `commit(epic: int, task: int, work: int, employee: str, message: str, tree: str) -> str`. Called twice for the same work, it gives the same commit.
  - `committed(task: int, work: int) -> str | None`.
  - `save_unfinished(epic: int, task: int, work: int, employee: str, how: str) -> str | None`.
  - `merge(epic: int, task: int, title: str) -> Merge`, with `Merge(commit: str | None, tree: str | None, onto: str, conflicts: tuple[str, ...])`. It moves no branch.
  - `check_out(epic: int, commit: str) -> Path`.
  - `advance(epic: int, onto: str, commit: str) -> bool`, `merged(epic: int, task: int) -> str | None`, `drop_task(task: int) -> None`, `release(epic: int) -> None`, `small(ticket: int, commit: str) -> Path`, `tip(epic: int) -> str`.

- [x] **Step 1: Write the failing tests.** On real repositories, with the names and what they assert:

```python
# worktrees
def test_two_tasks_use_one_worktree_and_keep_what_is_ignored(): ...   # target/x written before is there for the second, an untracked file isn't
def test_two_epics_have_two_worktrees_and_a_free_one_is_reused(): ...
@pytest.mark.rule("R6.1-3")
def test_unfinished_work_of_a_task_isnt_in_the_next(): ...
@pytest.mark.rule("R9.1-3")
def test_only_its_own_branches_and_none_after_the_merge(): ...        # the project's branches and tags are the same before and after
def test_unfinished_work_is_kept_and_found_again(): ...               # save_unfinished, prepare: the file is there; None when nothing changed
def test_a_failed_reviewer_leaves_nothing(): ...
def test_BranchIsFixedAfterBuilding_nobody_but_the_coder_moves_it(): ...  # after commit(): prepare, small and changed files leave the branch where it is
# handing in
def test_names_with_spaces_line_breaks_and_umlauts(): ...
def test_what_a_hand_in_refuses(): ...                                # a protected file (also deleted or renamed), a nested .git, a conflict mark, no change at all
def test_a_nested_git_in_ignored_files_is_fine(): ...
def test_the_same_work_is_committed_once(): ...
def test_a_change_after_the_check_changes_the_tree(): ...
# nothing in a worktree decides what runs
def test_hooks_settings_and_filters_of_a_worktree_never_run(): ...    # .git replaced by a folder with hooks, .gitattributes with a filter, the user's own global hooksPath
# merging
def test_a_task_becomes_one_commit(): ...                             # three commits and one unfinished → one on the epic's branch, with Swarm-Ticket
def test_the_epics_branch_only_moves_from_where_it_was(): ...         # advance() is False after another merge
def test_a_conflict_moves_nothing_and_names_the_files(): ...
def test_a_moved_epic_comes_into_the_task_first(): ...                # A blocked, B merged, prepare(A) has B's change
def test_a_conflict_is_left_in_the_files(): ...                       # conflicts == ("a.txt",); once solved and committed, the merge is clean
def test_an_unfinished_conflict_can_go_on(): ...                      # save_unfinished with marks, prepare: marks still there, no second merge
def test_merged_is_found_again_after_a_crash(): ...
# projects
def test_what_kind_of_project_is_refused(): ...                       # no repository there, no such main_branch, private over HTTPS
```

- [x] **Step 2:** Run `<pytest> tests/repo -q`. Expected: import errors.
- [x] **Step 3: Implement.** What the tests don't decide:
  - `tree` adds everything to a temporary index and writes it (`add -A`, `write-tree`), so the worktree's own index isn't touched.
  - `merge` uses `git merge-tree --write-tree` and `commit-tree`, `advance` uses `update-ref` with the old value.
  - Bringing in the epic's branch: a clean one is a commit with both parents. With a conflict, the files are written with their marks, and `MERGE_HEAD` stays until the next commit, which then has both parents, an unfinished one too. A mark is a line that begins with `>>>>>>> <prefix>epic-<id>`.
  - Which epic has a worktree is in `worktrees/<n>.epic`, replaced in one go (`os.replace`).
  - Commits are by `<employee> <employee@swarm.cafe.invalid>`.
- [x] **Step 4:** Run the tests again. Expected: all pass. Take R6.1-3 and R9.1-3 off the list. `BranchIsFixedAfterBuilding` stays, without its step, and with the reason "It's about a branch in Git, which the database doesn't see".
- [x] **Step 5:** `repository.md`: §1 (any Git repository, when `main` is fetched), §3 (the `.git` file is read-only too), §5 (check first, then the commit; unfinished work).
- [x] **Step 6:** Commit: `repo: the worktree manager`.

### Task 6: Containers, the image and gates with slots

Complexity: high

**Files:**
- Create: `src/swarm_cafe/runner/__init__.py`, `runner/containers.py`, `runner/docker.py`, `runner/image.py`, `runner/network.py`, `runner/gates.py`, `inside/__init__.py`, `inside/gate.py`, `inside/firewall.sh`, `tests/support/containers.py` (the stand-in), `tests/runner/test_gates.py`, `tests/runner/test_network.py`, `tests/runner/test_image.py`, `tests/docker/conftest.py`, `tests/docker/test_isolation.py`, `tests/docker/test_slots.py`
- Modify: `pyproject.toml` (markers `docker` and `e2e`, both left out by default; the files of `inside/` in the package), `checks/run.py`, `tests/checks/test_run.py`, `checks/untested.toml`, `docs/architecture/scheduling.md` §3, `docs/architecture/repository.md` §3 and §6, `docs/architecture/agents.md` §7, `docs/architecture/overview.md` §5

**Interfaces:**
- Consumes: `Settings`, `Gate`, `Tools`, `Home` (Task 4), `Checkout` (Task 5), `GateEnded` (Task 3).
- Produces, in `runner/containers.py`:
  - `Mount(source: Path, writable: bool = False, target: Path | None = None)`; without a target it's the same path.
  - `Job(name: str, command: tuple[str, ...], folder: Path, mounts: tuple[Mount, ...], variables: Mapping[str, str], secrets: Mapping[str, str])`.
  - `Containers` (Protocol): `problems() -> list[str]`; `build(tools: Tools) -> None` (raises `BuildFailed` with the end of the output); `start(job: Job, on_line: Callable[[str], None]) -> Running`; `clean() -> list[str]` (containers and networks); `remove_images() -> list[str]`.
  - `Running` (Protocol): `wait(timeout: float | None = None) -> int | None` (`None`: it's still running), `kill() -> None`. Both containers are gone after either end.
- Produces, in `runner/docker.py`: `Docker(namespace: str, name_servers: tuple[str, ...], user: tuple[int, int])`.
- Produces, in `runner/network.py`: `refused(addresses: Iterable[str]) -> str` (the nftables rules for this machine's addresses), `machine_addresses() -> list[str]`, `name_servers(chosen: tuple[str, ...], files: tuple[Path, ...]) -> tuple[str, ...]`.
- Produces, in `runner/gates.py`: `Gates(containers: Containers, home: Home, settings: Settings, clock: Callable[[], datetime])` with `run(gate: str, checkout: Checkout, tree: str, number: str, *, on_line: Callable[[str], None], on_wait: Callable[[bool], None], stop: threading.Event) -> GateRun`, and `GateRun(ok: bool, waited: float, seconds: float, file: Path, tail: tuple[str, ...], why: str)`. `why` is empty, `"stopped"`, `"silent for 10 minutes"` or `"its container broke"`.

- [x] **Step 1: Write the failing tests without Docker.** `tests/support/containers.py` has `Local(Containers)`: it runs a job as an ordinary process group on the machine, with the job's variables and folder. `inside/gate.py` therefore runs for real in `check`.

```python
# tests/runner/test_gates.py
@pytest.mark.rule("R8.3-2")
def test_a_second_run_waits_for_the_slot(): ...           # with 1 slot the runs don't overlap, and the second has waited > 0
def test_two_swarms_share_the_slots(): ...                # two Gates with different namespaces and the same root
def test_a_slot_is_held_while_its_gate_lives_and_free_after(): ...  # the starting process is killed with SIGKILL: taken; then the gate too: free
def test_a_swarm_only_takes_its_own_number(): ...         # slots 1 beside a swarm with slots 2: it waits although the second lock is free
def test_waiting_says_who_has_the_slot(): ...             # "waiting for a slot of check, held by default, task 3"
def test_a_silent_gate_is_stopped(): ...                  # why == "silent for …"; waiting isn't silence
def test_the_log_has_everything_and_the_tail_is_short(): ...   # 100000 lines: all in the file, 200 in tail
def test_a_gate_gets_no_secrets_and_no_socket(): ...      # the Job has neither
# tests/runner/test_network.py
def test_every_address_of_the_machine_is_refused(): ...   # 203.0.113.7 and the private ranges are in the rules, and all of IPv6
def test_name_servers(): ...                              # chosen ones; resolv.conf; 127.0.0.53 → the second file; private → 1.1.1.1 and 9.9.9.9
# tests/runner/test_image.py
@pytest.mark.rule("R8.4-1")
def test_the_tools_of_the_settings_are_in_the_image(): ...  # base and every setup line are in the Dockerfile text, in order, before the swarm's own
def test_the_name_changes_with_what_is_in_it(): ...         # and with the namespace
```

- [x] **Step 2: Write the failing tests with Docker**, marked `docker`. A probe returns whether it got through. Every one runs twice: in an ordinary container or on the machine, where it has to succeed, and in a job, where it has to fail.

```python
@pytest.mark.rule("R8.2-2")
@pytest.mark.parametrize("probe", ["home_file", "service_on_each_address", "docker_gateway", "another_container",
                                   "write_central_copy", "write_git_file", "replace_git_file", "add_hook", "start_on_machine"])
def test_a_job_cannot(probe): ...
def test_the_firewall_cannot_be_changed_from_inside(): ...
def test_without_its_rules_no_job_starts(): ...            # a broken firewall.sh: start() fails and the job's command never ran
@pytest.mark.rule("R8.2-3")
def test_a_job_reaches_the_internet(): ...                 # https://registry.npmjs.org/ answers 200
def test_files_belong_to_you_and_the_cache_is_at_the_same_path(): ...
def test_a_killed_job_leaves_nothing(): ...                # no container with the label
def test_clean_only_removes_its_own(): ...                 # a container of another namespace and one without the label stay
# tests/docker/test_slots.py
def test_a_gate_that_outlives_its_swarm_keeps_its_slot(): ...
```

- [x] **Step 3:** Run `<pytest> tests/runner -q` and `<pytest> tests/docker -m docker -q`. Expected: import errors.
- [x] **Step 4: Implement** as in record sections 7 and 10. What it leaves open:
  - Docker is used through its command-line program. Secrets go in as `-e NAME` with the value only in the environment of that program.
  - The network's owner runs `inside/firewall.sh`: it loads the rules, creates `/run/ready`, and sleeps. The job starts after `docker exec` has seen that file, at most 10 seconds later.
  - The image: `FROM <base>`, the setup lines, then Python 3, Git, nftables, Node 24, ACPX 0.27.4, the adapter at the newest version that works with it, Claude Code 2.1.358, and `inside/`. All versions are constants in `image.py`.
  - `inside/gate.py <allowed> <folder> -- <command>`: tries the locks `1.lock` to `<allowed>.lock` without blocking once a second, prints `{"swarm": "waiting"}` or `{"swarm": "slot", "number": n}`, and starts the command as its child with the lock not inherited. The swarm creates the lock files, and writes `<n>.holder` when it reads the slot's line.
- [x] **Step 5:** `checks/run.py`: a part `docker` (`pytest tests/docker -m docker`, 4 cores, gate `verify`, always runs), and `not docker and not e2e` in `pytest` and `pytest-all`. `tests/checks/test_run.py`: `check` has no part that needs Docker.
- [x] **Step 6:** Run both commands of step 3 again. Expected: all pass. Take R8.2-2, R8.2-3, R8.3-2 and R8.4-1 off the list.
- [x] **Step 7:** The four pages, as record section 16 says.
- [x] **Step 8:** Commit: `runner: containers behind a firewall, and gates with slots`.

### Task 7: Agents and the loop

Complexity: high

**Files:**
- Create: `src/swarm_cafe/runner/agent.py`, `runner/tool.py`, `runner/swarm.py`, `runner/texts/coder.md`, `inside/agent.py`, `inside/swarm.py`, `tests/support/scripted_agent.py` (an ACP agent over standard input that follows a script and calls `swarm`), `tests/support/swarms.py`, `tests/runner/test_tool.py`, `tests/runner/test_agent.py`, `tests/runner/test_swarm.py`, `tests/runner/test_recovery.py`
- Modify: `checks/untested.toml`, `docs/architecture/agents.md` §6, `docs/architecture/repository.md` §6, `docs/architecture/scheduling.md` §3, `docs/implementation/workflow.md` (only where it says that check runs after the commit)

**Interfaces:**
- Consumes: everything that Tasks 3 to 6 produce.
- Known from the tasks before:
  - The core doesn't save why work was interrupted. The run's file has to hold how it ended, and the next coder's note comes from there.
  - `RunEnded` with `how="failed"` or `"interrupted"` needs its `then`, otherwise the work stays open.
  - `Worktrees.prepare(…, coder=False)` for everybody but the coder. `Worktrees.changed(before, after)` names the files that changed while check ran. `sync()` comes first at the start, since it removes the locks of a killed Git.
  - `Gates.run`: `number` is `<ticket>-<n>` and unique in the namespace. It blocks, and calls `on_line` and `on_wait` in the caller's thread. `Containers.start` calls `on_line` in another one. `start` and `clean` raise `ContainersFailed`.
  - `workplace(checkout, home, tools)` in `runner/containers.py` gives the mounts and variables that agents and gates share.
  - The image has `acpx` and `claude` on the PATH. `swarm` still has to be linked there.
  - `Local.clean()` only knows the jobs of its own process. The tests with SIGKILL need it to find those of the killed one.
  - `docs/architecture/scheduling.md` §3 still says that the tool takes the slot. The gate does, from inside its container.
- Produces, in `runner/swarm.py`: `Swarm(core: Core, settings: Settings, home: Home, worktrees: Worktrees, containers: Containers, providers: Mapping[str, Provider], clock: Callable[[], datetime], say: Callable[[str], None])` with
  - `recover() -> None`, `tick() -> bool` (starts what can start; `False` when nothing runs and nothing can), `run(stop: threading.Event) -> None`, `stop() -> None` (ends all runs as `stopped` and returns when their work is saved).
- Produces, in `runner/tool.py`: `Tool(path: Path, handle: Callable[[Request], Reply])`, one for each run, with `Request(verb: str, arguments: Mapping[str, Any])` and `Reply(ok: bool, text: str, ends: bool = False)`. One JSON line each way. The verbs `request`, `turn-ended` and `line` are for `inside/agent.py`, all others are the agent's commands.
- Produces, in `tests/support/swarms.py`: `swarm(tmp_path, project, *, containers, says: list[…]) -> Generator[SwarmUnderTest]` with `epic(*tasks: str) -> int`, `until(condition, seconds=30)`, `kill()`, `restart()`, `move_clock(minutes)`, and scripted approvals. Task 9 uses it with `Docker`.

- [x] **Step 1: Write the failing tests**, all with `Local` containers and the scripted agent:

```python
# test_tool.py
def test_what_each_command_answers(): ...                   # ticket, check, hand-in, ask
def test_a_coder_cannot_do_what_others_do(): ...            # plan, review, merge: "your role can't do that"; message, search: "this comes later"
def test_a_run_only_acts_for_itself(): ...                  # a second run's socket isn't mounted, and no argument names a run
def test_nonsense_on_the_socket_is_refused(): ...           # no JSON, 10 MB, a closed connection: the swarm goes on
def test_only_tickets_of_its_epic(): ...
# test_agent.py
def test_an_agent_that_forgets_is_reminded_once(): ...      # second prompt in the same session, then `failed`
@pytest.mark.rule("R11.4-1")
def test_everything_a_run_did_is_kept(how): ...             # for handed_in, failed, stopped: the file has the agent's lines up to the end
def test_a_sign_in_never_reaches_the_file(): ...            # the agent prints its variable: "•••" is there instead
@pytest.mark.rule("R11.2-3")
def test_a_run_that_takes_too_long_is_stopped(): ...        # after 60 minutes of the moved clock; waiting for a slot doesn't count
def test_what_the_coder_is_told(): ...                      # plan, story, reviews, answers, the last output of check, how the last run ended, files with conflicts
# test_swarm.py
def test_a_task_is_built_and_merged(): ...                  # one commit on the epic's branch, `merged` in the result is that commit
@pytest.mark.rule("R6.1-2")
def test_a_task_starts_after_the_one_it_builds_on(): ...    # and has its change in the worktree
@pytest.mark.rule("R6.1-5")
def test_a_red_check_refuses_the_hand_in(): ...             # no commit, the output is the answer, the same session goes on and hands in
def test_ten_red_hand_ins_block_the_task_and_stop_the_agent(): ...
def test_check_runs_once_for_the_same_content(): ...        # `swarm check`, hand-in and merge: 1 gate run. With a moved epic: 2
def test_files_changed_while_check_ran(): ...               # refused, and named
def test_a_red_check_after_the_merge_sends_it_back(): ...   # the epic's branch hasn't moved, and the next coder gets the output
@pytest.mark.rule("R8.3-1")
def test_never_more_coders_than_the_settings_say(): ...     # 3 epics, coders: 2
@pytest.mark.rule("R8.3-3")
def test_nothing_runs_when_there_is_nothing_to_do(): ...
@pytest.mark.rule("R11.2-1", "R11.2-4")
def test_a_lost_connection_is_tried_again_and_others_go_on(): ...   # after 1 minute; the task of another epic is merged meanwhile
def test_a_usage_limit_holds_up_only_its_provider(): ...    # says "claude: the usage limit is reached, 1 task waits until 14:00"; no try is counted
def test_a_refused_sign_in_says_what_to_do(): ...           # "run `swarmcafe auth claude`"
def test_a_question_keeps_the_unfinished_work(): ...
def test_a_cancelled_task_stops_its_agent_first(): ...      # the next task only starts when the agent is gone
def test_docker_stops_while_agents_work(): ...              # runs end as failed, `tick` goes on, and all is built once it's back
# test_recovery.py
def test_NothingIsOnlyInASession_after_a_crash_another_coder_goes_on(): ...
@pytest.mark.parametrize("point", ["container started", "agent works", "gate runs", "tree checked", "committed",
                                   "merge computed", "merge checked", "branch moved", "result handed in"])
def test_killed_at(point): ...                              # in a process of its own, SIGKILL; restarted: each task merged once, no try counted
```

- [x] **Step 2:** Run `<pytest> tests/runner -q`. Expected: the new ones fail on imports.
- [x] **Step 3: Implement.** What the record leaves open:
  - **Threads:** the loop's thread owns the core. A run and a gate each have a thread, and they call the core through a queue (`Desk.ask(call: Callable[[Core], T]) -> T`), which `tick` works off.
  - **Order of a hand-in:** `refusals`, `tree`, `core.passed` or the gate, `tree` again, `commit`, then `Commit(check=…)`. Of a merge: `merge`, `core.passed` or `check_out` and the gate, `advance`, then `MergeResult`, then `drop_task`. Each input's id is made from its work and what it is, such as `work-12-commit`, so repeating it after a crash changes nothing.
  - **Recovery:** `containers.clean()`, then `ProviderReady` for sign-ins that were refused, then for each open work of a coder: `committed` → hand in the commit; otherwise `save_unfinished` and `Interrupted("crashed")`. For each task in Release: `merged` → hand in the merge.
  - **`inside/agent.py`:** `acpx … sessions new --name run`, `set effort <e>` when there is one, then a prompt with `-f -`. It passes every line on, and after each turn asks `turn-ended`: the answer is another prompt or the end.
  - **Kill points:** `Swarm` calls `self.reached(point: str)` at each, which does nothing outside tests.
  - `texts/coder.md` says in plain words: the task, the four commands with an example each, that files are committed for it, that it must hand in or ask before it stops, and that its container goes away afterwards.
- [x] **Step 4:** Run `<pytest> tests/runner -q`. Expected: all pass, in under a minute. Take R6.1-2, R6.1-5, R8.3-1, R8.3-3, R11.2-1, R11.2-3, R11.2-4 and R11.4-1 off the list. `NothingIsOnlyInASession` stays, without its step, and with the reason "It's about what an agent knows, which the database can't see".
- [x] **Step 5:** The pages: `agents.md` §6 (check belongs to the hand-in), `repository.md` §6 (the container for check), `scheduling.md` §3 (a pass is saved for the content), `workflow.md`. Its parser (`checks/document.py`) reads the tables and names there, so only sentences change: run `<pytest> tests/checks/test_document.py tests/workflow/test_document.py -q`.
- [x] **Step 6:** Commit: `runner: coders build tasks, and tasks are merged`.

### Task 8: The commands

Complexity: medium

**Files:**
- Create: `src/swarm_cafe/cli.py`, `tests/cli/test_commands.py`, `tests/cli/test_serve.py`
- Modify: `pyproject.toml` (`[project.scripts] swarmcafe = "swarm_cafe.cli:main"`), `checks/untested.toml`

**Interfaces:**
- Consumes: `Home`, `read`, `Worktrees`, `Docker`, `Swarm`, `Store.open(holder=…)`.
- From Task 7: `Swarm.run(stop)` calls `stop()` itself at the end. `recover()` lets `GitFailed` and `ContainersFailed` through, so `serve` shows them as a refusal. `Home.create()` only makes the namespace's folder and its `config.yaml`. A run's file is `runs/<work>.ndjson`.
- Clean up only what a test made itself, by its own path. Never by a pattern in `/tmp`: other checkouts use the same prefix.
- Produces: `main(arguments: list[str] | None = None) -> int`, and `run(arguments: list[str], *, root: Path, containers: Callable[[str, Settings], Containers], providers: Mapping[str, Provider], clock: Callable[[], datetime], out: TextIO, err: TextIO, stdin: TextIO) -> int`, which tests and Task 9 call.

- [x] **Step 1: Write the failing tests:**

```python
@pytest.mark.rule("R1.1-1")
def test_auth_tries_the_sign_in_before_it_saves_it(): ...        # a good one: saved, exit 0. A wrong one: nothing saved, exit 1, the token isn't shown
@pytest.mark.rule("R1.1-3")
def test_check_says_what_is_ready_and_what_isnt(): ...           # one line each: settings, Docker, tools, project, sign-in for claude
@pytest.mark.rule("R1.1-5")
def test_every_refusal_says_how_to_fix_it(case): ...             # no project, no Docker, no sign-in, wrong settings, unknown provider, bad namespace, serve twice, remove while running
@pytest.mark.rule("R1.1-4", "R1.2-1")
def test_serve_reports_everything_before_any_work(): ...         # two problems, both named, no container started
@pytest.mark.rule("R1.2-3")
def test_a_failed_start_leaves_nothing(): ...                    # the image doesn't build: no container, and the lock is free
@pytest.mark.rule("R1.2-4")
def test_a_second_serve_says_where_the_first_is(): ...           # process id, machine and folder
@pytest.mark.rule("R1.2-5")
def test_settings_apply_from_the_next_start(): ...
@pytest.mark.rule("R1.3-1")
def test_ctrl_c_once_and_twice(): ...                            # once: work saved, exit 0, nothing running. Twice: ends within 2 seconds
@pytest.mark.rule("R1.3-2")
def test_after_a_stop_the_work_goes_on(): ...                    # no try counted, the file of the first run is in the task's commit
@pytest.mark.rule("R8.1-1")
def test_namespaces_share_nothing(): ...                         # sign-ins, settings, tickets, branches
@pytest.mark.rule("R1.1-6", "R8.1-3", "R11.4-2")
def test_remove_takes_everything_and_says_what(): ...            # another namespace and `slots` stay; "there is no namespace x" for an unknown one
```

- [x] **Step 2:** Run `<pytest> tests/cli -q`. Expected: import errors.
- [x] **Step 3: Implement** with `argparse`. `serve` runs in the foreground and prints one line for each start, end, merge and wait. `auth claude` first says to run `claude setup-token`, reads the token without showing it (`getpass` on a terminal, else standard input), and tries it with the cheapest request: `sonnet low`, "Reply with OK". `remove` takes the database's lock before it removes anything, and unregisters nothing outside its folder.
- [x] **Step 4:** Run the tests again. Expected: all pass. Take the rules above off the list.
- [x] **Step 5:** Commit: `swarmcafe: auth, check, serve and remove`.

### Task 9: The whole thing for real

Complexity: high

**Files:**
- Create: `tests/docker/rust-project/` (`Cargo.toml`, `Cargo.lock`, `src/lib.rs`, `justfile`, `.gitignore`; `serde_json` as its only dependency), `tests/docker/test_one_task.py`, `tests/docker/test_crashes.py`, `tests/docker/test_commands.py`, `tests/e2e/test_a_real_coder.py`, `checks/try_task.py`, `tests/checks/test_try_task.py`
- Modify: `justfile` (`e2e-tests`, `try-task`), `omc/AGENTS.md` (one line for each), `checks/untested.toml`, `docs/architecture/testing.md` §1 and §2, `tasks/step-3-whole-epic.md`, `tasks/step-4-chat.md`, `tasks/ci-and-releases.md`

**Interfaces:**
- Consumes: `tests/support/swarms.py` with `Docker`, `cli.run`.
- From Task 7:
  - The harness has `kill(point)`, not `kill()`: the swarm goes on in a process of its own and gets SIGKILL at that point. The containers have to be picklable for that, which was tried only with `Local`.
  - The scripted agent gets its files through `tools.caches: {SCRIPTED: scripted}`, which wasn't tried in Docker yet.
  - The image was changed (`swarm` on the PATH, `BASH_DEFAULT_TIMEOUT_MS` and `BASH_MAX_TIMEOUT_MS` at 2 hours) and never built or run since. This task is the first to do it.
  - ACPX 0.27.4 itself asks for the adapter `^0.100.0`, and the image has 0.119.2. The first real prompt with it is in this task.
  - A hand-in, `swarm check` and a merge don't count a pass when files changed while check ran. So a check that writes files Git doesn't ignore never gets through: the test project's `.gitignore` has to name `target/`.
  - A coder can ask the dev lead, the QA lead, the product manager and the owner. `try-task` answers for all of them.
- From Task 8:
  - `cli.run` handles Ctrl-C, so it has to be called in the main thread. `serving()` in `tests/support/commands.py` runs `serve` in a process of its own.
  - The scripted agent takes any sign-in but `wrong`, `busy` and `used-up`. In Docker its file has to be in the cache folder of the namespace under test.
  - `check` and `serve` build the image as part of their checks. `auth` tries the sign-in in a container (`runner/trial.py`). Neither ran with Docker yet.
  - To fix here: `runner/swarm.py` tells people to run `swarmcafe auth <provider>` without `--namespace`, which is wrong for every namespace but `default`.
- Clean up only what a test made itself, by its own path or namespace. Never by a pattern in `/tmp`: other checkouts use the same prefix.
- Produces: `python -m checks.try_task <repository> <task-file>`.

- [x] **Step 1: Write the tests with Docker** (the brief's "Done when"):

```python
def test_two_tasks_in_one_worktree_without_building_everything_again(): ...  # "Compiling" lines of check: more than 5, then exactly 1
def test_another_runs_socket_and_another_roles_command(): ...                # both fail from inside
@pytest.mark.parametrize("point", ["agent works", "gate runs", "committed", "branch moved"])
def test_killed_at(point): ...                          # after the restart no container of the old process is left, and the task is merged once
def test_two_swarms_never_exceed_the_slots(): ...       # starts and ends of 6 gate runs over 2 swarms, one killed: never 2 at once with 1 slot
def test_the_commands_from_start_to_end(): ...          # auth with the scripted provider, check, serve, Ctrl-C, remove: nothing with the label is left
```

- [x] **Step 2: Write `tests/checks/test_try_task.py`** (without Docker): the first line is the title, an empty file is refused; the namespace is `try-<folder>`, and a second repository with the same folder name is refused; without check's command in the project it stops and names the settings file; the repository's branches are the same afterwards; a question is printed, and the answer from standard input reaches the coder.
- [x] **Step 3:** Run `<pytest> tests/docker -m docker -q` and `<pytest> tests/checks/test_try_task.py -q`. Expected: the new ones fail.
- [x] **Step 4: Implement `checks/try_task.py`:** an epic with one story whose only rule is the title, your yes with its answer, the room, the check against `main`, one task that covers the rule, and both approvals, all through `Core.hand_in`. Then it runs `Swarm` until the task is Done. Fix what the tests with Docker find in the code of Tasks 6 to 8.
- [x] **Step 5: `just e2e-tests`** runs `pytest tests/e2e -m e2e`. Its one test builds a small task in a copy of the Rust project with the real provider, `sonnet medium`, up to the merge, and asserts the commit on the epic's branch, a test in it that passes, the cost in `run`, and that a question fails the test and is shown. Without a sign-in it fails and says where it looked. Neither gate has it.
- [x] **Step 6:** Run the commands of step 3 again. Expected: all pass. Run `just e2e-tests` once when a sign-in is there (`CLAUDE_CODE_OAUTH_TOKEN` or the namespace `e2e`). Without one, the task's report says that it hasn't run.
- [x] **Step 7:** `checks/untested.toml`: R6.1-4 gets step 3 and the reason "The QA lead checks whether a test fails when its rule is broken, and there is none yet". R11.2-2 gets step 4 and "Work waits for the reset, but there is no chat that says so". No entry has step 2 any more: `grep -c 'step = "2"' checks/untested.toml` prints 0.
- [x] **Step 8:** The briefs and `testing.md`, as record section 16 says, and `omc/AGENTS.md`. Then `just links-check`.
- [x] **Step 9:** Commit: `tests: a task is built for real, also when the swarm is killed`.
