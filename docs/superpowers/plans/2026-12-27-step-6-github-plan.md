# Step 6: projects on GitHub, Implementation Plan

> **For agentic workers:** this plan is built by the project's `/implement`, one task at a time. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a project can be an address on GitHub, and the swarm takes its epics through the project's CI into a real `main` there.

**Architecture:** the core stays as it is and gets a few more inputs and transitions. A GitHub connector fulfils the same protocol as
the stand-in, polls in a thread of its own and keeps what it heard in a small SQLite file, so the main loop never waits for the
network. Whatever only concerns a project's folder goes behind one interface, which has an empty version for addresses.

**Tech Stack:** Python 3.14, PyGithub 2.11.0, SQLite, Git and Git LFS, TLA+, pytest.

**Spec:** `docs/superpowers/specs/2026-12-27-step-6-github-design.md`. Where the two disagree, the spec wins.

## Global Constraints

- New dependency: exactly `PyGithub==2.11.0`, nothing else. Its own retries are off (`retry=None`), since ours are the only ones.
- An epic is always one commit in `main`. Default `merge: rebase`; `merge: commit` is the other value.
- Unreachable (no connection, HTTP 5xx, a limit reached, also a 403 that says so) never counts as one of the 3 tries. 403, 404, 405 and
  422 are answers.
- News is asked for about every 30 seconds, only while a pull request is open, with `If-None-Match`.
- 10 minutes: no check has appeared; an outage is told. 30 minutes: slow CI is told, once. 1 minute: no new check, so CI is complete.
- A token is never in an address, a command line, a log, a record or a container.
- Nobody without write access, and no bot, gets text to an agent or a model.
- Tests ask no model and no network but `127.0.0.1`. Only `just github-tests` reaches GitHub, and only `swarm-cafe/test-project`.
- Run single tests with `env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV uv run --frozen python -m pytest <files> -q`, called `pytest` below.
- Every rule changed by an entry gets a test that names it, as `checks/rules.py` expects.
- Texts for people follow the style of the existing ones: plain, short, and with what to do next.

## Review Focus

1. A pull request with checks that GitHub skips or marks neutral: they count as passed, as GitHub itself treats them. Task 17.
2. A comment that is edited or deleted after the swarm has read it: the first version stays, and nothing breaks. Task 14.
3. A token that ends while a push or a long wait for CI is going on: it's renewed, and the epic doesn't notice. Task 15.
4. More than one page of comments, reviews or checks: all are read. Task 14.
5. An epic's title or a task's title with quotes, line breaks or `Swarm-Ticket:` in it: the commit and the pull request show it as text,
   and nothing takes it for the swarm's own lines. Task 12.

---
### Task 1: Apply decision 29

Complexity: simple
Conducted by the main session.

**Files:** Modify: the theme files that hold R7.4-1, R7.4-2 (`docs/design/`), `docs/decision-log.md`

Epics get into `main` by a rebase, without a merge commit.

- [x] **Step 1:** In a fresh agent, follow `/apply-decision 29`. It edits the pages, marks the entry applied with the real `Affected`, and commits both.
- [x] **Step 2:** `just decisions show 29` prints `applied`, and `git status --short docs` prints nothing.

### Task 2: Apply decision 30

Complexity: simple
Conducted by the main session.

**Files:** Modify: the theme files that hold T8.5, R8.5-1, R7.3-1 (`docs/design/`), `docs/decision-log.md`

The whole suite passes on your machine before the push, and then in the project's CI too.

- [x] **Step 1:** In a fresh agent, follow `/apply-decision 30`. It edits the pages, marks the entry applied with the real `Affected`, and commits both.
- [x] **Step 2:** `just decisions show 30` prints `applied`, and `git status --short docs` prints nothing.

### Task 3: Apply decision 31

Complexity: simple
Conducted by the main session.

**Files:** Modify: the theme files that hold R7.4-7 (`docs/design/`), `docs/decision-log.md`

Only comments of people who may write to the repository count on a merge request.

- [x] **Step 1:** In a fresh agent, follow `/apply-decision 31`. It edits the pages, marks the entry applied with the real `Affected`, and commits both.
- [x] **Step 2:** `just decisions show 31` prints `applied`, and `git status --short docs` prints nothing.

### Task 4: Apply decision 32

Complexity: simple
Conducted by the main session.

**Files:** Modify: the theme files that hold R5.1-5, R7.4-7 (`docs/design/`), `docs/decision-log.md`

The dev lead answers questions on a merge request.

- [x] **Step 1:** In a fresh agent, follow `/apply-decision 32`. It edits the pages, marks the entry applied with the real `Affected`, and commits both.
- [x] **Step 2:** `just decisions show 32` prints `applied`, and `git status --short docs` prints nothing.

### Task 5: Apply decision 33

Complexity: simple
Conducted by the main session.

**Files:** Modify: the theme files that hold R7.4-4 (`docs/design/`), `docs/decision-log.md`

Approvals on the merge request: as many as GitHub requires.

- [x] **Step 1:** In a fresh agent, follow `/apply-decision 33`. It edits the pages, marks the entry applied with the real `Affected`, and commits both.
- [x] **Step 2:** `just decisions show 33` prints `applied`, and `git status --short docs` prints nothing.

### Task 6: Apply decision 34

Complexity: simple
Conducted by the main session.

