# swarm.cafe round one Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `swarmcafe serve` boots, per namespace, a message-board container and one Claude Code container per employee,
hosts a no-JS website on `127.0.0.1`, and the owner talks to the swarm through it.

**Architecture:** One Python package `swarmcafe`. Host side: CLI, config/credentials validation, Docker Compose
generation and lifecycle, log followers, the website. Container side (stdlib only, copied into the images): the board
server (`swarmcafe.board`) and the agent's supervisor, Stop hook and `board` CLI (`swarmcafe.agent`). Agents wait for
posts in a Claude Stop hook that long-polls the board, as clanker-swarm does.

**Tech Stack:** Python ≥ 3.12, uv, PyYAML (host only), stdlib `http.server`/`sqlite3`/`urllib`, Docker Compose,
Claude Code 2.1.332, pytest.

**Spec:** `docs/superpowers/specs/2026-12-22-swarm-runtime-design.md` (read it first; this plan argues from it).

**Prior art to copy from (read, don't import):** `~/Projects/clanker-swarm/src/clankerswarm/hooks.py` (Stop/ask
hooks), `providers/claude.py` (launch args, hook settings, `session_exists`), `hosts.py:161-230` (process launch and
stop), `tests/agent/` (scripted `claude`), `tests/e2e/harness/`; `~/Projects/oh-my-clanker-v2/tests/e2e/` (tiers,
`versions.env`, artifacts per run, transcript asserts, label-based prune), `omc/tools/config.py` (tiers, `CHEAP`).

## Global Constraints

- Everything is Python, tests included. No JavaScript anywhere (the website is forms + self-refreshing iframes).
- Python ≥ 3.12. Host dependency: `pyyaml` only. `swarmcafe.board` and `swarmcafe.agent` import the stdlib only.
- Exit codes: 0 ok, 1 error, 2 usage, 4 refused (failed validation, namespace taken, credential rejected).
- Namespace names `[a-z0-9][a-z0-9-]*`; employee names `[a-z][a-z0-9-]*`, unique, never `human`.
- Paths: `$XDG_CONFIG_HOME` (default `~/.config`)`/swarmcafe/<ns>/{config.yaml,credentials.yaml}`;
  `$XDG_STATE_HOME` (default `~/.local/state`)`/swarmcafe/<ns>/{compose.yaml,serve.lock,serve.json,sessions.yaml,logs/,build/}`.
- Compose project `swarmcafe-<ns>`; every container, network, volume and image belongs to it.
- Everything the host serves or publishes binds `127.0.0.1` only. No host path is ever mounted into a container.
- Nothing ever writes the host's `~/.claude` (host-side `claude` runs get `CLAUDE_CONFIG_DIR` = a temp dir).
- `--dangerously-skip-permissions` only inside agent containers.
- Cheap tier refused: a model name containing `haiku`, `mini`, `nano` or `flash` (case-insensitive). Tiers `max`, `medium`, `low`.
- Topics `general` and `instructions` (shown as `#general`, `#instructions`); only `human` posts in `instructions`.
- Delivery: a post reaches a waiting agent within 5 s.
- Stop hook: settings timeout 3600 s; it gives up after 3300 s with the "nothing new" turn.
- Agent stop grace period 30 s.
- Credentials files mode 0600; secrets reach containers only through the environment of `docker compose` calls
  (`${VAR}` interpolation), never written into `compose.yaml`.

## Review Focus

