# swarm.cafe round two (product pipeline) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** With `project:` set, a namespace runs a product team (PM, architect, dev lead, coder) on a swarm-internal
git server that enforces per-employee write globs and a design sign-off gate, records sign-offs and MRs, runs the
review loop, and pushes each approved MR as a squashed branch to the project's real `origin`.

**Architecture:** A new stdlib-only package `swarmcafe.git` (globs, push check, sign-off/MR store, an HTTP server that
fronts `git http-backend` plus a JSON API, the pre/post-receive hooks, a client) runs in its own `git` compose
service. Agents clone from it into `/scratch/project` and use a new `repo` CLI next to `board`. Host side, `serve`
seeds and mirrors the swarm's `main` from the project's `origin/main` and an `Exporter` thread pushes approved MRs out
with the host's own git. Channels come from `chat.yaml`. Without `project:`, everything behaves as round one.

**Tech Stack:** Python ≥ 3.12, uv, PyYAML (host only), stdlib `http.server`/`sqlite3`/`subprocess`, `git` (≥ 2.39,
`git http-backend`, `git patch-id --stable`), Docker Compose, Claude Code 2.1.332, Node.js 24 LTS in the agent image,
the superpowers plugin, pytest.

**Spec:** `docs/superpowers/specs/2026-12-23-product-pipeline-design.md` (read it first). Round one's spec and plan
(`docs/superpowers/specs/2026-12-22-swarm-runtime-design.md`, `docs/superpowers/plans/2026-12-22-swarm-runtime-plan.md`)
describe everything this extends.

## Global Constraints

- `swarmcafe.board`, `swarmcafe.agent` and `swarmcafe.git` import the stdlib only (and each other); `tests/test_stdlib_only.py` covers all three.
- A config without `project:` is a round-one swarm: no `git` service, no clone, no presets required; every round-one test keeps passing unchanged in behaviour.
- The board stays a chat: no sign-off, MR or git state in `swarmcafe.board`. The git server talks to the board only as member `swarmcafe` through `BoardClient`.
- Everything published binds `127.0.0.1` only; no host path is mounted into any container; the real remote's credentials never enter a container.
- Only member `swarmcafe` may update `refs/heads/main` of the swarm repo. Agents push branches only, named `[a-z0-9][a-z0-9-]*`.
- Globs: gitignore-style `**`, `*`, `?`, anchored at the repo root, matched against repo-relative POSIX paths.
- Presets: `pm`, `architect`, `dev-lead`, `coder`. `review_rounds` default 10. `main` mirror interval 300 s.
- Refusal texts (exact): `refused: <path> is written by @a, @b; ask them` (or `refused: nobody may write <path>`); `refused: <branch> is not signed off by @pm, @architect yet (<path>)`; `refused: <sha7> is a merge commit; rebase onto main instead`; `refused: only swarmcafe updates main`; `refused: branch names match [a-z0-9][a-z0-9-]*`.
- Exported commits: author and committer `swarm.cafe <swarm.cafe@localhost>`; names `<branch>`, `<branch>-2`, `-3`, …
- The project's working tree is never touched (only `git fetch`, `git branch <name> <sha>`, `git push origin <name>` on the host repo).
- Exit codes as round one: 0 ok, 1 error, 2 usage, 4 refused.
- No cheap/fast models; `--dangerously-skip-permissions` only in containers; nothing writes the host's `~/.claude`.

## Review Focus

1. **Tokens rotate on every boot.** An agent's existing `/scratch/project` clone must get the new token header before each launch, or every fetch/push after a restart fails with 401. Test in Task 7.
2. **Large pushes.** git sends gzip-encoded request bodies for big packs; the server must pass `Content-Encoding` through to `git http-backend` and stream the body. Test in Task 5 (a 2 MB file).
3. **Two writers on the git store.** The server process and the hook processes open the same SQLite file at once; WAL plus `busy_timeout` 5000 ms, and no lost update. Test in Task 4.
4. **The export name is taken locally but not on origin** (or the owner has the branch checked out): pick the next free name, never move or reset an existing branch. Test in Task 8.
5. **A branch name agents can't use** (`feature/x`, `Calc`, `main2/..`): refused at push with the branch-name text, so no MR or notice is ever keyed by a bad name. Test in Task 3.

---

### Task 1: Config — project, access globs, presets, the team starter

