# Step 6b: several projects in one swarm, Implementation Plan

> **For agentic workers:** this plan is built by the project's `/implement`, one task at a time. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** one swarm works on all your projects, also on those of other teams, and you can add another one at any time.

**Architecture:** the core and the class `Swarm` stay what they are for one project. An outer loop owns all projects and shares limits, slots
and accounts between them. Several repositories are hidden behind one version ID, so only the package `repo`, the reviews' differences
and the merge requests know of them.

**Tech Stack:** Python 3.14, SQLite, Git and Git LFS, Docker, ACPX, PyGithub, TLA+, pytest. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-27-step-6b-projects-design.md`. Where the two disagree, the spec wins. "Section" means one of the spec.

## Global Constraints

- Nothing of the swarm gets into an imported repository: no file, no `Swarm-…` line, no address of swarm.cafe, no name of an employee.
- An epic and its stories never name a repository. A task works in exactly one. Only the epic that adopts one names it.
- Nothing of an epic is merged before all reviews and approvals are there and the whole suite passed with all repositories together.
- No migration removes or changes saved data. After each change of a `schema.sql`, run `just migration` and commit what it makes. This branch makes
  version 3, anew each time.
- A sign-in is never in the settings repository, a container that isn't its agent's, an address, a command line or a log.
- Agents never see another project: no file, message, name or setting. `#help` is hidden from them.
- One container for each agent, and no other kind but the one for questions to a model, which exists already. No firewall.
- `check` and `verify` ask no model, and no network but `127.0.0.1`. A real model is only used in the proof of Task 9 and in `e2e-tests`, at most Sonnet with medium effort.
- Limits from the spec: 30 seconds for each check of an address, 5 corrections by the import agent, 5 minutes between two tries of a wait, 15 minutes
  between two looks at a used-up account.
- Names of projects and repositories: `[a-z0-9]+(-[a-z0-9]+)*`.
- Run single tests with `env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV uv run --frozen python -m pytest <files> -q`, called `pytest` below, always from this worktree's root,
  so that no environment of another checkout is changed.
- Every rule changed by an entry gets a test that names it, as `checks/rules.py` expects. A task that brings a rule's test takes the rule out of
  `checks/untested.toml`. These rules were changed and have a test that only shows their old part, so the task that builds the new part adds one:
  Task 5: R9.1-1, R9.2-1, R8.4-1. Task 4 or 6: R4.1-2, R4.4-2, R4.4-5, R7.3-1, R7.4-1, R7.4-2, R7.4-3, R7.4-6, R7.4-7, R8.5-1, R9.1-7, R4.2-3, R4.2-7.
  Task 7: R2.2-2, R3.1-1, R3.1-2, R3.4-1, R3.6-1, R4.3-1, R8.1-1, R8.3-1, R8.3-2, R12.2-3. Task 8: R3.2-2, R3.2-3. Task 9 or 10: R1.2-5, R11.2-2. A rule whose page comes with step 5 goes into `checks/untested.toml`.
- Texts for people follow the style of the existing ones: plain, short, and with what to do next.
- Every process that an agent of this run starts, also in the background, has ended before the agent returns.

## Review Focus

1. Two repositories whose address ends in the same name, such as `a/api` and `b/api`: the second gets a name of its own, `api-2`, and nothing overwrites. Task 8.
2. A default branch that isn't `main`, and a different one in each repository: every text, merge and check uses the right one. Task 3.
3. A repository without any commit: adding refuses it with the reason, instead of failing in the import. Task 2.
4. Your Git settings have no name or address, or sign every commit: adding asks for the former, and the swarm's commits never wait for a passphrase. Task 5.
5. The settings repository was changed by hand and is broken, or its remote has other commits: that project says so in `#help`, and nothing is overwritten. Task 7.

---
### Task 1: All 31 decisions go into the rules

Complexity: medium
Conducted by the main session.

**Files:** Modify: the pages in `docs/design/` named below, `docs/decision-log.md`, and what `just links-check` names

One fresh agent for each step, one after the other. It follows `/apply-decision` for its decisions in id order, with one commit each. There is one check, at the end of the task.

| Decision | Pages |
|---|---|
| 41 | T2.1, T2.2, R3.1-1, R3.1-2, R3.4-1, R3.6-1, R3.7-1, R4.3-1, R4.9-1, R8.1-1, R8.3-1, R12.2-3, design/README.md |
| 42 | T2.1, T3.1, R5.1-5, design/README.md |
| 43 | R8.4-1, T9.1, T9.2, design/README.md |
| 44 | T9.1, R9.1-2, design/README.md |
| 45 | T8.4, T9.1, R10.12-1, design/README.md |
| 46 | R7.4-1, R7.4-4, R7.4-7, R4.10-3 |
| 47 | T9.1, T4.2 |
| 48 | R11.2-1, R11.2-2 |
| 49 | R4.3-1, R8.3-1, R8.3-2, R12.2-1, R12.2-3 |
| 50 | R8.1-3, R10.3-1, R10.12-1, R11.4-2, T9.1 |
| 51 | R1.2-1, R8.1-1, R10.1-1, R10.3-1, T3.1 |
| 52 | T9.1, R9.1-4, R9.1-5, R9.1-6, R7.4-8 |
| 53 | R1.2-1, R1.2-5, R11.2-2, R10.12-1, R10.12-2 |
| 54 | R1.2-1, R1.2-3 |
| 55 | T4.1, T8.4, T9.1 |
| 56 | R9.1-1 |
| 57 | T4.1, T7.3, T7.4, R7.4-2, T9.1, design/README.md |
| 58 | T4.1, R4.4-1, R4.4-2, R4.4-5, R7.4-1, T7.4 |
| 59 | T9.1, T7.4 |
| 60 | R3.6-1, R3.2-3 |
| 61 | R7.4-6 |
| 62 | T4.2, R4.2-3 |
| 63 | R7.4-2 |
| 64 | R7.4-2 |
| 65 | T4.1 |
| 66 | R9.1-1 |
| 67 | R7.4-1, T7.4 |
| 68 | R7.3-3, R7.4-3, R7.4-7, R9.1-7 |
| 69 | R4.2-3 |
| 70 | R4.2-7, R7.4-7 |
| 71 | R8.5-1 |

- Decision 56: For the sign-in, `decision 66` replaces it, so only what it says about commits reaches a page.
- Decision 61: The rule also says that one epic at a time is meant for each project.
- Decision 62: Where `decision 69` names a second epic of this kind, leave that to it.
- Decision 63: `decision 68` widens it, and is applied after it.

