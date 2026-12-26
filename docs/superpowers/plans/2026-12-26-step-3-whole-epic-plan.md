# Step 3: a whole epic, built and merged locally, Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A wish on the command line becomes an epic that the team builds, reviews, tests and merges into the project's own `main`, without help.

**Architecture:** A pure scheduler decides what starts, and the runner's loop carries it out. All roles share one kind of agent run in a container; a role adds its request, commands, workplace and time limit. Plain code does all Git work, runs the whole suite on the machine, and merges through a local stand-in for a merge request service. Scripted agents take epics through the whole path first; real instructions come last.

**Tech Stack:** Python 3.14 standard library, PyYAML, python-statemachine, SQLite, Git, Docker, ACPX (in the image only), TLA+/TLC, pytest.

**Spec:** `docs/superpowers/specs/2026-12-26-step-3-whole-epic-design.md` ("the record", §12 corrected after task 15). Where this plan and the record disagree, the record wins.

## Global Constraints

- Only the core writes to `swarm`'s database, and only the loop's thread uses the core. Every change is one transaction, together with what caused it.
- Time comes from a clock that is passed in. Nothing in `src/` but `cli.py` reads the real one.
- `check` needs no Docker. Neither `check` nor `verify` asks a model. Tests that need Docker carry the marker `docker`, slow ones `slow`, those that ask a model `e2e`.
- No task runs `just e2e-tests` or anything else that asks a real model: that needs the owner's word.
- ACPX is never installed on the machine.
- `docs/design/**` is protected: only tasks 1 to 7 change it, through `/apply-decision`.
- Whatever is done outside the database first looks whether it's done already, so it can be repeated after a crash.
- The project's folder: uncommitted changes are never overwritten, and none of its Git hooks run.
- A sign-in is never on a command line, in a log, in an image, in an error text, or in the environment of a command on the machine.
- A refusal says what's wrong and what to do about it (R1.1-5), and names everything that is missing at once.
- What runs inside a container is in `src/swarm_cafe/inside/` and only uses Python's standard library.
- A rule that gets a test carries `@pytest.mark.rule(...)` there and leaves `checks/untested.toml` in the same commit.
- Each changed transition changes `docs/implementation/workflow.md`, the machine and, where the record says so, `workflow.tla` in one commit.
- `pyright` is strict for `src` and `checks`. Lines have at most 120 characters.
- Every command that runs `uv`, also for `ruff` and `pyright`, begins with `unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV;`: the
  shell names an environment that other worktrees share.
- `<pytest>` below means `unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV; uv run --frozen python -m pytest`.
- Tests put their folders under pytest's `tmp_path`, never in `~/.swarmcafe`.
- Every commit names its files (`git add -- <path>…`) and ends with the attribution trailer the harness gives.

## Review Focus

- **The project's folder has a detached HEAD, or an unfinished merge or rebase, but no changed file:** it counts as in the way and is named. Nothing is switched, so no commit gets lost. Test in Task 12.
- **You commit to `main` in the same moment as the swarm merges:** the merge is refused, the epic goes back to CI, and your commit stays. Test in Task 12.
- **The suite changes tracked files while it runs:** its pass doesn't count, and the files are named. Test in Task 13.
- **"yes", and a second later "no, wait":** both are kept in order, and the first answer of the model comes too late. The epic doesn't start on the first one if it hasn't been decided yet. Test in Task 14.
- **`tell` with an empty text, line breaks, quotes, or a number that doesn't exist:** empty and unknown are refused with the reason, everything else arrives unchanged. Test in Task 14.

## Files

| Path under `src/swarm_cafe/` | What it's for |
|---|---|
| `scheduler/plan.py` | what starts next, when the next epic starts, who gets a slot. Pure |
| `core/inputs.py`, `core/handin.py`, `core/core.py`, `core/runs.py`, `core/shown.py`, `core/messages.py` | what comes in, and what is shown |
| `workflow/shared.py`, `workflow/epic.py`, `store/schema.sql`, `store/facts.py` | the changed transitions and tables |
| `runner/swarm.py` | the loop: carries out what the scheduler says |
| `runner/agent.py` | one agent's run, for every role |
| `runner/roles/` (`product_manager.py`, `dev_lead.py`, `coder.py`, `qa_lead.py`, `ci_agent.py`, `forms.py`) | each role's commands and workplace, and reading the JSON files |
| `runner/request.py`, `runner/texts/*.md` | what each role is told |
| `runner/ask_model.py`, `runner/decide.py`, `runner/texts/transitions.toml` | a short model request, and LLM transitions with it |
| `runner/machine.py` | commands on the machine, and ending everything they started |
| `runner/ci.py`, `runner/epic_work.py` | CI and Release; starting an epic and bringing in `main` |
| `repo/worktrees.py`, `repo/epics.py`, `repo/folder.py` | worktrees as before, `main` and epics, the project's folder |
| `connectors/merge_requests.py`, `connectors/stand_in.py` | the interface, and the local stand-in |
| `inbox.py`, `cli.py`, `settings.py`, `home.py` | `tell`, `tickets`, the settings, the folders |

---

### Task 1: Apply decision 10

Complexity: simple
Conducted by the main session.

**Files:** `docs/design/T04-tickets.md`, `docs/decision-log.md` (by `/apply-decision`), `checks/untested.toml`

- [x] **Step 1:** Run `/apply-decision 10` in a fresh agent. Expected in T4.8: when all stories of an epic you agreed to are cancelled, the epic is cancelled too.
- [x] **Step 2:** If it added a rule, list its id in `[rules]` of `checks/untested.toml`: `{ step = "3", reason = "The workflow doesn't do this yet" }`.
- [x] **Step 3:** Run `<pytest> tests/checks/test_rules.py -q`. Expected: all pass. Commit `checks/untested.toml` if it changed.

### Task 2: Apply decision 13

Complexity: simple
Conducted by the main session.

**Files:** `docs/design/T04-tickets.md`, `docs/design/README.md`, `docs/decision-log.md`

- [x] **Step 1:** Run `/apply-decision 13` in a fresh agent. Expected: R4.6-1 reads "An epic is started when there's room for it (T12.2).", and step 2 of "The path of a wish" in the README no longer names the engineering manager. The log's entry names only R4.6-1; the README belongs to its real set.
- [x] **Step 2:** Run `<pytest> tests/checks/test_rules.py -q`. Expected: all pass.

### Task 3: Apply decision 14

Complexity: simple
Conducted by the main session.

**Files:** `docs/design/T09-the-repository.md`, `docs/design/T04-tickets.md`, `docs/design/T12-keeping-work-flowing.md` (as far as the decision reaches them), `docs/decision-log.md`, `checks/untested.toml`

- [x] **Step 1:** Run `/apply-decision 14` in a fresh agent. Expected: a rule in T9.1 about the project's folder, and that uncommitted changes keep new epics from starting. Decision 13's wording of R4.6-1 stays.
- [x] **Step 2:** List each new rule in `checks/untested.toml`: `{ step = "3", reason = "The swarm doesn't look at the project's folder yet" }`. Run and commit as in Task 1.

### Task 4: Apply decision 15