**Files:** Modify: the theme files that hold R6.5-2, R8.5-1 (`docs/design/`), `docs/decision-log.md`

With verify on your machine turned off, a Require CI task runs in the project's CI too.

- [x] **Step 1:** In a fresh agent, follow `/apply-decision 34`. It edits the pages, marks the entry applied with the real `Affected`, and commits both.
- [x] **Step 2:** `just decisions show 34` prints `applied`, and `git status --short docs` prints nothing.

### Task 7: Apply decision 35

Complexity: simple
Conducted by the main session.

**Files:** Modify: the theme files that hold R7.4-1, R7.4-2 (`docs/design/`), `docs/decision-log.md`

An epic is always one commit in `main`. It replaces the second sentence of R7.4-2. R7.4-3 speaks of "the merge of `main`" for the same reason, so read it too and name it in `Affected` if it changes.

- [x] **Step 1:** In a fresh agent, follow `/apply-decision 35`. It edits the pages, marks the entry applied with the real `Affected`, and commits both.
- [x] **Step 2:** `just decisions show 35` prints `applied`, and `git status --short docs` prints nothing.

### Task 8: Apply decision 36

Complexity: simple
Conducted by the main session.

**Files:** Modify: the theme files that hold T7.4, R9.1-3 (`docs/design/`), `docs/decision-log.md`

Somebody else's commits on a swarm branch block the epic, and you decide.

- [x] **Step 1:** In a fresh agent, follow `/apply-decision 36`. It edits the pages, marks the entry applied with the real `Affected`, and commits both.
- [x] **Step 2:** `just decisions show 36` prints `applied`, and `git status --short docs` prints nothing.

### Task 9: Apply decision 37

Complexity: simple
Conducted by the main session.

**Files:** Modify: the theme files that hold R7.4-2, R9.1-2 (`docs/design/`), `docs/decision-log.md`

A repository that does not require up-to-date branches is accepted.

- [x] **Step 1:** In a fresh agent, follow `/apply-decision 37`. It edits the pages, marks the entry applied with the real `Affected`, and commits both.
- [x] **Step 2:** `just decisions show 37` prints `applied`, and `git status --short docs` prints nothing.

### Task 10: Apply decision 38

Complexity: simple
Conducted by the main session.

**Files:** Modify: the theme files that hold T7.4, R9.1-3 (`docs/design/`), `docs/decision-log.md`

You can also have somebody else's commits dropped from a swarm branch. Together with decision 36 this is one rule with two choices, not two rules.

- [x] **Step 1:** In a fresh agent, follow `/apply-decision 38`. It edits the pages, marks the entry applied with the real `Affected`, and commits both.
- [x] **Step 2:** `just decisions show 38` prints `applied`, and `git status --short docs` prints nothing.

### Task 11: The links of the docs

Complexity: simple

**Files:** Modify: what `just links-check` names

- [x] **Step 1:** Run `just links-check`. Expected: no problem.
- [x] **Step 2:** If it names one, follow `/reconcile-links`, run it again, and commit the pages by name.

### Task 12: One commit for each epic, and the setting `merge`

Complexity: high

For projects in a folder first, so this works without GitHub.

**Files:**
- Modify: `src/swarm_cafe/repo/epics.py`, `src/swarm_cafe/repo/central.py`, `src/swarm_cafe/repo/worktrees.py` (`fix`, `put_branch_back`, `_is_fix`), `src/swarm_cafe/runner/ci.py`, `src/swarm_cafe/runner/roles/ci_agent.py`, `src/swarm_cafe/settings.py`
- Test: `tests/repo/test_epics.py`, `tests/runner/test_ci.py`, `tests/runner/roles/test_commands.py`, `tests/settings/test_settings.py`, `tests/docker/test_whole_epic.py`

**Interfaces, produced:**
- `Epics.as_one(epic: int, commit: str, base: str, title: str, tasks: Sequence[str]) -> str`: one commit with the content of `commit` and `base` as its
  only parent. It keeps `commit` (`Central.keep`) and moves no branch. If `commit` is that commit already, it's returned as it is.
- `Epics.to_land(epic: int, commit: str, base: str, title: str, how: Literal["rebase", "commit"]) -> str`: what a folder's `main` becomes: `commit`
  itself, or today's merge commit. It replaces `merge_commit`.
- `Settings.merge: Literal["rebase", "commit"]`, in the file `merge: rebase  # or: commit, which adds a merge commit`.

- [x] **Step 1: Write the failing tests** in `tests/repo/test_epics.py`:
  - `test_an_epic_becomes_one_commit`: two tasks, then `as_one`. `central.commits(base, one)` has one entry with `parents == (base,)`, its tree is that of the
    epic, and its message begins with the title and has a line `- <title>` for each task.
  - `test_one_commit_after_a_solved_conflict_moves_on_with_main`: `main` is merged in after a conflict, `as_one`, then another version of `main` in another
    file. `bring_in` gives `replayed=True` and no conflicts.
  - `test_the_fixes_of_ci_stay_listed`: commits with `Swarm-Fix` lines. `central.fixes(base, one)` is the same list as before.
  - `test_titles_cant_pass_for_the_swarms_lines`: a title `x\n\nSwarm-Ticket: 99` and a task title with quotes. `central.commits` still says the right ticket.
  - `test_as_one_twice_is_the_same_commit`.
