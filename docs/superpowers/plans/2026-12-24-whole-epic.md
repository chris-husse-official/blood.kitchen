# The Whole Epic Implementation Plan (part 3 of 3)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An epic whose tasks are all Done is checked as a whole, repaired by itself where it falls short, and arrives as a
branch on the project's remote, where the owner merges it.

**Architecture:** One more workflow, `EpicFlow`, next to `TaskFlow`. The dispatcher starts it when an epic is complete; it ends
with the export, or with fix tasks, and is started again when those are Done. So rounds and state live on the epic's
ticket, not in a workflow that waits for days. What asks and waits for answers is shared with `TaskFlow`.

**Tech Stack:** as in part 2, nothing new.

**Spec:** `docs/superpowers/specs/2026-12-24-task-pipeline-design.md`, "The flow" 8 and 9, "Testing", "Order of building" 3.

## Global Constraints

- Branch `feature/whole-epic`, from `main` at `191ca55`. Unit tests, `uv run ruff check .`, `npx tsc --noEmit -p .` and
  `npm test` in `web/ui` are green after every task.
- No new container that stays, no new process. Product code, `bin/check` and `bin/verify` never run on the host; that includes
  hooks: git on the host pushes with `--no-verify`.
- Nothing is ever pushed to the remote's `main`, and nothing on the remote is overwritten or deleted.
- `swarmcafe/{board,agent,git,tickets}` import only the stdlib and each other. Only `swarmcafe/engine/` imports `temporalio`.
- Secrets never in an argv, a file, a prompt or a log. Every model run uses medium effort; no Haiku-class model.
- 3 tries per step; 3 rounds of fix tasks per epic, then the owner is asked.

## Review Focus

1. A story is changed or added, or a task written, while the epic is being checked: nothing is exported that lacks it
   (Tasks 3 and 4).
2. The remote cannot be reached or refuses the push (no network, no rights, the branch exists with other commits): the owner
   is told why, their answer tries again, nothing is overwritten (Tasks 2 and 4).
3. `serve` is killed between the push and the closing of the epic: one branch, one message, the epic closes (Task 4).
4. The project's `main` moves again and again while the epic is checked: it gets in, and the check still ends (Task 4).
5. The owner answers the epic's question with "leave it like that": it is exported as it is, no further round (Task 4).

---

## File Structure

- `engine/flow.py`: `Asking`, what both workflows share (`_step`, `_ask`, `_do`, the signals); `TaskFlow`; `EpicFlow`.
- `engine/activities.py` is 440 lines: what concerns epics goes to a new `engine/epics.py`, class `EpicActivities`, built on
  the same helpers.
- `engine/texts/{epic-code,epic-qa,epic-product,fixes}.md`: the new steps.
- `git/branches.py`, `git/check.py`: `main` into an epic. `project.py`: the export.
- `tests/flow/`: the live scenarios, started by hand.

---

### Task 1: Epics that are checked and closed

**Files:** Modify `src/swarmcafe/tickets/{store,client}.py`, `src/swarmcafe/board/server.py`, `src/swarmcafe/agent/ticket_cli.py`.
Test: `tests/test_ticket_store.py`, `tests/test_ticket_server.py`, `tests/test_ticket_cli.py`.

**Interfaces (Produces),** on `TicketStore`, the same names on `TicketClient`; all but the changed ones are for member `swarmcafe`:
- `epics()` rows and `get(epic)` gain `complete: bool`, `round: int`, `branch: str | None`, `stamp: str`, `asked`.
  - `complete`: not cancelled, not closed, at least one story, and every story that is not cancelled has at least one task that is
    not cancelled, all of them Done.
  - `stamp`: changes whenever a story or task of the epic is added, changed or cancelled (story versions and task ids, hashed).
- `begin(epic, key) -> dict`: the check starts; from Blocked it goes back to being checked. 409 unless `complete`.
- `block`, `ask`, `resume`: accept an epic whose check has begun.
- `fix(epic, tasks: list[{"story", "title", "plan", "kind"}], key) -> list[dict]`: writes them as the dev lead's, already
  Ready, all or none; `round` + 1. `kind` may be `merge` here, and only here.