**Files:**
- Modify: `src/swarmcafe/config.py`
- Create: `src/swarmcafe/project.py` (host-side project validation now; mirror/export in Tasks 6 and 8)
- Modify: `src/swarmcafe/cli.py` (`_check` also validates the project)
- Modify: `tests/fakes.py` (add `ROUND_ONE`: today's `STARTER` text verbatim), every test that uses `config.STARTER` as a one-employee config switches to `fakes.ROUND_ONE` (`tests/test_config.py`, `tests/test_compose.py`, `tests/test_readme.py`, `tests/conftest.py`, others found by `grep -rl STARTER tests`)
- Test: `tests/test_config.py`, `tests/test_project.py`

**Interfaces:**
- Produces:
  - `config.PRESETS = ("pm", "architect", "dev-lead", "coder")`
  - `@dataclass(frozen=True) class Access: read: tuple[str, ...] = ("**",); write: tuple[str, ...] = (); read_exclude: tuple[str, ...] = (); write_exclude: tuple[str, ...] = ()`
  - `Employee` gains `preset: str | None = None`, `access: Access = Access()`, `signs_off: bool = False`, `reviews: bool = False` (after the existing fields). `role` may be `""` when `preset` is set.
  - `Config` gains `project: Path | None = None`, `review_rounds: int = 10`; property `pipeline -> bool` (`project is not None`).
  - `config.roster(cfg: Config) -> list[dict]`: per employee `{"name", "preset", "role", "read", "write", "read_exclude", "write_exclude", "signs_off", "reviews"}` with lists for the globs.
  - `project.validate(path: Path, *, run=subprocess.run) -> None`, raises `Refused`.

- [ ] **Step 1: Write the failing tests** in `tests/test_config.py`:
  - `test_team_starter_parses`: `config.parse(config.STARTER, "x")` gives employees `pm, architect, dev-lead, coder` with presets equal to their names; `pm.access.write == ("product/**",)`, `architect.access.write == ("architecture/**",)`, `dev-lead.access.write == ("docs/plans/**",)`, coder `write == ("**",)` and `write_exclude == ("product/**", "architecture/**", "docs/plans/**")`; `signs_off` true for pm and architect only; `reviews` true for pm, architect, dev-lead; `cfg.project is None`, `cfg.pipeline is False`, `cfg.review_rounds == 10`.
  - `test_access_defaults`: an employee without glob keys gets `Access()`.
  - `test_glob_lists_must_be_strings`: `write: product/**` (a string, not a list) and `write: [1]` are refused with `"write must be a list of glob strings"`.
  - `test_unknown_preset`: `preset: tester` refused naming the four presets.
  - `test_role_optional_with_preset` / `test_role_required_without_preset`.
  - `test_pipeline_needs_all_presets`: with `project: /tmp/x`, a config lacking a `coder` preset is refused with `"needs an employee with preset 'coder'"`; lacking any `signs_off` → `"needs at least one employee with signs_off: true"`; same for `reviews`.
  - `test_review_rounds`: `review_rounds: 0` and `"x"` refused (`"review_rounds must be a whole number of at least 1"`).
  - `test_roster`: `config.roster(cfg)[0] == {"name": "pm", "preset": "pm", "role": …, "read": ["**"], "write": ["product/**"], "read_exclude": [], "write_exclude": [], "signs_off": True, "reviews": True}`.
  - In `tests/test_project.py`, against real git in `tmp_path`: `test_validate_ok` (a repo with a commit on `main`, an `origin` bare repo, `git fetch origin`); `test_not_a_repo`, `test_no_origin`, `test_no_origin_main` each raise `Refused` whose message names the path and the fix (`git remote add origin …`, `git fetch origin`).

- [ ] **Step 2: Run** `uv run pytest tests/test_config.py tests/test_project.py -q` — Expected: FAIL.

- [ ] **Step 3: Implement.** In `config.py`: parse `project` (string → `Path(...).expanduser()`), `review_rounds`, and per employee `preset`, `read`, `write`, `read_exclude`, `write_exclude`, `signs_off`, `reviews` (booleans checked like `enabled`). The pipeline checks run in `parse` only when `project` is set (filesystem checks stay in `project.validate`). Replace `STARTER` with the four-employee team (all `agent: claude`; pm and architect `tier: max`, dev-lead `tier: max`, coder `tier: medium`), a commented `# project: /path/to/your/repo   # set it to turn on the product pipeline` line and `# review_rounds: 10`, comments explaining each new key. `project.validate`: `git -C <p> rev-parse --is-inside-work-tree`, `git -C <p> remote get-url origin`, `git -C <p> rev-parse --verify --quiet refs/remotes/origin/main`. `cli._check` calls `project.validate(cfg.project)` when `cfg.pipeline`.

- [ ] **Step 4: Move round-one tests to `fakes.ROUND_ONE`** and run `uv run pytest -q` — Expected: all PASS.

- [ ] **Step 5: Commit** — `git commit -m "config: project, access globs, presets, the team starter"`

---

### Task 2: Channels from `chat.yaml`

**Files:**
- Create: `src/swarmcafe/chat.py`
- Modify: `src/swarmcafe/paths.py` (`Namespace.chat_file` → `config_dir / "chat.yaml"`)
- Modify: `src/swarmcafe/board/store.py` (`Store(path, members, topics=DEFAULT_TOPICS)`), `src/swarmcafe/board/server.py` (`main()` reads `BOARD_TOPICS`)
- Modify: `src/swarmcafe/compose.py` (board env `BOARD_TOPICS`), `src/swarmcafe/cli.py` (`check` loads chat), `src/swarmcafe/serve.py` (boot loads chat), `src/swarmcafe/plugins/claude_code/prompt.md` (thread rule)
- Test: `tests/test_chat.py`, `tests/test_board_store.py`, `tests/test_compose.py`

**Interfaces:**
- Produces: `chat.STARTER: str`; `chat.load(ns: Namespace) -> list[tuple[str, str]]` (writes the starter when the file is missing; refuses on bad YAML, a channel name not matching `[a-z][a-z0-9-]*`, duplicates, or a list lacking `general` or `instructions`); `compose.render(..., channels: list[tuple[str, str]])` (new keyword, required); board env `BOARD_TOPICS` = JSON list of `[name, summary]`.

- [ ] **Step 1: Write the failing tests:**
  - `test_chat.py`: `test_starter_written_and_loaded` (missing file → starter written, returns `[("general", …), ("instructions", …), ("product", …), ("reviews", …)]`); `test_needs_general_and_instructions`; `test_bad_name`; `test_duplicate`; `test_bad_yaml` (message names `chat.yaml` and the line).
  - `test_board_store.py`: `test_configured_topics_only`: `Store(db, ["ada"], [("general","g"),("instructions","i"),("product","p")]).topics()` lists those three in order; a store reopened with `[("general","g"),("instructions","i")]` lists two and `post("human","product","x")` raises `NotFound`, while old `product` posts stay in the DB; `test_summary_updated` on reopen.
  - `test_compose.py`: `test_board_topics_env`: `json.loads(doc["services"]["board"]["environment"]["BOARD_TOPICS"]) == [["general", …], …]`.

- [ ] **Step 2: Run** `uv run pytest tests/test_chat.py tests/test_board_store.py tests/test_compose.py -q` — Expected: FAIL.

- [ ] **Step 3: Implement.** Store: add column `active INTEGER NOT NULL DEFAULT 1` to `topics` (an `ALTER TABLE` guarded by `PRAGMA table_info` for old DBs); at open, mark all inactive, then upsert the given topics active with their order (`position` column); `topics()` and `post()` see active topics only. `server.main()`: `topics = json.loads(os.environ.get("BOARD_TOPICS") or "null") or st.DEFAULT_TOPICS`. Add to `prompt.md` under "How to behave": "When someone @mentions you, answer in the thread of that message: `board reply <its id>` for a top-level post, `board reply <its parent id>` for a reply. Start a new top-level post only for something new."

- [ ] **Step 4: Run** `uv run pytest -q` — Expected: PASS.

- [ ] **Step 5: Commit** — `git commit -m "chat.yaml: the board's channels"`

---

### Task 3: Globs and the push check

**Files:**
- Create: `src/swarmcafe/git/__init__.py`, `src/swarmcafe/git/globs.py`, `src/swarmcafe/git/check.py`
- Modify: `tests/test_stdlib_only.py` (dirs `board`, `agent`, `git`; `ALLOWED` adds `swarmcafe.git`)
- Test: `tests/test_globs.py`, `tests/test_push_check.py` (real `git` in `tmp_path`; a helper builds a bare repo plus a work clone and returns `Update`s from `git rev-parse`)

**Interfaces:**
- Produces:
  - `globs.match(path: str, pattern: str) -> bool`; `globs.allowed(path: str, include: Sequence[str], exclude: Sequence[str]) -> bool`; `globs.writers(path: str, roster: list[dict]) -> list[str]` (names whose `write`/`write_exclude` allow it, roster order).
  - `check.ZERO = "0" * 40`; `@dataclass(frozen=True) class Update: old: str; new: str; ref: str`; `check.SWARMCAFE = "swarmcafe"`; `check.BRANCH = re.compile(r"[a-z0-9][a-z0-9-]*")`
  - `check.refusals(repo: Path, pusher: str, updates: list[Update], roster: list[dict], signed_off: Callable[[str], set[str]]) -> list[str]` — empty means accept.
  - `check.patch_ids(repo: Path, rev_range: list[str]) -> list[str]` (in commit order; used by Tasks 4–5).

- [ ] **Step 1: Write the failing tests.**
  - `test_globs.py` (parametrized): `("product/a.md", "product/**") → True`; `("product", "product/**") → False`; `("a/b/c.ts", "**/*.ts") → True`; `("c.ts", "**/*.ts") → True`; `("src/c.ts", "*.ts") → False` (anchored); `("src/x.ts", "src/?.ts") → True`; `("src/xy.ts", "src/?.ts") → False`; `("x", "**") → True`; `allowed("product/a", ["**"], ["product/**"]) → False`; `writers("product/a.md", roster_of_starter) == ["pm"]`.
  - `test_push_check.py`, with the starter roster and `signed_off` from a dict:
    - `test_pm_writes_product` → `[]`.
    - `test_coder_product_refused` → `["refused: product/calc.md is written by @pm; ask them"]`.
    - `test_delete_counts` (coder deletes `product/x.md` on a signed branch) → refused; `test_rename_counts_both_ends` (coder renames `product/a.md` to `src/a.md`) → refused for `product/a.md`.
    - `test_gate_before_signoff`: coder adds `src/calc.ts` on unsigned `calc` → `["refused: calc is not signed off by @pm, @architect yet (src/calc.ts)"]`; with only pm signed → names `@architect` only; signed by both → `[]`.
    - `test_gate_allows_design_paths`: architect adds `architecture/a.md` on unsigned `calc` → `[]`.
    - `test_rebase_of_pm_commit_is_exempt`: branch `calc` holds the PM's `product/` commit; `main` moves; the coder rebases `calc` onto `main` and force-pushes (`old` = old tip) → `[]`.
    - `test_merge_commit_refused` → `["refused: <sha7> is a merge commit; rebase onto main instead"]`.
    - `test_main_only_swarmcafe`: coder updating `refs/heads/main` → `["refused: only swarmcafe updates main"]`; pusher `swarmcafe` → `[]`.
    - `test_branch_name` (Review Focus 5): `refs/heads/feature/x`, `refs/heads/Calc`, `refs/tags/v1` → `["refused: branch names match [a-z0-9][a-z0-9-]*"]`.
    - `test_branch_deletion_allowed` (`new == ZERO`) → `[]`.
    - `test_unknown_pusher` → `["refused: <name> is not on the team"]`.

- [ ] **Step 2: Run** `uv run pytest tests/test_globs.py tests/test_push_check.py tests/test_stdlib_only.py -q` — Expected: FAIL.

- [ ] **Step 3: Implement.** `globs.match`: translate to a regex once per pattern (`**/` → `(?:.*/)?`, `**` → `.*`, `*` → `[^/]*`, `?` → `[^/]`, everything else escaped), `fullmatch`. `check.refusals`, per update:
  1. ref must be `refs/heads/<BRANCH>`; `main` only for `swarmcafe` (who skips every other rule).
  2. deletion → accept.
  3. new commits: `git rev-list --reverse <new> --not --all` (in pre-receive the refs are not yet updated, so `--all` is what the repo already had).
  4. exempt patch-ids: `patch_ids(repo, ["--all", "--not", "refs/heads/main"])` (any commit already accepted on any branch; spreading an accepted change elsewhere grants nothing new).
  5. per new commit not exempt: more than one parent → merge refusal; files = `git diff-tree --root --no-commit-id --name-only -r --no-renames <c>`; each file must pass `globs.allowed` for the pusher, else the writers refusal; if the branch lacks a sign-off from some `signs_off` member, each file must be writable by some `signs_off` member, else the gate refusal (missing signers in roster order).
  `patch_ids`: `git rev-list <range>` then `git diff-tree -p <c> | git patch-id --stable` per commit (root commits with `--root`). One refusal line per offending file (deduplicated), in commit order.

- [ ] **Step 4: Run** the tests — Expected: PASS.

- [ ] **Step 5: Commit** — `git commit -m "git: globs and the push check"`

---

### Task 4: The sign-off and MR store

**Files:**
- Create: `src/swarmcafe/git/store.py`
- Test: `tests/test_git_store.py`

**Interfaces:**
- Produces `class Store(path: str, signers: list[str], reviewers: list[str], rounds: int)`, exceptions `NotFound`, `Forbidden`, `Invalid` (same names as the board's, own classes), and:
  - `sign(branch: str, member: str, tip: str) -> None` (`Forbidden` unless `member in signers`); `signed(branch: str) -> set[str]`
  - `open_mr(branch: str, author: str, summary: str, tip: str, patch_ids: list[str]) -> dict` (`Invalid` if the branch has an MR in state `open`, `approved` or `stuck`)
  - `set_thread(branch: str, thread_id: int) -> None`
  - `mr(branch: str) -> dict | None`: the branch's latest MR `{"branch", "author", "summary", "state", "round", "tip", "thread_id", "pushed_as", "verdicts": {member: {"verdict", "text", "tip", "round"}}}`
  - `mrs(state: str | None = None) -> list[dict]`
  - `review(branch, member, verdict, text, tip, on_main: bool) -> tuple[dict, list[str]]` (`verdict in ("approve", "changes")`; `Forbidden` unless reviewer; `Invalid` unless state `open`/`approved`, or if `tip != mr tip`)
  - `pushed(branch, tip, patch_ids, on_main: bool) -> tuple[dict | None, list[str]]` (no MR: `(None, [])`)
  - `main_moved(on_main: Callable[[str], bool]) -> list[tuple[dict, list[str]]]` (callback gets the MR tip)
  - `deleted(branch) -> None` (clears sign-offs; an MR in `open`/`approved`/`stuck` becomes `closed`)
  - `mark_pushed(branch, name) -> dict` (`Invalid` unless `approved`; sets `pushed`, `pushed_as`; clears sign-offs)
  - The `list[str]` returned are **events**, in order, from: `"round"`, `"rebased"`, `"approved"`, `"stuck"`, `"reopened"`, `"on-hold"` (approved → open because `main` moved).

- [ ] **Step 1: Write the failing tests:**
  - `test_sign_and_signed`, `test_sign_forbidden_for_coder`.
  - `test_open_mr_round_one` (state `open`, round 1, tip); `test_one_open_mr_per_branch`; `test_new_mr_after_pushed_or_closed`.
  - `test_all_approve_on_main_approves`: three reviewers approve on the tip with `on_main=True` → last call returns event `"approved"`; with `on_main=False` stays `open`.
  - `test_verdict_on_old_tip_invalid`.
  - `test_push_new_patch_ids_is_new_round`: event `"round"`, round 2, an approve from round 1 no longer counts (needs a new approve on the new tip).
  - `test_pure_rebase_keeps_verdicts`: same patch-ids, new tip → event `"rebased"`, verdicts' `tip` updated, round unchanged; if all had approved and `on_main=True` → also `"approved"`.
  - `test_stuck_after_rounds`: `rounds=2`; round 2 ends with every reviewer's verdict in, one `changes` → event `"stuck"`; a further `pushed` with new patch-ids → `["reopened", "round"]`, round 3.
  - `test_main_moved_puts_approved_on_hold`: approved MR, `on_main` → False → `[(mr, ["on-hold"])]`, state `open`.
  - `test_deleted_clears`, `test_mark_pushed_clears_signoffs`.
  - `test_two_writers` (Review Focus 3): two `Store` objects on one file, 200 interleaved `sign` calls from two threads, all 200 present, no `database is locked`.

- [ ] **Step 2: Run** `uv run pytest tests/test_git_store.py -q` — Expected: FAIL.

- [ ] **Step 3: Implement** on SQLite (WAL, `PRAGMA busy_timeout=5000`, `isolation_level=None`, explicit `BEGIN IMMEDIATE` per write method). Tables: `signoffs(branch, member, tip, at)`, `mrs(id, branch, author, summary, state, round, tip, patch_ids, thread_id, pushed_as, opened_at)`, `verdicts(mr_id, member, verdict, text, tip, round)` (one row per member, replaced). "Every reviewer approved" = every reviewer has a verdict with `verdict == "approve"` and `tip == mr.tip`. "Round ended" = every reviewer has a verdict with `round == mr.round`.

- [ ] **Step 4: Run** the tests — Expected: PASS.

- [ ] **Step 5: Commit** — `git commit -m "git: sign-off and MR store"`

---

### Task 5: The git server — smart HTTP, hooks, JSON API, notices, client

**Files:**
- Create: `src/swarmcafe/git/server.py`, `src/swarmcafe/git/hook.py`, `src/swarmcafe/git/notices.py`, `src/swarmcafe/git/client.py`, `src/swarmcafe/git/image/Dockerfile`
- Test: `tests/test_git_server.py` (in-process server on `127.0.0.1:0`, real `git` over HTTP, a fake board recording posts), `tests/test_git_client.py`

**Interfaces:**
- Consumes: Task 3 `check.refusals`, `check.patch_ids`, `Update`; Task 4 `Store`; `swarmcafe.board.client.BoardClient`.
- Produces:
  - Environment of the server: `GIT_TOKENS` (JSON `{token: member}`), `GIT_ROSTER` (JSON, `config.roster` output), `GIT_DATA` (`/data`), `REVIEW_ROUNDS`, `BOARD_URL`, `BOARD_TOKEN` (member `swarmcafe`), `PORT`.
  - `server.make_server(data: Path, tokens: dict[str, str], roster: list[dict], rounds: int, board: BoardClient, host: str, port: int) -> ThreadingHTTPServer`; `server.main()`.
  - Repo at `<data>/project.git`, created at start if missing (`git init --bare -b main`, `http.receivepack true`, hooks `pre-receive` and `post-receive` as two-line sh scripts running `python3 -m swarmcafe.git.hook pre-receive|post-receive`).
  - Routes (all but `/health` need `Authorization: Bearer <git token>`; JSON errors `{"error": …}` with 400/401/403/404 as the board):
    - `GET /health`; `/project.git/...` → `git http-backend`
    - `GET /roster` → roster list
    - `POST /signoffs {"branch"}` → `{"branch", "member", "tip"}` (404 if no such branch)
    - `GET /mrs?state=<s>` → list; `GET /mrs/<branch>` → MR or 404
    - `POST /mrs {"branch", "summary"}` → MR (201)
    - `POST /mrs/<branch>/verdicts {"verdict", "text"}` → MR
    - `PUT /mrs/<branch>/pushed {"name"}` → MR (403 unless `swarmcafe`)
  - `notices.Notices(board: BoardClient, store: Store, roster: list[dict])` with `signed(branch, member, tip)`, `opened(mr)` (creates the `#reviews` post, then `store.set_thread`), `verdict(mr, member, verdict, text)`, `events(mr, events)`, `pushed_out(mr)`. Board failures are logged to stderr and never fail the request or the push.
  - Notice texts (exact; `<tip7>` = first 7 hex; reviewers as `@a @b @c` in roster order):
    - `#general`: `<member> signed off <branch> at <tip7>`
    - MR post in `#reviews`: `MR <branch> by @<author>: <summary>\nReviewers: <reviewers>. Review with: repo mr review <branch> approve|changes "<comments citing path:start-end>"`
    - in the MR thread: `<member>: <verdict> at <tip7>\n<text>`; `round <n>: <tip7> <reviewers>`; `rebased onto main, verdicts kept: <tip7>`; `approved at <tip7>; swarm.cafe pushes it out`; `@human stuck after <n> rounds without approval; answer here, and a new push reopens it`; `main moved: @<author> rebase <branch> onto main` (plus ` (approval on hold)` for `on-hold`); `pushed <name> to origin @human`
  - `client.RepoClient(url: str, token: str, timeout: float = 10)` with `roster()`, `signoff(branch)`, `open_mr(branch, summary)`, `mr(branch)`, `mrs(state=None)`, `review(branch, verdict, text)`, `pushed(branch, name)`; errors raise `RepoError(status, message)`.
  - `hook.main(argv)`: `pre-receive` reads `old new ref` lines from stdin, prints each refusal to stderr, exits 1 if any; `post-receive` updates the store and posts notices: a deleted branch → `store.deleted`; an updated `main` → `store.main_moved`; any other branch with an MR → `store.pushed` with `patch_ids(main..new)` and `on_main` = `git merge-base --is-ancestor refs/heads/main <new>`. The pusher is `REMOTE_USER`, which the server sets for the CGI.

- [ ] **Step 1: Write the failing tests** (`tests/test_git_server.py`, cloning with `git -c http.extraHeader="Authorization: Bearer <tok>" clone http://127.0.0.1:<port>/project.git`):
  - `test_health_and_auth` (401 without a token, for git and API).
  - `test_clone_push_fetch` (swarmcafe pushes `main`; pm clones, pushes `calc` with `product/a.md`).
  - `test_refused_push_shows_reason`: the coder's push of `product/a.md` fails and git's stderr contains `refused: product/a.md is written by @pm; ask them`.
  - `test_large_push` (Review Focus 2): a 2 MB random file pushed by the coder on a signed branch succeeds.
  - `test_signoff_and_notice`: `POST /signoffs` by pm → 200, fake board got `#general` text `pm signed off calc at <tip7>`; by coder → 403.
  - `test_mr_flow`: open MR → `#reviews` post with the exact text and `thread_id` set; three approves → thread got `approved at …`; `GET /mrs?state=approved` lists it; `PUT pushed` by coder → 403, by swarmcafe → state `pushed`, thread got `pushed calc to origin @human`.
  - `test_push_during_mr_is_round`: after a `changes` verdict, the coder pushes a new commit → thread got `round 2: <tip7> @pm @architect @dev-lead`.
  - `test_main_moved_notice`: swarmcafe pushes a new `main` under an approved MR → thread got `main moved: @coder rebase calc onto main (approval on hold)`.
  - `test_board_down_does_not_fail_push`: the fake board raises; the push still succeeds.
  - `tests/test_git_client.py`: each `RepoClient` method's method/path/body against a recording HTTP server, and `RepoError` on 403.

- [ ] **Step 2: Run** `uv run pytest tests/test_git_server.py tests/test_git_client.py -q` — Expected: FAIL.

- [ ] **Step 3: Implement.** The CGI call: `subprocess.Popen(["git", "http-backend"], env={**os.environ, "GIT_PROJECT_ROOT": str(data), "GIT_HTTP_EXPORT_ALL": "1", "PATH_INFO": path, "QUERY_STRING": query, "REQUEST_METHOD": m, "CONTENT_TYPE": …, "CONTENT_LENGTH": …, "HTTP_CONTENT_ENCODING": …, "REMOTE_USER": member, "SWARM_GIT_DB": …, "SWARM_ROSTER": …, "REVIEW_ROUNDS": …, "BOARD_URL": …, "BOARD_TOKEN": …}, stdin=PIPE, stdout=PIPE)`; copy the request body to stdin in chunks; parse the CGI header block (`Status:` → response code, default 200), then stream stdout. Send `Connection: close` on git responses. The store DB is `<data>/swarm.sqlite`. The Dockerfile: `FROM python:3.12-slim`, `apt-get install -y --no-install-recommends git`, `COPY pkg/ /opt/swarmcafe/`, `ENV PYTHONPATH=/opt/swarmcafe PYTHONUNBUFFERED=1`, `CMD ["python3", "-m", "swarmcafe.git.server"]`; SIGTERM handled as in the board's `main()`.

- [ ] **Step 4: Run** `uv run pytest -q` — Expected: PASS.

- [ ] **Step 5: Commit** — `git commit -m "git: the swarm's git server, hooks, API and notices"`

---

### Task 6: Wiring — compose, tokens, boot, seeding and mirroring `main`

**Files:**
- Modify: `src/swarmcafe/compose.py`, `src/swarmcafe/serve.py`, `src/swarmcafe/project.py`
- Test: `tests/test_compose.py`, `tests/test_serve.py`, `tests/test_project.py`

**Interfaces:**
- Consumes: Task 1 `Config.pipeline`, `config.roster`; Task 2 `channels`; Task 5 server environment.
- Produces:
  - `compose.stage` also copies `swarmcafe/git` into every context's `pkg/` and, when `cfg.pipeline`, stages context `git` from `swarmcafe/git/image/` (key `"git"` in the returned dict).
  - `compose.render(..., git_tokens: dict[str, str] | None = None)`: when `cfg.pipeline`, service `git` (image `swarmcafe-<ns>-git:latest`, volume `git-data:/data`, ports `["127.0.0.1::8080"]`, the same healthcheck as the board, `depends_on` board healthy, env per Task 5 with `GIT_TOKENS` and the swarmcafe board token as `${…}` secrets and `GIT_ROSTER` through `_dollars`), and agents get `GIT_URL=http://git:8080/project.git`, `GIT_TOKEN=${SWARMCAFE_GIT_TOKEN_<NAME>}` and `depends_on` git healthy too. The board's tokens then include member `swarmcafe`.
  - `project.Project(path: Path, git_url: str, token: str, *, run=subprocess.run)` with `mirror_main() -> str` (`git -C <path> fetch origin main`, then `git -C <path> -c http.extraHeader=… push --force <git_url> refs/remotes/origin/main:refs/heads/main`; returns the sha).
  - `Swarm` gains `self.repo: RepoClient | None`, `self.project: Project | None`, `self.notices_board: BoardClient | None` (as `swarmcafe`); boot order with pipeline: board up → git up → `mirror_main()` → agents up.

- [ ] **Step 1: Write the failing tests:**
  - `test_compose.py`: `test_round_one_has_no_git` (ROUND_ONE: no `git` service, no `GIT_URL`); `test_git_service` (pipeline config: ports, volume, depends_on, no secret value in the document, `GIT_ROSTER` round-trips through JSON after undoing `$$`); `test_agents_get_git_env`; `test_stage_git_context` (`contexts["git"] / "pkg/swarmcafe/git/server.py"` exists; the agent context has `pkg/swarmcafe/git/client.py`).
  - `test_project.py`: `test_mirror_main` (real repos: origin has a new commit on `main`; after `mirror_main()` a stand-in bare "git server" repo's `main` equals it; the work tree's files and `HEAD` unchanged).
  - `test_serve.py` (with `FakeCompose`): `test_pipeline_boot_order` (`up` calls `["board"]`, `["git"]`, then the agents; `mirror_main` called between git and agents via an injected project factory); `test_round_one_boot_unchanged`.

- [ ] **Step 2: Run** the three files — Expected: FAIL.

- [ ] **Step 3: Implement.** In `_boot`, when `cfg.pipeline`: `git_tokens = {n: secrets.token_urlsafe(32) for n in [*employees, "swarmcafe"]}`; add `"swarmcafe"` to the board tokens; after `self.compose.up(["git"])`, build `RepoClient(f"http://127.0.0.1:{port('git', 8080)}", git_tokens["swarmcafe"])` and `Project(cfg.project, f"…/project.git", git_tokens["swarmcafe"])`; `project.validate` runs in `boot()` before the lock, next to `credentials.check`. Shutdown stops agents, then `git` (grace 10 s), then the board. `_remove`'s inventory already reads the compose file, so `git-data` and the git image are covered.

- [ ] **Step 4: Run** `uv run pytest -q` — Expected: PASS.

- [ ] **Step 5: Commit** — `git commit -m "serve: the git service, its tokens, seeding and mirroring main"`

---

### Task 7: Agent side — workspace, `repo` CLI, prompt and presets, image

**Files:**
- Modify: `src/swarmcafe/agent/supervisor.py`, `src/swarmcafe/agent/board_cli.py` (extract `print_unseen(client: BoardClient, me: str) -> None`)
- Create: `src/swarmcafe/agent/repo_cli.py`, `src/swarmcafe/plugins/claude_code/presets/{pm,architect,dev-lead,coder}.md`
- Modify: `src/swarmcafe/plugins/claude_code/__init__.py` (`system_prompt`), `prompt.md`, `image/Dockerfile`, `image/versions.env`; `src/swarmcafe/plugins/__init__.py` (`AgentPlugin.system_prompt` signature); `src/swarmcafe/compose.py` (passes the roster)
- Modify: `tests/agent/scripted_claude.py` (accept `--plugin-dir` in `VALUE_FLAGS`)
- Test: `tests/test_supervisor.py`, `tests/test_repo_cli.py`, `tests/test_plugins.py`

**Interfaces:**
- Consumes: Task 5 `RepoClient`; Task 1 `config.roster`.
- Produces:
  - `Settings` gains `git_url: str | None`, `git_token: str | None` (from `GIT_URL`, `GIT_TOKEN`, optional); `workdir` is `/scratch/project` when `git_url` is set, else `/scratch`.
  - `supervisor.prepare_workspace(s: Settings, *, run=subprocess.run) -> str | None` (None on success, else the error text): clone if `workdir/.git` is missing; then always `git config http.extraHeader "Authorization: Bearer <token>"`, `user.name <name>`, `user.email <name>@swarm.cafe`. `Supervisor.run` calls it before every launch; a failure counts like a crash (backoff, then the `crashed` notice).
  - `launch_args(..., plugin_dir: Path | None = None)` adds `--plugin-dir <dir>` before `--settings` when given; the supervisor passes `/opt/superpowers` when it exists.
  - `repo` command: `repo roster`, `repo signoff <branch>`, `repo mr open <branch> <summary>`, `repo mr review <branch> approve|changes <text>`, `repo mr show <branch>`; prints a one-line result, then `print_unseen`; exit 1 with `repo: <message>` on `RepoError`.
  - `AgentPlugin.system_prompt(employee, colleagues: list[str], namespace: str, roster: list[dict] | None = None) -> str`. With a roster, the prompt adds, after `prompt.md`: a "Your team" section (one line per employee: `@name (preset): role; writes <globs> except <globs>; signs off; reviews`), "Your files" (the agent's own read/write/exclude globs, and that reads outside `read` are guidance), "Git" rules (work in `/scratch/project`; one branch per feature named by the PM; rebase onto `origin/main`, never merge; never push `main`; a `refused:` push means ask the named owner in the feature's thread; `repo` commands), then `presets/<preset>.md`.
  - Image: Node.js `NODE_VERSION` (the newest 24.x at implementation time, written into `versions.env`) from `https://nodejs.org/dist/v$NODE_VERSION/node-v$NODE_VERSION-linux-x64.tar.xz`, checked against that release's `SHASUMS256.txt`, unpacked into `/usr/local`; superpowers at `SUPERPOWERS_REF` (the tag `v7.0.2`, or the commit that release points to; verify it exists) cloned from `https://github.com/obra/superpowers` into `/opt/superpowers` with `.git` removed; `repo` wrapper like `board`.

- [ ] **Step 1: Write the failing tests:**
  - `test_supervisor.py`: `test_workdir_with_git`; `test_prepare_clones_once` (fake `run` records: first call `git clone … /scratch/project`, a second `prepare_workspace` with `.git` present does no clone); `test_prepare_sets_new_token_every_launch` (Review Focus 1: two launches with different `GIT_TOKEN` → the second `git config http.extraHeader` carries the second token); `test_clone_failure_is_a_crash_with_backoff`; `test_plugin_dir_in_args`.
  - `test_repo_cli.py`: each subcommand calls the matching `RepoClient` method (fake client) and prints its result line then the unseen posts; `RepoError(403, "x")` → stderr `repo: x`, exit 1.
  - `test_plugins.py`: `test_prompt_with_roster` (contains `@pm (pm)`, `writes product/**`, the coder's `except product/**, architecture/**, docs/plans/**`, the "never merge" rule and the text of `presets/coder.md` for the coder); `test_prompt_without_roster_unchanged` (equals today's output); `test_presets_exist` (all four files, each non-empty and naming its role's review question from the spec: "built as designed", "built along the architecture", "code quality").
  - Preset contents, from the spec's "Standing instructions" list, plus for every preset: the human partner in any superpowers skill is whoever tagged you, reached through the board; never ask the owner during /implement or /audit (dev-lead and coder); reviewers don't raise new minor findings in later rounds.

- [ ] **Step 2: Run** the three files — Expected: FAIL.

- [ ] **Step 3: Implement** to the interfaces above; `compose.render` passes `config.roster(cfg)` to `system_prompt` only when `cfg.pipeline`.

- [ ] **Step 4: Run** `uv run pytest -q` — Expected: PASS.

- [ ] **Step 5: Commit** — `git commit -m "agents: workspace clone, repo CLI, team prompt and presets, node and superpowers in the image"`

---

### Task 8: Export — approved MRs go out as branches

**Files:**
- Modify: `src/swarmcafe/project.py` (`export`)
- Create: `src/swarmcafe/exporter.py`
- Modify: `src/swarmcafe/serve.py` (start/stop the exporter)
- Test: `tests/test_project.py`, `tests/test_exporter.py`, `tests/test_serve.py`

**Interfaces:**
- Consumes: Task 5 `RepoClient.mrs/pushed`, MR dicts; Task 6 `Project`, `Swarm.repo`, `Swarm.notices_board`.
- Produces:
  - `Project.export(mr: dict) -> str` (returns the pushed name): fetch `+refs/heads/<branch>:refs/swarmcafe/<branch>` and `+refs/heads/main:refs/swarmcafe/main` from the git server; `sha = git commit-tree <tip>^{tree} -p refs/swarmcafe/main` with message `<summary>\n\nReviewed by @pm, @architect, @dev-lead in swarm.cafe; built from <branch> at <tip7>.` (the reviewers in roster order, from the MR's verdicts) and `GIT_AUTHOR_*`/`GIT_COMMITTER_*` = `swarm.cafe <swarm.cafe@localhost>`; name = the first of `<branch>`, `<branch>-2`, … for which neither `git show-ref --verify --quiet refs/heads/<n>` nor `git ls-remote --exit-code --heads origin <n>` succeeds; `git branch <n> <sha>`; `git push origin <n>`.
  - `exporter.Exporter(repo: RepoClient, project: Project, board: BoardClient, *, interval: float = 5.0, mirror_every: float = 300.0, clock=time.monotonic)` with `tick() -> None` (export every `approved` MR, then `repo.pushed(branch, name)`; mirror `main` when `mirror_every` has passed), `start()`, `stop()` (joins within 10 s). An export or mirror error posts `@human pushing <branch> failed: <first line of stderr>` in the MR thread, once per distinct error per MR, and retries on the next tick.

- [ ] **Step 1: Write the failing tests:**
  - `test_project.py`: `test_export_squashes_onto_main` (real repos: the exported branch on origin has exactly one commit whose parent is origin's `main`, whose tree equals the MR tip's tree, author `swarm.cafe`, and the message's first line is the summary); `test_export_name_taken_locally` (Review Focus 4: a local branch `calc` exists and is checked out, unchanged afterwards; export pushes `calc-2`); `test_export_name_taken_on_origin` → `calc-2`, then `calc-3`; `test_export_leaves_worktree` (status, `HEAD` and files identical before/after).
  - `test_exporter.py` (fakes for repo, project and board): `test_tick_exports_and_marks`; `test_error_posted_once_and_retried` (two failing ticks → one post; third tick succeeds → `pushed` called); `test_mirror_interval` (clock advanced 299 s → no mirror; 301 s → one).
  - `test_serve.py`: `test_exporter_started_with_pipeline_and_stopped_first` (the exporter's `stop` runs before the agents are stopped).

- [ ] **Step 2: Run** the three files — Expected: FAIL.

- [ ] **Step 3: Implement** to the interfaces.

- [ ] **Step 4: Run** `uv run pytest -q` — Expected: PASS.

- [ ] **Step 5: Commit** — `git commit -m "serve: export approved MRs as branches to origin"`

---

### Task 9: Docker tier — the whole flow with scripted agents

**Files:**
- Modify: `tests/agent/scripted_claude.py` (the `scripted: run` command), `tests/test_scripted_claude.py`
- Modify: `tests/e2e/harness.py` (a helper that makes a project repo plus a bare `origin` under the test's tmp dir)
- Create: `tests/e2e/test_pipeline_docker.py` (marker `docker`)

**Interfaces:**
- Produces: in the scripted `claude`, a human post that @mentions this agent and whose text (after the mention) starts with `scripted: run ` runs the rest with `sh -c` in the agent's working directory and replies `ran: exit <code>\n<last 1500 chars of stdout+stderr>` in the post's thread; other agents ack it as before.

- [ ] **Step 1: Write the failing unit test** `test_scripted_run` in `tests/test_scripted_claude.py`: a post `@pm scripted: run echo hi` to agent `pm` → reply `ran: exit 0\nhi`; the same post seen by agent `coder` → the usual ack.

- [ ] **Step 2: Run** `uv run pytest tests/test_scripted_claude.py -q` — Expected: FAIL; implement; PASS.

- [ ] **Step 3: Write `test_pipeline_flow`** (one scenario, through the website as `human`, waiting on replies in the post's thread). A namespace with the team starter, every employee scripted, `project:` set to the helper's repo:
  1. `@pm scripted: run git checkout -b calc && mkdir -p product && echo plus-minus > product/calc.md && git add -A && git commit -qm product && git push -q origin calc` → `ran: exit 0`.
  2. `@coder scripted: run git fetch -q && git checkout -q calc && echo 'export {}' > calc.ts && git add -A && git commit -qm code && git push -q origin calc` → exit ≠ 0 and the output contains `refused: calc is not signed off by @pm, @architect yet (calc.ts)`.
  3. `@coder scripted: run git reset -q --hard origin/calc && echo x >> product/calc.md && git commit -qam p && git push -q origin calc` → contains `refused: product/calc.md is written by @pm; ask them`.
  4. `@pm scripted: run repo signoff calc`, `@architect scripted: run repo signoff calc` → `#general` shows both sign-off notices.
  5. The coder resets to `origin/calc`, re-adds `calc.ts`, pushes → exit 0; then `repo mr open calc "calculator"` → `#reviews` has the MR post.
  6. `@pm … repo mr review calc changes "calc.ts:1-1 add the plus"`; the coder pushes a new commit → the MR thread shows `round 2:`; all three reviewers approve.
  7. Within 30 s the MR thread shows `pushed calc to origin @human`; the bare origin has branch `calc` with one commit on top of `main` containing `calc.ts` and `product/calc.md`.

- [ ] **Step 4: Run** `uv run pytest -m docker tests/e2e/test_pipeline_docker.py -v` — Expected: PASS. Then `just e2e-docker` — all round-one docker tests still PASS.

- [ ] **Step 5: Commit** — `git commit -m "e2e: the product pipeline with scripted agents"`

---

### Task 10: README

**Files:**
- Modify: `README.md`, `tests/test_readme.py`

- [ ] **Step 1: Write the failing test** `test_pipeline_documented`: the README mentions `project:`, `chat.yaml`, `repo signoff`, `repo mr open`, `review_rounds`, and the exact refusal text `is not signed off by`.

- [ ] **Step 2: Run** `uv run pytest tests/test_readme.py -q` — Expected: FAIL.

- [ ] **Step 3: Write** a "Product pipeline" section: what `project:` turns on; the four roles and their globs (the starter); `chat.yaml`; the flow (#product thread, tag @architect, tag @dev-lead, MR in #reviews, rounds, `stuck`); the git server (agents never see `origin`; only swarm.cafe writes `main`; the refusals); export (squashed branch, `-2` naming, host credentials, working tree untouched); what is not there yet (CI watching, auto-merge, read enforcement). Add `chat.yaml` and `git-data` to "Where things live", and the docker tier's new test count and time.

- [ ] **Step 4: Run** `uv run pytest -q` — Expected: PASS.

- [ ] **Step 5: Commit** — `git commit -m "README: the product pipeline"`

---

### Task 11: Live run — the calculator, with the builder as the owner

Conducted by the main session (needs judgement in the thread; not a subagent task, not part of `just e2e-live`).

- [ ] **Step 1:** Create `.cache/live/calculator/` with a repo (`README.md` only, on `main`) and a bare `origin` it has pushed to; a namespace `calc-live` with the team starter, `project:` pointing at it, a real Claude credential (`swarmcafe --namespace calc-live auth`).
- [ ] **Step 2:** `just swarmcafe --namespace calc-live serve`; through the website, post in `#product`: "Build a hello world web page in TypeScript with a calculator made of buttons: digits 0–9, +, −, =, and clear. It only needs to add and subtract." Answer the PM's questions in the thread; when the PM has written `product/`, tag `@architect`; after both sign-offs, tag `@dev-lead`.
- [ ] **Step 3:** Wait for `pushed <name> to origin @human` in the MR thread (watching agent logs for stalls). Check out the branch from `origin` in a fresh clone; run its tests (`npm test` or what the plan says) and open the page; `+` and `−` work.
- [ ] **Step 4:** Report to the owner: wall time per phase, review rounds, token use and cost from the agents' `result` events, and anything that broke. Keep the board export and logs under `.cache/live/calculator/`. Stop serve.