Complexity: simple
Conducted by the main session.

**Files:** `docs/design/T09-the-repository.md`, `docs/decision-log.md`

- [x] **Step 1:** Run `/apply-decision 15` in a fresh agent. Expected: R9.2-3 also covers a story that changes in the review of the finished epic.
- [x] **Step 2:** Run `<pytest> tests/checks/test_rules.py -q`. Expected: all pass.

### Task 5: Apply decision 16

Complexity: simple
Conducted by the main session.

**Files:** `docs/design/T07-the-whole-epic.md`, `docs/decision-log.md`, `checks/untested.toml`

- [x] **Step 1:** Run `/apply-decision 16` in a fresh agent. Expected: T7.4 says that a finished epic waits in Release while the project's folder has uncommitted changes, and that this doesn't send it back to CI.
- [x] **Step 2:** List a new rule as in Task 3. Run and commit as in Task 1.

### Task 6: Apply decision 17

Complexity: simple
Conducted by the main session.

**Files:** `docs/design/T11-interruptions-and-failures.md`, `docs/decision-log.md`

- [x] **Step 1:** Run `/apply-decision 17` in a fresh agent. Expected: R11.2-3 names planning and starting an epic among what may take longer than 15 minutes.
- [x] **Step 2:** Run `<pytest> tests/checks/test_rules.py -q`. Expected: all pass.

### Task 7: Apply decision 18

Complexity: simple
Conducted by the main session.

**Files:** `docs/design/T07-the-whole-epic.md`, `docs/decision-log.md`

- [x] **Step 1:** Run `/apply-decision 18` in a fresh agent. Expected: R7.4-2 and R7.4-3 say that a rebase becomes a merge once a conflict with `main` was solved. Decision 16's wording stays.
- [x] **Step 2:** Run `<pytest> tests/checks/test_rules.py -q`. Expected: all pass.

### Task 8: The links

Complexity: simple
Conducted by the main session.

**Files:** the pages that tasks 1 to 7 changed, as far as a link in them is broken

- [x] **Step 1:** Run `just links-check`. Expected: no problem.
- [x] **Step 2:** If it reports one, run `/reconcile-links` and commit what it changed, by name.

### Task 9: The workflow and the core

Complexity: high

**Files:**
- Create: `tests/core/test_epic_commit.py`, `tests/core/test_passing_on.py`, `tests/core/test_folder.py`
- Modify: `src/swarm_cafe/workflow/shared.py`, `workflow/epic.py`, `workflow/types.py`, `core/inputs.py`, `core/handin.py`, `core/core.py`, `core/shown.py`, `store/schema.sql`, `store/facts.py`; `docs/implementation/workflow.md`, `docs/implementation/workflow.tla`, `docs/architecture/data.md` §4; `checks/translate.py`, `checks/try_task.py`; `tests/support/team.py`, `tests/support/scripts.py`, `tests/support/swarms.py`, `tests/workflow/test_transitions.py`, `tests/core/test_handin.py`, `tests/checks/test_no_gaps.py`