- [x] **Step 2: Run them.** `pytest tests/repo/test_epics.py`. Expected: FAIL, `as_one` is missing.
- [x] **Step 3: Implement `as_one` and `to_land`.** The lines at the end are `Swarm-Ticket` once, and all `Swarm-Fix` lines of the commits it replaces, through
  `message_for`. Line breaks in titles become spaces.
- [x] **Step 4: Write the failing tests of CI** in `tests/runner/test_ci.py`:
  - `test_main_has_one_commit_for_an_epic`: a whole epic with two tasks. `main` is the tested commit, and its only parent is the old `main`.
  - `test_with_merge_commit_main_has_both`: with `merge: commit`, the parents are `(old main, tested commit)`, and the tested commit's only parent is the old `main`.
  - `test_the_request_is_opened_after_the_pass`: while the suite runs, and after it failed, `StandIn.opened()` is empty. After the pass it has the commit.
  - `test_a_fix_of_the_ci_agent_is_in_the_one_commit`: after a hand-in with `--fix`, there is still one commit since `base`, and the fix is in `small_fixes`.
- [x] **Step 5: Implement.** `CiRun._on_main` calls `as_one` after `bring_in` and moves the branch with `advance(..., replayed=True)`. `open_request` moves behind
  the pass, in `CiRun._do` and in `Fixes._hand_in`. `Fixes` calls `as_one` after `worktrees.fix` and goes on with that commit; `put_branch_back` accepts
  both commits. `ReleaseRun` uses `to_land`.
- [x] **Step 6: Reviews after a return.** `tests/repo/test_worktrees.py::test_a_review_after_one_commit_shows_only_what_changed`: reviewed, made one commit, a
  follow-up task merged. `changed_since` names only the follow-up's files.
- [x] **Step 7: The setting.** `test_merge_is_rebase_or_commit` in `tests/settings/test_settings.py`: default `rebase`, `commit` is read, `squash` is refused with both
  names in the message.
- [x] **Step 8:** `pytest tests/repo tests/runner tests/settings tests/crash`. Expected: PASS. Adapt older tests that expect a merge commit; none is deleted.
- [x] **Step 9: Pages.** `docs/architecture/repository.md` 7 and 8, `data.md` 9 (the setting). Commit.

### Task 13: The workflow, its models and the database

Complexity: high

**Files:**
- Modify: `docs/implementation/workflow.md`, `workflow.tla`, `epics.tla`, `src/swarm_cafe/workflow/epic.py`, `types.py`, `shared.py`, `src/swarm_cafe/core/inputs.py`,
  `handin.py`, `steps.py`, `told.py`, `src/swarm_cafe/store/schema.sql`, `src/swarm_cafe/store/facts.py`
- Test: `tests/workflow/test_transitions.py`, `tests/core/test_handin.py`, `tests/core/test_step.py`, `tests/store/test_constraints.py`, `tests/epics/`,
  `tests/support/detours.py`

**Interfaces, produced** (inputs, all `frozen`, `kw_only`, with `ticket: int`):
- `MrChangesRequested(author: str, text: str)`: a review that requests changes. `text` is empty when it says nothing.
- `MrReviewWithdrawn(author: str)`.
- `MrApprovals(sha, ok, needed: bool = True)`. With `needed`, an epic whose `approval` is `none` gets `merge_request`.
- `MrInterfered(what: Literal["commits", "closed", "branch_deleted"], by: str, commit: str | None, commits: tuple[str, ...])`.
- `MrMergedByHand(by: str, commit: str, passed_ci: bool)`.
- `MergeResult` gets `other_main: bool = False`: `main` had moved in the moment of the merge (decision 37).

**Transitions, new:**

| Transition | From | To | Type | Applies when |
|---|---|---|---|---|
| `mr-changes-requested` | ci | in_progress | code | a review requests changes and says which |
| `mr-changes-requested-while-waiting` | blocked | in_progress | code | the same, while it waits for an approval or for what should change |
| `needs-explanation` | ci | blocked | code | a review requests changes and says nothing |
| `review-withdrawn` | blocked | ci | code | it waits for that, and the review was withdrawn |
| `interfered` | in_progress, the three reviews, ci, release, blocked | blocked | code | somebody else changed the branch or closed the pull request, and no merge has begun |
| `import-wanted` | blocked | in_progress | llm | it was blocked by commits, and you want them |
| `drop-wanted` | blocked | where it was, and ci for release and for one that waited for an approval | llm | it was blocked by commits, and you don't want them |
| `reopen-wanted` | blocked | the same | llm | the pull request was closed or its branch deleted, and you want to go on |
| `merged-by-hand` | every state that isn't final | done | code | somebody merged its pull request |

- [x] **Step 1: The document and the models.** Add the transitions to `docs/implementation/workflow.md` with their priorities: `merged-by-hand` before everything,
  `interfered` before all but that, `mr-changes-requested` before `mr-findings`. In `epics.tla`, `MergedOnLatestMain` holds unless the step is `merged-by-hand` or
  one with `main` having moved in the same step. In `workflow.tla` and the document, `EpicReviewedInOrder`, `ManualNeedsApproval`, `MergedIsWhatPassed` and
  `StoriesSettledAfterReview` except `merged-by-hand`; `EpicReleaseIsUndisturbed` also allows `interfered` and `merged-by-hand`; `WaitingHoldsUpNobody` treats
  an epic that waits for an explanation or for your answer about interference like one that waits for its approval.
