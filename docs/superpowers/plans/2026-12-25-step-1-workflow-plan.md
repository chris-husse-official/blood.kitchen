# Step 1: the workflow runs, Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Scripted epics run from Backlog to Done in real code on SQLite, survive a crash at any point, and are compared step by step with the TLA+ model.

**Architecture:** Every move of a ticket is one SQLite transaction: load the facts, ask the transitions, save the step. Constraints and triggers check each step on their own. TLC writes out the model's states and steps, and a test makes the real core take each of them.

**Tech Stack:** Python 3.14, uv, python-statemachine 3.2.2, SQLite (`sqlite3`), pytest with pytest-xdist, ruff, pyright, TLC 1.7.4 on Java.

**Spec:** `docs/superpowers/specs/2026-12-25-step-1-workflow-design.md` ("the record"). Where this plan and the record disagree, the record wins.

## Global Constraints

- One step is one transaction, opened with `BEGIN IMMEDIATE`. The row of the step is written last.
- SQLite: `STRICT` tables, `foreign_keys=ON`, WAL, `synchronous=FULL`. Every constraint carries the name of its assumption, exactly as in `docs/implementation/workflow.md`.
- No second description of the workflow: no Python copy of the model, no list of exceptions in the comparison.
- `check` and `verify` never ask a model. LLM answers are scripted.
- `docs/design/**` is protected and isn't edited.
- Names: transition `qa-findings-to-lead` of a task is `TaskQaFindingsToLead` in `workflow.tla`. In `epics.tla` the level is left out: `ci-passed` is `CiPassed`.
- Time and ids are passed in, never read from the clock or drawn at random inside `src/`.
- `check` under 5 minutes when the workflow changed, under 1 minute when it didn't. `verify` under 30 minutes. No part is silent for more than 20 seconds.
- TLC runs with `-Xmx4g`. All parts of one gate together use at most 12 of 16 cores.
- The shell may inherit `UV_PROJECT_ENVIRONMENT` from another checkout, and uv would overwrite that one's environment. Every shell command with a plain `uv` starts with `unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV;`. `just …` sets its own and needs nothing.
- Every commit names its files (`git add -- <path>…`) and ends with the attribution trailer the harness gives.
- Documents are written in the plain style of the existing ones. After changing one, `just links-check` is green.

## Review Focus

- **The same result is handed in twice** (an agent repeats its command after a crash): the second is recognised and changes nothing. Test in Task 4.
- **A result arrives for a ticket that has moved on or was cancelled:** it's saved for its old visit and moves nothing. Test in Task 4.
- **A second process opens the same database:** it's refused with a clear message, and the first goes on. Test in Task 3.
- **The disk is full or the database is locked in the middle of a step:** nothing of the step is saved, and it's not recorded as a bug in the core. Test in Task 4.
- **An epic without stories, or a story without rules:** agreeing to it is refused with a reason, instead of running straight to Done. Test in Task 4.

## Files

| Path | What it's for |
|---|---|
| `pyproject.toml`, `uv.lock` | the package `swarm-cafe`, its tools and their settings |
| `src/swarm_cafe/workflow/` | `types.py`, `plugins.py`, `choose.py`, `chart.py`, `shared.py`, `epic.py`, `story.py`, `task.py`: the machines, without any database |
| `src/swarm_cafe/store/` | `schema.sql`, `db.py`, `facts.py`: tables, constraints, transactions, loading |
| `src/swarm_cafe/core/` | `core.py`, `handin.py`, `inputs.py`: the loop, and what comes in |
| `checks/` | the project's own checks, not shipped: `run.py`, `stamp.py`, `tlc.py`, `document.py`, `names.py`, `shapes.py`, `broken.py`, `translate.py`, `compare.py`, `replay.py`, `rules.py`, `untested.toml` |
| `tests/` | pytest, with the scripted team in `tests/support/team.py` and its scripts in `tests/support/scripts.py` |
| `docs/implementation/*.tla`, `*.cfg` | the models |

---

### Task 1: The project, the TLC runner and the gates

Complexity: medium

**Files:**
- Create: `pyproject.toml`, `uv.lock`, `.python-version`, `src/swarm_cafe/__init__.py`, `checks/__init__.py`, `checks/tlc.py`, `checks/stamp.py`, `checks/run.py`, `tests/checks/test_tlc.py`, `tests/checks/test_stamp.py`, `tests/checks/test_run.py`
- Modify: `omc/bin/check`, `omc/bin/build`, `omc/bin/verify`, `.gitignore` (add `dist/`)