**Interfaces** (inputs are `frozen=True, kw_only=True`):
- Changed: `RoomForEpic.role` is `SWARM` by default, and only the swarm hands it in. `has_to_act` gives `SWARM` for a Ready epic without room.
- Changed: `Problem` gets `conflicts: tuple[str, ...] = ()` and `protected: tuple[str, ...] = ()` (those of `conflicts` that are protected files). `finding` gets the columns `conflicts`, `protected` and `solution`, and `settled` also allows `'solved'`.
- Changed: `MainBroughtIn` gets `sha: str | None = None` (the epic's commit afterwards, needed when `ok`), `conflicts`, `protected`, and `check_failed: str | None = None` (the output). `ok=True` with `check_failed` saves the finding ("Check fails with the latest main", `main at <base>`, "Make check pass again"), with the output in its text, and is no conflict.
- New: `ConflictSolved(_Work)`: `finding: int`, `solution: str` (a commit), `main_is_in: bool`. From the product manager in In Progress. With `main_is_in` the finding is settled as `solved`. Until it's handed in, `has_to_act` gives `PRODUCT_MANAGER` for an epic with an open finding whose `protected` isn't empty.
- New: `ProtectedChanged(_Input)`: `ticket`, `work: int`, `sha`, `files: tuple[str, ...]`, `check_failed: str | None = None`. Only while the product manager works on the epic in Ready or Product Review. It ends no work.
- New: `Note(_Input)`: `ticket`, `role`, `employee: str | None`, `text`. A table `note`; it moves nothing and ends no pause.
- New: `PassOn(_Input)`: `ticket`, `role`, `to`, `text`, `work: int | None = None`. A table `passed_on (id, question, by_role, to_role, text)`. `facts.question.asked` is the last `to_role`. Refused when `to` has passed this question on before, unless `to` is `OWNER`. After 3 failed tries of whoever is asked, the core passes the question to `OWNER` itself, with the last failure as its text.
- New: `FolderSeen(_Input)`: `files: tuple[str, ...]`, saved in a table `project_folder` when it differs from the last one. `Core.in_the_way() -> tuple[str, ...]`. While it isn't empty, `RoomForEpic` is refused, and `Core.waiting()` gives an epic in Release the reason "uncommitted changes in the project's folder: <files>".
- New: `Core.epic_commit(epic: int) -> str | None`: the newest of the epic's `main_in.sha`, `ProtectedChanged.sha`, a merged task's `merged`, and a CI fix's `sha`. An epic's `Review` that names another commit is refused.
- Changed: `Reviewed` gets `sha: str`. `Shown` gets `notes: tuple[tuple[str, str], ...]` and `reviewed: Mapping[str, str]` (role to the commit of its last review).
- Changed: `WORKERS` allows `SWARM` in (epic, CI), (epic, Release) and (task, CI). A merge has begun when the swarm has open work on the epic in Release; `TakeWork` on a ticket being cancelled stays refused.
- Transitions: `cancel` also applies to an epic past Backlog when all its stories are cancelled, or are being cancelled, and it isn't in Release. `main-moved` also applies when the epic is being cancelled and no merge has begun; without that, a cancellation in Release still waits for the merge.

- [x] **Step 1: Write the failing tests**, with `Running` and the worlds of `tests/support`:

```python
# tests/core/test_cancel.py
def test_an_epic_is_cancelled_with_its_last_story(running): ...          # agreed, both stories cancelled: epic "cancelled"
def test_before_you_agreed_it_stays_in_backlog(running): ...              # both cancelled in backlog: epic "backlog"
def test_an_epic_that_waits_in_release_is_cancelled_through_ci(running): ...  # moves: main-moved, cancel. No ci result
def test_a_merge_that_has_begun_is_finished_first(running): ...           # TakeWork by the swarm, cancel, MergeResult: "done"

# tests/core/test_epic_commit.py
def test_a_review_of_an_older_commit_is_refused(running): ...
def test_protected_changes_move_the_epics_commit(running): ...
def test_check_that_fails_with_main_is_a_finding_and_no_conflict(running): ...  # finding.fix == "Make check pass again"
def test_protected_conflicts_go_to_the_product_manager_first(running): ...      # role: product_manager, then dev_lead
def test_when_only_protected_files_conflict_nobody_else_acts(running): ...      # main_is_in: product_review follows

# tests/core/test_passing_on.py
def test_the_question_goes_to_the_new_one(running): ...
def test_it_doesnt_go_back_to_who_passed_it_on(running): ...
def test_after_three_failures_you_are_asked(running): ...                 # asked == "owner", text has the last failure

# tests/core/test_folder.py
def test_no_room_while_something_is_in_the_way(running): ...
def test_an_epic_in_release_says_what_is_in_the_way(running): ...
```

- [x] **Step 2:** Run `<pytest> tests/core -q`. Expected: the new tests fail on missing names, all others pass.
- [x] **Step 3: Change `workflow.md`** as the record's section 9 says ("All stories cancelled" and "Other changes to the workflow's page"), then `workflow.tla` for `decision 10` (`EpicCancel`; `EpicNeverStuck` counts a cancelled epic as finished). `main-moved` needs no change in either model.
- [x] **Step 4: Change the schema, the inputs and the machines** as in Interfaces. For every new `CHECK` or constraint with a name, add the refused write to `tests/store/test_constraints.py`.
- [x] **Step 5: Change the callers:** `team.py` (the swarm gives room; reviews name `epic_commit`), `scripts.py` (`_main_conflicts` with `conflicts`), `swarms.py`, `translate.py`, `try_task.py`, `test_no_gaps.py`. Add scripts to `scripts.py` for: all stories cancelled, a check that fails with `main`, a protected conflict, a passed-on question.
- [x] **Step 6:** Run `<pytest> tests/core tests/workflow tests/epics tests/store tests/checks -q`, then `<pytest> -m "tlc or crash" -q`. Expected: all pass. Remove R4.2-5 and the rule of decision 10 from `untested.toml`.
- [x] **Step 7:** Commit: `workflow: what a whole epic needs, from room to the way out of Release`.

### Task 10: The scheduler

Complexity: high

**Files:**
- Create: `src/swarm_cafe/scheduler/__init__.py`, `scheduler/plan.py`, `tests/scheduler/test_order.py`, `tests/scheduler/test_next_epic.py`, `tests/scheduler/test_slots.py`
- Modify: `src/swarm_cafe/runner/swarm.py`, `runner/gates.py`, `runner/desk.py`, `runner/agent.py`; `docs/architecture/scheduling.md` §1, §3 to §5; `tests/runner/test_swarm.py`, `tests/runner/test_gates.py`, `tests/docker/test_slots.py`

**Interfaces** in `scheduler/plan.py` (all frozen, no imports from `runner`, `store` or `repo`):
- `class Group(IntEnum)`: `ANSWER, MODEL, CI, REVIEW, RETURNED, NEW, PLAN, START`, in this order.
- `Wait(key: str, group: Group, role: str, place: int, ticket: int, epic: int | None, worktree: int | None, not_before: datetime | None)`. `place` is the epic's place in the order; `worktree` is the epic whose worktree it needs, `-1` CI's worktree, `None` none.
- `Busy(key: str, role: str, employee: str | None, worktree: int | None)`.
- `Person(name: str, role: str, usable: bool)`.
- `Snapshot(now, waits: tuple[Wait, ...], busy: tuple[Busy, ...], people: tuple[Person, ...], coders: int, ready: tuple[int, ...], starting: bool, in_the_way: bool)`. `ready`: Ready epics without room, first by priority, without Blocked ones. `starting`: an epic has room and hasn't started, or has started and has a story without a plan.
- `Start(wait: Wait, employee: str | None)`; `Plan(starts: tuple[Start, ...], room: int | None, held_up: tuple[Wait, ...])`; `decide(there: Snapshot) -> Plan`. `held_up`: what could start if a provider could be used.
- `order(wait: Wait) -> tuple[int, int, int]`: group, place, ticket.
- `compete(waiting: Sequence[tuple[tuple[int, int, int], str]], holding: int, slots: int) -> frozenset[str]`: the keys that may compete now.

In the runner: `Swarm._snapshot() -> Snapshot`, and `_start` only carries out `decide`. `runner/gates.py` gets `Turnstile(slots: Mapping[str, int])` with `enter(gate, key, order) -> None`, `may_compete(gate, key) -> bool`, `has_slot(gate, key) -> None`, `leave(gate, key) -> None`, which is thread-safe and uses `compete`. `Gates.run` takes `order: tuple[int, int, int]`, starts its container only when it may compete, and ends and later restarts one that still waits when it may no longer. That counts as waiting.

- [x] **Step 1: Write the failing tests** with plain values:

```python
@pytest.mark.rule("R4.5-1", "R6.1-1", "R6.1-6")
def test_the_order_of_the_groups(): ...            # one wait of each group, shuffled: they start in Group's order
def test_within_a_group_the_epics_place_decides(): ...
@pytest.mark.rule("R12.2-2")
def test_only_coders_count(): ...                  # coders=1, one coder busy: a review and a plan start, a task doesn't
@pytest.mark.rule("R2.1-7")
def test_one_employee_does_everything_of_its_role(): ...   # 5 reviews, 1 QA lead: 5 starts
@pytest.mark.rule("R6.1-7")
def test_a_worktree_has_one_at_a_time(): ...       # two waits with worktree=7: one start. worktree=8 starts beside it
def test_nothing_starts_before_its_time(): ...
def test_the_one_with_the_fewest_runs_is_taken(): ...         # two QA leads, one busy: the other. Unusable ones never
@pytest.mark.rule("R4.6-1", "R12.2-1", "R12.2-3")
def test_room_when_coders_lack_work(): ...         # coders=2, 1 task could start, ready=(5, 6): room == 5
@pytest.mark.parametrize("why", ["enough tasks", "starting", "in the way", "none is ready"])
def test_no_room(why): ...                         # room is None
def test_only_the_first_ones_compete(): ...        # slots=2, holding=1, three wait: only the first by order
```

and in `tests/runner/test_gates.py`:

```python
def test_a_later_run_steps_back_for_an_earlier_one(): ...   # and gets the slot after it; its `waited` covers both waits
def test_a_run_with_a_slot_goes_on(): ...
```

- [x] **Step 2:** Run `<pytest> tests/scheduler tests/runner/test_gates.py -q`. Expected: the new ones fail on missing names.
- [x] **Step 3: Implement `plan.py`**, then the turnstile, then `_snapshot` and `_start`. A returned task is one in In Progress. A free coder is `coders` minus busy coders.
- [x] **Step 4:** In `tests/runner/test_swarm.py`, name `WorkFitsTheMachine` in a test that starts 5 tasks in 5 epics with `coders: 2` and never sees more than 2 coders. Remove its step in `untested.toml`, and the rules above.
- [x] **Step 5:** Run `<pytest> tests/scheduler tests/runner -q`. Expected: all pass.
- [x] **Step 6:** Commit: `scheduler: decides what starts, when the next epic does, and who gets a slot`.

### Task 11: One run for all roles

Complexity: high

**Files:**
- Create: `src/swarm_cafe/runner/roles/__init__.py`, `roles/forms.py`, `roles/product_manager.py`, `roles/dev_lead.py`, `roles/coder.py`, `roles/qa_lead.py`, `runner/texts/product_manager.md`, `dev_lead.md`, `qa_lead.md` (short ones, enough for scripted agents; Task 16 writes the real ones), `tests/runner/roles/test_forms.py`, `test_commands.py`, `test_requests.py`
- Modify: `runner/agent.py`, `runner/request.py`, `runner/swarm.py`, `runner/desk.py`, `repo/worktrees.py` (`small`, `prepare`), `settings.py`; `docs/architecture/agents.md` §5; `tests/support/scripted_agent.py`, `tests/support/swarms.py`, `tests/runner/test_agent.py`, `test_recovery.py`, `tests/settings/test_settings.py`, `checks/try_task.py`

**Interfaces:**
- `runner/agent.py`: `AgentRun` replaces `CoderRun`. It keeps the course of a run: container, socket, record, time limit, reminder, end. Everything about a role is behind

```python
class Part(Protocol):
    limit: timedelta
    commands: Mapping[str, Callable[[list[str]], Reply]]
    def workplace(self) -> Checkout: ...
    def request(self) -> str: ...
    def over(self, ending: Ending) -> None: ...      # what is saved or thrown away in its workplace
```

- `runner/roles/__init__.py`: `part(kind: str, run: AgentRun, shop: Shop, ...) -> Part`, with `kind` one of `"task"`, `"review"`, `"plan"`, `"start"`, `"conflict"`, `"question"`, `"messages"`, `"ci"`. The last two raise `NotImplementedError` until tasks 13 and 14.
- `runner/roles/forms.py`: `epic(text: str) -> WriteEpic`, `plan(text) -> tuple[TaskPlan, ...]`, `findings(text) -> tuple[Problem, ...]`, `replacement(text) -> ReplaceTask`. Each raises `Incomplete(problems: tuple[str, ...])` with every problem and its place, such as `stories[1].rules: is missing`. `ids` are filled in by the caller.
- Commands and their words: `ticket [n]`, `note [n] "<text>"`, `ask <role> "<text>"`, `answer "<text>" [--plan <file>]`, `pass <role> "<why>"`, `epic <file>`, `order <n>…`, `cancel <n> "<why>"`, `agreed "<your words>"`, `protect --message "<text>"`, `start`, `plan <file>`, `review [--findings <file>] [--changed-test <name>]… --text "<text>"`, `replace <file>`, `check`, `hand-in … [--require-ci]`. `say`, `run`, `verify` and `problems` come with tasks 13 and 14.
- `Worktrees.small(ticket: int, commit: str) -> Checkout`, and `Worktrees.drop_small(ticket: int)`. `Worktrees.review(epic: int, commit: str) -> Checkout`: the epic's worktree on exactly this commit; `over` puts it back. `Worktrees.keep_reviewed(ticket: int, role: str, commit: str)` holds a ref `refs/swarm/reviewed/<ticket>/<role>`, `drop_reviewed(epic: int)` lets them go.
- `settings.py`: `Employee.personality: str`, `Limits.plan: timedelta`, `Limits.ci: timedelta`, `Limits.answer: timedelta` (now used), `Settings.approval: Literal["none", "owner"]`, `Settings.transitions: Model` (of the default provider), `Gate.where`, and the default file from the record's section 10. `Settings.missing_roles() -> list[str]` without the engineering manager. A gate `verify` with `command: null` is allowed by `read` and reported by `check` and `serve`.
- Every request shows a ticket's notes (`Shown.notes`), and for a question that was passed on, by whom and why
  (`Asked.passed_on`).
- `Swarm._snapshot` covers the work of all these roles, and `Swarm._say_what_waits` names what waits, not always "tasks".
- `Swarm(..., only_coders: bool = False)`: for `try-task`. Only tasks and merges are started, the folder isn't looked at, and no other role is needed.

- [x] **Step 1: Write the failing tests.** `test_forms.py`: one complete example of each file, and one with three things wrong, whose three problems are all named. `test_commands.py`, with a table of the record's section 6:

```python
@pytest.mark.parametrize(("role", "verb"), [(role, verb) for role in ROLES for verb in VERBS])
def test_a_role_has_its_commands_and_no_others(role, verb): ...    # refused: "Your role can't do that: <verb>. …"
@pytest.mark.rule("R9.2-2", "R9.2-3")
def test_protect_takes_only_protected_files(...): ...              # and commits them when check fails, with its output
@pytest.mark.rule("R4.6-2", "R4.6-4")
def test_only_the_product_manager_starts_an_epic(...): ...         # `ask owner` instead of `start`: the epic is blocked
@pytest.mark.rule("R4.2-7")
def test_a_story_changes_in_the_review_after_agreed(...): ...      # refused without `agreed`; a finding follows
def test_a_plan_of_a_changed_protected_file_gets_checks_output(...): ...
def test_the_approval_is_the_one_from_when_the_epic_was_created(...): ...   # the settings change afterwards: no effect
def test_what_a_reviewer_changed_is_gone(...): ...                 # the next coder's `git status` is empty
```

`tests/settings/test_settings.py`: `approval: merge_request` and `where: project` are refused with "comes with step 6"; every
missing role is named at once, and never the engineering manager; the new defaults are those of the record's section 10.

`test_requests.py`:

```python
@pytest.mark.rule("R2.1-8")
def test_name_and_personality_come_first(): ...
@pytest.mark.rule("R6.2-3", "R7.2-2")
def test_after_a_fix_only_what_changed_is_reviewed(): ...          # names the old commit and the changed files; also after a rebase
@pytest.mark.rule("R6.3-1", "R6.3-2")
def test_findings_reach_the_coder_with_place_and_fix(): ...
def test_a_finding_from_ci_says_to_run_its_tests(): ...
```

- [x] **Step 2:** Run `<pytest> tests/runner/roles tests/settings -q`. Expected: they fail on missing names.
- [x] **Step 3: Split `CoderRun`** into `AgentRun` and `roles/coder.py` without changing what a coder sees. Run `<pytest> tests/runner -q`. Expected: all pass. Commit: `runner: one run for every role`.
- [x] **Step 4: Implement the other parts**, the settings, and `Swarm` starting them. In `recover`, a run's part is found by its work's role and its ticket's state; only a coder's unfinished work is saved, everything else in a worktree is thrown away.
- [x] **Step 5: Let `scripted_agent.py` play every role** from a script in the ticket's or epic's text, one fenced block for each role (```` ```script qa_lead ````). A role without a block says yes: plans one task for all rules, approves, starts. `swarms.py` only plays models and you from here on.
- [x] **Step 6:** Run `<pytest> tests/runner tests/settings tests/cli tests/checks/test_try_task.py -q`. Expected: all pass.
- [x] **Step 7:** Commit: `runner: product manager, dev lead and QA lead work with commands of their own`.

### Task 12: `main`, epics and the project's folder

Complexity: high

**Files:**
- Create: `src/swarm_cafe/repo/epics.py`, `repo/folder.py`, `runner/epic_work.py`, `tests/repo/test_epics.py`, `tests/repo/test_folder.py`, `tests/runner/test_epic_work.py`
- Modify: `repo/worktrees.py` (`_take`, `refusals`, `prepare`, `release`), `runner/swarm.py`, `cli.py` (`_looks`); `docs/architecture/repository.md` §1 to §3 and §7 to §9; `tests/repo/conftest.py`, `tests/cli/test_commands.py`

**Interfaces:**
- `repo/epics.py`, `class Epics` (uses the `Git` and lock of `Worktrees`):
  - `begin(epic: int) -> str`: fetches `main`, makes the branch, gives the worktree. When the branch exists without a task's commit, it's moved to the latest `main`, with the product manager's commits replayed.
  - `main() -> str`: the latest one, after a fetch.
  - `bring_in(epic: int, base: str) -> BroughtIn`, with `BroughtIn(commit: str | None, tree: str | None, onto: str, conflicts: tuple[str, ...], replayed: bool)`. It moves no branch; `Worktrees.advance` does, with a flag for a replay. It replays with `git merge-tree --write-tree --merge-base`, one commit after the other, each keeping its message and author. If a commit since `main` has two parents, one of them from `main`, it merges instead.
  - `solve(epic: int, base: str, finding: int) -> Checkout`: the epic's worktree with `main` merged and the conflict in the files, for the product manager. `solved(finding: int, files, employee) -> str`: a commit that holds the solution under `refs/swarm/solved/<finding>`.
  - `merge_commit(epic: int, commit: str, base: str, title: str) -> str`: parents `base` and `commit`, the tree of `commit`.
  - `end(epic: int)`: removes the epic's and its tasks' branches, solutions and reviewed refs, and frees the worktree.
    It also runs for a cancelled epic, and what a cancelled task leaves (branch, reviewed refs) goes when the task is
    cancelled. Test: after a cancelled task and a cancelled epic, no ref of theirs is left.
  - It takes over `begin`, `conflict` and `commit_solution`, which task 11 put into `Worktrees`.
- `Worktrees.prepare(epic, task, *, coder=True, main: str | None = None, solution: str | None = None)`: with `main`, that is merged into the task's branch first, with the solution's files in place. `refusals` compares protected files with every parent of the merge: a file that equals one side, or the solution, isn't the coder's change.
- `repo/folder.py`, `class ProjectFolder(path: Path, branch: str, central: Git, note: Path)`:
  - `look() -> tuple[str, ...]`: finishes a half-done update of its own, switches a clean folder to `branch`, and gives back what is in the way, empty when nothing is. In the way are changed and new files, an unfinished merge, rebase or cherry-pick, and a detached HEAD whose commit is on no branch.
  - `take(new: str, old: str) -> bool`: moves branch and files from `old` to `new`. `False` when the branch isn't at `old` any more. Raises `InTheWay(files)`.
  - Order in `take`: `look()`, compare the branch with `old`, fetch `new` from the central copy, write `note` (`{"old": …, "new": …}`, synced), `git -c core.hooksPath=/dev/null merge --ff-only <new>`, remove `note`.
  - With a `note` left: every differing file has to have its content from `old` or from `new`. Then `read-tree --reset -u new`, move the branch, remove the note. If one has neither, it's yours: it's in the way, and nothing is touched.
- `runner/epic_work.py`: `BringIn`, one thread like a merge: bring in, check on the result, move the branch, hand in `MainBroughtIn`. The branch moves also when check fails. Conflicts move nothing.
- When the swarm's own part of starting an epic fails (fetching `main`, making the branch), that is a failed try too:
  `WORKERS` allows `SWARM` in (epic, Ready) for `TakeWork` and `FailedTry`, with a test. After 3 you're asked, as for the
  product manager's.
- `ConflictSolved.check_failed`: the output of check on the result, when `main_is_in`.
- `Swarm` looks at the folder at the start, before `RoomForEpic`, before a merge, and every 30 seconds while something is in the way, and hands in `FolderSeen`.
- `cli.py`: a project that is an address is a problem of `check` and `serve`: "project: <address> is an address. Merging there comes later. Give the path of a folder on this machine".

- [x] **Step 1: Write the failing tests** on real repositories:

```python
# tests/repo/test_epics.py
def test_replaying_keeps_one_commit_for_each_task(): ...
def test_a_conflict_moves_nothing_and_names_the_files(): ...
def test_after_a_solved_conflict_main_is_merged(): ...            # main moves twice after it: no conflict comes back
def test_protected_files_from_main_arent_the_coders(): ...
def test_the_solution_of_the_product_manager_is_there_for_the_coder(): ...
def test_the_merge_commit_has_exactly_what_passed(): ...          # tree equal, parents == (base, commit)
@pytest.mark.rule("R9.1-3")
def test_only_the_swarms_branches_go(): ...

# tests/repo/test_folder.py
def test_a_clean_folder_on_another_branch_is_switched(): ...      # the other branch is still there
@pytest.mark.parametrize("what", ["changed", "staged", "new", "deleted"])
def test_uncommitted_changes_are_in_the_way(what): ...            # named, and byte for byte the same afterwards
@pytest.mark.parametrize("what", ["merge", "rebase", "detached with a commit of its own"])
def test_unfinished_work_of_yours_is_in_the_way(what): ...
def test_an_ignored_file_isnt_in_the_way(): ...
def test_a_commit_of_yours_in_the_same_moment_wins(): ...         # take(...) is False, your commit is on main
@pytest.mark.parametrize("after", range(5))
def test_an_interrupted_update_is_finished(after): ...            # killed after each step of `take`, then look() == ()
def test_your_change_during_an_interrupted_update_stays(): ...
def test_no_hook_runs(): ...                                      # post-merge, post-checkout, reference-transaction

# tests/runner/test_epic_work.py
@pytest.mark.rule("R4.6-3")
def test_an_epic_starts_on_the_latest_main(): ...
def test_when_check_fails_with_main_the_branch_has_it(): ...
def test_no_epic_starts_while_something_is_in_the_way(): ...      # and one does without a restart once it's gone
```

- [x] **Step 2:** Run `<pytest> tests/repo tests/runner/test_epic_work.py -q`. Expected: the new ones fail on missing names.
- [x] **Step 3: Implement `epics.py`, `folder.py`, then `epic_work.py` and the loop.** `_take` no longer makes a branch.
- [x] **Step 4:** Run `<pytest> tests/repo tests/runner tests/cli -q`. Expected: all pass. Remove the rules above and decision 14's from `untested.toml`.
- [x] **Step 5:** Commit: `repo: epics follow main, and the project's folder is the swarm's to keep`.

### Task 13: CI on the machine, and the stand-in

Complexity: high

**Files:**
- Create: `src/swarm_cafe/runner/machine.py`, `runner/ci.py`, `runner/roles/ci_agent.py`, `runner/texts/ci_agent.md` (short), `connectors/__init__.py`, `connectors/merge_requests.py`, `connectors/stand_in.py`, `tests/runner/test_machine.py`, `tests/runner/test_ci.py`, `tests/connectors/suite.py`, `tests/connectors/test_stand_in.py`
- Modify: `runner/gates.py`, `runner/desk.py`, `runner/swarm.py`, `core/core.py`, `core/handin.py`, `home.py`, `cli.py`; `docs/architecture/agents.md` §7, `overview.md` §5, `connectors.md` §5 and §7, `testing.md` §1

**Interfaces:**
- `runner/machine.py`: `class Machine(namespace: str, base: Mapping[str, str])` with `start(job: Job, on_line) -> Running` like `Containers.start`, and `clean() -> list[str]`. Each process gets the variable `SWARM_CAFE_JOB=<namespace>/<job name>`. Ending a job kills its process group and every process of this user whose `/proc/<pid>/environ` has that value, until none is left. `clean` does the same for the whole namespace, at the start of `serve`. `base` is the environment without any provider's `secret_variable` and without `VIRTUAL_ENV`.
- `Gates.run` runs a gate on `Machine` when its name is `verify`, with `sys.executable` and the path of `inside/gate.py`. Everything else about slots, silence and logs stays the same.
- `Shop.gate(name: str, ticket, tree, checkout, now, …)` replaces `Shop.check`; `check` stays as a short form.
- `home.py`: `Home.ci_worktree`, `Home.ci_caches`, `Home.merge_requests`. `package_folders` takes the caches' folder as an argument.
- `connectors/merge_requests.py`:

```python
class MergeRequests(Protocol):
    def open(self, id: str, epic: int, title: str, text: str, commit: str, base: str) -> str: ...   # its number; again: updates it
    def listen(self, after: int) -> list[News]: ...                    # News(number: int, epic: int, what: Comment | Approvals | Merged)
    def reply(self, id: str, epic: int, to: int, text: str) -> None: ...
    def merge(self, id: str, epic: int, commit: str, base: str) -> MergedAs | Blocked: ...
```

- `connectors/stand_in.py`: `StandIn(path: Path | None, land: Callable[[str, str], bool])`. `path=None`: in memory. `land` is `ProjectFolder.take`. For tests only: `comment(epic, author, text)`, `approve(epic, commit)`.
- `runner/ci.py`, one thread for each epic or tagged task: `CiRun` (bring in, check out in CI's worktree, open, `verify`, hand in a pass or start the agent) and `ReleaseRun` (take the work as the swarm, `merge_commit`, `merge`, hand in `MergeResult`, `Epics.end`). A pass is only handed in when `Core.passed("verify", command, tree)` is true for the commit's tree.
- From task 12: `Epics` and `ProjectFolder` as they are in the code, whose signatures differ in places from task 12's text.
  CI and Release get `main` with `latest_main` of `runner/epic_work.py`, which hands in `MainMoved`. The look before a merge
  into `main` and the callers of `take` and `merge_commit` are this task's.
- `FolderSeen` gets `error: str | None = None`, saved with the files, so that `Core.waiting()` and the refusal of
  `RoomForEpic` don't call an error of Git "uncommitted changes". What you're told begins with "In the way in <folder>:"
  where it isn't changed files, and names a leftover `index.lock` with what to do about it. The lock is never removed.
- `roles/ci_agent.py`: `run "<command>"`, `verify`, `hand-in --fix "<what>"…`, `problems <file>`. `hand-in` refuses protected files, commits on the epic's branch, and runs `verify`. The third failure after a fix answers "Hand in what is left with `swarm problems`", and `hand-in` is refused from then on.

- [x] **Step 1: Write the failing tests:**

```python
# tests/runner/test_machine.py
def test_everything_ends_with_the_job(tmp_path): ...               # a child with setsid and nohup, and its child: all gone
def test_clean_ends_what_a_killed_swarm_left(tmp_path): ...
def test_another_namespaces_jobs_stay(tmp_path): ...
def test_no_sign_in_is_in_its_environment(): ...

# tests/connectors/suite.py: a class of tests that takes a fixture `service`; test_stand_in.py runs it on file and in memory
def test_opening_twice_is_one_request(service): ...
def test_merging_twice_is_one_merge(service): ...
def test_it_doesnt_merge_onto_another_main(service): ...           # Blocked
def test_listen_goes_on_where_it_stopped(service): ...

# tests/runner/test_ci.py
@pytest.mark.rule("R7.3-1", "R9.1-2")
def test_an_epic_that_passes_is_merged_without_an_agent(): ...     # no run with the role ci_agent; main has one merge commit
@pytest.mark.rule("R7.3-2")
def test_a_minor_fix_is_listed_and_the_suite_runs_again(): ...
def test_a_fix_ends_an_approval(): ...                             # approval: owner. You're asked again after the fix
def test_a_merge_that_fails_three_times_goes_back_to_ci(): ...     # a passing reason: tried again, then moves has `main-moved`
def test_after_three_failed_fixes_problems_are_all_that_is_left(): ...
@pytest.mark.rule("R7.3-4")
def test_follow_ups_run_check_and_the_named_tests_only(): ...      # gate_run has no `verify` between the two CI visits
def test_an_agent_cant_claim_a_pass(): ...
def test_a_pass_on_changed_files_doesnt_count(): ...               # the suite writes a tracked file: named, not passed
def test_nothing_of_a_coders_build_is_in_ci(): ...                 # an ignored file in the epic's worktree isn't in CI's
def test_the_cis_build_output_stays_for_the_next_epic(): ...
def test_a_tagged_task_is_tested_without_an_agent(): ...
def test_a_tagged_task_doesnt_wait_for_an_epic_in_release(): ...
def test_an_epic_waits_in_release_while_something_is_in_the_way(): ...   # visit and turn stay, tries == 0, then "done"
@pytest.mark.rule("R9.1-1")
def test_nothing_of_the_epic_is_left_after_the_merge(): ...        # no swarm branch, no reviewed ref, a free worktree
```

- [x] **Step 2:** Run `<pytest> tests/runner/test_machine.py tests/runner/test_ci.py tests/connectors -q`. Expected: they fail on missing names.
- [x] **Step 3: Implement `machine.py` and `Gates` on it**, then the stand-in, then `ci.py`, then the CI agent's part. Opening and merging go through `outbox` with the ids `epic-<n>-visit-<v>-open` and `epic-<n>-visit-<v>-merge`.
- [x] **Step 4:** `check` and `serve` report `Settings.missing_roles()` and a missing `verify` command, both with the lines to add. Test in `tests/cli/test_commands.py`.
- [x] **Step 5:** Run `<pytest> tests/runner tests/connectors tests/cli tests/core -q`. Expected: all pass. Remove the rules above and decision 16's from `untested.toml`.
- [x] **Step 6:** Commit: `ci: the whole suite on the machine, and the merge into main`.

### Task 14: Your messages, and what models decide

Complexity: high

**Files:**
- Create: `src/swarm_cafe/inbox.py`, `core/messages.py`, `runner/ask_model.py`, `runner/decide.py`, `runner/texts/transitions.toml`, `runner/texts/decide.md`, `checks/definitions.py`, `tests/cli/test_tell.py`, `tests/cli/test_tickets.py`, `tests/core/test_messages.py`, `tests/runner/test_decide.py`, `tests/checks/test_definitions.py`
- Modify: `cli.py`, `core/inputs.py`, `core/handin.py`, `core/core.py`, `core/runs.py`, `store/schema.sql`, `runner/trial.py`, `runner/swarm.py`, `runner/roles/product_manager.py`, `checks/run.py`; `docs/architecture/data.md` §6 and §8, `docs/architecture/workflow.md` §6; `tests/support/swarms.py`, `tests/support/scripted_agent.py`

**Interfaces:**
- `inbox.py`: `put(folder: Path, ticket: int | None, text: str, id: str) -> None` (a temporary file, synced, then renamed to `<time>-<id>.json`); `read(folder: Path) -> list[Letter]`, in order, with `Letter(id, ticket, text, file)`.
- Inputs: `Tell(_Input)`: `ticket: int | None`, `text`. `Say(_Input)`: `ticket: int | None`, `text`, `run: int`. Table `message (id, ticket, sender, text, used_as, handled_by)`, with `sender` in (`owner`, `product_manager`) and `used_as` in (`agreement`, `approval`, `answer`) or NULL. `Tell` saves the message and, in the same transaction, what it counts as (record, section 7, points 1 and 2).
- `Core.new_messages() -> list[Message]`, `Core.conversation(ticket: int | None, last: int = 50) -> list[Message]`, `Core.told() -> list[Told]` with `Told(key: str, text: str)`, computed from what is saved: questions for you, the last 5 merged epics, stuck work that waits for you, waiting providers, the folder.
- `RunStarted`: `ticket: int | None`, `work: int | None = None`, `question: int | None = None`, `messages: tuple[int, ...] = ()`; exactly one of the three. Table `run` gets `question`, and `work` and `ticket` may be NULL, with a `CHECK` for exactly that. `RunEnded.ticket` may be `None`. A run about messages that ends without `handed_in` leaves them new, with the pauses of a failed try; after 3 it's in `told`.
- `runner/ask_model.py`: `ask_model(request: str, name: str, model: Model, provider, secret, home, tools, containers, record: Path, clock, stop: Event) -> str | Trouble`: one turn in a container without a project. `trial` uses it. It knows nothing about tickets.
- `runner/decide.py`: `request(question: LlmQuestion, definitions) -> str`, `answers(text: str, transitions: tuple[str, ...]) -> dict[str, bool] | None` (a JSON object with exactly these keys and booleans, alone or in one fenced block; anything else is `None`).
- `transitions.toml`: for each LLM transition `applies`, `not`, `example_applies`, `example_not`, word for word from `docs/implementation/workflow.md`. `checks/definitions.py` compares the two and is part of `check`.
- While a half-done merge is held, `Core.waiting()` leaves that epic out, since its work is open. `tickets` says for it too
  what is in the way.
- `cli.py`: `tell [number] <text>` and `tickets [number]`. Their help says "Until there is a chat". Both open the database read-only (`file:…?mode=ro`), without its lock. `tell` refuses an empty text, an unknown number, and an epic with several tickets below it that wait for you, with their numbers and questions.
- `Worktrees`: the product manager's messages get a small worktree on the epic's branch when all new messages are about one epic that has one, else on `main`.

- [x] **Step 1: Write the failing tests:**

```python
# tests/cli/test_tell.py
def test_it_arrives_while_nothing_runs(): ...                      # tell, then serve: the epic is written
@pytest.mark.parametrize("text", ["Zwei\nZeilen", 'mit "Anführungszeichen"', "$HOME `ls`", "🙂"])
def test_the_text_arrives_unchanged(text): ...
def test_what_it_refuses(): ...                                    # "", "   ", ticket 999, an epic with two open questions below
# tests/cli/test_tickets.py
def test_it_lists_open_epics_and_what_they_wait_for(): ...         # state, "2 of 3 tasks merged", the reason, then what you've been told
def test_one_ticket_with_everything_said_about_it(): ...           # text, stories, reviews, notes, conversation
def test_it_only_reads_and_works_while_serve_runs(): ...           # the database's bytes and the lock stay as they are
# tests/core/test_messages.py
def test_a_yes_is_used_and_the_product_manager_still_sees_it(running): ...   # used_as == "agreement", in new_messages()
def test_a_message_to_the_epic_answers_the_one_question_below_it(running): ...
def test_two_messages_in_a_row(running): ...                       # the model's answer to the first moves nothing
def test_the_same_letter_twice_is_one_message(running): ...
def test_you_are_told_once_and_for_as_long_as_it_holds(running): ...
# tests/runner/test_decide.py
@pytest.mark.parametrize("text", ["yes", "{}", '{"agreed": "yes"}', '{"agreed": true, "more": true}', "[true]"])
def test_other_answers_are_none(text): ...
def test_all_transitions_of_a_moment_are_one_request(): ...
def test_after_three_failures_you_are_told(): ...
def test_a_usage_limit_is_no_failure(): ...
```

- [x] **Step 2:** Run `<pytest> tests/cli tests/core/test_messages.py tests/runner/test_decide.py tests/checks/test_definitions.py -q`. Expected: they fail on missing names.
- [x] **Step 3: Implement** the inbox and messages, then runs without work, then `ask_model` and `decide`, then the product manager's `messages` part with `say`, then `tell` and `tickets`. `serve` prints each new `Told.key` once.
- [x] **Step 4:** `scripted_agent.py` answers a decision with yes for all, unless the text has a `script model` block. `swarms.py` stops playing models and you: it uses `inbox.put`.
- [x] **Step 5: Write `tests/runner/test_whole_epic.py`:** one epic from `tell` to `main` with the containers' stand-in, killed at every `reached` point and restarted. The end is the same each time: `done`, one merge commit, one merge request, each message handled once.
- [x] **Step 6:** Run `<pytest> tests/cli tests/core tests/runner tests/checks -q`. Expected: all pass.
- [x] **Step 7:** Commit: `messages: a wish becomes an epic, and a model decides what is a yes`.

### Task 15: Every detour, in real containers

Complexity: high

**Files:**
- Create: `tests/docker/test_whole_epic.py`, `tests/docker/test_ci_on_the_machine.py`, `tests/support/detours.py`
- Modify: `tests/docker/conftest.py`, `tests/docker/test_isolation.py`, `tests/docker/test_crashes.py`, `checks/run.py`; `docs/architecture/testing.md` §1 and §4; whatever these tests find wrong in `src/`

**Interfaces:** `tests/support/detours.py`: `DETOURS: Mapping[str, Detour]`, with `Detour(epics: tuple[str, ...], during: Callable[[SwarmUnderTest], None], ends: Mapping[int, str])`: the wishes with their scripts, what happens outside meanwhile, and how each epic ends.

- [x] **Step 1: Write `DETOURS`**, one for each of: a moved `main`, a conflict with `main`, a conflict in protected files, a check that fails with `main`, findings of each reviewer on a task and on the epic, a finding that needs a new plan, a story changed in the review, a passed-on question, an answerer that fails 3 times, a stuck task, 3 rounds of follow-ups that you accept, a minor fix in CI, a real problem in CI, an approval, changes wanted instead of an approval, a cancelled epic, all stories cancelled, a cancellation in Release, a Require CI task that fails once, uncommitted changes in the folder.
- [x] **Step 2: Write the tests:**

```python
@pytest.mark.docker
def test_three_epics_at_once(real_swarm): ...        # several detours in three epics; all end in main, one after the other;
                                                     # never more coders than allowed, never two epics in release
@pytest.mark.slow
@pytest.mark.parametrize("detour", DETOURS)
def test_a_detour_ends_as_it_should(detour): ...     # with the containers' stand-in
@pytest.mark.slow
@pytest.mark.parametrize("detour", DETOURS)
def test_a_detour_survives_every_kill(detour): ...   # SIGKILL after every commit and every `reached` point: the same end
@pytest.mark.docker
def test_nothing_of_ci_is_left_on_the_machine(real_swarm): ...   # a server started in the background: after a stop, after SIGKILL and a restart
@pytest.mark.docker
@pytest.mark.rule("R8.2-1")
def test_no_other_role_reaches_the_machine(real_swarm): ...      # run, verify, CI's worktree and caches, for all four other roles
```

- [x] **Step 3:** Run them: `<pytest> -m "slow or docker" tests/docker tests/runner -q -n auto`. Fix what they find in `src/`, each with a fast test beside the code that would have caught it.
- [x] **Step 4:** If a part of `verify` takes longer than its silence limit or 10 minutes, split it into parts in `checks/run.py` that run side by side, with a stamp of what they read, as the crash part does.
- [x] **Step 5: Close what tasks 13 and 14 left**, each with a test that fails first: an epic that `main` already has, whose merge
  then reported an error, is Done and not Cancelled when you cancel before the retry. And a CI agent that moves the epic's
  branch itself (`swarm run "git update-ref …"`) and then hands in problems, or ends without a hand-in, leaves the branch
  where the swarm had it. `swarmcafe tell` takes every text as it is, also one that starts with `-`, such as "-hello there"
  or "-nope". An epic that was merged right before a kill is still said once by `serve` after the restart. The docstring of
  `tests/support/swarms.py` says that `agreed` and `epic` are shortcuts.
- [x] **Step 6: Bring `check` back under its limit.** Do this step first. After task 14 its tests took 384 seconds on a busy machine. The limit
  for all of check is 5 minutes, the target 1. Measure with `<pytest> -q -n auto --durations=40`, find what the time goes
  to (waiting, starting processes, Git), and take that out of the tests or their support files. Tests that only repeat
  what a faster one covers, such as the same kill at many points, move to `slow`; no assertion gets lost. Report the
  times before and after, with the machine's load.
- [x] **Step 7:** Commit: `tests: every detour of an epic, also killed at every step`.

### Task 16: The real instructions, and what they leave behind

Complexity: high

**Files:**
- Create: `tests/e2e/conftest.py`, `tests/e2e/test_transitions.py`, `tests/e2e/test_roles.py`, `tests/e2e/test_a_small_epic.py`, `tests/runner/test_texts.py`
- Modify: `src/swarm_cafe/runner/texts/*.md`, `tests/e2e/test_a_real_coder.py`, `checks/untested.toml`, `omc/AGENTS.md`, `justfile` (the comment of `e2e-tests`); `docs/architecture/testing.md` §2, `docs/implementation/build-order.md`, `tasks/step-4-chat.md`, `tasks/step-4-chat-core.md`, `tasks/step-5-website.md`, `tasks/step-6-github.md`, `tasks/step-7-engineering-manager.md`

- [x] **Step 1: Read** the prototype's texts (`git show prototype/spike/prototype:src/swarmcafe/plugins/claude_code/presets/<role>.md`, and those in `src/swarmcafe/engine/texts/`), and "What each role relies on most" in `docs/implementation/workflow.md`.
- [x] **Step 2: Write the instructions** of each role as `coder.md` is written: who it is, what it decides, what it leaves to others, its commands with an example of each, a complete example of each JSON file, and how to end. Each has what the record's section 6 lists under "What matters most in each". `coder.md` also says to run the tests a finding names, and to make check pass again when the plan says so.
- [x] **Step 3: Write `tests/runner/test_texts.py`:** each command of a role is in its text, and no command of another role is; every JSON example in a text is accepted by `forms.py`; no text names a model, a file of `src/` or a step of the build.
- [x] **Step 4: Write the `e2e` tests**, all on `sonnet medium` or lower, with the sign-in as `test_a_real_coder.py` finds it (moved to `conftest.py`):

```python
def test_a_transition_decides_its_examples(name, example): ...     # every LLM transition, both examples, `sonnet low`
@pytest.mark.rule("R2.1-1", "R4.1-4")
def test_the_product_manager_writes_an_epic(): ...                 # every story has rules and says what it doesn't include
@pytest.mark.rule("R7.1-2")
def test_the_product_manager_finds_a_story_that_isnt_built(): ...
@pytest.mark.rule("R2.1-2", "R4.2-4")
def test_the_dev_lead_plans_a_story(): ...                         # every rule is covered
@pytest.mark.rule("R6.2-1", "R6.6-2")
def test_the_dev_lead_finds_what_isnt_in_the_plan(): ...           # and settles a stuck task without asking you
@pytest.mark.rule("R2.1-4", "R6.1-4", "R6.2-2")
def test_the_qa_lead_finds_a_test_that_cant_fail(): ...
@pytest.mark.rule("R2.1-5", "R7.3-3")
def test_the_ci_agent_tells_minor_from_real(): ...                 # a formatting error is fixed, a wrong result is a problem with a fast check
@pytest.mark.rule("R2.1-3")
def test_a_small_epic_from_a_wish_to_main(): ...                   # two stories; tell, "yes", and nothing else from you
```

- [x] **Step 5:** Run `<pytest> tests/runner/test_texts.py -q`. Expected: all pass. Run `<pytest> tests/e2e -m e2e --collect-only -q`. Expected: all are listed. They aren't run.
- [x] **Step 6: Clear `untested.toml`** of every rule with `step = "3"`. Expected afterwards: `grep -c 'step = "3"' checks/untested.toml` prints 0. R8.5-1, R8.5-2 and what needs a thread keep their steps.
- [x] **Step 7: Change the briefs and pages** as the record's section 14 says: step 6 without what is built here and with `merged` among what
  GitHub's connector has to do, step 7 with the message about uncommitted changes, steps 4 and 5 with the removal of `tell` and `tickets`, `step-4-chat-core` with `runner/ask_model.py`, `build-order.md`, `omc/AGENTS.md`.
- [x] **Step 8:** Run `<pytest> tests/checks tests/runner -q` and `just links-check`. Expected: all pass, no problem.
- [x] **Step 9: Two leftovers of task 15:** wrap lines 59 and 64 of `docs/architecture/testing.md` at 120 characters. In
  `test_no_other_role_reaches_the_machine` each role tries to create a file of its own, and only the CI agent's exists
  afterwards. Run that test: `<pytest> tests/docker/test_ci_on_the_machine.py -m docker -q`.
- [x] **Step 10:** Commit: `roles: instructions for the whole team, with a test on a real model for each`.