- [x] **Step 1:** Decisions 41 to 48. `just decisions show` prints `applied` for each.
- [x] **Step 2:** Decisions 49 to 56. `just decisions show` prints `applied` for each.
- [x] **Step 3:** Decisions 57 to 64. `just decisions show` prints `applied` for each.
- [x] **Step 4:** Decisions 65 to 71. `just decisions show` prints `applied` for each.
- [x] **Step 5:** `just links-check` prints `OK`, after `/reconcile-links` for what it named. `git status --short docs` prints nothing.

### Task 2: Settings, and projects that are a remote

Complexity: high

#### Part A: The settings of the swarm and of a project

**Files:**
- Create: `src/swarm_cafe/projects/__init__.py`, `src/swarm_cafe/projects/settings.py` (reads and writes the three kinds of files), `tests/projects/test_settings.py`
- Modify: `src/swarm_cafe/settings.py`, `src/swarm_cafe/home.py`, `src/swarm_cafe/runner/image.py`, `tests/settings/test_settings.py`, `tests/settings/test_home.py`, `tests/support/shop.py`

**Interfaces, produced:**

```python
@dataclass(frozen=True)
class Repository: name: str; address: str; branch: str; merge: Literal["rebase", "commit"]
@dataclass(frozen=True)
class Person: name: str; address: str        # who the commits are from
@dataclass(frozen=True)
class Shared: limits: Limits; slots: Mapping[str, int]; assistant: Model; importer: Model; backup: str | None
# Settings: `project` and `main_branch` go. New: `name: str`, `repositories: tuple[Repository, ...]`, `author: Person | None`. `limits` comes from Shared.
def read_shared(text: str, providers) -> Shared: ...
def read_project(name: str, project: str, gates: str | None, shared: Shared, providers) -> Settings: ...   # raises settings.Wrong

class Home:            # of the namespace
    shared_database: Path; settings: Path; copies: Path; slots: Path
    def project(self, name: str) -> ProjectHome: ...
class ProjectHome:     # projects/<name>/, with everything that Home has for one project today: database, copies, runs, worktrees, caches, github, …
```

- [x] **Step A1: Write the failing tests** in `tests/projects/test_settings.py`:
  - `test_defaults`: a `project.yaml` with only `repositories` gives today's team, channels, limits and prefix `swarm/`.
  - `test_the_rest_of_the_suite_needs_one_repository`: `where: project` with two repositories, or with one outside of GitHub, is `Wrong`, and the text names the reason.
  - `test_gates_yaml_says_no_where`: `where` in `gates.yaml` is refused, with "only you change that, in project.yaml".
  - `test_protected_files_of_an_imported_repository`: refused with "adopt it first". The caller passes which are adopted.
  - `test_name_servers_is_ignored`, `test_a_password_in_an_address_is_hidden`, `test_names`: `Shop`, `a_b`, `-a` and an empty name are refused.
  - `test_everything_wrong_is_told_together`: three mistakes in two files, each with its file and place.
- [x] **Step A2:** `pytest tests/projects tests/settings`. Expected: FAIL.
- [x] **Step A3: Implement.** `_Reader` in `settings.py` is split by group and used by both functions. Image names, container names and lock files contain the project
  (`runner/image.py: name(namespace, project, tools)`). For this task, `cli.py` builds one `ProjectHome` for the namespace's only project, so everything else keeps working.
- [x] **Step A4:** `pytest tests/projects tests/settings tests/cli tests/runner`. Expected: PASS. Commit with `docs/architecture/data.md` 9.

**First, a proof** in `.cache/spike/lfs-over-ssh/`, never committed:

- [x] **Proof: Git LFS over SSH.** An SSH server on `127.0.0.1` with keys of its own and a bare repository, with `git-lfs-transfer` or `git-lfs-authenticate` on it.
  `git-lfs` of this machine pushes and fetches a file of 5 MB. Without the server's part, note Git's words for the refusal in section 7. Stop only what this started, and add the result to the spec in two or three sentences.

#### Part B: A project is a remote, and signing in covers several

**Files:**
- Create: `src/swarm_cafe/projects/adding.py` (the checks of section 7), `tests/projects/test_adding.py`, `tests/support/git_daemon.py`
- Modify: `src/swarm_cafe/repo/central.py`, `remote.py`, `lfs.py`, `git.py`, `runner/service.py`, `runner/ci.py`, `runner/swarm.py`, `core/inputs.py`, `core/handin.py`, `core/shown.py`, `core/told.py`,
  `connectors/github_token.py`, `github_login.py`, `connectors/stand_in.py`, `cli.py`
- Delete: `src/swarm_cafe/repo/folder.py`, `tests/repo/test_folder.py`, `tests/core/test_folder.py`

**Interfaces, produced:**

```python
@dataclass(frozen=True)
class Asked: address: str; branch: str | None        # None: the remote's default branch
@dataclass(frozen=True)
class Known: project: str; archived: bool; repositories: frozenset[tuple[str, str]]   # address and branch
class Reach(Protocol):                               # what is asked over the network, so tests can play it
    def branches(self, address: str) -> Mapping[str, str]: ...     # and "HEAD" for the default one
    def may_push(self, address: str) -> str | None: ...            # None, or why not
    def needs(self, address: str, branch: str) -> Needs | None: ...
    def lfs(self, address: str, commit: str) -> str | None: ...    # None, or what is wrong
@dataclass(frozen=True)
class CanBeAdded: repositories: tuple[Repository, ...]; required: tuple[Needs | None, ...]   # None: not on GitHub
@dataclass(frozen=True)
class CanNot: address: str; why: str; how: str | None   # how: the command or the link that puts it right
def try_out(asked: Sequence[Asked], known: Sequence[Known], reach: Reach, limit: float = 30.0) -> CanBeAdded | CanNot: ...
# Tokens(...) takes an owner: `for_repository(repository: str) -> str`. sign-ins.json keeps one app for each owner, and one entry for your own account.
```

- The table `project_folder` and its triggers stay in the schema, since saved data does. Only the code that writes and reads it goes, with `FolderSeen`, `InTheWay` and "in the way".
- SSH runs with `BatchMode=yes` and `ConnectTimeout`. An address on GitHub is always reached over HTTPS with the swarm's own sign-in.

- [x] **Step B1: The server for tests.** `git_daemon.py` serves bare repositories on a free port of `127.0.0.1`, with pushing allowed for each repository or not. It replaces the folder in
  `tests/support/shop.py`, `swarms.py` and `world.py`.