- [x] **Step 2: Write the failing tests** in `tests/workflow/test_transitions.py`, one that applies and one that doesn't for each row above, and in
  `tests/core/test_handin.py`:
  - `test_a_review_that_requests_changes_asks_no_model`: `core.questions()` stays empty, and the epic is in In Progress with one finding with that text.
  - `test_an_empty_review_gives_up_the_turn`: the next epic gets its turn.
  - `test_github_needs_approvals_although_the_setting_is_none`: after `MrApprovals(needed=True, ok=False)` and a pass, the epic is blocked by `needs-approval`.
  - `test_merged_by_hand_cancels_what_is_open`: open stories and tasks are cancelled, a merge of a task that is running is finished first, and you're told who, whether
    it had passed CI, and which were cancelled.
  - `test_import_goes_through_all_reviews`: no approval counts afterwards.
  - `test_drop_only_covers_what_you_were_told_about`: a newer `MrInterfered` after your answer blocks and asks again.
- [x] **Step 3: Run them.** `pytest tests/workflow tests/core`. Expected: FAIL.
- [x] **Step 4: Implement** the machine, the hand-ins, the facts and what you're told. A new `Effect.CANCEL_OPEN` cancels what is open below the epic.
- [x] **Step 5: The database.** Exceptions in the triggers of `schema.sql` for `merged-by-hand`, and for a merge whose result has `other_main`. In
  `tests/store/test_constraints.py`, for each constraint one test that the exception is allowed, and that the same without it is still refused.
- [x] **Step 6:** `pytest tests/workflow tests/core tests/store tests/epics tests/checks`. Expected: PASS. Commit with the pages `data.md` 4 and `chat.md` 11.

### Task 14: The GitHub connector and a fake GitHub

Complexity: high

**Files:**
- Create: `src/swarm_cafe/connectors/github.py` (the protocol), `github_api.py` (every call to PyGithub, and what its errors mean), `heard.py` (the file with
  news, numbers and what was pushed), `tests/support/fake_github.py`, `tests/connectors/test_github.py`
- Modify: `src/swarm_cafe/connectors/merge_requests.py`, `stand_in.py`, `tests/connectors/suite.py`, `test_stand_in.py`, `pyproject.toml`, `uv.lock`, `src/swarm_cafe/home.py`

**Interfaces, produced:**

```python
class Unreachable(Exception): """The service can't be reached now. It says nothing about the epic."""
class SignInRefused(Exception): """The sign-in doesn't work any more. Its text says which command fixes it."""

@dataclass(frozen=True)
class ChangesRequested: author: str; text: str
@dataclass(frozen=True)
class Withdrawn: author: str
@dataclass(frozen=True)
class Interfered: what: Literal["commits", "closed", "branch_deleted"]; by: str; commit: str | None; commits: tuple[str, ...]
@dataclass(frozen=True)
class Checks: commit: str; state: Literal["none", "running", "passed", "failed"]; failed: tuple[str, ...]; since: datetime
# Comment gets `lines: str = ""` (the file and the lines it's about), Approvals `needed: bool = True`, Merged `by: str | None = None` (None: the swarm)

class MergeRequests(Protocol):  # beside open, listen, reply, merge, merged
    def checks(self, commit: str) -> Checks: ...      # as heard last, never over the network
    def log(self, commit: str) -> str: ...            # the ends of the failed jobs' logs
    def run_again(self, commit: str) -> None: ...     # only the failed jobs
    def landed(self, epic: int) -> MergedAs | None: ...  # whether the service has merged it, for the time after a crash
    def close(self, epic: int) -> None: ...           # without a merge, and again changes nothing
    def renew_approvals(self, epic: int, why: str) -> None: ...  # withdraws them, and asks the same people again
    def draft(self, id: str, task: int, title: str, commit: str) -> str: ...
    def end_draft(self, task: int) -> None: ...
    def needs(self) -> Needs: ...                     # what main requires

@dataclass(frozen=True)
class Needs:
    approvals: int; checks: tuple[str, ...]; up_to_date: bool; stale_dismissed: bool; methods: frozenset[Literal["merge", "rebase", "squash"]]
    known: bool  # False: this account may not read it
```

- `GitHub(api: Api, heard: Heard, repository: str, how: Literal["rebase", "commit"], push: Callable[[str, str, str | None], None], clock)`, with `start()` and
  `stop()` for its thread. `push(commit, branch, expected)` is given by Task 16.
- The file is `Home.github`, `github.db` beside `merge-requests.db`. The schema of the swarm's own database doesn't change for it.
- `merge` keeps its contract: `commit` gets into `main` while that is at `base`, and it returns what `main` became, which can have another ID.

- [x] **Step 1: The suite with real commits.** In `tests/connectors/suite.py`, `Main` becomes a small bare repository with `commit(files, parent) -> str`, and all made-up
  names go. `test_stand_in.py` passes with it before anything else changes.
- [x] **Step 2: The fake GitHub.** `FakeGitHub` in `tests/support/fake_github.py`: an `http.server` on `127.0.0.1` with the bare repository behind it. It answers what
  `github_api.py` calls, with pages of 2 entries, `ETag` and 304. Knobs: `away`, `slow(seconds)`, `limit_reached`, `main_moves_at_merge`, `required_checks`,
  `required_approvals`, `strict`, `classic_protection`. People: `person(login, permission)`, `bot(login)`, `comment`, `review`, `push`, `close`, `merge_by_hand`. Its answers are
  those of section 4 of the spec, word for word where it quotes them.