**Interfaces:**
- Produces:
  - `checks.tlc.run(module: Path, cfg: str, *, workers: int = 4, dump: Path | None = None, extra: Mapping[str, str] = {}, on_line: Callable[[str], None] = print) -> TlcResult`. `cfg` is the text of the configuration, `extra` more modules by file name. It works in a new folder under `.cache/checks/tlc/`.
  - `TlcResult(ok: bool, violated: str | None, deadlock: bool, states: int, trace: list[dict[str, str]], output: str)`. `violated` is the name of the invariant or property. TLC doesn't name a violated temporal property, so `run` takes it from `cfg` when that has exactly one, and leaves it `None` otherwise.
  - `checks.stamp.fresh(name: str, inputs: Iterable[Path | str]) -> bool` and `checks.stamp.passed(name, inputs) -> None`: a hash of the contents in `.cache/checks/stamps/<name>`.
  - `checks.run`: `PARTS: dict[str, Part]`, `Part(command: list[str] | Callable[[], int], cores: int, inputs: list[str] | None, gates: set[str])`, `python -m checks.run check|verify [--only <part>,…]`, which prints the time of each part. `inputs` are globs; `None` means it always runs.

- [x] **Step 1: Set up the package.** `requires-python = ">=3.14"`, dependency `python-statemachine==3.2.2`, group `dev` with `pytest`, `pytest-xdist`, `ruff`, `pyright` in exact versions, build backend `uv_build`. `pyright` strict for `src` and `checks`, ruff line length 120. pytest `pythonpath = ["."]`, `testpaths = ["tests"]`. Run: `uv sync && uv run ruff check . --exclude omc && uv run pyright`. Expected: both without findings.
- [x] **Step 2: Write the failing tests for TLC.**

```python
def test_a_violated_invariant_is_named(tmp_path):   # a two-state module written by the test
    r = tlc.run(module, "SPECIFICATION Spec\nINVARIANT Small")
    assert (r.ok, r.violated, r.trace[-1]["x"]) == (False, "Small", "2")

def test_a_violated_property_is_named(tmp_path): ...   # PROPERTY Ends, violated == "Ends"
def test_a_deadlock_is_reported(tmp_path): ...         # r.deadlock is True, r.ok is False
def test_a_module_that_does_not_parse_raises(tmp_path): ...  # TlcError, message contains TLC's own
def test_a_jar_with_another_checksum_is_refused(tmp_path, monkeypatch): ...  # TlcError, nothing is started
def test_missing_java_says_so(monkeypatch): ...        # TlcError("TLC needs Java, and there is none on this machine")
```

- [x] **Step 3: Run them.** `uv run pytest tests/checks/test_tlc.py`. Expected: FAIL, no module `checks.tlc`.
- [x] **Step 4: Implement `checks/tlc.py`.** The jar is `https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar`, SHA-256 `936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`, kept as `.cache/checks/tla2tools-1.7.4.jar`, downloaded to a temporary name, verified, then renamed. The checksum is verified before every start. Start `java -XX:+UseParallelGC -Xmx4g -cp <jar> tlc2.TLC -workers <n> -metadir <folder> -config <cfg> <module>`, with `-dump dot,actionlabels <file>` for `dump`. Every line goes to `on_line` as it comes.
- [x] **Step 5: Stamps, test first.** `test_unchanged_inputs_are_fresh`, `test_a_changed_byte_is_not_fresh`, `test_a_removed_file_is_not_fresh`, `test_nothing_is_fresh_before_it_passed`.
- [x] **Step 6: The runner, test first.** `test_all_parts_run_even_when_one_fails` (exit code 1, the failed part named last with its output), `test_a_fresh_part_is_skipped_and_named`, `test_never_more_cores_than_allowed` (12), `test_a_quiet_part_still_shows_progress` (a line `<part> … <seconds> s` at least every 20 seconds, the time injected).
- [x] **Step 7: Fill the gates.** `omc/bin/check`: `exec uv run --frozen python -m checks.run check`. `verify` likewise. `build`: `exec uv build`. Parts for now: `links` (`just links-check`), `ruff check`, `ruff format --check` (both without `omc/`), `pyright`, `pytest -n 6`. Tests marked `slow` run in `verify` only.
- [x] **Step 8: Run `uv run pytest`.** Expected: PASS. **Commit:** `step 1: the package, the TLC runner and the gates`.

---

### Task 2: The ticket workflow and its models without gaps

Complexity: high

**Files:**
- Modify: `docs/implementation/workflow.md`, `workflow.tla`, `workflow.cfg`, `workflow-finishes.cfg`, `epics.tla`, `epics.cfg`
- Create: `checks/document.py`, `checks/names.py`, `checks/shapes.py`, `checks/broken.py`, `tests/checks/test_document.py`, `tests/checks/test_names.py`, `tests/checks/test_models.py`
- Modify: `checks/run.py`