- [x] **Step B2: Write the failing tests** in `test_adding.py`, one for each row of the table in section 7, each asserting the text and that no file is left:
  `test_a_folder`, `test_a_file_address`, `test_a_password`, `test_the_same_repositories_twice`, `test_an_archived_one`, `test_one_repository_in_two_projects_is_fine`,
  `test_not_reachable`, `test_no_such_branch`, `test_no_commit_yet` ("has no commit yet. Push one first"), `test_lfs_is_missing_here`, `test_may_read_but_not_push`,
  `test_the_way_to_merge_is_not_allowed`, `test_no_sign_in_for_this_owner` (names `swarmcafe login github`), `test_the_app_is_not_installed` (gives the link),
  `test_one_refused_repository_refuses_all`, `test_it_never_asks_for_input` (a remote that wants a password ends within the limit).
  In `tests/connectors/test_github_token.py`: `test_apps_of_two_owners`, `test_your_own_account_covers_all`, `test_a_sign_in_of_step_6_still_works`.
- [x] **Step B3:** `pytest tests/projects tests/connectors`. Expected: FAIL.
- [x] **Step B4: Implement.** For a remote that isn't on GitHub, `Central` pushes `main` with `--force-with-lease=<branch>:<tested>` and gives `Blocked` when it's refused for that. After a crash, the
  start fetches `main` and looks whether it has the epic.
- [x] **Step B5:** `pytest tests/projects tests/connectors tests/repo tests/runner tests/core tests/cli`. Expected: PASS. Commit with `docs/architecture/repository.md` 1, 8 and 9.

### Task 3: Versions with several repositories

Complexity: high

**Files:**
- Create: `src/swarm_cafe/repo/versions.py`, `src/swarm_cafe/repo/settings_repository.py`, `tests/repo/test_versions.py`, `tests/repo/test_settings_repository.py`
- Modify: `src/swarm_cafe/repo/worktrees.py`, `epics.py`, `central.py`, `runner/request.py`, `runner/roles/shared.py`, `tests/repo/conftest.py`

**Interfaces, produced:**

```python
GATES = "gates"   # the settings repository's part, as a repository of the epic
class Versions:
    """A version is a commit in the project's own small repository, versions.git. Its tree has a link (160000) for each repository."""
    def make(self, commits: Mapping[str, str], parents: Sequence[str]) -> str: ...
    def commits(self, version: str) -> Mapping[str, str]: ...
    def content(self, version: str) -> str: ...        # the same for the same files in all repositories, whatever their commits
    def contains(self, version: str, older: str) -> bool: ...   # each repository's commit contains the older one's
class SettingsRepository:
    def commit(self, what: str) -> str | None: ...     # also what was changed by hand. None: nothing has changed
    def push(self) -> str | None: ...                  # what went wrong
# Worktrees and Epics keep their methods, and take and give versions. `Checkout` gets `folder: Path` (of the epic) and `repositories: Mapping[str, Path]`.
```

- An ID that `versions.git` doesn't have is a commit of the project's first repository, so everything saved before this step stays valid.
- `versions.git` is written before a branch moves, and a ref keeps each version of an epic.
- The epic's `gates/` has only the project's own part of the settings repository. It's a copy with commits of its own (`Gates`), so nothing of another project is in its history. It's mounted nowhere else.

- [x] **Step 1: Write the failing tests** in `test_versions.py`: `test_an_old_id_is_a_commit_of_the_first_repository`, `test_content_ignores_commits`, `test_content_changes_with_gates`,
  `test_a_task_changes_one_repository` (the version of a task differs from its base in one link only), `test_a_task_that_changed_another_one` (handing in is refused and names the files),
  `test_main_of_all_comes_in_together`, `test_a_conflict_names_its_repository`, `test_branches_with_different_names` (`main` and `develop`), `test_only_this_projects_gates_are_there`,
  `test_a_crash_between_two_branches` (killed at each point in `reached`, the next start finishes or takes back all of them), `test_diff_has_the_repository_before_each_file`.
  In `test_settings_repository.py`: `test_changes_by_hand_are_committed`, `test_a_failed_push_stops_nothing`, `test_other_commits_on_the_remote` (nothing is overwritten, and the text says what to do).
- [x] **Step 2:** `pytest tests/repo`. Expected: FAIL.
- [x] **Step 3: Implement.** With one repository, paths in requests and reviews stay without its name.
- [x] **Step 4:** `pytest tests/repo tests/reviews tests/runner`. Expected: PASS. Commit with `docs/architecture/repository.md` 2 to 8.

### Task 4: The workflow, its models and the database

Complexity: high

**Files:**
- Modify: `docs/implementation/workflow.md`, `workflow.tla`, `epics.tla`, `src/swarm_cafe/workflow/epic.py`, `task.py`, `shared.py`, `types.py`, `src/swarm_cafe/core/inputs.py`, `handin.py`, `steps.py`, `told.py`,
  `waiting.py`, `src/swarm_cafe/store/schema.sql`, `facts.py`, the made files in `src/swarm_cafe/store/migrations/`, `src/swarm_cafe/runner/roles/dev_lead.py`
- Test: `tests/workflow/test_transitions.py`, `tests/core/test_handin.py`, `tests/core/test_release_tasks.py` (new), `tests/store/test_constraints.py`, `tests/epics/`, `tests/support/detours.py`

**Tables and columns, new:**