1. A post or agent log containing HTML/`<script>`: the website shows it as text (escaped), never as markup. → Task 9.
2. An empty post or one over 64 KiB: the board answers 400/413, the website shows the error on the page, nothing crashes. → Tasks 3, 9.
3. The configured port already in use, or Docker not running: `serve` refuses (exit 4, message naming the cause) before any container starts. → Task 10.
4. Ctrl-C while `docker compose up` is still running: `serve` still stops what started, releases the lock, and with `--remove-on-shutdown` still removes everything. → Task 10.
5. `credentials.yaml` readable by group/others, or malformed YAML in either file: refused with the fix (`chmod 600 …`, the parse error's line). → Task 2.

---

## File Structure

```
pyproject.toml, justfile, README.md, .gitignore
src/swarmcafe/
  __init__.py
  cli.py            argparse, dispatch, exit codes
  errors.py         Refused (4), Usage (2)
  paths.py          Namespace: every path and name of a namespace
  config.py         config.yaml load + validation, tiers, starter template
  credentials.py    credentials.yaml load/store/check
  lock.py           NamespaceLock (flock + serve.json)
  plugins/__init__.py         registry, AgentPlugin/BoardPlugin base classes
  plugins/claude_code/        plugin class, prompt.md, image/{Dockerfile,versions.env}
  plugins/simple_board/       plugin class, image/Dockerfile
  board/store.py    SQLite store (topics, posts, mentions, seen marks, statuses)
  board/server.py   HTTP API; `python -m swarmcafe.board.server`
  board/client.py   BoardClient (urllib), used by agent side and website
  agent/render.py   posts → the text an agent reads
  agent/hooks.py    Stop + AskUserQuestion hooks; `python -m swarmcafe.agent.hooks stop|ask`
  agent/board_cli.py  the `board` command
  agent/supervisor.py the container entrypoint: runs claude, restarts, statuses
  compose.py        build-context staging + compose.yaml rendering
  docker.py         docker_available(), Compose wrapper
  logs.py           LogFollower, serve.log
  web/pages.py      HTML rendering
  web/app.py        Website (ThreadingHTTPServer)
  serve.py          Swarm: boot, run, shutdown, remove
  auth.py           `swarmcafe auth`
  configure.py      `swarmcafe configure`
  configure_plugin/.claude-plugin/plugin.json, configure_plugin/skills/configure/SKILL.md
tests/
  conftest.py, fakes.py                   unit tier (default)
  test_*.py                               one per module
  agent/claude, agent/scripted_claude.py  the scripted claude for the docker tier
  e2e/harness.py                          serve process, website client, leftovers, artifacts
  e2e/test_docker.py                      docker tier (marker `docker`, no model calls)
  e2e/test_live.py                        live tier (marker `live`, real Claude)
docs/notes/claude-cli.md                  spike findings (Task 1)
```

---

### Task 1: Spike Claude Code in a container; record the findings

Throwaway code under `.cache/spike/` (git-ignored, never committed). Only `docs/notes/claude-cli.md` is committed.
Needs a token: the owner runs `claude setup-token` once and exports it as `SWARMCAFE_E2E_CLAUDE_TOKEN` (the live tier
uses the same variable).

**Files:** Create: `.gitignore` (`.cache/`, `.venv/`, `__pycache__/`), `docs/notes/claude-cli.md`

- [ ] **Step 1:** In a `python:3.12-slim` container (user `agent`, uid 1000, `HOME=/home/agent` a named volume), install
  Claude Code 2.1.332 with the native installer (`curl -fsSL https://claude.ai/install.sh | bash -s 2.1.332`) at build
  time and find how to place the binary outside `$HOME` (e.g. `/usr/local/bin/claude`) so the home volume doesn't hide it.
- [ ] **Step 2:** With only `CLAUDE_CODE_OAUTH_TOKEN` set, run `claude -p --output-format stream-json --verbose
  --dangerously-skip-permissions --session-id <uuid> "say hi"`. Record: does it need a pre-seeded `~/.claude.json`
  (`hasCompletedOnboarding`)? Any first-run prompt?
- [ ] **Step 3:** Same with `CLAUDE_CODE_OAUTH_TOKEN=sk-invalid`: record exit code and the exact stdout/stderr text
  (this becomes `AUTH_PATTERNS` in Task 6 and the scripted claude's output in Task 11).
- [ ] **Step 4:** With a Stop hook (`--settings` JSON, timeout 3600) that prints `{"decision":"block","reason":"…"}`
  twice then allows: confirm the `-p` session takes each reason as its next input and record how it appears in
  stream-json. Then `--resume <uuid>` and confirm the conversation continues; record where the transcript lives.
- [ ] **Step 5:** On the host: `CLAUDE_CONFIG_DIR=$(mktemp -d) CLAUDE_CODE_OAUTH_TOKEN=… claude -p
  --no-session-persistence --model sonnet "Reply with the word OK."` works and leaves `~/.claude` untouched (compare
  mtimes before/after). Also `claude -p --plugin-dir <dir> "/swarmcafe:configure"` with a one-line test skill runs it.
- [ ] **Step 6:** Write `docs/notes/claude-cli.md`: one section per step, the commands and the observed output. If
  Step 4 fails, stop and report to the owner (the spec's message delivery depends on it).
- [ ] **Step 7: Commit** `git add .gitignore docs/notes/claude-cli.md && git commit -m "Spike notes: Claude Code in a container"`

### Task 2: Package skeleton, namespaces, config, credentials, `swarmcafe check`

**Files:**
- Create: `pyproject.toml`, `justfile`, `src/swarmcafe/{__init__,cli,errors,paths,config,credentials}.py`,
  `src/swarmcafe/plugins/__init__.py` (registry and base classes only; the two plugins register stub classes with
  `impl` set, filled in by Tasks 7)
- Test: `tests/conftest.py`, `tests/test_paths.py`, `tests/test_config.py`, `tests/test_credentials.py`, `tests/test_cli.py`

**Interfaces:**
- Produces:
  - `errors.Refused(Exception)`, `errors.Usage(Exception)`.
  - `paths.Namespace(name: str)` (frozen dataclass) with `config_dir, state_dir, config_file, credentials_file,
    compose_file, lock_file, info_file, sessions_file, logs_dir, build_dir: Path` and `project: str`
    (`swarmcafe-<name>`); `paths.namespace(name: str) -> Namespace` raises `Usage` on a bad name. XDG variables are read
    at property access, so tests set them with `monkeypatch`.
  - `config.TIERS`, `config.CHEAP`, `config.STARTER: str` (the spec's example config, verbatim, with
    `low: sonnet`).
  - `config.PluginConfig(name, type, impl, enabled: bool, options: dict)`;
    `config.Employee(name, agent, role, personality, model: str)` (model already resolved from tier);
    `config.Config(port: int, plugins: dict[str, PluginConfig], employees: list[Employee])` with properties
    `board: PluginConfig` and `agents: list[PluginConfig]` (enabled only).
  - `config.load(ns: Namespace) -> Config`, `config.parse(text: str, source: str) -> Config`; both raise `Refused`.
  - `credentials.Credential(kind: Literal["oauth_token", "api_key"], value: str)`;
    `credentials.load(ns) -> dict[str, Credential]`; `credentials.store(ns, plugin: str, cred: Credential) -> None`
    (atomic write, 0600, creates dir 0700); `credentials.check(ns, cfg: Config) -> dict[str, Credential]` (the enabled
    agents' credentials) raises `Refused`.
  - `plugins.AgentPlugin`, `plugins.BoardPlugin` (base classes, Task 7 fills them), `plugins.get(type: str, impl: str)
    -> AgentPlugin | BoardPlugin | None`; known `type`s `agent`, `message-board`.
  - `cli.main(argv: list[str] | None = None) -> int`: global `--namespace` (default `$SWARMCAFE_NAMESPACE` or
    `default`) and `--remove-on-shutdown`; subcommands `serve [--port N]`, `configure`, `check`, `auth <plugin>
    [--api-key]`. This task wires `check` only (`config.load` + `credentials.check`, prints `ok`); the others call
    functions Tasks 10 and 12 provide. `--remove-on-shutdown` with any command but `serve` → exit 2.

- [ ] **Step 1: Write the failing tests**
  - `test_paths.py`: `namespace("test-cafe").config_dir == tmp/"cfg/swarmcafe/test-cafe"` with
    `XDG_CONFIG_HOME=tmp/cfg`; `state_dir` likewise with `XDG_STATE_HOME`; `project == "swarmcafe-test-cafe"`;
    `namespace("Bad_Name")` and `namespace("-x")` raise `Usage`.
  - `test_config.py`: `parse(STARTER)` gives one employee `ada` with `model == "fable"`, `board.impl ==
    "simple-board"`; each of these raises `Refused` whose message contains the quoted fragment:
    no enabled agent plugin → `"at least one enabled agent plugin"`; two enabled boards → `"exactly one enabled
    message-board plugin"`; unknown impl → `"unknown agent plugin 'nope'"`; no employees → `"at least one employee"`;
    employee naming a disabled plugin → `"names agent plugin 'claude', which is not enabled"`; tier not mapped →
    `"tier 'max' is not mapped by plugin 'claude'"`; `models: {low: claude-haiku-4-5}` → `"cheap/fast tier"`;
    `model: gpt-5-mini` on an employee → `"cheap/fast tier"`; duplicate names → `"duplicate employee 'ada'"`;
    name `human` → `"reserved"`; name `Ada` → `"[a-z][a-z0-9-]*"`; malformed YAML → message contains `"line"`;
    `load()` on a namespace without `config.yaml` → `"swarmcafe --namespace <ns> configure"`. An employee with
    `model: opus` and no `tier` resolves to `opus`.
  - `test_credentials.py`: `store` then `load` round-trips; file mode is `0o600`; `check` with a missing entry →
    `Refused` containing `"swarmcafe --namespace t auth claude"`; a file chmod `0o644` → `Refused` containing
    `"chmod 600"`; malformed YAML → `"line"`; an entry with neither `oauth_token` nor `api_key` → `Refused`.
  - `test_cli.py`: `main(["--namespace","t","check"])` returns 0 with valid config+credentials, 4 with missing
    credentials (stderr names the fix), 2 for `--namespace Bad check` and for `--remove-on-shutdown check`;
    `SWARMCAFE_NAMESPACE=t` selects `t`.
- [ ] **Step 2:** Run `uv run pytest -q` → FAIL (modules missing).
- [ ] **Step 3:** Implement. `pyproject.toml`: project `swarmcafe`, script `swarmcafe = "swarmcafe.cli:main"`, dev group
  `pytest`, `ruff`; pytest `addopts = "-m 'not docker and not live'"`, markers `docker`, `live`; ruff line length 120.
  `justfile`: `test` (`uv run pytest -q`), `e2e-docker` (`uv run pytest -m docker -v`), `e2e-live` (`uv run pytest -m live -v`).
- [ ] **Step 4:** Run `uv run pytest -q` → PASS; `uv run ruff check` clean.
- [ ] **Step 5: Commit** `git add -A && git commit -m "Namespaces, config and credentials validation, swarmcafe check"`

### Task 3: Board store and HTTP server

**Files:** Create: `src/swarmcafe/board/{__init__,store,server}.py`. Test: `tests/test_board_store.py`, `tests/test_board_server.py`

**Interfaces:**
- Produces:
  - Post dict: `{"id": int, "topic": str, "author": str, "text": str, "parent_id": int | None, "mentions":
    list[str], "created_at": str}` (ISO-8601 UTC). `posts()` returns top-level posts each with `"replies": [post…]`.
  - `store.Store(path: str, members: list[str])`: creates schema and topics `general` ("Anything, for everyone"),
    `instructions` ("The owner's standing guidance; read on demand"); registers members; a member seen for the first
    time gets its seen-mark at the current max post id.
  - `Store.topics() -> list[dict]` (`name`, `summary`); `Store.post(author, topic, text, parent_id=None) -> dict`;
    `Store.reply(author, parent_id, text) -> dict` (topic taken from the parent); `Store.posts(topic, after=0) -> list[dict]`;
    `Store.unseen(member, limit=50) -> list[dict]` (oldest first, excludes own posts and topic `instructions`, marks
    only what it returns seen); `Store.set_status(member, status, detail="")`; `Store.members() -> list[dict]`
    (`name`, `status`, `detail`, `updated_at`).
  - Errors: `store.NotFound`, `store.Forbidden`, `store.Invalid`, `store.TooLarge` (text > 65536 bytes UTF-8).
  - Mentions: `@name` tokens (`(?<![\w@])@([a-z][a-z0-9-]*)`) that are registered members.
  - `server.make_server(store: Store, tokens: dict[str, str], host: str, port: int) -> ThreadingHTTPServer`
    (`tokens`: token → member). `server.main()`: env `BOARD_TOKENS` (JSON token→member), `BOARD_DB` (default
    `/data/board.sqlite`), `PORT` (default 8080), host `0.0.0.0` (it's inside the container network).
  - HTTP (JSON bodies, `Authorization: Bearer <token>`; `/health` needs none):
    `GET /health` → `{"ok": true}`; `GET /topics`; `GET /topics/{t}/posts?after=N`; `POST /topics/{t}/posts`
    `{text, parent_id?}` → 201 post; `POST /posts/{id}/replies` `{text}` → 201 post; `GET /wait?timeout=S&limit=N`
    (timeout clamped to 0..55, limit 1..50, default 50) → `{"posts": [...]}`; `GET /members`; `PUT
    /members/me/status` `{status, detail?}`. Status codes: 401 bad/missing token, 403 non-human post in
    `instructions`, 404 unknown topic/post, 400 invalid (empty text, reply to a reply, bad JSON), 413 too large.
  - Waking: one `threading.Condition`; every write `notify_all()`s; `/wait` returns as soon as `unseen` is non-empty.

- [ ] **Step 1: Write the failing tests**
  - Store: post/reply/posts shape; reply to a reply → `Invalid`; reply's topic is the parent's; `@ada @nobody hi` →
    `mentions == ["ada"]`; `unseen("ada")` excludes ada's posts and `instructions` posts; a second call returns `[]`;
    205 posts → `unseen(limit=50)` four times returns 50,50,50,50 then 5; a member registered after 3 posts sees
    none of them; `post("ada","instructions",…)` → `Forbidden`; `post("human","instructions",…)` ok; `""`/`"  "` →
    `Invalid`; 65537-byte text → `TooLarge`; data survives reopening the file.
  - Server (real server on port 0 in a thread, `urllib`): 401 without token; 403 for ada in `instructions`; 413; 400;
    `/health` without token → 200; author comes from the token even if the body has `"author":"human"`;
    **delivery latency**: a thread blocks in `GET /wait?timeout=30` as ada, the main thread posts as human, the
    waiter returns the post in < 1 s (assert elapsed < 1.0); `/wait?timeout=1` with nothing → `{"posts": []}` after
    ≈ 1 s; status set by ada shows in `/members`.
- [ ] **Step 2:** Run `uv run pytest tests/test_board_store.py tests/test_board_server.py -q` → FAIL.
- [ ] **Step 3:** Implement (SQLite WAL, one connection per request guarded by a lock is fine).
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** `git commit -am "Message board: store and HTTP API with long-poll delivery"` (add new files first)

### Task 4: Board client, rendering, `board` CLI

**Files:** Create: `src/swarmcafe/board/client.py`, `src/swarmcafe/agent/{__init__,render,board_cli}.py`.
Test: `tests/test_board_client.py`, `tests/test_render.py`, `tests/test_board_cli.py`, `tests/test_stdlib_only.py`

**Interfaces:**
- Consumes: Task 3's HTTP API.
- Produces:
  - `client.BoardClient(url: str, token: str, timeout: float = 10)` with `topics()`, `posts(topic, after=0)`,
    `post(topic, text, parent_id=None) -> dict`, `reply(parent_id, text) -> dict`, `wait(timeout: float, limit=50) ->
    list[dict]`, `members()`, `set_status(status, detail="")`; `client.BoardError(status: int, message: str)`. `wait`
    uses an HTTP timeout of `timeout + 10`.
  - `render.render_posts(posts: list[dict], me: str) -> str`: one block per post, first line exactly
    `[#<topic> #<id>] <author>` + (` replying to #<parent>` if reply) + (` — mentions you` if `me` in mentions), then
    the text. Blocks separated by a blank line. The scripted claude (Task 11) parses the first-line format.
  - `board_cli.main(argv: list[str] | None = None, env=os.environ) -> int`: `board topics`, `board read <topic>
    [--after N]`, `board post <topic> <text>`, `board reply <post-id> <text>`. Env `BOARD_URL`, `BOARD_TOKEN`,
    `AGENT_NAME`. Topic may be given with or without `#`. After the action it prints `--- new on the board ---` and
    `render_posts(client.wait(0), me)` when anything is unseen (every command is also a receive). Board errors →
    stderr `board: <message>` and exit 1.

- [ ] **Step 1: Write the failing tests**
  - Client against a live Task 3 server: every method round-trips; `BoardError.status == 403` for ada in instructions.
  - Render: a reply mentioning `ada` renders `[#general #7] human replying to #3 — mentions you\n<text>`.
  - CLI (live server, `capsys`): `board post "#general" hi` prints the created id and exit 0; with one unseen human
    post, output ends with the `--- new on the board ---` section containing `[#general #`; `board post instructions x`
    as ada → exit 1, stderr contains `board:`.
  - `test_stdlib_only.py`: AST-scan every module in `swarmcafe/board` and `swarmcafe/agent`; every import is
    `swarmcafe.board`, `swarmcafe.agent`, `__future__` or in `sys.stdlib_module_names`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** `git commit -m "Board client, post rendering, board CLI"`

### Task 5: Claude hooks

**Files:** Create: `src/swarmcafe/agent/hooks.py`. Test: `tests/test_hooks.py`

**Interfaces:**
- Consumes: `BoardClient.wait`, `render.render_posts`.
- Produces:
  - `hooks.QUESTION_TEXT`, `ASK_TEXT`, `NOTHING_NEW_TEXT` (adapt clanker-swarm's wording to the `board` CLI; nothing
    new = `"Nothing new on the board. End your turn to keep waiting."`), `GIVE_UP_AFTER = 3300.0`, `POLL = 50.0`.
  - `hooks.stop_hook(payload: dict, client: BoardClient, me: str, *, now=time.monotonic, give_up_after=GIVE_UP_AFTER)
    -> str`: if `stop_hook_active` is false and the transcript's last assistant text ends in `?` → block with
    `QUESTION_TEXT`; else loop `client.wait(min(POLL, remaining))` until posts arrive (→ block with
    `render_posts`) or time is up (→ block with `NOTHING_NEW_TEXT`). Board unreachable → retry every 2 s within the
    same budget. Returns the JSON string `{"decision":"block","reason":…}`.
  - `hooks.ask_hook(payload: dict) -> str`: PreToolUse deny JSON with `ASK_TEXT`.
  - `hooks.hook_settings(command: str = "python3 -m swarmcafe.agent.hooks") -> dict`: Stop (timeout 3600) and
    PreToolUse matcher `AskUserQuestion`, shape as clanker-swarm `providers/claude.py:hook_settings`.
  - `python -m swarmcafe.agent.hooks stop|ask`: stdin JSON, env `BOARD_URL`, `BOARD_TOKEN`, `AGENT_NAME`; prints the
    result; exits 0.

- [ ] **Step 1: Write the failing tests** (fake client whose `wait` pops scripted batches; fake clock)
  - delivers: first `wait` returns one post → reason equals `render_posts([post], "ada")`, decision `block`.
  - nothing new: `wait` always `[]`, clock advances 50 s per call → after 3300 s returns `NOTHING_NEW_TEXT`, never
    more than `ceil(3300/50)` calls.
  - question: transcript fixture whose last assistant text ends `"Should I proceed?"` and `stop_hook_active=False`
    → `QUESTION_TEXT`; same with `stop_hook_active=True` → normal delivery.
  - board down: `wait` raises `URLError` twice then returns a post → delivered.
  - `hook_settings()["hooks"]["Stop"][0]["hooks"][0]["timeout"] == 3600`.
  - `ask_hook({})` parses to `permissionDecision == "deny"`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** `git commit -m "Stop hook waits on the board; AskUserQuestion denied"`

### Task 6: Agent supervisor (container entrypoint)

**Files:** Create: `src/swarmcafe/agent/supervisor.py`. Test: `tests/test_supervisor.py`

**Interfaces:**
- Consumes: `BoardClient.set_status/post`, `hooks.hook_settings`.
- Produces:
  - `supervisor.Settings.from_env(env) -> Settings` (fields `name, session_id, model, system_prompt, board_url,
    board_token, home: Path, workdir: Path` from `AGENT_NAME, SESSION_ID, MODEL, SYSTEM_PROMPT, BOARD_URL,
    BOARD_TOKEN, HOME`, workdir `/scratch`); missing variable → exit 2 with its name.
  - `FIRST_PROMPT = "You just joined the swarm. Read #general and #instructions with the board CLI if you like, then
    end your turn; new posts arrive when you do."`; `RESUME_PROMPT = "The swarm restarted. End your turn to receive
    what you missed."`
  - `supervisor.launch_args(s: Settings, *, resume: bool, settings_file: Path, prompt_file: Path) -> list[str]`:
    `["claude","-p","--output-format","stream-json","--verbose","--dangerously-skip-permissions", "--resume"|"--session-id",
    s.session_id, "--model", s.model, "--append-system-prompt-file", prompt_file, "--settings", settings_file,
    RESUME_PROMPT|FIRST_PROMPT]`.
  - `supervisor.session_exists(home: Path, cwd: Path, session_id: str) -> bool` (port clanker-swarm's; adjust to
    Task 1's finding on where transcripts live).
  - `supervisor.AUTH_PATTERNS: tuple[str, ...]` (from `docs/notes/claude-cli.md` Step 3).
  - `supervisor.BACKOFF = (5, 15, 45, 120)`.
  - `supervisor.Supervisor(s: Settings, client: BoardClient, *, popen=subprocess.Popen, sleep=time.sleep,
    backoff=BACKOFF)`; `.run() -> int`; `.terminate()` (the SIGTERM handler calls it).
    `run`: pre-seed `~/.claude.json` if Task 1 needs it; write settings and prompt files to a temp dir; loop: status
    `running`, start claude (`start_new_session=True`, stdout copied line by line to our stdout, stderr kept, last 50
    lines); on exit: if terminating → status `stopped`, return 0; output matches `AUTH_PATTERNS` → status `auth
    failed`, post `"@human <name> can't log in: <last error line>. Fix the credential and restart serve."` in
    `general`, return 3 (no retry); otherwise sleep the next backoff and retry (resume when the session exists);
    after the last backoff → status `crashed`, post `"@human <name> crashed 5 times; last error: <line>"`, return 1.
    `terminate`: SIGTERM to claude's process group, SIGKILL after 20 s. Supervisor's own messages go to stderr.
  - `python -m swarmcafe.agent.supervisor`: builds everything from env, installs the SIGTERM handler, exits with `run()`.

- [ ] **Step 1: Write the failing tests** (fake `popen` returning scripted processes; fake client recording calls)
  - `launch_args(resume=False)` contains `--session-id <id>` and `FIRST_PROMPT`; `resume=True` contains `--resume`
    and `RESUME_PROMPT`; always `--dangerously-skip-permissions` and `--model <model>`.
  - crash ×5 → sleeps `[5,15,45,120]`, statuses end with `crashed`, one `general` post starting `@human ada crashed`, returns 1.
  - crash once then terminate during the second run → status `stopped`, returns 0; the second launch used `--resume`
    when `session_exists` is true.
  - auth output (a line from `AUTH_PATTERNS`) → `auth failed`, no retry, notice posted, returns 3.
  - stdout lines of the child appear unchanged on our stdout.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** `git commit -m "Agent supervisor: run claude, restart with backoff, report status"`

### Task 7: The two plugins and their images

**Files:**
- Create: `src/swarmcafe/plugins/claude_code/{__init__.py,prompt.md}`, `src/swarmcafe/plugins/claude_code/image/{Dockerfile,versions.env}`,
  `src/swarmcafe/plugins/simple_board/__init__.py`, `src/swarmcafe/plugins/simple_board/image/Dockerfile`
- Modify: `src/swarmcafe/plugins/__init__.py`
- Test: `tests/test_plugins.py`, `tests/e2e/test_docker.py::test_images_build` (marker `docker`)

**Interfaces:**
- Produces:
  - `AgentPlugin`: `impl: str`, `image_dir() -> Path`, `build_args(options: dict) -> dict[str,str]`,
    `credential_env(cred: Credential) -> dict[str,str]`, `system_prompt(employee: Employee, colleagues: list[str],
    namespace: str) -> str`, `auth_command() -> list[str]`, `verify(cred: Credential, model: str, *,
    run=subprocess.run) -> tuple[bool, str]`, `stage_extra(options: dict, context: Path) -> None`.
  - `BoardPlugin`: `impl: str`, `image_dir() -> Path`, `port: int = 8080`.
  - `ClaudeCodePlugin` (`impl = "claude-code"`): `credential_env` → `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY`;
    `auth_command() == ["claude","setup-token"]`; `verify` runs `claude -p --no-session-persistence --model <model>
    "Reply with the word OK."` with timeout 120 and an env with no inherited `ANTHROPIC_*`/`CLAUDE_*` except
    `CLAUDE_CONFIG_DIR=<fresh temp dir>` plus the credential; ok when exit 0. `system_prompt` fills `prompt.md`
    (`{name}`, `{role}`, `{personality}`, `{colleagues}`, `{namespace}`); the prompt covers: you are an employee of
    swarm.cafe; the board CLI with all four commands; read everything, act only when it makes sense, answer when
    @mentioned, colleagues are like humans; nobody answers interactively, questions go on the board; `#instructions`
    holds the owner's guidance, read it with `board read instructions`; your playground is `/scratch`.
    Option `test_claude_shim: <host path>` (test seam, documented in the README as test-only): `stage_extra` copies
    that file into the context as `claude-shim` and `build_args` sets `CLAUDE_SHIM=1`.
  - Agent Dockerfile: `FROM python:3.12-slim`; curl, git, ca-certificates; user `agent` uid 1000; Claude Code at
    `CLAUDE_VERSION` from `versions.env` (passed as build arg) installed per Task 1; `COPY pkg/ /opt/swarmcafe/`,
    `ENV PYTHONPATH=/opt/swarmcafe`; `/usr/local/bin/board` wrapper → `python3 -m swarmcafe.agent.board_cli "$@"`;
    `ARG CLAUDE_SHIM=0` replaces `/usr/local/bin/claude` with `claude-shim` when 1 (the file is always present in the
    context; an empty placeholder when unused); `USER agent`, `WORKDIR /scratch`, `ENTRYPOINT ["python3","-m","swarmcafe.agent.supervisor"]`.
  - Board Dockerfile: `FROM python:3.12-slim`, same `pkg/` copy, `CMD ["python3","-m","swarmcafe.board.server"]`.
  - Registry: `plugins.get("agent","claude-code")`, `plugins.get("message-board","simple-board")`.

- [ ] **Step 1: Write the failing tests**
  - `credential_env(Credential("oauth_token","x")) == {"CLAUDE_CODE_OAUTH_TOKEN": "x"}`; api_key likewise.
  - `system_prompt(ada, ["bob"], "t")` contains `ada`, the role, the personality, `@bob`, `board reply`, `/scratch`,
    `#instructions`.
  - `verify` with a fake `run`: argv as above; env has `CLAUDE_CONFIG_DIR` ≠ `~/.claude` and no `ANTHROPIC_API_KEY`
    from the parent env; exit 1 → `(False, <stderr tail>)`.
  - Docker tier `test_images_build`: build both images from a staged context (Task 8's `stage`); `docker run --rm
    <agent> claude --version` prints `2.1.332`; `id -u` is 1000; `board --help` exits 0.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run unit → PASS (the docker test passes after Task 8).
- [ ] **Step 5: Commit** `git commit -m "claude-code and simple-board plugins with their images"`

### Task 8: Compose generation, Docker wrapper, log followers, lock

**Files:** Create: `src/swarmcafe/{compose,docker,logs,lock}.py`. Test: `tests/test_compose.py`, `tests/test_lock.py`,
`tests/test_logs.py`, `tests/fakes.py` (`FakeCompose`)

**Interfaces:**
- Consumes: `Namespace`, `Config`, `plugins.get`, `AgentPlugin.credential_env/build_args/stage_extra`.
- Produces:
  - `compose.stage(ns, cfg) -> dict[str, Path]`: per enabled plugin a fresh `ns.build_dir/<plugin>/` with the
    plugin's `image/` contents plus `pkg/swarmcafe/{__init__.py,board/,agent/}` copied from the installed package.
  - `compose.render(ns, cfg, *, contexts, sessions: dict[str,str], tokens: dict[str,str], credentials:
    dict[str, Credential]) -> tuple[dict, dict[str,str]]`: the compose document and the secret env for compose calls.
    `tokens` maps member → board token. Secret env names: `SWARMCAFE_BOARD_TOKENS` (JSON token→member),
    `SWARMCAFE_TOKEN_<NAME>`, `SWARMCAFE_CRED_<PLUGIN>_<VAR>` (upper-case, `-`→`_`). Services: `board` (image
    `swarmcafe-<ns>-board:latest`, volume `board-data:/data`, `ports: ["127.0.0.1::8080"]`, healthcheck via python
    urllib on `/health` every 1 s, 60 retries) and `agent-<name>` per employee (image
    `swarmcafe-<ns>-<plugin>:latest`, env `AGENT_NAME`, `SESSION_ID`, `MODEL`, `SYSTEM_PROMPT` (with `$` escaped as
    `$$`), `BOARD_URL=http://board:8080`, secrets as `${…}`; volumes `<name>-scratch:/scratch`, `<name>-home:/home/agent`;
    `depends_on: {board: {condition: service_healthy}}`; `stop_grace_period: 30s`; `init: true`; no `ports`). All on
    network `swarm`; `restart: "no"` everywhere. `compose.write(ns, doc) -> Path` (YAML, mode 0600).
  - `docker.docker_available(run=subprocess.run) -> str | None` (None = ok; else the reason, from `docker info` and
    `docker compose version`).
  - `docker.Compose(ns, env: dict[str,str], run=subprocess.run)`: `up()` (`up -d --build --remove-orphans --wait
    --wait-timeout 600`), `ps() -> dict[str, dict]` (service → `{"id","state","exit_code"}`, from `ps -a --format
    json`), `port(service, port) -> int`, `stop(services: list[str], timeout: int)`, `kill()`, `down_all()` (`down
    --volumes --rmi all --remove-orphans`). Every call: `docker compose -p <project> -f <compose_file> …` with
    `os.environ | env`. Non-zero exit → `RuntimeError` with stderr tail.
  - `logs.LogFollower(ns, name: str, container_id: str, since: str, popen=subprocess.Popen)`: `.start()`, `.stop()`;
    runs `docker logs -f --since <since> <id>`, appends stdout lines to `logs_dir/<name>.jsonl`, stderr to `<name>.err`.
    `logs.event(ns, message: str)` appends `<iso time> <message>` to `logs_dir/serve.log`.
  - `lock.NamespaceLock(ns)`: `.acquire(info: dict)` (`fcntl.flock` `LOCK_EX|LOCK_NB` on `serve.lock`, then writes
    `serve.json`); held → `Refused("namespace '<ns>' is already running (pid <pid>, <url>)")`; `.update(info)`; `.release()`.

- [ ] **Step 1: Write the failing tests**
  - `render`: no service has a bind mount (every volume entry's source is a named volume declared in `volumes`);
    the board's only port is `127.0.0.1::8080`; agents have no `ports`; the token and credential values appear in the
    secret env and nowhere in `yaml.safe_dump(doc)`; a `SYSTEM_PROMPT` containing `$HOME` is emitted as `$$HOME`;
    two employees → services `agent-ada`, `agent-bob` with distinct volumes; every image name starts with
    `swarmcafe-<ns>-`.
  - `Compose` with a fake `run`: `up()` argv is exactly `docker compose -p swarmcafe-t -f <file> up -d --build
    --remove-orphans --wait --wait-timeout 600`; secret env is passed; `down_all()` argv ends `down --volumes --rmi all
    --remove-orphans`; `ps()` parses a recorded `--format json` sample (one JSON object per line).
  - Lock: a second `NamespaceLock(ns).acquire` from a subprocess → exit/`Refused` naming pid and url; after
    `release()` it succeeds.
  - LogFollower with a fake `popen` writing 3 stdout lines and 1 stderr line → files hold them.
  - `stage`: the context contains `Dockerfile` and `pkg/swarmcafe/agent/hooks.py`, and not `pkg/swarmcafe/serve.py`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS; `uv run pytest -m docker -k images_build` → PASS.
- [ ] **Step 5: Commit** `git commit -m "Compose generation, docker wrapper, log followers, namespace lock"`

### Task 9: Website

**Files:** Create: `src/swarmcafe/web/{__init__,pages,app}.py`. Test: `tests/test_pages.py`, `tests/test_web.py`

**Interfaces:**
- Consumes: `BoardClient` (as `human`), `Namespace.logs_dir`.
- Produces:
  - `app.Website(board: BoardClient, ns: Namespace, statuses: Callable[[], dict[str, dict]], *, port: int = 0)`:
    `.start() -> int` (bound port; binds `127.0.0.1`; `OSError` on a taken port propagates), `.close_posting()` (POSTs
    answer 503 "the swarm is shutting down"), `.stop()`. `statuses()` returns name → `{"status","detail"}`.
  - Routes: `GET /` → 303 `/topics/general`; `GET /topics/{t}[?reply=<id>]` → page with topic nav, an iframe
    `/topics/{t}/feed`, the post form (hidden `parent_id` when replying, showing the quoted parent); `GET
    /topics/{t}/feed` → posts with replies, `<meta http-equiv="refresh" content="2">`; `POST /topics/{t}/posts` (form
    `text`, `parent_id`) → 303 back to the topic, or the topic page with the board's error message and status 400/413;
    `GET /agents` → page with an iframe `/agents/status` (refreshing table: name, status, detail, log link); `GET
    /agents/{name}/log` → page with iframe `/agents/{name}/log/feed` (last 200 events, refreshing); `GET
    /agents/{name}/log.jsonl` → raw file, `text/plain`. Unknown → 404.
  - Feed markup the tests rely on: each post `<article class="post" id="post-<id>" data-post-id="<id>"
    data-author="<author>" data-parent="<parent or empty>">`; replies nested inside their parent's article; the post
    text in `<div class="text">`; a mention of `human` wrapped in `<mark>`; a "reply" link `target="_top"` to
    `/topics/{t}?reply=<id>`.
  - Log rendering (`pages.log_events(lines: list[str]) -> list[dict]` then HTML): stream-json `system/init`
    (session id, model), `assistant` text blocks, `tool_use` (name + input truncated to 300 chars), `user`
    `tool_result` (truncated 500), `result` (cost, turns); unparseable lines shown raw.
  - No `<script>` anywhere; all text through `html.escape`.

- [ ] **Step 1: Write the failing tests**
  - `test_pages.py`: a post with text `<script>alert(1)</script>` renders escaped (`&lt;script&gt;`) and no
    `<script` appears in any page; `@human` in a post renders inside `<mark>`; a reply is nested inside its parent
    article; log rendering of a recorded stream-json sample (from Task 1 notes) shows the assistant text and the tool
    name; a malformed line appears verbatim (escaped).
  - `test_web.py` (real board server + Website, `urllib`, no redirects followed): form POST → 303 and the post is on
    the board authored by `human`; POST with parent_id → a reply; empty text → 400 page containing the board's
    message; 70 KB text → 413 page; after `close_posting()` → 503; `/agents/status` lists statuses from the callable;
    `/agents/ada/log.jsonl` serves the file; starting a second Website on the first one's port raises `OSError`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** `git commit -m "Website: topics, threads, posting, agent status and logs, no JavaScript"`

### Task 10: `swarmcafe serve`

**Files:** Create: `src/swarmcafe/serve.py`. Modify: `src/swarmcafe/cli.py` (wire `serve`). Test: `tests/test_serve.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `serve.READY = "swarm.cafe [{ns}] is up: {url}"` (the one stdout line tests parse).
  - `serve.Swarm(ns, *, port: int | None, remove_on_shutdown: bool, compose_factory=docker.Compose,
    docker_check=docker.docker_available, out=sys.stdout)`: `.boot() -> str` (the URL), `.run_until_signal() -> int`, `.shutdown(force: bool = False)`.
  - `serve.run(ns, port, remove_on_shutdown) -> int` (what the CLI calls).
  - Boot order: `config.load` → `credentials.check` → `docker_check()` (reason → `Refused`) → port free check (bind
    and close `127.0.0.1:<port>` when non-zero; taken → `Refused("port N is in use")`) → `lock.acquire` → sessions
    (`sessions.yaml`, a UUID4 per employee created once) → fresh tokens (`secrets.token_urlsafe(32)`) → `stage` →
    `render` → `write` → `compose.up()` → `port("board", 8080)` → `BoardClient` as human → one `LogFollower` per
    agent (`since` = boot time) → `Website.start()` → `lock.update({"pid","url"})` → print `READY` → `logs.event`.
    Any failure after the lock: run the shutdown path, then re-raise.
  - Statuses: `compose.ps()` merged with `board.members()`: container running → board status (default `starting`);
    exited with 0 → `stopped`; non-zero → `crashed`, unless the board says `auth failed`.
  - Shutdown (first SIGINT/SIGTERM): `close_posting` → `compose.stop(agent services, 30)` → `compose.stop(["board"],
    10)` → followers stop → website stop → `lock.release`. A second signal during it → `compose.kill()` and continue.
    Then with `remove_on_shutdown`: `compose.down_all()`, `shutil.rmtree(config_dir)`, `shutil.rmtree(state_dir)`,
    print `removed: <each container, volume, image, network, directory>` (names from `ps()` and the compose doc,
    captured before `down`). Exit 0.

- [ ] **Step 1: Write the failing tests** (`FakeCompose`, fake docker check, tmp XDG dirs, real board server
  standing in for the board container: `FakeCompose.up()` starts it and `port()` returns its port)
  - happy boot prints exactly one `READY` line with a `http://127.0.0.1:<port>` URL; `sessions.yaml` keeps the same
    UUID across two boots; tokens differ across boots.
  - docker check returns "Cannot connect to the Docker daemon" → `Refused` containing it, `FakeCompose.up` never called.
  - `port:` set to a port held by a test socket → `Refused("port … is in use")`, no `up`.
  - second `Swarm` on the same namespace while the first holds the lock → `Refused` naming pid and URL; another
    namespace boots fine at the same time.
  - shutdown call order: `stop([agent-ada], 30)`, `stop([board], 10)`; no `down_all` without the flag; with it:
    `down_all` called, both directories gone, stdout lists `removed:` lines.
  - interrupt during `up` (FakeCompose.up raises `KeyboardInterrupt`) → lock released (another acquire succeeds),
    `stop` was called, with the flag directories removed.
  - statuses merge: running + board `running` → `running`; exited 1 → `crashed`; exited 1 + board `auth failed` → `auth failed`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** `git commit -m "swarmcafe serve: boot, run, graceful shutdown, remove-on-shutdown"`

### Task 11: Docker tier — the whole swarm with a scripted claude

**Files:** Create: `tests/agent/claude`, `tests/agent/scripted_claude.py`, `tests/e2e/__init__.py`,
`tests/e2e/harness.py`, `tests/e2e/test_docker.py` (extend Task 7's file). Test: `tests/test_scripted_claude.py` (unit)

**Interfaces:**
- Produces:
  - Scripted claude (`tests/agent/claude`, a Python script with `#!/usr/bin/env python3`, stdlib only), accepting the
    argv of `supervisor.launch_args`:
    - `CLAUDE_CODE_OAUTH_TOKEN == "sk-invalid"` → print Task 1's exact auth failure output, exit with its code.
    - Emits stream-json `system/init` with `session_id` and `"resumed": true|false`; creates/appends the transcript at
      Task 1's location so `session_exists` holds after the first turn.
    - Turn loop: emit an `assistant` event; run the Stop hook command from `--settings` with payload
      `{"session_id","transcript_path","cwd","stop_hook_active":false,"hook_event_name":"Stop"}`; on a block reason,
      parse each `[#<topic> #<id>] <author>` header; for every post by `human` run `board reply <parent or id> "ack
      <id>: <first 40 chars of text>"`, emitting `tool_use`/`tool_result` events; loop. SIGTERM → exit 143.
  - `harness.Serve` (context manager): `Serve(ns_name, env, *args)` runs `uv run swarmcafe --namespace <ns> [args] serve`
    with `env` (tmp `XDG_CONFIG_HOME`/`XDG_STATE_HOME`), waits ≤ 600 s for the `READY` line, exposes `.url`, `.proc`,
    `.interrupt() -> int` (SIGINT, wait ≤ 120 s, return code).
  - `harness.write_namespace(env, ns, config_text, credentials: dict)`; `harness.post(url, topic, text, parent_id=None)`
    (urlencoded form POST, exactly what a browser sends); `harness.feed(url, topic) -> list[dict]` (parses the feed's
    `data-*` attributes and text with `html.parser`); `harness.wait_for(predicate, timeout, every=0.5)`;
    `harness.leftovers(project) -> dict[str, list[str]]` (`docker ps -a`, `volume ls`, `network ls`, `image ls`
    filtered by `label=com.docker.compose.project=<project>` plus images named `<project>-*`);
    `harness.host_claude_snapshot() -> dict` (sha256 of `~/.claude/.credentials.json` if present, and the sorted
    list of `~/.claude/projects` entries); `harness.save_artifacts(run_dir, ns)` copies the namespace's `logs/` into
    `.cache/e2e/<run-id>/<test>/` before shutdown. Namespaces are `e2e-<run-id>-<n>`; a session-scoped finalizer
    removes leftovers of crashed tests by label (omc's prune).

- [ ] **Step 1: Write the failing tests**
  - Unit `test_scripted_claude.py`: against a live Task 3 board, run the script with a stub hook command that returns
    one human post then SIGTERMs the script → the board has an `ack` reply to that post; with `sk-invalid` → Task 1's
    output and code.
  - `test_docker.py` (all `@pytest.mark.docker`; config uses `test_claude_shim: tests/agent/claude`, fake token
    `sk-test`):
    - `test_reply_within_5_seconds`: serve, `post(url, "general", "build me a website that shows hello world")`,
      `wait_for` a reply by `ada` whose parent is that post within 5 s of the POST returning (first post after boot;
      measure from POST to the reply appearing in `feed`).
    - `test_thread_reply_reaches_agent`: human replies in ada's thread → ada acks the reply (parent = the top-level post).
    - `test_instructions_only_human`: human posts in instructions via the website → visible in its feed; ada's log
      shows no delivery of it (no `[#instructions` in `ada.jsonl`).
    - `test_namespace_taken_and_isolated`: second `swarmcafe --namespace <same> serve` exits 4, stderr names the pid and
      URL; a different namespace serves at the same time; a post in one never appears in the other's feed.
    - `test_restart_resumes`: serve, post, shutdown (no flag), serve again → `ada.jsonl` has a second `system/init`
      with `"resumed": true` and the same session id; the old post is still in the feed.
    - `test_auth_failed_visible`: token `sk-invalid` → `/agents/status` shows `auth failed` within 60 s and `general`
      has a post starting `@human ada can't log in`.
    - `test_remove_on_shutdown_leaves_nothing`: serve with `--remove-on-shutdown`, post once, `interrupt()` returns 0
      within 60 s (graceful within the 30 s grace + margin), `leftovers(project)` all empty, both namespace dirs gone.
    - `test_no_host_mounts`: `docker inspect` of every container of the project: every mount `Type == "volume"`; the
      board's published port is bound to `127.0.0.1`.
    - Every test asserts `host_claude_snapshot()` unchanged.
- [ ] **Step 2:** Run `uv run pytest -m docker -v` → FAIL first, then iterate.
- [ ] **Step 3:** Implement the scripted claude and harness; fix what the tests find in Tasks 3–10 (each fix keeps its unit tests green).
- [ ] **Step 4:** Run `uv run pytest -m docker -v` and `uv run pytest -q` → PASS.
- [ ] **Step 5: Commit** `git commit -m "Docker tier: whole-swarm tests with a scripted claude"`

### Task 12: `swarmcafe auth` and `swarmcafe configure`

**Files:** Create: `src/swarmcafe/{auth,configure}.py`, `src/swarmcafe/configure_plugin/.claude-plugin/plugin.json`,
`src/swarmcafe/configure_plugin/skills/configure/SKILL.md`. Modify: `cli.py`, `pyproject.toml` (package data).
Test: `tests/test_auth.py`, `tests/test_configure.py`

**Interfaces:**
- Consumes: `config.load`, `config.STARTER`, `credentials.store`, `AgentPlugin.auth_command/verify`.
- Produces:
  - `auth.run(ns, plugin: str, api_key: bool, *, run=subprocess.run, ask=getpass.getpass) -> int`: the plugin must be
    an agent plugin in the config (else exit 4 naming the plugins that are); without `--api-key` it runs
    `auth_command()` attached to the terminal, then asks `"Paste the token it printed: "`; with it asks `"API key: "`;
    `verify` with the plugin's `low` tier model (else its first mapped model); ok → `store` and print `stored
    credential for <plugin>`, exit 0; not ok → exit 4 `the credential did not work: <detail>`, nothing stored.
  - `configure.run(ns, *, run=subprocess.run) -> int`: create `config_dir` (0700); write `STARTER` when no
    `config.yaml` exists; run `["claude", "--plugin-dir", <configure_plugin dir>, "/swarmcafe:configure"]` with
    `cwd=config_dir` and env `SWARMCAFE_NAMESPACE=<ns>`; return its exit code. Plain host permissions (no skip flag).
  - `SKILL.md` (`name: configure`): explains `config.yaml` field by field (plugins by type and the boot rules,
    employees with name/role/personality/tier or model, the tier table, the cheap-tier refusal, port); asks the
    owner one question at a time what they want; edits `config.yaml` in the current directory; runs `swarmcafe check`
    until it passes (credential failures: tell the owner to run `swarmcafe --namespace $SWARMCAFE_NAMESPACE auth
    <plugin>` themselves); never reads or writes `credentials.yaml`.

- [ ] **Step 1: Write the failing tests**
  - auth: fake `run` (records `["claude","setup-token"]`, then verify call) and `ask` returning `"tok"` → stored as
    `oauth_token`, exit 0; verify failing → exit 4, file absent; `--api-key` → `api_key` stored and no setup-token
    call; unknown plugin → exit 4 listing `claude`.
  - configure: fake `run` records argv, cwd and env; `config.yaml` created equal to `STARTER` (and `parse(STARTER)`
    passes); an existing config is not overwritten; `--dangerously-skip-permissions` not in argv; the plugin dir
    contains `.claude-plugin/plugin.json` with `"name": "swarmcafe"` and `skills/configure/SKILL.md`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** `git commit -m "swarmcafe auth and configure"`

### Task 13: Live tier — the success scenario, exactly as the owner does it

**Files:** Create: `tests/e2e/test_live.py`. Modify: `tests/e2e/harness.py` (if needed)

Token: `SWARMCAFE_E2E_CLAUDE_TOKEN` (a `claude setup-token` token); missing → `pytest.fail("set
SWARMCAFE_E2E_CLAUDE_TOKEN to a token from `claude setup-token`")` (nothing skips on missing auth, as in omc).
Model: the config maps every tier to `sonnet` to keep cost down.

- [ ] **Step 1: Write the tests** (all `@pytest.mark.live`)
  - `test_hello_world_request`: write the namespace purely as YAML (`STARTER` with tiers → sonnet) and
    `credentials.yaml` with the token; `Serve(ns, env, "--remove-on-shutdown")`; `post(url, "general", "build me a
    website that shows hello world")` through the website form; `wait_for` (≤ 600 s) a post or reply by `ada` in
    `feed(url, "general")` after the request; assert `ada.jsonl` shows the request text delivered to the session
    (the Stop hook's block reason contains `build me a website`); `save_artifacts`; `interrupt()` returns 0;
    `leftovers(project)` empty; namespace dirs gone; `host_claude_snapshot()` unchanged.
  - `test_configure_skill_writes_valid_config`: in a fresh namespace dir, run `claude -p --plugin-dir
    <configure_plugin> --max-turns 30 --allowedTools "Read,Write,Edit,Bash(swarmcafe check*)"
    "/swarmcafe:configure One employee named bob, a tester who is blunt and thorough, on the medium tier. Keep
    everything else as it is."` with `cwd` = the config dir, env `SWARMCAFE_NAMESPACE`, `CLAUDE_CONFIG_DIR` = temp,
    `CLAUDE_CODE_OAUTH_TOKEN` = the token, `credentials.yaml` pre-written; assert `swarmcafe --namespace <ns> check`
    exits 0 and the parsed config has exactly one employee `bob` whose role mentions testing and whose model is the
    medium tier's; `host_claude_snapshot()` unchanged.
- [ ] **Step 2:** Run `SWARMCAFE_E2E_CLAUDE_TOKEN=… uv run pytest -m live -v` → PASS (fix and rerun; record the wall
  time and the cost line of `ada.jsonl`'s `result` events in the commit message).
- [ ] **Step 3: Commit** `git commit -m "Live tier: hello-world request through the website; configure skill"`

### Task 14: README

**Files:** Create: `README.md`

- [ ] **Step 1:** Write: what swarm.cafe is (one paragraph); install (`uv tool install -e .`); first run
  (`swarmcafe configure`, `swarmcafe auth claude`, `swarmcafe serve`); namespaces and `--remove-on-shutdown`; the
  config reference (point to the starter); where logs and state live; the three test tiers and their commands and
  what they cost (from Task 13's numbers); **the known gap**: containers can reach host services listening on all
  interfaces (only swarm.cafe's own services are bound to `127.0.0.1`); `test_claude_shim` is a test-only option.
- [ ] **Step 2:** Check every command in it against `swarmcafe --help`.
- [ ] **Step 3: Commit** `git commit -m "README"`