**Interfaces:**
- Consumes: `tlc.run`, `stamp`, `PARTS`.
- Produces:
  - `document.read(path: Path) -> Document`, with `Document.machines: dict[Level, DocMachine]`, `DocMachine(states: dict[str, DocState], transitions: dict[tuple[str, str], DocTransition], priorities: dict[str, list[tuple[str, str]]])`; a transition's key is `(from, name)`, a priority is `(higher, lower)` under its state. `DocState(assumptions: list[str])`, `DocTransition(name, source, target, kind, applies_when, definition: DocDefinition | None)`, `Document.assumptions: dict[str, bool]` (True: marked "(code)").
  - `names.action(level: str, transition: str) -> str`, `names.actions(tla: Path) -> set[str]`, `names.assumptions(tla: Path) -> set[str]`
  - `shapes.Shape(stories: int, tasks: tuple[TaskShape, ...], follow_ups: int, max_findings: int)`, `TaskShape(story: int, depends_on: tuple[int, ...], requires_ci: bool)`, `shapes.TODAY`, `shapes.SMALL`, `shapes.LARGER`, `shapes.module(shape, extends="workflow") -> dict[str, str]`, `shapes.cfg(shape, *, bounded: bool, checks: Iterable[str]) -> str`

- [x] **Step 1: Correct `workflow.md`,** one change for each row of the record's section 6 that names the document. New priority lines under "Shared transitions": `cancel` before `ask` before everything else. In Epic blocked: `changes-wanted` before `mr-findings-while-waiting` before `approved` and `mr-approved`. In `answered`: it also applies after `qa-findings-to-lead`; after that and after a clash it starts a new visit. `built` of a story: every rule and finding is covered by a task that wasn't cancelled. `merge-failed`: also after 3 failed tries. "Several epics": a cancelled epic gives up its turn. Say that an open LLM question holds back lower priorities, and that a change asked for stays open across visits. Run `just links-check`. Expected: exit code 0.
- [x] **Step 2: Test and write the reader.** `test_every_state_and_transition_is_read` (11 epic states with Cancelled, the epic's `ci` has exactly `ci-passed`, `ci-failed`, `mr-findings` and the shared ones), `test_a_transition_without_a_definition_fails` and `test_an_llm_transition_needs_when_when_not_and_an_example_of_each` (both on a changed copy, `DocumentError` names the transition), `test_tables_and_diagrams_agree`.
- [x] **Step 3: Write the failing name comparison** in `test_names.py`: `names.actions(workflow.tla)` without `Work…` equals the actions of all document transitions; the same for `epics.tla` with the epic's transitions from `ci`, `release` and `blocked`, and `cancel`, where `building` stands for everything before; the assumptions not marked "(code)" equal those of both models. Expected: FAIL, naming the clash actions.
- [x] **Step 4: Change `workflow.tla`.**
  - `Stories`, `Tasks`, `FollowUps`, `Deps` (a set of `<<task, on>>`), `RequiresCI`, `Owner0` become constants. `.cache/spike/tlc/tr.py` and the shape files beside it show a form that works.
  - Limits stand apart from guards. `Limited` is the set of actions whose guard holds while only a limit refuses them: `found < MaxFindings`, no free follow-up, `setbacks < 1`.
  - `EpicClash`, `StoryClash(i)`, `TaskClash(k)`: from every working state but Release to Blocked. `EpicClash` clears `verdict` and `sVerdict`. `StoryClash` keeps `sVerdict`.
  - `EpicMrApproved` and `EpicMrFindingsWhileWaiting` get bodies of their own, so that TLC labels them.
  - `WorkMainConflict`: in In Progress, everything built and no finding open, leaves a finding on the epic.
  - `WorkProductFinds(B)` replaces `WorkProductFinds` and `WorkStoryChanges(i)`: `B` is any non-empty set of stories in Product Review and 0 for the epic. The verdict of each story in `B` is `"bad"`. `StoryChangesOnlyInReview` is stated over it.
  - Cancelling follows `Deps` all the way, across stories. `TaskCancel(k, r)`: `r = 0` when what's done already covers it, else a free follow-up that becomes Ready for the same owner. Tasks of other owners that go along leave a finding for their owner. `StoryCancel` does that for all tasks outside the story.
- [x] **Step 5: Change `epics.tla`:** `Cancel(i)` from every state but Release and Done, giving up the turn; `MrFindings(i)` and `Ask(i)` in CI with or without the turn; `MainMoved(i)` also when the merge is blocked; `CiPassed(i)` may lose the approval; `MrApproved`, `MrFindingsWhileWaiting`. The assumptions stay as they are.
- [x] **Step 6: Run the models.** `test_models.py`, marked `tlc`: `TODAY` keeps every assumption; `workflow-finishes` keeps `EpicFinishes`; `epics` keeps its three. `shapes.SMALL` is 1 story, 2 planned tasks (the second builds on the first and requires CI), 1 follow-up, 1 finding. `shapes.LARGER` is 2 stories with a planned task each, the second building on the first and requiring CI, 1 follow-up, 1 finding. When TLC finds a way to break an assumption, the workflow is changed, in the document and the model together, never the assumption alone. When `TODAY` takes more than 120 seconds, its shape gets smaller until it doesn't, and the record's section 6 sentence about it is followed.
- [x] **Step 7: Broken workflows.** `broken.BROKEN: list[Broken]`, `Broken(assumption: str, model: str, shape: Shape, changes: tuple[tuple[str, str], ...])`, exactly one for each assumption of both models. A test runs each with only that assumption in the configuration and expects `violated == assumption`. A second test expects that each `changes` text occurs exactly once in the model, and that `{b.assumption for b in BROKEN}` equals all assumptions of the models.
- [x] **Step 8: Clean up after TLC.** `checks/tlc.py` removes the folder of a run that ended without an error, and keeps it otherwise. Tests: `test_a_good_run_leaves_no_folder`, `test_a_failed_run_keeps_its_folder`.
- [x] **Step 9: Add the parts** `models` (4 cores) and `broken` (4 cores, side by side with 1 worker each), with the models, `shapes.py` and `broken.py` as inputs. Take them out of the plain `pytest` part.
- [x] **Step 10: Run** `uv run pytest tests/checks`. Expected: PASS. **Commit:** `step 1: the ticket workflow and its models without gaps`.

---

### Task 3: The database and what it refuses

Complexity: high

**Files:**
- Create: `src/swarm_cafe/store/__init__.py`, `schema.sql`, `db.py`, `tests/store/test_constraints.py`, `tests/store/test_db.py`, `tests/support/world.py`

**Interfaces:**
- Produces:
  - `Store.open(path: Path, *, on_commit: Callable[[], None] = lambda: None) -> Store`; a second opener gets `StoreInUse`.
  - `Store.transaction() -> ContextManager[sqlite3.Connection]`: `BEGIN IMMEDIATE`, commit or roll back, then `on_commit`.
  - `Refused(assumption: str)`: raised for every constraint with a name. Other SQLite errors stay what they are.
  - `Store.allow(moves: Iterable[tuple[str, str, str, str]])`: fills the table of defined moves with `(level, from, name, to)` once at the start.
  - `tests.support.world.World`: puts tickets in any state into a database with everything that belongs to them, for tests.

- [x] **Step 1: Write `test_constraints.py` first.** One test for each assumption in the table of the record's section 4, named `test_<assumption>_is_refused`. Each builds a correct `World`, writes one wrong change directly with SQL, and expects `Refused` with that name and an unchanged database. Beside it, the nearest correct change is accepted. Also: `test_a_state_change_without_history_is_refused`, `test_history_cannot_be_changed_or_removed`, `test_a_move_that_is_not_defined_is_refused`, `test_a_whole_epic_is_cancelled_in_one_step`.
- [x] **Step 2: Run them.** Expected: FAIL, no module `swarm_cafe.store`.
- [x] **Step 3: Write `schema.sql`.** Tables for `docs/architecture/data.md` sections 1 to 5 and the outbox, plus:
  - `event`: one growing number for everything that is saved, so results and steps have one order. `step` and `result` each point to their event.
  - `ticket.step` references `step` as `DEFERRABLE INITIALLY DEFERRED`; a trigger demands a new, not yet written step for every change of `state` or `came_from`.
  - the trigger on inserting a `step` checks every assumption of the kind "several tickets" for its epic, one `RAISE(ABORT, '<assumption>')` each.
  - `refusal`: a refused step with the assumption, the transition and the facts as JSON.
  - `change_request`: belongs to the epic; open, no change wanted, or became a finding.
  - `CHECK` constraints are named with `CONSTRAINT <assumption>`. Unique indexes are named `<assumption>`; since SQLite reports their columns instead, `db.py` maps those to the name.
- [x] **Step 4: Write `db.py`.** The lock against a second process is `fcntl.flock` on `<path>.lock`. An existing database with another `PRAGMA user_version` is refused: until step 4b the schema is simply changed.
- [x] **Step 5: `test_db.py`:** `test_a_second_process_is_refused_and_the_first_goes_on` (a real second process), `test_an_error_inside_rolls_everything_back`, `test_on_commit_runs_only_after_a_commit`, `test_every_table_is_strict`, `test_settings_of_the_connection` (`foreign_keys` 1, `journal_mode` wal, `synchronous` 2).
- [x] **Step 6: Compare the schema with the document.** `test_every_assumption_is_a_constraint_or_listed`: the names found in the schema plus the seven of the record's section 4 list equal `Document.assumptions`.
- [x] **Step 7: Run** `uv run pytest tests/store`. Expected: PASS. **Commit:** `step 1: the database refuses what must never be true`.

---

### Task 4: The machines and the core

Complexity: high

**Files:**
- Modify: `src/swarm_cafe/store/schema.sql`, `tests/store/test_constraints.py`, `tests/support/world.py`
- Create: everything in `src/swarm_cafe/workflow/` and `src/swarm_cafe/core/`, `src/swarm_cafe/store/facts.py`, `tests/workflow/test_choose.py`, `tests/workflow/test_document.py`, `tests/workflow/test_transitions.py`, `tests/core/test_step.py`, `tests/core/test_handin.py`, `tests/core/test_stuck.py`, `tests/core/test_cancel.py`

**Interfaces:**
- Consumes: `Store`, `Refused`, `World`, `document.read`.
- Produces:
  - `types.py`: `Level`, `State` (`StrEnum`), `Answer(applies: bool | None, reason: str)` where `None` is an open LLM question, `Transition(name: str, source: State, target: State | None, kind: Literal["fixed", "code", "llm"], applies: Callable[[Facts], Answer], new_visit: bool = True)` where target `None` is the state the ticket came from, `Machine(level, states, transitions, priorities: dict[State, tuple[tuple[str, str], ...]])`, `MACHINES: dict[Level, Machine]`.
  - `choose(machine: Machine, facts: Facts) -> Choice`; `Choice(taken: Transition | None, asked: dict[str, Answer], clash: tuple[str, ...], waits_for: str | None)`.
  - `facts.load(con: sqlite3.Connection, ticket: int) -> Facts`: a frozen dataclass with the ticket, its epic with all its tickets, and the current visit's results.
  - `Core(store: Store, clock: Callable[[], datetime], answers: Answers, machines=MACHINES)`; `Answers` is a protocol with `answer(question: LlmQuestion) -> dict[str, bool]`.
  - `Core.step_once(ticket: int) -> Step | None`; `Core.run_until_quiet() -> list[Step]`; `Core.waiting() -> list[Waiting]` (what each ticket waits for and since when, with the role that has to act).
  - `Core.hand_in(input: Input) -> int`; `inputs.py` has one frozen dataclass for each kind, each with an `id: str` from the caller: `WriteEpic`, `Agree`, `RoomForEpic`, `CheckedAgainstMain`, `TakeWork`, `Plan`, `Commit`, `CheckResult`, `Review`, `CiResult`, `MergeResult`, `MainMoved`, `MainBroughtIn`, `Ask`, `Reply`, `Approval`, `MrComment`, `MrApprovals`, `Cancel`, `ReplaceTask`, `FailedTry`, `Reorder`.

**What the database of Task 3 expects:**
- Inside a step: insert the `event`, then for each ticket its `move` line followed by the change of the ticket, the `step` row last. The step's id is its event's id, `ticket.visit` the id of the step that started the visit.
- New tickets are created in a step too, with the move `created` from `''`. `answered` is passed to `Store.allow` once for each state it can lead to.
- Approvals that count are rows in `passed`; the core deletes them when a ticket goes back. After a clash in a review, the findings of that visit are marked `dropped`.
- Every open ticket has `waits_for` and `waits_since`, or an open row in `work`. A blocked one also has its `question`.
- A review without approval has at least one finding, saved under the same event. When the product manager changes a story in the review, that is a finding too, also when only the wording of a rule changed: the story takes `product-findings`, never `product-approved`.
- A missing `step` row is a plain `sqlite3.IntegrityError` at the commit. The core treats it as a bug like a `Refused`.

- [x] **Step 0: Close what the review of Task 3 left,** test first, in `schema.sql` and `tests/store/test_constraints.py`: a finding can be settled by a task that is already done, saved as a settlement that names the task, which `ReplaceTask` needs; a task's first version is only accepted in the step that creates it; a step has at least one move with its own name; `take` of a task whose dependency is done is accepted.
- [x] **Step 1: `choose`, test first,** on small made-up machines: `test_nothing_applies`, `test_priority_decides`, `test_no_priority_is_a_clash_and_names_both`, `test_an_open_question_holds_back_lower_priorities`, `test_an_open_question_does_not_hold_back_higher_ones`, `test_a_fixed_transition_follows_finished_work`, `test_a_second_way_out_beside_a_fixed_one_is_refused` (when the machine is defined).
- [x] **Step 2: The machines against the document, test first.** `test_document.py`: states, transitions with source, target and kind, and priorities of `MACHINES` equal `document.read(...)`, in both directions. `test_every_state_is_reachable_and_reaches_the_end`. `test_an_llm_transition_has_a_priority_against_all_that_can_apply_with_it`.
- [x] **Step 3: Write the four machine files and `chart.py`.** `chart.machine(m: Machine, state: State) -> StateChart` builds a python-statemachine with `allow_event_without_transition = False`. Independent files, so they can be written side by side. In `test_transitions.py` every transition has two tests named after it, `test_<level>_<transition>_applies` and `…_does_not_apply`; a test in the same file fails when one of the names is missing.
- [x] **Step 4: One step, test first,** in `test_step.py`: `test_state_history_and_outbox_are_saved_together`, `test_the_other_tickets_are_asked_in_a_fixed_order` (parent, children, dependants, other tasks of the epic, other epics in CI), `test_a_refused_step_is_recorded_and_the_ticket_waits` (a machine with a wrong transition; the refusal has name, transition and facts; `run_until_quiet` ends; a new `Core` tries once more), `test_a_full_disk_saves_nothing_and_is_no_refusal` (`PRAGMA max_page_count`; the error comes out, no `refusal`), `test_the_question_is_saved_before_the_answer_is_used`, `test_an_answer_for_an_old_visit_moves_nothing`.
- [x] **Step 5: Implement `facts.py` and `core.py`** as in the record's section 3.
- [x] **Step 6: What comes in, test first,** in `test_handin.py`: `test_the_same_id_twice_changes_nothing`, `test_a_result_for_an_old_visit_is_kept_and_moves_nothing`, `test_an_epic_without_stories_cannot_be_agreed`, `test_a_story_without_rules_cannot_be_agreed`, `test_a_plan_with_a_circle_is_refused`, `test_a_plan_that_misses_a_rule_is_refused`, `test_a_role_cannot_hand_in_what_is_not_its_own`, `test_a_new_version_needs_a_new_yes`, `test_an_improvement_counts_as_the_yes_for_the_first_version`, `test_a_change_request_stays_open_until_it_is_settled`. A refused input raises `NotAllowed(reason)` and saves nothing.
- [x] **Step 7: Stuck work and cancelling, test first.** `test_stuck.py`: the question comes after exactly 3 failed tries, 10 review rounds, 10 failed checks in a row (one that passes starts again), 3 rounds of follow-ups; not one earlier; an answer starts the count again; the counts are the same after a restart; 3 failed tries to merge lead to In Progress and the question is asked there. `test_cancel.py`: everything below stops in one step; a task in Release is merged first, then cancelled work stops; dependants in other stories go along, and their story stays In Progress until it's planned again; `ReplaceTask` without a covering plan is refused; a cancelled epic gives up its turn.
- [x] **Step 8: Run** `uv run pytest tests/workflow tests/core`. Expected: PASS. **Commit:** `step 1: the machines and the core`.

---

### Task 5: Every step compared with the model

Complexity: high

**Files:**
- Create: `checks/translate.py`, `checks/compare.py`, `tests/checks/test_translate.py`, `tests/checks/test_compare.py`
- Modify: `checks/run.py`

**Interfaces:**
- Consumes: `tlc.run(dump=…)`, `shapes`, `World`, `Core`, `names`.
- Produces:
  - `translate.ModelState`: a frozen dataclass with one field for each variable of `workflow.tla`; `translate.parse(label: str) -> ModelState`.
  - `translate.save(state: ModelState, shape: Shape, world: World) -> Iterator[None]`: gives one database for each case the model doesn't tell apart. `translate.load(con, shape) -> ModelState`.
  - `translate.causes(action: str, args: tuple[int, ...]) -> list[Input]`: the inputs that make the core take this action.
  - `translate.event(row) -> tuple[str, tuple[int, ...]] | None`: the action for a saved event, `None` when the model has nothing for it, such as a commit.
  - `compare.run(shape: Shape, processes: int) -> Report(states, steps, attempts, seconds, differences: list[Difference])`

**What Tasks 2 to 4 left for this one:**
- `workflow.tla` has the variable `deps`. `Limited` holds `<<action, <<arguments>>>>`; when no follow-up is free, a replacement is listed once for each follow-up. The `.cfg` files hold only the specification and the assumptions, `shapes.py` adds the rest. `Broken.shape` is `None` for `epics`.
- `Transition.effects` can be changed on a copy of `MACHINES` for the wrong effect in Step 4.
- `hand_in` returns the number of the event, `Core.created(event)` gives the new tickets. `visit=None` is the current visit; a late result names its old one.
- `TaskCancel(k, 0)` needs a finished task that covers the cancelled one's rules, so the databases need fitting `covers`.
- `World` writes about 500 times a second and the core takes about 5,000 steps a second on a small epic. So one saved state is kept for all its attempts, each in a savepoint.

- [x] **Step 0: Close what the review of Task 4 left,** test first, in `src/swarm_cafe/core/handin.py`: `ReplaceTask.settled` only takes findings the cancelled tasks covered; `Ask` and `FailedTry` are refused once CI has passed too, for an epic only while that is on the latest `main`; an incomplete finding in a late result raises `NotAllowed`. In `docs/implementation/workflow.md` and the reason in `epic.py`, `findings-accepted` says what the model allows: any open finding, whether from a review, CI or `main`; CI still has to pass.
- [x] **Step 1: The translation, test first.** `test_there_and_back`: for every state of `SMALL`, `load(save(s)) == s`. `test_every_action_has_a_cause`: `causes` knows every action of the model but the clashes.
- [x] **Step 2: The pilot.** Compare only the transitions of a task, from `take` to `merged`. Measure attempts per second with one process and work out the time for all of `SMALL` and `LARGER`. Write both numbers into the commit message. Budget: `SMALL` within 60 seconds and `LARGER` within 10 minutes, with at most 8 processes. Over it: first the loading of facts and the resetting between attempts are made faster (one database in memory for each process, a savepoint for each attempt), then the states are split over more processes. No state and no attempt is left out.
- [x] **Step 3: Compare everything.** For each state and each of its databases:
  1. each step of the model: hand in its causes, `step_once`, `load` equals the model's next state, and the action is the one taken
  2. every other transition out of a ticket's current state: hand in what would cause it, and it isn't taken
  3. for all transitions from other states, one attempt per state is refused by the machine
  4. the union over the databases of a state gives every step of the model

  What is in `Limited` for that state is left out of 2. TLC labels steps only when `Next` stands alone, so `Limited` comes from a second dump by a module that adds it as a variable, joined over the other variables.
- [x] **Step 4: Show that it finds mistakes,** in `test_compare.py`, each on a changed copy of `MACHINES`: a transition that goes to the wrong state, one that is missing, one that applies too early, and a wrong effect (an approval that survives In Progress). Each gives a `Difference` that names state, action, expected and actual.
- [x] **Step 5: Add the parts** `compare` (`SMALL`, `check`) and `compare-larger` (`LARGER`, `verify`), 8 cores each, with the models, `src/` and `checks/` as inputs. Split the part `models` in two that run side by side, 4 cores each: the safety searches, and the ones for `EpicFinishes` and `epics`. Together they took 241 seconds in one part.
- [x] **Step 6: Run** `uv run python -m checks.compare small`. Expected: `0 differences`, with the number of states, steps and attempts. A difference is worked out from the record: the code is wrong, or document and model are, together. **Commit:** `step 1: every step of a small epic compared with the model`.

---

### Task 6: The scripted team, whole epics and their histories

Complexity: high

**Files:**
- Create: `tests/support/team.py`, `tests/support/scripts.py`, `checks/replay.py`, `tests/epics/test_main_epic.py`, `tests/epics/test_detours.py`, `tests/epics/test_several_epics.py`, `tests/checks/test_replay.py`
- Modify: `checks/run.py`

**Interfaces:**
- Consumes: `Core`, `inputs`, `translate.event`, `tlc.run`, `shapes`.
- Produces:
  - `Script(epics: tuple[EpicScript, ...], turns: dict[Moment, Act])`, `Moment(ticket: str, state: State, visit: int)`; `play(core: Core, script: Script) -> None`. Without an entry the work succeeds. The team decides only from what is saved, never from its own memory, so it can go on after a crash.
  - `scripts.MAIN`, `scripts.DETOURS: dict[str, Script]`, `scripts.SEVERAL: dict[str, Script]`
  - `replay.History(name, shape, steps: list[tuple[str, tuple[int, ...], Observed]])`, `replay.record(store: Store, name: str) -> History`, `replay.check(histories: Iterable[History]) -> list[Impossible]`, `Impossible(history: str, step: int, action: str)`

**What Task 4 left for this one:** giving an epic its turn is only a change of `ticket.turn`, without an event, so a replay against `epics.tla` infers `WorkTakeTurn`. The owner is asked at the fourth return with findings, after three finished rounds. The dev lead's new plan for a blocked task comes in with `Reply(plan=…)`.

**What Task 5 left for this one:**
- An event is translated with `translate.event(con, translate.tickets(con, shape), number)`; arguments can be frozensets, not only numbers.
- The comparison leaves out the clashes, so the scripts here have to cover `clash` of an epic, a story and a task.
- `checks/run.py` can't make one part wait for another yet. `replay` needs that, since it runs after the tests that write the histories. A replay that has nothing to read fails.
- Tests that start TLC carry the marker `tlc` and belong to a part with inputs, like `compare-tests`; `test_run.py` checks that every test is in exactly one part. New parts take at most 4 cores.

- [x] **Step 1: The main epic, test first.** Two stories, three planned tasks and two follow-ups, one from the product manager's review and one from the QA lead's. `test_it_reaches_done`: all tickets Done, no `refusal`, no open question, everything in the outbox once.
- [x] **Step 2: The team.** `play` repeats: ask `core.waiting()`, hand in what the script or the default says, `run_until_quiet()`, until nothing waits for anybody. A script entry that was never used fails the test.
- [x] **Step 3: The detours,** one script for each, parametrised over `DETOURS`: findings in every review of a task and of an epic; QA findings that need a new plan; a question from every working state; every way of getting stuck from Task 4; failed CI of a task and of an epic; a conflict and a failed check in a task's merge; a conflict when `main` comes in; `main` moved in Release; approval in the chat and on the merge request, each given and with changes wanted; a change asked for in CI, while the owner is waited for, and during Release; an approval lost by a fix in CI; findings accepted; cancelling a task, a story and an epic, also during a merge; an epic from an improvement; a clash, with one priority taken out of the machines. Each ends in the state its script names.
- [x] **Step 4: Several epics.** Three epics go through CI and Release one at a time in their order; a changed order is followed; one that waits for an approval lets the others through; `main` moved by somebody outside; the epic whose turn it is gets cancelled.
- [x] **Step 5: The replay, test first.** `test_a_history_with_a_missing_step_is_named` (history and step), `test_a_wrong_state_is_named`, `test_good_histories_pass`. One module for each shape with all its histories: variables `h` and `i`, each step has to be the recorded action with the recorded states of epic, stories and tasks, and stopping before the end is the error. `.cache/spike/tlc/tr.py` has a form that works. The histories of several epics are checked against `epics.tla` with the observed `st` and `turn`.
- [x] **Step 6: Record and check.** Every test in `tests/epics` leaves its history in `.cache/checks/histories/` in a form without times, so equal runs give equal bytes. The part `replay` runs after `pytest`, with the histories and the models as inputs. It fails when a script has no history.
- [x] **Step 7: Run** `uv run pytest tests/epics tests/checks/test_replay.py && uv run python -m checks.replay`. Expected: PASS, and `0 impossible`. **Commit:** `step 1: scripted epics and their histories`.

---

### Task 7: Crashes, no gaps and the lists

Complexity: high

**Files:**
- Create: `tests/crash/run_epic.py`, `tests/crash/test_crash.py`, `checks/rules.py`, `checks/untested.toml`, `tests/checks/test_rules.py`, `tests/checks/test_no_gaps.py`, `checks/coverage.py`
- Modify: `checks/run.py`, `docs/architecture/workflow.md`, `docs/architecture/data.md`, `docs/architecture/testing.md`

**Interfaces:**
- Consumes: everything above. `Store.open(on_commit=…)` is where the process kills itself.
- Produces: `coverage.Seen`: which transitions were asked, taken, seen not to apply and refused, written by a pytest plugin in `tests/conftest.py` and joined over all processes.

**What Tasks 4 to 6 left for this one:**
- `team.open_core`, `play`, `scripts.MAIN` (one script), `scripts.DETOURS` and `scripts.SEVERAL` (scripts by name). The team decides only from the database and finishes an interrupted turn first. The clock of `open_core` starts again at 2026-01-01 each time, so times aren't compared.
- `MAIN` has 1,458 commits, and playing it on after a stop took roughly half a second. So the crashes are a part of their own with inputs, skipped while those are unchanged, on up to 8 cores: `crashes` in `check`, `crashes-all` in `verify`. Every commit is covered. To be fast, one run may keep a copy of the database folder, with its WAL, at each commit; each copy is made by a process that is then really killed, and played on from there. When `check` as a whole would go over 5 minutes, that is made faster, no commit is left out.
- Tests that start TLC or crash runs carry a marker and belong to exactly one part, which `test_run.py` checks.
- Small things from the review of Task 6, in Step 1: `tests/checks/test_replay.py` closes its `Turns`; the two scripts with two failures list `merge-failed` and `main-moved` twice; one test plays the same script twice and compares the bytes of the histories.

- [x] **Step 1: Crashes, test first.** `run_epic.py <db> <script> <n>` plays a script and sends itself `SIGKILL` after its n-th commit. `test_crash.py`: for every n up to the number of commits without a crash, run it, start it again without a limit, and compare with the run without a crash: the same tickets, the same history apart from times, the same outbox with each id once. `MAIN` in `check`, all of `DETOURS` marked `slow` for `verify`.
- [x] **Step 2: A crash twice in a row.** `test_a_crash_during_the_recovery`: killed at n, killed again after the first commit of the restart, then finished. The result is the same.
- [x] **Step 3: No gaps.** One test for each line of `docs/architecture/workflow.md` section 6 that isn't covered by Task 4, named after it, reading `coverage.Seen`: every transition was taken and was seen not to apply; every impossible one was refused in every state; no combination of facts gives two code transitions without a priority; every state was entered a second time without an effect of the first visit; every state was saved and restored; every kind of work was interrupted and repeated. For the combinations of facts, the attempts of `compare` count too.
- [x] **Step 4: Each of these checks can fail.** For every line of sections 6 and 7 a test breaks it on a copy (a removed test name, a removed priority, an undocumented transition, an assumption without a test, a broken history) and expects the check to fail with a message that names it.
- [x] **Step 5: The lists.** `untested.toml` has `[rules."R4.9-1"]` with `reason` and `step`, and `[assumptions.EpicFinishes]` with `reason`, and `step` where a later one will test it. `rules.py` reads all rules from `docs/design/T*.md` and the marker `@pytest.mark.rule("R4.8-1")` from the tests. `test_rules.py`: an untested rule that isn't listed fails; a listed rule with a test fails; an unknown rule fails; a reason or step left empty fails; an assumption marked "(code)" without a test or a line fails. Then mark the tests of Tasks 3 to 7 with the rules of the brief's "Rules" line. R11.1-3 is listed for step 4.
- [x] **Step 6: Bring the architecture up to date,** as the record's section 12 says: `workflow.md` (one transaction for each step, what an open LLM question holds back, how a clash is settled, the comparison of every step), `data.md` (events and steps, when an answer starts a new visit, what happens after a refusal), `testing.md` (what runs in `check` and in `verify`, reason and step in the list). Run `just links-check`. Expected: exit code 0.
- [x] **Step 7: Measure the slow parts.** Run `uv run python -m checks.run check --only models,finishes,broken,compare,compare-tests,pytest,replay,replay-tests,crashes` twice: once with `.cache/checks/stamps` removed, once unchanged. Expected: under 5 minutes, then under 1 minute. Over it, the slowest parts are split over more processes within the 12 cores. The two times go into the commit message.
- [x] **Step 8: Run** `uv run pytest -m "slow or not slow"`. Expected: PASS. **Commit:** `step 1: crashes, no gaps, and the list of rules without a test`.