| | Columns |
|---|---|
| `task_place` | `task`, `version`, `repository`, `kind` (`work`, `merge`, `wait`, `change`), `command` (only for `wait`) |
| `repository_merged` | `id` (event), `epic`, `repository`, `sha`, `by_hand` |
| `commit_fact` | `repository`, `sha`, `ticket`, `work`, `employee`, `unfinished`, `fix` (what CI fixed with it) |
| `approved_by_import` | `epic`: Ready without your yes (decision 69) |
| `halted` | `run`, `account`, `folder` (of the session's files), `ended`: used by Task 9 |
| `change_request` | gets `size` (`small`, `unclear`, `large`; NULL: not sorted) and `answered` |

**Inputs, new** (`frozen`, `kw_only`): `TaskPlan` gets `repository: str`, `kind` and `command`. `RepositoryMerged(ticket, repository, sha, by_hand)`. `WaitOver(ticket)`. `ReadyFromImport(ticket)`. `Sorted(comment, size)`.

**What changes:**

- Release tasks are planned with `kind` other than `work` while the epic is in its reviews, stay open until Release and are worked on there, in the order of what they build on. A `change` goes through
  code review, QA review, check and the whole suite. `merge` and `wait` have no agent and no review.
- When the dev lead plans none, the swarm adds one `merge` for each changed repository, those first that others depend on. `gates` is merged right after the first one.
- An epic in Release that waits, for a `wait` task or your answer, gives up its turn. It takes the next free one before any epic that has merged nothing yet. An epic that changes a repository
  which the waiting one still has to merge doesn't get the turn (decision 61).
- With a row in `repository_merged`, nothing sends the epic out of Release but `ask`, `interfered`, `cancel` and the end. A conflict, a requested change, imported commits or a real problem in CI become a
  `change` task (decision 68). Without one, step 6's ways stay.
- `merged-by-hand` for one repository: with everything ready it counts as merged. Before that, the epic is Blocked and you're told.
- Done: every changed repository is in `repository_merged`.

- [x] **Step 1: The document and the models.** Write the above into `workflow.md`. In `epics.tla`: a set of repositories with 2 elements, `MergedOnLatestMain` for each, one more value of `why` for the middle of a
  release, and `OneEpicAtATime` without those that wait there. A new property `NothingMergedBeforeReady`: no repository is merged while a review, an approval or the whole suite is missing. In `workflow.tla`:
  `NothingOpenInReview` and `TaskBuildsInItsStory` except release tasks, and `EpicReleaseIsUndisturbed` allows `ask` and, for a half-merged epic, `cancel`.
- [x] **Step 2: Write the failing tests.** In `test_release_tasks.py`: `test_nothing_is_merged_while_something_is_missing` (one case for each review, approval and the suite), `test_the_order`,
  `test_a_change_goes_through_all_reviews`, `test_a_wait_lets_others_through`, `test_not_one_that_changes_the_same_repository`, `test_it_comes_before_epics_that_merged_nothing`,
  `test_main_moves_half_way`, `test_a_conflict_half_way`, `test_changes_requested_half_way`, `test_ci_fails_half_way`, `test_merged_by_hand_when_ready`, `test_merged_by_hand_before`,
  `test_cancel_half_way_says_what_stays`, `test_a_merge_that_is_refused_for_good_asks_you`, `test_an_epic_from_the_import_holds_up_all_others`. In `test_handin.py`:
  `test_a_task_without_a_repository` and `test_a_story_with_a_repository` are refused. For each changed constraint, one test in `test_constraints.py` that it allows the new case and still refuses the old one.
- [x] **Step 3:** `pytest tests/workflow tests/core tests/store`. Expected: FAIL.
- [x] **Step 4: Implement,** then `just migration`. What it names that it can't know: `task_place` has no rows for old tasks, and a task without one works in the first repository.
- [x] **Step 5:** `pytest tests/workflow tests/core tests/store tests/migrations tests/epics tests/checks`. Expected: PASS. Commit with `docs/architecture/workflow.md` and `data.md` 4 and 10.

### Task 5: Agents work in an epic with several repositories

Complexity: high

**Files:**
- Modify: `src/swarm_cafe/runner/gates.py`, `desk.py`, `crew.py`, `docker.py`, `epic_work.py`, `ci.py`, `request.py`, `runner/roles/coder.py`, `dev_lead.py`, `ci_agent.py`, `shared.py`, `runner/texts/`, `repo/git.py`,
  `repo/central.py`, `repo/epics.py`
- Test: `tests/runner/test_several_repositories.py` (new), `tests/runner/test_gates.py`, `test_crew.py`, `test_requests.py`, `tests/repo/test_git.py`

**Interfaces, produced:**
- `gates_of(worktrees, settings, home, version: str) -> GatesThere(check: str, verify: str | None, tools: Tools, silence, beside)`: `just check` of each repository with a `swarm.yaml` in that commit, then the script in `gates/`.
- `person_of_machine() -> Person | None` (`Person` is from Task 2) from `git config --get user.name` and `user.email`. All commits get it as author and committer, with `commit.gpgSign=false`.
- `Crew.agent(employee, image)`: an idle one with that image, or a new one. Idle ones with an image that no open epic and no `main` needs are ended.

- [x] **Step 1: Write the failing tests** in `test_several_repositories.py`, with the scripted agent and `git daemon`:
  - `test_the_working_folder_is_the_epics`: a gate sees `web`, `api` and `gates` beside each other.
  - `test_a_pass_counts_for_all_repositories_and_the_gates`: a changed `verify` runs again although no repository changed.
  - `test_code_and_check_change_in_one_epic`: two tasks, one in `web` and one in `gates`. Cancelled, neither is left.
  - `test_an_imported_repository_shows_nothing`: after a merged epic, no file, message, author or branch in `main`'s history has `swarm` or an employee's name in it.
  - `test_commits_are_yours`, `test_signed_commits_are_off`, `test_a_projects_own_name`, `test_the_facts_are_there_after_a_crash` (a commit that wasn't handed in is found by `commit_fact`, without `Swarm-…` lines).
  - `test_changed_tools_get_agents_with_the_new_image`, `test_a_build_that_the_epic_broke_is_its_failed_check`.
  - `test_the_agent_is_told_its_repository`: the coder's request names it once, and the product manager's names none.
- [x] **Step 2:** `pytest tests/runner tests/repo`. Expected: FAIL.
- [x] **Step 3: Implement.** `commit_fact` is written before a branch moves. `Central.author`, `commits` and `fixes` read it, and fall back to the lines for commits from before.
- [x] **Step 4:** `pytest tests/runner tests/repo tests/reviews tests/crash`. Expected: PASS. Commit with `docs/architecture/agents.md` 7 and `repository.md` 3 to 6.

**Left by Task 3, to be done here:**

- `worktrees_of()` builds only the first repository and no gates, and `cli.py` refuses a project with several. Both have to go. `ci.py`, `project_ci.py`, `interference.py`, `epic_work.py`,
  `ci_agent.py` and `swarm.py` pass an epic's commit to `worktrees.central`, which only works with one repository. They have to use versions.
- `repo/worktrees.py`: when `_follow` fails without a crash, a second `advance` returns True without following, so a repository's branch stays behind until the next start. Test:
  `test_a_branch_that_could_not_follow_does_so_at_the_next_try`. And `newest` names the first repository's `main` when another one's branch is missing.
- `runner/request.py`: two spaces in "still makes sense,  start it".

**Left by Task 4, to be done here:**

- `src/swarm_cafe/cli.py` creates `Core` without `repositories`. It has to pass them.
- `CiResult.fixed_in` is new: the runner fills it with the repositories in which the CI agent fixed something. Without it, small fixes are refused once a part of the epic is merged.
- `commit_fact` is in the database, but nothing writes it yet.

### Task 6: Merge requests, the release, and comments

Complexity: high

#### Part A: Merge requests and the release of an epic

**Files:**
- Create: `src/swarm_cafe/runner/release.py` (takes `_Release`, `ReleaseRun`, `RemoteRelease` out of `ci.py`), `tests/runner/test_release.py`
- Modify: `src/swarm_cafe/runner/ci.py`, `project_ci.py`, `service.py`, `interference.py`, `swarm.py`, `connectors/github.py`, `heard.py`, `stand_in.py`, `tests/connectors/suite.py`, `tests/support/fake_github.py`

**Interfaces, produced:**
- `MergeRequests` methods take `repository: str` beside the epic, and `News` has it. `Service` holds one connector for each repository: GitHub's or the stand-in.
- `is_for_good(blocked: Blocked) -> bool`: a protected branch, a missing right, a way to merge that isn't allowed. Everything else is tried again as today.
- `FakeGitHub` serves several repositories: `repository(name) -> FakeRepository`, with today's knobs on each.

- [x] **Step A1: Write the failing tests** in `test_release.py`, each with one repository on GitHub and one on `git daemon` where it makes no difference, and with both on GitHub otherwise:
  - `test_the_plan_of_the_spec`: `api` is merged, the wait's command succeeds at its third try, the change in `web` is reviewed, then `web` is merged.
  - `test_a_dependents_ci_is_red_until_its_turn`: `web`'s CI fails before `api` is merged, no finding comes of it, it's run again afterwards and has to pass.
  - `test_an_independent_ci_is_awaited_before_the_first_merge`: with one of them red, nothing is merged.
  - `test_each_repository_has_its_approvals`, `test_pull_requests_link_to_each_other`.
  - `test_for_good_blocks_and_lets_others_through`, `test_an_open_conversation_is_tried_again`.
  - `test_theirs_in_one_repository`: import becomes a `change` half way, and drop runs only that CI again.
  - `test_the_wait_has_no_sign_in`: the command's environment has none, and it needs no slot.
  - `test_killed_between_any_two_steps`: for every point in `reached`, the next start ends in the same `main` of both, with each merged once.
- [x] **Step A2:** `pytest tests/runner tests/connectors`. Expected: FAIL.
- [x] **Step A3: Implement.**
- [x] **Step A4:** `pytest tests/runner tests/connectors tests/crash`. Expected: PASS. Commit with `docs/architecture/connectors.md` 5 and `scheduling.md` 3.

#### Part B: Which comments the swarm addresses without you

**Files:**
- Modify: `src/swarm_cafe/runner/decide.py`, `runner/texts/transitions.toml`, `core/core.py`, `core/handin.py`, `core/told.py`, `core/steps.py`, `runner/swarm.py`, `runner/roles/product_manager.py`, `runner/roles/forms.py`
- Test: `tests/runner/test_decide.py`, `tests/runner/test_colleagues.py`, `tests/core/test_handin.py`, `tests/e2e/test_transitions.py`

**Interfaces, produced:** `decide.SIZE = "size"`, a question beside `ASKS`. Its answer is `small`, `unclear` or `large`, and anything else counts as `unclear`. It's asked once for each comment or review that wants a change.

- [x] **Step B1: Write the failing tests** in `test_colleagues.py`: `test_a_small_one_becomes_a_finding`, `test_an_unclear_one_asks_you_and_nothing_moves`, `test_a_large_one_changes_nothing_until_you_agree`,
  `test_after_your_yes_the_stories_change_first` (product manager, your yes to the new version, then the dev lead plans), `test_you_turn_it_down` (the author gets your reason, and the epic goes on),
  `test_an_answer_nobody_can_read_is_unclear`, `test_the_author_hears_that_it_is_looked_at`, `test_an_empty_review_is_asked_about_there`, `test_nothing_is_merged_while_you_are_asked`.
- [x] **Step B2:** `pytest tests/runner/test_colleagues.py tests/runner/test_decide.py`. Expected: FAIL.
- [x] **Step B3: Implement.** The text of the question has the three rows of section 11 with their examples, the epic's stories and the comment. It says: when you aren't sure, it isn't small.
- [x] **Step B4:** Add three comments of each size to `tests/e2e/test_transitions.py`. They're run only when the owner asks. `pytest tests/runner tests/core`. Expected: PASS. Commit with `docs/architecture/connectors.md` 5.

**Left by Task 3, to be done here:** merging `gates` into the settings repository. `Gates.sync` makes a new commit when the settings differ, so after the merge its `main` has to be the epic's own commit, or
it doesn't count as merged. `Epics.to_land` takes one way to merge for all repositories, and has to take each one's own. `Epics.as_one` lists all tasks in the commit of each repository, and has to list only
those of that repository.

**Left by Task 4, to be done here:**

- The runner carries out release tasks: it merges each repository, runs the command of a wait and hands in `WaitOver`. Before each merge it calls `core.send(id, "merge", epic, …)`, and
  `core.sent` after it. Only by that does the core know that a merge is running. The key in `runner/swarm.py` may need the repository.
- `Sorted` only saves the size of a comment, and nothing writes `change_request.answered` yet. Both belong to part B.
- A test each for R7.3-1, R7.4-1, R8.5-1 and the part of R4.2-7 about several repositories.
- A late CI result with small fixes in a repository that is merged already isn't refused yet.
- When approvals become required while an epic is half merged, that only counts once the epic moves, so one more merge could start without them. It must not: nothing is merged without an approval that is required. Test it.
- `core/handin.py`, `repository_merged` of an epic with one repository: when `MainMoved` was saved after CI passed and the successful `MergeResult` comes in before the core's next step, `MergedOnLatestMain`
  refuses it, and a merge that is in `main` isn't saved. Set `other_main` there as `_repository_merged` does. Test: `test_a_merge_is_saved_although_main_moved_before_it_was_handed_in`.
- `checks/translate.py`: the causes of `WorkPlanRelease` and `TaskRepositoryMerged` name no repository, so the core would refuse them. Give them one, or say in the docstring that they're never played.
- `tests/support/detours.py`: add detours with a release of several repositories, now that the runner can play them.
- `core/steps.py`: the sentence about a part that was merged too early is put together with `said[-1] += …`. One string is easier to read.

**Left by Task 5, to be done here:**

- `Worktrees.land`, `Gates.land` and `open_request` still refuse an epic that changes several repositories or `gates`, and on GitHub one that changes anything outside the first repository. All of these refusals have to go.
  When only another repository than the first is on GitHub, the stand-in is used. Each repository needs its own connector.
- `runner/swarm.py`, `_has_no_suite`: a task that requires CI, in an epic that began before `main` had a suite, waits in CI for good, because `main` only comes into the epic in the epic's own CI. Bring `main` in for such a task
  too. Test: `test_a_task_that_waits_for_ci_goes_on_once_main_has_a_suite`.
- `checks/untested.toml` still gives R9.4-1, R9.4-2 and R9.4-3 to "Task 3". Give them tests here, or name the task or step that really brings them.

### Task 7: Several projects in one process, archiving and deleting

Complexity: high

#### Part A: Several projects in one process

**Files:**
- Create: `src/swarm_cafe/projects/projects.py` (the outer loop), `turns.py`, `shared.sql`, `shared_migrations/0001.sql`, `store.py`, `takeover.py`, `tests/projects/test_projects.py`, `test_turns.py`, `test_takeover.py`
- Modify: `src/swarm_cafe/runner/swarm.py`, `scheduler/plan.py`, `runner/gates.py`, `runner/crew.py`, `store/migrating.py`, `cli.py`, `migrations/make.py`, `migrations/check.py`, `migrations/prove_all.py`, `tests/support/swarms.py`, `tests/support/recorded.py`

**Interfaces, produced:**

```python
type ProjectState = Literal["importing", "import_failed", "ready", "needs_remote", "wrong", "archived", "deleting"]
class Projects:
    def recover(self) -> None: ...
    def tick(self) -> bool: ...              # every project's Swarm.tick once, and the shared work
    def run(self, stop: threading.Event) -> None: ...
    def list(self) -> tuple[ProjectShown, ...]: ...   # name, state, why, repositories with adopted or not
class Turns:
    def coders(self, project: str) -> int: ...        # how many it may still start now
    def next(self, waiting: Collection[str]) -> str | None: ...   # round robin, from the one after the last
# Swarm(..., allowed: Callable[[], int], accounts: Accounts, stop_waiting: threading.Event). It no longer reads limits.coders or sign-ins itself.
```

- `shared.sql`: `project` (name, state, why, since), `account` (provider, reason, until, since, told), and the tables `#help` needs, with the same names and columns as in `store/schema.sql`.
- `Chain` exists twice, `CHAIN` and `SHARED_CHAIN`. `just migration`, its check and its proofs go through both.

- [x] **Step A1: Write the failing tests.** `test_turns.py`: `test_round_robin`, `test_one_alone_gets_everything`, `test_a_project_without_work_is_passed_over`, `test_slots_of_the_gates_too`, `test_the_order_within_a_project_stays`.
  `test_projects.py`: `test_two_epics_are_merged_at_the_same_time`, `test_nothing_of_one_is_in_the_other` (messages, tickets, search, requests, mounts),
  `test_an_error_in_one_does_not_stop_the_other`, `test_wrong_settings_of_one`, `test_a_database_that_is_newer_keeps_only_its_project_out`, `test_an_outage_is_told_once_in_help_and_once_when_over`,
  `test_settings_changed_by_hand_and_broken` (told with file and place, and the old ones aren't overwritten), `test_the_swarm_starts_empty`.
  `test_takeover.py`, from a recorded namespace of step 6: `test_on_github`, `test_a_folder_waits_for_its_remote` (readable, nothing runs, a remote without the folder's `main` is refused),
  `test_facts_from_the_lines`, `test_killed_at_every_point`, `test_nothing_is_lost` (every row of every table is there afterwards), `test_the_folder_is_not_touched`.
- [x] **Step A2:** `pytest tests/projects`. Expected: FAIL.
- [x] **Step A3: Implement,** then `just migration`.
- [x] **Step A4:** `pytest tests/projects tests/runner tests/scheduler tests/migrations tests/cli`. Expected: PASS. Commit with `docs/architecture/overview.md`, `data.md` 1, 9 and 11, `scheduling.md`.

#### Part B: Archiving and deleting

**Files:**
- Create: `src/swarm_cafe/projects/archive.py`, `tests/projects/test_archive.py`
- Modify: `src/swarm_cafe/projects/projects.py`, `repo/settings_repository.py`, `runner/crew.py`, `runner/docker.py`

**Interfaces, produced:** `archive(name)`, `unarchive(name) -> CanNot | None`, `delete(name, typed: str)` on `Projects`.

- [x] **Step B1: Write the failing tests:** `test_a_merge_is_finished_first`, `test_everything_else_halts_and_goes_on_after_unarchiving`, `test_still_readable`, `test_containers_images_and_caches_go`, `test_the_remote_is_checked_again`,
  `test_only_an_archived_one_is_deleted`, `test_the_name_has_to_be_typed`, `test_nothing_is_left` (database, copies, repositories, runs, its settings; the remote has all its branches),
  `test_you_are_told_what_stays_in_the_history`, `test_killed_while_deleting`, `test_other_projects_stay_as_they_are`.
- [x] **Step B2:** `pytest tests/projects/test_archive.py`. Expected: FAIL.
- [x] **Step B3: Implement.** The state `deleting` is saved first. Only folders below `projects/<name>/` and the project's folder in the settings repository are removed, with `home.remove_folder`.
- [x] **Step B4:** `pytest tests/projects`. Expected: PASS. Commit with `docs/architecture/data.md`.

**Left by Task 6, to be done here:**

- No runner test merges an epic that changes `gates`. Add `test_an_epic_that_changes_the_gates_is_released` to `tests/runner/test_release.py`: an epic over `api`, `web` and `gates` ends with the new check in the settings
  repository, merged right after the first repository.
- `tests/core/test_sorted_changes.py`, `test_half_way_it_becomes_a_task_of_the_release`: mark it with R4.2-7 too.
- `docs/implementation/workflow.md`: when the whole answer about a comment can't be read, it isn't `unclear`: the model is asked up to 3 times, then you're told. Say so there.
- R9.4-2 needs its test here (`checks/untested.toml` names this task).

### Task 8: `#help`, importing and adopting

Complexity: high

#### Part A: `#help` and its assistant

**Files:**
- Create: `src/swarm_cafe/projects/help.py`, `src/swarm_cafe/runner/roles/assistant.py`, `src/swarm_cafe/runner/texts/assistant.md`, `tests/projects/test_help.py`
- Modify: `src/swarm_cafe/chat/chat.py`, `chat/team.py`, `chat/waking.py`, `chat/search.py`, `runner/swarm.py`, `runner/crew.py`, `tests/support/scripted_agent.py`

**Interfaces, produced:** `Help(store, clock).chat: Chat`, with a team of only the assistant. Its commands: `projects`, `add`, `adopt`, `accounts`, `docs <words>`, and `reply`. `looks_like_a_secret(text: str) -> bool`.

- [x] **Step A1: Write the failing tests** in `test_help.py`: `test_every_message_is_answered`, `test_without_an_account_code_answers` (what is missing, and `swarmcafe login claude`), `test_a_token_is_never_passed_on`
  (neither to the model nor into a record; the answer says to replace it and where to sign in), `test_it_adds_a_project`, `test_it_cannot_archive_delete_or_change_settings`, `test_it_sees_no_code_and_no_chat_of_a_project`,
  `test_employees_do_not_find_help` (search, reading and a tag of an employee in `#help` bring nobody in), `test_you_find_everything`.
- [x] **Step A2:** `pytest tests/projects/test_help.py`. Expected: FAIL.
- [x] **Step A3: Implement.** The assistant's container has the docs of swarm.cafe, read-only, and nothing of a project. It uses the image with today's default tools.
- [x] **Step A4:** `pytest tests/projects tests/chat`. Expected: PASS. Commit with `docs/architecture/chat.md` and `agents.md`.

#### Part B: Adding and importing a project

**Files:**
- Create: `src/swarm_cafe/projects/importing.py`, `src/swarm_cafe/runner/roles/importer.py`, `src/swarm_cafe/runner/texts/import.md`, `tests/projects/test_importing.py`, `tests/e2e/test_import.py`
- Modify: `src/swarm_cafe/projects/projects.py`, `runner/roles/__init__.py`, `runner/roles/dev_lead.py`, `runner/request.py`, `tests/support/scripted_agent.py`

**Interfaces, produced:**

```python
def names_for(asked: Sequence[Asked], taken: Collection[str]) -> tuple[str, ...]: ...   # the last part of the address; `api-2` for a second one
@dataclass(frozen=True)
class Imported: check: str; verify: str; support: Mapping[str, str]; tools: Tools; silence: Mapping[str, timedelta]; requirements: str; missing: tuple[str, ...]
type ImportEnd = Ready | FailingTests | NeedsYourMachine | GaveUp    # each with the text for #help
class Import:  # one for each project that is importing, driven by Projects.tick
    def go_on(self) -> ImportEnd | None: ...
```

- [x] **Step B1: Write the failing tests** with a scripted import agent: `test_ready_after_both_pass` (you're told what each runs and how long it took), `test_five_corrections_and_no_more`, `test_nothing_in_the_repositories_changed`,
  `test_a_gate_that_writes_into_the_repository_is_sent_back`, `test_tests_that_fail_on_main` (one epic with one story that names them, Ready at once, nothing else starts),
  `test_a_missing_tool_on_your_machine`, `test_without_any_tests`, `test_your_answer_starts_it_again`, `test_killed_in_the_middle`, `test_only_missing_requirements_are_asked` (once, in `#general`, and the project doesn't wait),
  `test_requirements_are_learned_from_a_refused_merge`, `test_an_adopted_repository_is_used_as_it_is`, `test_a_repository_is_added_later` (the project works on until it's done),
  `test_two_repositories_with_the_same_name`.
- [x] **Step B2:** `pytest tests/projects/test_importing.py`. Expected: FAIL.
- [x] **Step B3: Implement.** The check for Git LFS moves out of `adding.try_out` into the import's first fetch, which ends only when nothing has come for 30 seconds:
  a large repository on a server without partial fetches would run into the limit otherwise. A repository that is refused there leaves nothing behind either. All Git commands of one
  check in `adding.py` share one deadline. Tests: `test_a_large_repository_without_partial_fetch`, `test_nothing_outlives_the_limit`. The text for the agent says what `check` and `verify` are for, that no test may be left out, loosened or skipped, where requirements are found, and that each names its source.
- [x] **Step B4:** Write `tests/e2e/test_import.py` for five small repositories: Node, Python, Rust with a release workflow, one without tests, one with failing tests. It's run only when the owner asks. `pytest tests/projects`.
  Expected: PASS. Commit with `docs/architecture/agents.md`.

#### Part C: Adopting a repository

**Files:**
- Create: `src/swarm_cafe/projects/adopting.py`, `tests/projects/test_adopting.py`
- Modify: `src/swarm_cafe/runner/roles/product_manager.py`, `repo/epics.py`, `runner/gates.py`, `core/handin.py`

**Interfaces, produced:** `is_adopted(central: Central, commit: str) -> bool` (it has a `swarm.yaml`), and `adopting_epic(project: str, repository: str) -> WriteEpic` with the fixed text of section 9 and your yes saved with it.

- [x] **Step C1: Write the failing tests:** `test_ready_at_once_because_you_asked`, `test_it_is_tested_with_its_own_gates`, `test_one_adopted_and_one_imported` (both gates run, and only the adopted one gets `Swarm-…` lines and protected files),
  `test_the_part_in_gates_goes_with_a_second_task`, `test_an_epic_under_way_keeps_its_gates`, `test_swarm_yaml_taken_out_again` (the import runs again), `test_a_coder_may_change_swarm_yaml_under_review`.
- [x] **Step C2:** `pytest tests/projects/test_adopting.py`. Expected: FAIL.
- [x] **Step C3: Implement.** Today's default image has no `just`, which the gates of an adopted repository need. The tools of a project with an adopted repository have to have it. Test: `test_the_image_of_an_adopted_repository_has_just`.
- [x] **Step C4:** `pytest tests/projects tests/runner`. Expected: PASS. Commit with `docs/architecture/repository.md` 5.

### Task 9: A used-up account halts its agents

Complexity: high

**First, a proof** in `.cache/spike/other-container/`, never committed:

- [x] **Proof: A session in another container.** With the swarm's own image (`runner/image.py`) and Sonnet with low effort: start a session in one container, end its
  run in the middle of the second of three commands, copy the session's files out, empty the home, and continue it with `session/resume` in a second
  container of the same image. It has to know what it was told, repeat nothing that is finished, and run the interrupted command again.
  Write down which files have to be kept, and at which path they have to be again. Part of this task uses exactly those. Stop only what this started, and add the result to the spec in two or three sentences. If it fails, this task has failed, with what was seen.

**Files:**
- Create: `src/swarm_cafe/projects/accounts.py`, `src/swarm_cafe/runner/halting.py`, `tests/projects/test_accounts.py`, `tests/docker/test_halting.py`
- Modify: `src/swarm_cafe/runner/agent.py`, `ask_model.py`, `crew.py`, `swarm.py`, `inside/agent.py`, `providers/claude.py`, `core/runs.py`, `scheduler/plan.py`, `tests/support/acpx.py`, `tests/support/scripted_agent.py`

**Interfaces, produced:**

```python
class Accounts:                                    # shared by all projects
    def refused(self, provider: str, trouble: Trouble) -> None: ...   # halts everybody who works with it
    def usable(self, provider: str) -> bool: ...
    def look(self, now: datetime) -> None: ...     # the limit has reset, another sign-in, or a small request every 15 minutes
HALTED = Ending("interrupted", "its account is used up", "halted")    # no failed try, and no result
def keep_session(container: Container, there: Path) -> None: ...       # the files that the proof found, before the home is emptied
def put_back(container: Container, there: Path) -> None: ...
```

- [x] **Step 1: Write the failing tests:** `test_all_agents_of_the_account_halt_in_all_projects`, `test_no_try_is_used_up`, `test_the_pause_does_not_count_as_time`, `test_a_halted_coder_takes_no_place_but_keeps_its_worktree`,
  `test_a_gate_goes_on`, `test_one_message_in_help_for_all`, `test_it_goes_on_after_the_reset`, `_after_another_sign_in`, `_after_loading_up`, `test_a_refused_sign_in_needs_a_new_one`,
  `test_halted_ones_come_first`, `test_it_is_told_about_the_pause`, `test_it_survives_a_restart`, `test_a_session_that_is_lost_starts_over`, `test_cancelled_meanwhile`, `test_a_question_to_a_model_is_asked_again`.
  `tests/docker/test_halting.py`: a scripted session continues in another container.
- [x] **Step 2:** `pytest tests/projects/test_accounts.py`. Expected: FAIL.
- [x] **Step 3: Implement.** What `_say_what_waits` and `_tell_what_waits` do in each project goes to `Accounts`.
- [x] **Step 4:** `pytest tests/projects tests/runner tests/docker/test_halting.py`. Expected: PASS. Commit with `docs/architecture/agents.md` and `scheduling.md`.

**Left by Task 7, to be done here:**

- `projects/archive.py`, `projects/projects.py` and `Swarm.halt`: archiving ends runs as interrupted, and their work starts over from the worktree. Section 14 wants them halted as in section 12, so that their sessions
  continue after unarchiving. Test: `test_an_unarchived_project_continues_its_sessions`.
- `projects/projects.py`, `_halt`: when `halt()` returns False, `Turns` isn't told, so the project keeps its last `busy` and `waits` until the closing thread ends, and the others may start no coder meanwhile. Call
  `self._turns.looked(name, busy=0, waits=False, took=False)` before that thread starts, and test it.
- `repo/settings_repository.py`: `git clean -ffdx` doesn't make read-only folders writable first, as `home.remove_folder` does, so one such folder makes every deletion of the project fail. Test it.
- A damaged `sign-ins.json` is told once for each project. It has to be told once for all.

**Left by Task 8, to be done here:**

- A refused account is only kept in memory, and after a refused sign-in a running project tries its provider again only after a restart. `swarm accounts` has to show used-up and refused ones, saved.
- The import agent and the assistant halt too, as every other agent.

### Task 10: The commands, the whole path and the last pages

Complexity: high

**Files:**
- Create: `src/swarm_cafe/projects/commands.py`, `tests/cli/test_projects.py`, `tests/docker/test_two_projects.py`
- Modify: `src/swarm_cafe/cli.py`, `checks/try_task.py`, `checks/untested.toml`, `tests/github/`, `tests/crash/`, `tests/e2e/test_a_small_epic.py`, `docs/architecture/testing.md`, `docs/implementation/build-order.md`, `tasks/step-5-website.md`,
  `tasks/step-7-engineering-manager.md`, `docs/architecture/data.md` (what still names `config.yaml`)

- [x] **Step 1: Write the failing tests** in `tests/cli/test_projects.py`, for every line of section 15 while `serve` runs and while it doesn't, and: `test_serve_without_a_project`, `test_serve_without_an_account`, `test_serve_without_docker_is_refused`,
  `test_check_goes_through_all_projects`, `test_check_without_a_project_is_no_failure`, `test_login_works_while_it_runs`, `test_logout`, `test_chat_without_a_project_is_help`.
- [x] **Step 2: The whole path** in `tests/docker/test_two_projects.py`: a swarm starts empty, two projects are added while it runs, one with two repositories, and a scripted epic is merged in each. Then every line of section 17
  that no test names yet gets one here.
- [x] **Step 3:** `pytest tests/cli tests/docker/test_two_projects.py`. Expected: FAIL.
- [x] **Step 4: Implement.** The commands reach a running swarm by letters, as `swarmcafe chat` does. Each calls one function in `commands.py` that step 5 will use too. `try-task` serves a copy of the given folder with `git daemon`.
- [x] **Step 5: The pages.** What section 18 names and no earlier task has changed. `tests/github/`: an epic over two repositories needs a second one in `swarm-cafe`. Without it, that test is skipped with the reason.
- [x] **Step 6:** `pytest tests/cli tests/docker tests/crash tests/checks`. Expected: PASS. Commit.

**Left by Task 7, to be done here:**

- `Projects.list()` also returns archived projects. The command that lists them hides them unless asked, as section 14 says.
- `chat` and `tickets` say that they can't choose a project yet. That goes with `--project`.
- `check` took 7 minutes on a busy machine, and 5 are the limit. Look at the slowest tests that this branch adds (`--durations`), and make those faster that wait or kill more often than they need to, without testing less.

**Left by Task 8, to be done here:**

- The command for `#help` has to call `leave` of `projects/help.py`, not `letters.put`, so that no file ever holds a secret.
- `runner/texts/import.md` and the text of the adopting epic (`projects/adopting.py`) have to say that the tools install `just` themselves when the base image's distribution has no package for it, such as Debian bookworm.
- When the same repository is refused a second time for a project that is there, with the same text, `#help` probably doesn't say it again, because the message's key is the same. Try it and fix it.
- `test_you_turn_it_down_after_you_have_seen_the_text` in `tests/runner/test_colleagues.py` seems to have failed once on a busy machine. Run it often under load, and fix the cause when it fails.

**Left by Task 9, to be done here:**

- `projects/accounts.py`: with a project on GitHub, a damaged `sign-ins.json` gives two messages in `#help`, since `connectors/github_token.py` turns it into a refused sign-in, which `projects/outages.py` tells too. Leave that
  outage out while the file is damaged, and test it with a GitHub project.
- `runner/swarm.py`, `_give_up`: when the `state.json` of a halted session can't be read, it assumes that the session had the epic's worktree, and can clean that of another halted agent. Skip it when another halted
  session has that worktree. A readable `state.json` without `used` has to count as lost too (`Alone._work_in`). Test both.