- `close(epic, branch, stamp, key) -> dict`: Done for good. 409 unless `complete`, or when `stamp` is not the current one.

The epic's state: Backlog as before; Blocked while its check asks; Done once closed; else In Progress, also when all its
tasks are Done. The epic row's own `state` column holds `backlog`, `in_progress`, `blocked` or `done`.

- [ ] **Step 1: Write the failing tests:** `test_an_epic_is_complete_when_every_story_has_done_tasks` (no story, a story without
  tasks, one cancelled task among done ones, only cancelled tasks), `test_the_stamp_follows_stories_and_tasks`,
  `test_a_complete_epic_is_in_progress_until_it_is_closed`, `test_begin_block_resume_an_epic`, `test_fix_tasks_are_ready_at_once`
  (author is the dev lead, `released_at` set, a repeated key writes nothing, a story of another epic is refused with 409 and
  writes nothing), `test_nobody_else_writes_merge_tasks`, `test_close_refuses_a_stamp_that_is_old`,
  `test_a_closed_epic_takes_nothing_more` (new story, new task, edit, cancel, story moved in: 409 "E-1 is finished; write a new
  epic").
- [ ] **Step 2: Run them.** `uv run pytest -q tests/test_ticket_store.py`. Expected: FAIL, unknown names.
- [ ] **Step 3: Implement.** Columns come through `MIGRATIONS` (`branch TEXT`); `round`, `asked`, `state` exist on every row.
- [ ] **Step 4: Routes and the `ticket` command:** `POST /tickets/<epic>/{begin,fix,close}`; `ticket show E-1` prints the round and
  the branch. Tests: `test_only_swarmcafe_checks_epics`, `test_show_an_exported_epic`.
- [ ] **Step 5: Run both files and the suite.** Expected: PASS.
- [ ] **Step 6: Commit** `tickets: an epic is checked, repaired and closed`

### Task 2: `main` into the epic, and the epic to the remote

**Files:** Modify `src/swarmcafe/git/{branches,check,server,client}.py`, `src/swarmcafe/project.py`. Test: `tests/test_git_server.py`,
`tests/test_push_check.py`, `tests/test_project.py`.

**Interfaces (Produces):**
- `Branches.refresh(epic, files, message) -> dict`, `RepoClient.refresh(...)`: commits `files` where they differ, merges `main` when
  it is not in yet, and moves the epic. `{"tip", "was"}`, or `{"conflict": [paths], "tip", "was"}` when `main` does not go in; the
  files are in then all the same. `was` is the tip before. Repeating it changes nothing.
- `check.refusals`: a merge commit is accepted when every parent but the first is on `main`. It answers for the files that
  differ from all of its parents (`git diff-tree -c`). Every other merge is refused as before.
- `Project.export(epic: str, sha: str, name: str) -> None`: fetches `epic/<id>` from the git server and pushes its commit `sha` to
  `origin` as `name`. Same commit there already: fine. Other commits there: `GitFailed("origin has a branch <name> with other commits")`.

- [ ] **Step 1: Write the failing tests:** `test_refresh_brings_main_in`, `test_refresh_twice_makes_one_commit`,
  `test_refresh_names_the_conflicts_and_keeps_the_pages`, `test_a_merge_of_main_may_be_pushed`,
  `test_a_merge_of_main_answers_for_what_it_changes_itself` (a `.github/x` that came from `main` passes, one written in the merge
  is refused), `test_another_merge_is_still_refused`, `test_export_pushes_one_branch` (nothing else on `origin` changes, no ref
  stays in the owner's repo, HEAD and files untouched), `test_export_overwrites_nothing`, `test_export_runs_no_hook` (a `pre-push` hook
  in the owner's repo that writes a file).
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** `refresh` reuses `merge-tree` and `_with`. The push names an expected value
  (`--force-with-lease=<ref>:<sha there or empty>`) after an `ls-remote`, so that it can only create the branch. `mirror_main` gets
  `--no-verify` too.
- [ ] **Step 4: Run them and the suite.** Expected: PASS.
- [ ] **Step 5: Commit** `git: main into an epic, an epic to the remote`

### Task 3: The steps of the whole epic

**Files:** Modify `src/swarmcafe/engine/steps.py`, `src/swarmcafe/engine/texts/code.md`. Create the four texts. Test:
`tests/test_steps.py`.

**Interfaces (Produces):**
- `check(step, reply)` for `epic-code`, `epic-qa`, `epic-product`: as a review, and each finding has `story`, one of the epic's.
- `check("fixes", reply)`: `{"tasks": [{"story", "title", "plan", "kind": "build" | "test"}]}` with at least one, or
  `{"accept": "<why>"}`.
- `epic_prompt(step, *, employee, epic, stories, thread, inputs) -> str`: the epic, every story with its rules, its tasks' titles.
- `code.md` gets a place `{update}`: rebasing for `build` and `test`; for `merge`: `git merge origin/main`, settle the conflicts so that
  both sides keep what they mean, never rebase.

What the texts ask for:
- `epic-code` (dev lead): `git diff origin/main...HEAD` as one change: do the parts fit together, is anything built twice, left
  over, or contradicting; no repeat of the tasks' reviews.
- `epic-qa` (QA lead): all changes of tests of the epic together: every rule of every story has a test that fails without it, no
  test was weakened on the way, each is in the right gate.
- `epic-product` (PM): run the product and try every rule of every story, from the outside. A rule that could not be tried is a
  finding that says why.
- `fixes` (dev lead): from the findings, as few tasks as fit, each under the story concerned. `accept` only when the owner has said
  in the thread that it may stay as it is.

- [ ] **Step 1: Write the failing tests:** every form of reply is accepted, each misfit is said in one sentence (a story of another
  epic, no tasks, `accept` without a reason); `test_the_epic_prompt_has_every_rule`; `test_a_merge_task_is_not_told_to_rebase`;
  `test_no_placeholder_is_left` covers the new texts.
- [ ] **Step 2: Run them.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Commit** `engine: what is asked about a whole epic`

### Task 4: The epic's workflow

**Files:** Modify `src/swarmcafe/engine/{flow,activities,dispatch,route,engine}.py`, `src/swarmcafe/serve.py`. Create
`src/swarmcafe/engine/epics.py`. Test: `tests/test_epic_flow.py`, `tests/test_epics.py`, `tests/test_dispatch.py`, `tests/test_route.py`.

**The flow** (`EpicFlow`, id `epic-E-1`, argument `{"epic"}`):
1. `begin`, then `prepare`: mirrors `origin/main`, writes the page `product/S-n.md` of every story that is not cancelled, calls
   `refresh`. A conflict goes to 4 as the only finding.
2. On that commit, side by side: `bin/verify`, `epic-code`, `epic-qa`, `epic-product`. A red `verify` is a finding.
3. No findings: `prepare` again. The same commit: 5. Only `main` came in: `bin/verify` on the result, then 3 again, at most 3
   times: after that, the last commit that `verify` passed is exported. Anything else: end, the dispatcher starts anew.
4. Findings are posted in the epic's thread, each under its reviewer's name. With `round` at 3, the owner is asked first. Then
   `fixes`, and either `fix` and end, or `accept`: on to 5. For a conflict the engine sets the kind `merge`, one task only.
5. `export`, `close`, and one post: `@human E-1 is finished: branch <name> on origin`, with the PM's words on what was tried.

Whenever `stamp` is not the one of step 1, the flow ends without an export. A failed export is asked about after 3 tries, with
git's words. The remote's name is `epic/E-1-<title in a-z0-9 and dashes, at most 40>`.

**Interfaces (Produces):**
- `class Asking` in `flow.py`: the signals `answer` and `passed`, `_step`, `_ask`, `_do`; both workflows derive from it.
- `Activities(..., project: Project | None)` instead of `Engine`'s `mirror`; `EpicActivities.all`.
- `Dispatcher.reconcile` starts `EpicFlow` for every epic that is `complete`, and ends that of a cancelled one.
- `route`: in the thread of a blocked epic, as for a blocked task; otherwise the owner reaches the PM, as before.

- [ ] **Step 1: Write the failing workflow tests** (real Temporal, canned activities): `test_an_epic_goes_to_the_remote`,
  `test_the_reviews_run_side_by_side`, `test_findings_become_fix_tasks_and_it_ends`, `test_a_red_verify_is_a_finding`,
  `test_a_conflict_with_main_is_one_merge_task`, `test_main_that_moved_is_only_verified`, `test_main_that_never_rests`,
  `test_the_fourth_round_asks_the_owner`, `test_the_owner_leaves_it_like_that`, `test_a_changed_epic_is_not_exported`,
  `test_a_refused_push_is_asked_about_and_tried_again`, `test_a_question_of_a_reviewer`.
- [ ] **Step 2: Write the failing activity tests** (real board and git server, fake containers): `test_prepare_writes_every_page` (also
  of a story whose last open task was cancelled), `test_findings_are_said_once_each`, `test_fix_makes_ready_tasks`,
  `test_export_and_close_after_a_crash` (each repeated: one branch, one post), `test_verify_of_an_epic_holds_no_credentials`.
- [ ] **Step 3: Write the failing dispatcher and route tests:** `test_a_complete_epic_is_checked_once`,
  `test_after_its_fix_tasks_it_is_checked_again`, `test_the_answer_to_a_blocked_epic`.
- [ ] **Step 4: Run them.** Expected: FAIL. **Step 5: Implement.** **Step 6: Run them and the suite.** Expected: PASS.
- [ ] **Step 7: Commit** `engine: the whole epic, from its last task to the remote`

### Task 5: Updates and lost connections

Two things the review of part 2 left open.

**Files:** Modify `src/swarmcafe/engine/{dispatch,runs}.py`, `src/swarmcafe/agent/run.py`. Test: `tests/test_dispatch.py`,
`tests/test_flow.py`, `tests/test_runs.py`, `tests/test_run.py`.

- **An update of swarm.cafe with tasks in progress.** `engine.json` holds a hash of `flow.py`. When it differs at the start, the
  running workflows are terminated, and the cards start new ones, as after a lost workflow. Chats whose posts were not read yet
  are started again with their newest post.
- **A clone that fails is nobody's try.** The end line gets `"prepared": false`; `Runs` raises `Lost` for it.

- [ ] **Step 1: Write the failing tests:** `test_another_version_starts_its_workflows_anew` (a task in Code Review ends Done, its card never
  leaves the board), `test_the_same_version_leaves_them`, `test_a_chat_survives_an_update`, `test_a_failed_clone_is_not_a_red_gate`.
- [ ] **Step 2: Run them.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run them and the suite.** Expected: PASS.
- [ ] **Step 5: Commit** `engine: updates with tasks in progress, clones that fail`

### Task 6: What the owner sees

**Files:** Modify `web/ui/src/tasks/{TasksPage,TicketPane}.tsx`, `web/ui/src/types.ts`, `README.md`,
`src/swarmcafe/plugins/claude_code/presets/{pm,dev-lead,qa-lead}.md`. Test: `TasksPage.test.tsx`, `TicketPane.test.tsx`,
`tests/test_readme.py`.

- An epic in the Epics tab and in the panel says where it stands: "final check, round 2", "waits for human", or its branch on the
  remote. A `merge` task has a badge, as a test task has. No live progress of epics, as decided.
- The role texts say what happens after the last task, that an epic that is finished takes nothing more, and that fix tasks
  need no agreement of the owner. README: "From the last task to your remote".

- [ ] **Step 1: Write the failing tests:** `an epic shows its round`, `an epic shows its branch`, `a merge task has a badge`.
- [ ] **Step 2: Run them.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Commit** `ui: where an epic stands`

### Task 7: The whole way in Docker

**Files:** Modify `tests/e2e/test_pipeline_docker.py`, `tests/e2e/harness.py`.

- [ ] **Step 1: `test_from_chat_to_the_epic_branch` goes on to the remote:** all approve; `origin` has one new branch with the three
  changes and both pages; its `main` is untouched.
- [ ] **Step 2: Write `test_an_epic_that_falls_short`:** one story, one task. The PM's final check has a finding, which becomes a fix
  task without the owner; meanwhile somebody pushes a conflicting commit to `origin/main`, which becomes a merge task; `serve` is
  killed during the last check. At the end the branch on `origin` holds everything, `main` included, and merges into it without
  a conflict.
- [ ] **Step 3: Run** `just e2e-docker`. Expected: PASS, in under 4 minutes. Fix what it finds, each with a unit test first.
- [ ] **Step 4: Commit** `tests: an epic to the remote in Docker`

### Task 8: Real models, a simulated person

**Files:** Create `tests/flow/{run,person}.py`, `tests/flow/plans/{calculator,planted-fault,late-comment}.md`, `tests/flow/README.md`,
`tests/test_flow_person.py`. Modify `justfile` (`just flow <plan>...`).

- `person.py` and the three plans come from v3's branch `feature/omc3-product-design-e2e-rules` (`tools/tests/flow/`), without
  Paperclip's cards: the person reads what is new for them in the chat and answers in the thread, or says nothing.
- `run.py`: per plan a namespace of its own, a project with an empty `main` and a bare `origin`, everybody on `low` (Sonnet), the
  person on Sonnet through `claude -p` with a throwaway config dir. The token is the live tests' (`SWARMCAFE_E2E_CLAUDE_TOKEN`).
  Plans run beside each other. It ends when the epic is closed or the plan's `limit_minutes` are over.
- `fault`: committed onto the epic's branch in the git server as soon as all tasks are Done. The flow sees a commit it did not
  check, and checks anew.
- Kept in `.cache/flow/<time>/<plan>/`: `conversation.md`, `timeline.txt` (each move of a card), `logs/`, the exported branch as a clone,
  tokens per employee. It searches all of it for the token and for email addresses, and fails when it finds one.

- [ ] **Step 1: Write the failing tests** for `person.py`: reading a plan, what is new for the person, a reply of nothing.
- [ ] **Step 2: Implement,** and run it once with the scripted agent and a scripted person. Expected: a closed epic, all files kept.
- [ ] **Step 3: Run `just flow calculator`** with the real models. Expected: a branch on `origin` on which `bin/verify` is green and
  `calculator "1+3/8"` prints 1.375. Read the conversation and the reviews; fix what goes wrong, texts included.
- [ ] **Step 4: Run `just flow planted-fault late-comment`.** Expected: the PM's final check finds the changed message and it is
  repaired; `2x3` gives 6 on the exported branch, and the late wish has its rule on a story.
- [ ] **Step 5: Write what the runs showed** to `docs/superpowers/specs/2026-12-24-flow-results.md`: times, tokens, what was changed.
- [ ] **Step 6: Commit** `tests: three epics with real models`

---

## Calls made in this plan

The design left these open or they differ from its wording:

1. `main` comes into the epic before the final check, and again before the export if it has moved. Conflicts show early, and what
   is reviewed is what is exported. (Spec: only before the export.)
2. The three final reviews and `verify` run at the same time, and all their findings make one round.
3. An epic says In Progress until it is on the remote; Done means closed. (Spec: Done when all its tasks are.)
4. A conflict with `main` becomes a task of the kind `merge`, whose coder may push a merge of `main`. No other merge is allowed.
5. On the remote the branch is called `epic/E-1-<title>`, and an existing branch is never overwritten.
6. When the owner answers "leave it like that" after three rounds, the epic is exported as it is.
7. The page of every story in `product/` is written once more at the start of the final check. That closes the gap with
   cancelled tasks.
8. After an update that changes the workflows, tasks in progress repeat their current step instead of being carried over.