- [x] **Step 3: Write the failing tests.** `TestGitHub(ConnectorTests)`, and in `test_github.py`:
  - `test_a_crash_after_opening_finds_the_request`: `open`, then a new `GitHub` with an empty file: one pull request, the same number.
  - `test_the_same_reply_twice_is_one_comment`: found by the hidden ID `<!-- swarm-cafe: reply-1 -->` in its text.
  - `test_strangers_and_bots_are_no_news`: permission `read`, `none` and a bot. `listen(0) == []`, and the file has none of their text.
  - `test_all_pages_are_read`: five comments with pages of 2.
  - `test_a_comment_that_changes_later_stays_as_it_was`, also when it's deleted.
  - `test_nothing_new_costs_nothing`: the second look has only 304.
  - `test_errors`: `away`, 500, 502, a 403 and a 429 about limits are `Unreachable`; 401 is `SignInRefused`; other 403, 404, 405 and 422 are answers.
  - `test_main_moves_at_the_merge`: with `strict`, `Blocked`. Without it, `MergedAs`, and its commit's parent isn't `base`.
  - `test_only_squash_is_allowed`: `rebase` uses it.
  - `test_our_own_push_is_no_interference`: also when a look comes between the push and its answer. What will be pushed is saved first, and both the old and the new
    commit count as ours until the push is done.
  - `test_somebody_pushes`, `_closes`, `_deletes_the_branch`, `_merges`: one news each, with who.
  - `test_what_main_requires`: a ruleset and older branch protection give the same `Needs`. Without the right to read it, `known` is False.
- [x] **Step 4: Run them.** `pytest tests/connectors`. Expected: the stand-in passes, `test_github.py` fails.
- [x] **Step 5: Implement.** Add `PyGithub==2.11.0` with `uv add`. Approvals come from GraphQL `reviewDecision`, all else from REST. `listen`, `checks` only read the file.
  The thread waits 30 seconds between looks, and 30, 60, 120, at most 300 while GitHub is away; a pull request that was just opened or updated wakes it.
  The stand-in gets the new methods: `checks` is `none`, `needs` requires nothing.
- [x] **Step 6:** `pytest tests/connectors tests/runner/test_ci.py`. Expected: PASS. Commit with `docs/architecture/connectors.md` 5 and 7.

### Task 15: Signing in to GitHub

Complexity: medium

**Files:**
- Create: `src/swarm_cafe/connectors/github_login.py` (the page and both ways), `src/swarm_cafe/connectors/github_token.py`
- Modify: `src/swarm_cafe/cli.py` (`login`, `_how`, `_looks`), `src/swarm_cafe/repo/git.py`
- Test: `tests/cli/test_github_login.py`, `tests/connectors/test_github_token.py`, `tests/repo/test_git.py`

**Interfaces:**
- Consumes: `Home.sign_in("github")`, `Home.save_sign_in("github", secret)`. The secret is JSON: `{"way": "app", "id", "slug", "client_id", "pem"}` or `{"way": "account"}`.
- Produces: `Tokens(home: Home, repository: str, run: Callable[[list[str]], str], clock)` with `token() -> str`, `bot() -> str | None` (the app's login) and
  `problems() -> list[str]`. `Git(repo: Path, token: Callable[[], str] | None = None)`.

- [x] **Step 1: Write the failing tests:**
  - `test_the_page_sends_you_to_github_first`: `GET /` links to GitHub's sign-in with the way back, and only `/ready` has the form with the manifest.
  - `test_the_manifest`: write for `contents`, `pull_requests`, `workflows`, `actions`; read for `checks`, `statuses`, `metadata`, `administration`; `public` false; the name begins
    with `swarm-cafe-`. For an organization, the form goes to `/organizations/<owner>/settings/apps/new`, for a person to `/settings/apps/new`.
  - `test_a_wrong_state_is_refused`: 404, and nothing is saved. The page only listens on `127.0.0.1`, on a free port.
  - `test_over_ssh_it_says_how_to_get_there`: with `SSH_CONNECTION`, the output has `ssh -L <port>:localhost:<port>`. Without it, it hasn't.
  - `test_the_app_isnt_installed_for_the_repository`: `login` and `check` give the link to its installation.
  - `test_your_own_account`: runs `gh auth login` when `gh auth token` fails, says how to install `gh` when it's missing, says that you can't approve there yourself, and saves no token.
  - `test_a_token_is_for_one_repository_and_is_renewed`: the request has `"repositories": ["<name>"]`, a second call within the hour asks nothing, and 5 minutes before its end a new one is asked for.
  - `test_git_gets_the_token_only_from_its_environment`: the arguments that Git was started with, and the message of a `GitFailed`, don't have it. The credential helper reads
    `SWARM_GIT_TOKEN`. Without a token there is no helper.
  - `test_a_token_that_ended_during_a_push`: the first push is refused with 401, and the second one with a new token goes through.
- [x] **Step 2: Run them.** Expected: FAIL.
- [x] **Step 3: Implement.** `login github` needs `project` in the settings and says so without it. It asks which way, the app first. The key's file has the rights that
  `Home` gives all sign-ins.
- [x] **Step 4:** `pytest tests/cli tests/connectors tests/repo/test_git.py`. Expected: PASS. Commit with `data.md` 9 and `repository.md` 9.

### Task 16: Projects that are an address

Complexity: high

**Files:**
- Create: `src/swarm_cafe/repo/remote.py`, `src/swarm_cafe/runner/service.py` (which connector a project gets), `tests/repo/test_remote.py`, `tests/runner/test_on_github.py`
- Modify: `src/swarm_cafe/repo/central.py`, `src/swarm_cafe/repo/folder.py`, `src/swarm_cafe/runner/swarm.py`, `epic_work.py`, `ci.py`, `src/swarm_cafe/cli.py`, `src/swarm_cafe/core/told.py`,
  `tests/support/swarms.py`, `tests/crash/run_epic.py`, `tests/crash/test_crash.py`

**Interfaces:**
- Consumes: `GitHub`, `Needs`, `Unreachable` (Task 14), `Tokens` (Task 15), `as_one` (Task 12), the inputs of Task 13.
- Produces:
  - `Remote(central: Central)`: `push(commit: str, branch: str, expected: str | None) -> bool` (False: somebody else's commit is there; `None`: the branch must be new),
    `delete(branch: str) -> None`, `fetch(commit: str) -> None`.
  - `NoFolder`, with the methods of `ProjectFolder` that `Swarm` uses: nothing is ever in the way, and nothing is half done.
  - `EpicWork._patiently[T](call: Callable[[], T]) -> T | None`: repeats while `Unreachable`, after 5, 10, 20, at most 300 seconds. None: it was stopped.
  - `github_repository(project: str) -> str | None`: `owner/name` of an HTTPS or SSH address on `github.com`.

- [x] **Step 1: Write the failing tests** in `tests/repo/test_remote.py`: `push` of a new branch, over our own commit, over somebody else's (False, and theirs stays), again after it was done,
  and `delete` twice.
- [x] **Step 2: Write the failing tests** in `tests/runner/test_on_github.py`, a whole swarm on `FakeGitHub` (`tests/support/swarms.py` gets `on_github=True`):
  - `test_an_epic_is_merged_by_itself`: one pull request, `main` has one new commit with the tested files, the branch is gone there and here, you're told.
  - `test_main_moves_between_ci_and_the_merge`: it goes through CI again, and what is merged was tested on the new `main`.
  - `test_main_moves_in_the_moment_of_the_merge`: not strict: merged, and you're told that `main` isn't exactly what was tested. Strict: back to CI.
  - `test_github_is_away`: for every point (`listen`, push, open, checks, merge, fetching `main`): no failed try, other epics go on, and the epic is merged once it's back.
    After 10 minutes you're told once, and once when it's over.
  - `test_serve_starts_while_github_is_away`: with the `main` it has. Without any, it says that it needs GitHub for the first start.
  - `test_the_sign_in_stopped_working`: you're told at once, with `swarmcafe login github`.
  - `test_a_cancelled_epic_is_closed_there`.
- [x] **Step 3: Run them.** Expected: FAIL.
- [x] **Step 4: Implement.** `Swarm.__init__` takes the folder and the service from `service.py`. `Swarm._listen` turns every kind of news into its input. `_finish_merges` and `latest_main`
  ask `requests.landed(epic)` for an address, since the commit in `main` has another ID, and hand in what it says. `ReleaseRun` compares the trees of the
  tested commit and of `main` after the merge, and sets `other_main`.
- [x] **Step 5: `check`.** `_wrong_project` accepts an address on GitHub and refuses others with "GitLab and others come later". `tests/cli/test_commands.py`: it refuses a merge method that the repository
  doesn't allow; recommends "up to date" and required checks; points out approvals that end with every push; says when it can't tell; each with what to do. A recommendation doesn't make `check` fail.
- [x] **Step 6: Crashes.** `tests/crash` runs an epic on `FakeGitHub` and kills the swarm at every `reached` point, with new ones `pushed`, `asked github to merge` and `github has merged`. Always one
  pull request and one merge.
- [x] **Step 7:** `pytest tests/repo tests/runner tests/cli tests/crash tests/core`. Expected: PASS. Commit with `repository.md` 1, 4, 8 and `data.md` 7.

### Task 17: The project's CI

Complexity: high

**Files:**
- Create: `src/swarm_cafe/runner/project_ci.py`, `tests/runner/test_project_ci.py`
- Modify: `src/swarm_cafe/runner/ci.py`, `src/swarm_cafe/runner/roles/ci_agent.py`, `src/swarm_cafe/runner/request.py`, `src/swarm_cafe/settings.py`, `src/swarm_cafe/cli.py`, `checks/untested.toml`

**Interfaces:**
- Consumes: `checks`, `log`, `run_again`, `draft`, `end_draft`, `needs` (Task 14), `_patiently` (Task 16).
- Produces: `wait_for_ci(requests: MergeRequests, commit: str, needs: Needs, stop: Event, clock, told: Callable[[str], None]) -> Outcome`, with
  `Outcome = Literal["passed", "failed", "nothing_ran", "stopped"]`. `Gate.where` of `verify` is `machine` or `project`.
- Only a project that is an address waits for CI. In a folder, `CiRun` ends after the pass on the machine, as today, and `wait_for_ci` is never called
  (`test_a_folder_waits_for_no_ci`).

- [x] **Step 1: Write the failing tests** of `wait_for_ci` with a clock of the test:
  - Required checks: only those count. One that is missing keeps it waiting, a red one that isn't required doesn't matter.
  - None required: all count. Complete once there is one, none is open, and none is new for 1 minute.
  - `test_skipped_and_neutral_checks_have_passed`.
  - Nothing after 10 minutes: `nothing_ran`. After 30 minutes, you're told once, and it goes on waiting.
- [x] **Step 2: Write the failing tests** of epics on `FakeGitHub`:
  - `test_both_have_to_pass`: the pull request is opened after the pass on the machine, and merged only after GitHub's (R7.3-1, R8.5-1).
  - `test_red_there_starts_the_ci_agent`: it gets the end of the failed job's log. After its fix, the suite passes on the machine again, and then there.
  - `test_the_ci_agent_runs_the_job_again`: `swarm again` reruns the failed jobs, and no fix is listed.
  - `test_with_where_project_only_check_runs_here`: the machine never runs `verify`, and a fix is pushed after the failed tests passed with `swarm run`.
  - `test_nothing_ran_there`: merged after the pass on the machine, and the epic says so.
  - `test_waiting_needs_no_slot`.
- [x] **Step 3: Require CI tasks:** `test_a_task_runs_there_as_a_draft` (its title begins with "Not for merging: ", the task's own commit stays, the result counts for it, closed and deleted
  afterwards), `test_a_draft_that_conflicts_with_main_runs_here`, `test_a_draft_without_checks_runs_here`, `test_a_cancelled_task_leaves_no_draft`,
  `test_comments_on_a_draft_dont_count`.
- [x] **Step 4: Settings.** `where: project` is read for `verify` only, and refused for a project in a folder. `check` refuses it when GitHub requires no checks. Only the settings file changes it (R8.5-2).
- [x] **Step 5: Run them, see them fail, implement.** With `where: project`, `has_passed` for the epic's commit is the result from GitHub: `CiResult` gets `where: Literal["machine", "project"]`, and its
  hand-in is refused unless the connector's file has that pass.
- [x] **Step 6:** Remove R8.5-1 and R8.5-2 from `checks/untested.toml`. `pytest tests/runner tests/settings tests/cli tests/checks`. Expected: PASS. Commit with `scheduling.md` 3 and 6 and `agents.md` 5.

### Task 18: Colleagues on the pull request

Complexity: high

**Files:**
- Create: `src/swarm_cafe/runner/interference.py`, `tests/runner/test_colleagues.py`, `tests/runner/test_interference.py`
- Modify: `src/swarm_cafe/settings.py`, `src/swarm_cafe/cli.py`, `src/swarm_cafe/runner/swarm.py`, `decide.py`, `src/swarm_cafe/core/handin.py`, `core.py`, `src/swarm_cafe/chat/saving.py`, `waking.py`,
  `src/swarm_cafe/runner/roles/chat.py`, `src/swarm_cafe/store/schema.sql`

**Interfaces:**
- Consumes: the news of Task 14, the inputs and transitions of Task 13, `Remote` of Task 16.
- Produces: `LlmAnswer.asks: bool = False`, whether a comment asks something. `import_commits(shop: Shop, epic: int, theirs: str) -> Imported` with
  `Imported(commit: str, left_out: tuple[str, ...])`, and `drop_commits(shop: Shop, epic: int, theirs: str) -> bool` (False: there are newer ones).

- [x] **Step 1: Approvals.** Failing tests, then the code:
  - `test_an_epic_waits_for_githubs_approval` and lets the next one through. After the approval it's merged.
  - `test_an_approval_after_a_fix_is_asked_for_again`: `renew_approvals` once. After a rebase alone it isn't called.
  - `test_it_may_not_withdraw_them`: a comment says so, and only a later approval counts.
  - Settings: `approval: merge_request` is read. `check` refuses it when GitHub requires none, and refuses `owner` when GitHub requires some, each with what to change. With `none` it says that approvals are
    waited for all the same.
- [x] **Step 2: Requested changes.** `test_a_requested_change_sends_the_epic_back_and_its_merged_after_the_fix`: its text and its comments on lines are the finding, no model is asked, and that person is asked for a
  new review. `test_a_review_without_text`: the swarm asks there once, and goes on after an answer or after it's withdrawn.
- [x] **Step 3: Questions.** The model is asked once for each comment, in whatever state the epic is: together with whether it asks for a change where that is asked today, else alone. A question is saved as a
  comment on the epic, with its author as `<login> on GitHub`, the lines it's about and the number of its news, and wakes the dev lead. What the dev lead answers there goes to the outbox as a
  `reply` and under the comment.
  Tests: `test_the_dev_lead_answers_a_question`, `test_a_question_doesnt_hold_up_the_merge`, `test_an_answer_is_sent_once` (killed before and after sending),
  `test_a_comment_can_ask_for_a_change_and_ask_something`, `test_thanks_gets_no_answer`, `test_a_stranger_reaches_no_model`.
- [x] **Step 4: Interference.** Tests in `test_interference.py`:
  - `test_commits_block_the_epic`: you're told who and what, nothing is pushed or merged, the next epic goes on.
  - `test_import`: the commits are in the epic, all three reviews and CI run again. `test_import_leaves_protected_files_out`: the product manager's review gets those changes, and you're told the files.
  - `test_drop`: our commit is back there, and CI goes on. `test_newer_commits_arent_dropped`.
  - `test_closed_or_deleted_and_reopened`: the same pull request. `test_merged_by_hand`: in Release, in In Progress, and while a task's merge runs.
  - `test_the_same_for_a_draft_of_a_task`.
- [x] **Step 5:** `pytest tests/runner tests/core tests/chat tests/cli tests/settings tests/store`. Expected: PASS. Commit with `connectors.md` 5, `agents.md` 5, `chat.md` 11, `data.md` 10.

### Task 19: Git LFS, files that a gate writes, and this repository

Complexity: medium

**Files:**
- Create: `src/swarm_cafe/repo/lfs.py`, `tests/repo/test_lfs.py`
- Modify: `src/swarm_cafe/repo/git.py`, `central.py`, `worktrees.py`, `remote.py`, `src/swarm_cafe/runner/desk.py`, `ci.py`, `src/swarm_cafe/settings.py`, `src/swarm_cafe/cli.py`, `ci/setup.py`, `tests/ci/test_setup.py`

**Interfaces, produced:** `uses_lfs(central: Central, commit: str) -> bool` (a `.gitattributes` with `filter=lfs`), `Gate.writes: tuple[str, ...]` (file names, no globs).

- [x] **Step 1: Write the failing tests** in `tests/repo/test_lfs.py`, with a bare repository and a small LFS server in `tests/support/fake_github.py`:
  - `test_a_worktree_has_the_real_files`, also for `small`, `ci` and `with_merge`.
  - `test_a_new_file_is_committed_through_lfs`: the blob begins with `version https://git-lfs.github.com/spec/v1`.
  - `test_the_objects_are_there_before_the_branch`: when they can't be pushed, neither is the branch.
  - `test_a_project_without_lfs_doesnt_need_it`: with no `git-lfs` on the `PATH`, all works, and `check` says nothing. A project with it is refused with how to install it.
- [x] **Step 2: Implement.** The filters go on Git's command line in `Git.run` with `filter.lfs.required=true`, only for projects that use it. `git lfs fetch` runs after `sync`, `git lfs push` before `Remote.push`.
- [x] **Step 3: `writes`.** `tests/runner/test_ci.py`: `test_a_file_that_the_suite_writes_goes_into_the_commit` (the pass counts for the commit with it, no fix is listed, an approval stays),
  `test_any_other_changed_file_still_fails`. A second run on the new commit isn't needed. Protected files can't be in `writes`; the settings refuse that.
- [x] **Step 4: This repository.** In `ci/setup.py`, `allowed_merge_methods` is `["merge", "rebase"]` and `allow_rebase_merge` True. Nothing else changes, and `tests/ci/test_setup.py` says so. The live setting is made with
  `just ci-setup` after the branch is in `main`, by the owner.
- [x] **Step 5: Its tools.** `docs/implementation/build-order.md` gets the settings for this repository as a project: `tools.setup` lines for Node, Nix, just, uv and Git LFS, `gates.verify.command: just verify`, `writes: [dvc.lock]`,
  `protected: [docs/design/**]`. Build that image once with Docker on this machine, and run `git lfs version`, `nix --version`, `node --version` and `just --version` in it. An epic that changes pictures waits for step 5b; the page says so.
- [x] **Step 6:** `pytest tests/repo tests/runner tests/ci tests/settings`. Expected: PASS. Commit.

### Task 20: Tests on the real GitHub, and the last pages

Complexity: medium

**Files:**
- Create: `tests/github/conftest.py`, `tests/github/test_connector.py`, `tests/github/test_small_epic.py`
- Modify: `justfile`, `pyproject.toml` (the marker `github`, left out by default like `e2e`), `checks/untested.toml`, `docs/architecture/testing.md` 1 and 8, `omc/AGENTS.md`, `tests/support/fake_github.py`

- [x] **Step 1: `just github-tests`**, built like `e2e-tests`, runs `tests/github -m github`. It takes the trial app from the file that `SWARM_GITHUB_APP` names, the colleague from `gh auth token`, and refuses any repository but
  `swarm-cafe/test-project`. For this branch the file is `.cache/spike/github/app.json`.
- [x] **Step 2: `TestRealGitHub(ConnectorTests)`**: every run has a branch prefix of its own, `trial-<8 characters>/`, and closes and deletes what it opened, also after a failure.
- [x] **Step 3: A small epic** with scripted agents: merged by itself; one with an approval by the colleague; one with a requested change that is fixed; one whose job is run again. The ruleset is put back as it was afterwards.
- [x] **Step 4: Run it.** `SWARM_GITHUB_APP=$PWD/.cache/spike/github/app.json just github-tests`. Expected: PASS. Where the real GitHub answers differently from the fake, correct the fake first, see its test fail, then the code.
- [x] **Step 5: What the trials didn't cover:** your own account through `gh` runs the connector's suite too, except for approving its own pull requests. The spec's section 4 stays as it is; what is new goes into `connectors.md` 5.
- [x] **Step 6:** Remove R11.2-5 from `checks/untested.toml`. Read every page of the spec's section 14 against the code and correct what is still old. `omc/AGENTS.md` gets one line on `just github-tests`: on demand, and before
  the push of a branch that changes the connector.
- [x] **Step 7:** `pytest tests/checks tests/connectors tests/runner`. Expected: PASS. Commit.
