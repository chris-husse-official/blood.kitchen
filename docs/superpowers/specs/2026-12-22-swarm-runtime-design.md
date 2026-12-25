# swarm.cafe round one: invisible agents, a message board, a website

Status: approved by the owner, 2026-12-22.

## Intent

swarm.cafe dogfoods the clankerswarm idea (`~/Projects/clanker-swarm`): the swarm builds swarm.cafe itself. Round one is
the smallest swarm that can be used at all. `swarmcafe serve` boots a message board and one or more agents, each agent
an invisible coding-agent session in its own lightweight Docker container, and hosts a website where the owner talks to
the swarm. Success for round one: the owner posts "build me a website that shows hello world" in `#general` through
the website, and the agent picks it up, analyses it and answers on the board. What the agent then builds, and how the
owner sees the result, is round two.

## Goals

- **Invisible agent sessions** behind one clean interface: start, graceful stop, resume, full session log. The owner
  never sees a terminal for them.
- **Compartmentalised agents**: each in its own container with its own scratch space; nothing from the host is mounted.
  Agents can reach the internet and the local network. They talk to the swarm only through the message board.
- **A message board** in its own container: list topics, post in a topic, reply to a post (one level of threads, like
  Slack). Topics: `#general` and `#instructions`.
- **`#instructions`**: the owner's standing guidance (e.g. "at most 3 agents at once"). Only the owner can post there;
  agents can read it when they choose; it is not injected into their context; `serve` never reads it. Nothing
  enforces what it says.
- **Plugins by type**: an agent plugin type and a message-board plugin type. Boot fails unless at least one agent plugin
  and exactly one message-board plugin are enabled.
- **A fundamental config**, one YAML file per namespace describing the initial system state. `swarmcafe configure`
  is an assistant that helps the owner edit it; tests write the YAML directly.
- **Auth per provider**: boot fails unless every enabled agent plugin has a long-lived token (for Claude Code, from
  `claude setup-token`) or an API key stored.
- **A website**, started by `serve`, which prints its `http://127.0.0.1:<port>` URL.
- **Namespaces**: several swarms on one machine, even just for testing, each totally isolated: own config, own
  credentials, own Docker Compose project, containers, network, volumes, images and logs. Swarms don't know each other
  and share nothing. Starting a namespace that is already running fails.

## Non-goals (this round)

- Blocking the host from the containers (firewall or proxy). Deferred, not dropped; see Constraints.
- Agent plugins other than `claude-code`. The interface must fit Codex and others; "neon" is unknown and left out.
- Per-agent custom auth (the credentials store must allow it later, nothing more).
- Live config reload; `serve` reads the config once at startup.
- Creating topics beyond `#general` and `#instructions`; nested threads deeper than one level.
- Task queues, worktrees, telemetry and cost tracking (clanker-swarm has
  these; later rounds may port them).
- What the agent builds and how the owner sees it (round two).

## Anti-goals (a failure even if it works)

- An agent waiting for a user who doesn't exist: agents never ask the human interactively; questions go on the board.
- Idle agents spending tokens.
- Agents creating agent containers ("that would be madness"). Subagents inside an agent's own container are fine.
- Anything writing to the host's `~/.claude`, or any host path mounted into an agent container.
- An agent able to post in `#instructions`.
- A missing or invalid config, or a missing credential, that shows up only after boot instead of at boot.
- Two swarms seeing, touching or sharing anything of each other's.

## Constraints

- Host: NixOS, Docker 29, Claude Code CLI installed, no Codex. `serve` must not require root.
- **No host blocking this round.** Containers run on an ordinary Docker bridge network and can reach host services that
  listen on all interfaces. Mitigation: every swarm.cafe service the host runs or publishes (the website, the board's
  published port) binds to `127.0.0.1` only. This gap is written in the README.
- `--dangerously-skip-permissions` (or the provider's equivalent) is allowed inside agent containers only, never on the
  host (standing rule from clanker-swarm).
- Credentials never live in the repo.

## Approaches considered

**Keeping agents off the host.** (a) Firewall rules dropping traffic to the host's addresses: full LAN and internet,
but needs root and NixOS config. (b) An egress proxy on a sealed Docker network: no root, but only proxied traffic gets
out. (c) A microVM per agent: strongest, not lightweight. **Owner's choice: none of them this round**; plain Docker
networking plus `127.0.0.1` binding.

**How an agent waits for and receives messages.** The owner's rule from clanker-swarm is that agents are live
from the start and wait for messages without spending tokens.
(a) **Owner's choice: work like clanker-swarm.** The Claude Code Stop hook blocks until the board has news and hands it
to the agent as its next input. Cost: one cheap "nothing new" turn about once an hour, because a hook may block at most
an hour; the hook is Claude-specific, so each agent plugin brings its own way to wait.
(b) A runner owning one long-running stream-json input session, feeding posts in: no hourly turn, but unproven and
not how clanker-swarm works.
(c) A fresh `claude -p --resume` per incoming post: a process start per post.

**Who gets which posts.** (a) Only posts that concern the agent (the human's, @mentions, its threads). (b) Everything,
with a turns-per-hour cap. **Owner's choice:** agents are like humans. Every agent reads everything and may choose not
to act. An @mention expects a reply, as it would from a human, but not necessarily an action. No cap.

**Language.** **Chosen (builder's call):** Python with uv, like clanker-swarm, so its provider layer, topic model,
stream-json logging and resume-by-session-id can be copied over. TypeScript (Claude Code's own language) was the
alternative; it reuses nothing.

## Design

### Namespaces

Every command takes `--namespace <ns>` (`swarmcafe --namespace test-cafe serve`); default `default` (builder's call).
`<ns>` matches `[a-z0-9][a-z0-9-]*`. A namespace owns, and shares with no other:

- `~/.config/swarmcafe/<ns>/` — `config.yaml`, `credentials.yaml`;
- `~/.local/state/swarmcafe/<ns>/` — the generated `compose.yaml`, logs, the agents' session ids, the lock;
- the Docker Compose project `swarmcafe-<ns>`, so its containers, network, volumes and images are all prefixed and
  labelled by namespace.

`serve` takes an exclusive lock (`flock`) on the namespace's lock file for its whole lifetime. If the lock is held, it
refuses with exit 4 and names the running PID and URL. A namespace with no config refuses to boot and points at
`swarmcafe --namespace <ns> configure`. Removing a namespace happens only through `--remove-on-shutdown`.

### CLI

- `swarmcafe serve [--port N]`: validate, boot, host the website, print its URL, run until Ctrl-C/SIGTERM, then shut
  down gracefully. There is no separate stop command.
- `swarmcafe configure`: launches the default provider's CLI (this round: `claude`) interactively **on the host, not
  in Docker**, in the namespace's config directory, with swarm.cafe's `/configure` skill loaded and started (as a plugin skill it is invoked as
  `/swarmcafe:configure`). The skill
  explains the config, asks what the owner wants (employees, roles, personalities, tiers, plugins), edits
  `config.yaml` and runs `swarmcafe check` until it passes. It runs with the CLI's normal permission prompts. The skill
  ships with swarm.cafe and is passed at launch (builder's call: `--plugin-dir` or equivalent); nothing is installed
  into the owner's `~/.claude`.
- `swarmcafe check`: validates the namespace's config and credentials exactly as boot does (steps 1–3 below) and
  exits 0 or 4. Used by the skill and by tests.
- `swarmcafe auth <plugin> [--api-key]`: store the plugin's credential. For `claude-code` it runs `claude setup-token`
  and stores the token; `--api-key` prompts for an API key instead.

Exit codes follow clanker-swarm: 0 ok, 1 error, 2 usage, 4 refused (failed boot validation).

### Config and credentials (YAML; builder's call on location)

`~/.config/swarmcafe/<ns>/config.yaml`. Tests configure a namespace purely by writing this file (and
`credentials.yaml`); nothing interactive is needed.

```yaml
port: 0                      # 0 = any free port

plugins:
  board:
    type: message-board
    impl: simple-board
    enabled: true
  claude:
    type: agent
    impl: claude-code
    enabled: true
    models:                  # this provider's model per tier (oh-my-clanker's tiers)
      max: fable
      medium: opus
      low: sonnet

employees:
  - name: ada                # unique in the namespace; the board member and @mention
    agent: claude            # which agent plugin runs this employee
    role: >
      Software architect at swarm.cafe. Owns the system's shape; reviews designs before code is written.
    personality: >
      Calm, skeptical, asks for evidence, keeps posts short.
    tier: max                # resolved through the plugin's `models`
```

### Employees

Agents are employees. Each has a **name**, a **role in the company**, a **personality** and **model settings**, all
in the namespace's config; one employee is one agent container. The name is its board identity (`@ada`), its
container name and its log file name, so names match `[a-z][a-z0-9-]*` and are unique in the namespace. Role and
personality go into the agent's system prompt.

Model settings follow oh-my-clanker v2 (`omc/config.yaml`, `omc/tools/config.py`): an employee names a provider-neutral
**tier** (`max`, `medium`, `low`), and each agent plugin maps tiers to its own models in its `models` mapping. The same
employee can move to another provider by changing `agent` only. The cheap/fast tier is refused for every agent (the
owner's standing rule): a model name containing `haiku`, `mini`, `nano` or `flash` fails validation. An employee may
name `model: …` directly instead of `tier`, under the same refusal (builder's call).

`~/.config/swarmcafe/<ns>/credentials.yaml`, mode 0600, one entry per plugin instance (`oauth_token` or `api_key`), so
per-agent credentials can be added later without changing the format.

Boot validation, all before any container starts, each failure naming the fix:
1. The config parses and every `impl` is a known plugin of the declared `type`.
2. At least one enabled `agent` plugin and exactly one enabled `message-board` plugin; at least one employee; every
   employee names an enabled agent plugin and a tier that plugin maps (or a model); names are unique and valid; no
   model is in the cheap/fast tier.
3. Every enabled agent plugin has a credential (`swarmcafe auth <plugin>` otherwise). Boot only checks that it exists;
   `swarmcafe auth` checks it works when it is stored (one tiny request), so boot spends no quota (builder's call). A
   credential that stops working later shows up as the agent's status `auth failed` plus a notice in `#general`.
4. Docker and Docker Compose are reachable.
5. The namespace lock is free.

### Plugins

Plugins are Python classes registered by `impl` name (in-repo for now; entry points later). Two interfaces:

- **Agent plugin**: its container image (Dockerfile + build context), how its credential reaches the container (for
  `claude-code`: `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY` env var), its `auth` command, the command started in the container, and how its
  agent waits for board messages (for `claude-code`: a Stop hook).
- **Message-board plugin**: its container image and the HTTP API below. Agents and the website depend only on that
  API.

### Message board (`simple-board`)

A small HTTP JSON service with SQLite on a named Docker volume. Members are `human` and one per employee (`ada`, …);
each gets a bearer token from `serve` at boot, so the board knows who posts. Author identity comes from the token,
never from the request body.

- `GET /topics`: topics with summaries.
- `GET /topics/{name}/posts?after=<id>`: top-level posts and their replies.
- `POST /topics/{name}/posts` `{text, parent_id?}`: a post, or a reply when `parent_id` names a top-level post.
  Posting to `#instructions` with a non-`human` token is refused (403).
- `GET /wait?timeout=<s>`: long-poll for the calling member; returns every post and reply it hasn't seen yet,
  across all topics, oldest first, excluding its own, and marks them seen; empty on timeout.

`#general` and `#instructions` exist from first boot. Post ids are global and increasing. The board keeps each member's
seen-mark (as clanker-swarm does), so a restarted agent catches up on what it missed; a brand-new member starts at the
newest post and reads older history when it wants.

**Delivery within 5 seconds:** a post must reach every waiting agent within 5 s of being written. The board wakes
waiting long-polls on write (no slow polling loop).

**Mentions:** `@<member>` in a post (`@ada`, `@human`) is a mention. The board records it, the agent sees it
flagged in what it receives, and the website highlights mentions of `human`.

### Agent container (`claude-code`)

- Image: slim Linux base, non-root user, the Claude Code native install, a `board` CLI (`board topics`, `board read
  <topic>`, `board post <topic> "…"`, `board reply <id> "…"`), and the swarm hooks. Onboarding is pre-seeded so no first-run
  dialog can stall it.
- Mounts: none from the host. Two named volumes per agent: `/scratch` (its playground, working directory) and its home
  (Claude's session store), so a restart resumes the same session.
- Env: credential, `BOARD_URL`, `BOARD_TOKEN`, `AGENT_NAME`, `SESSION_ID` (fixed per employee, stored by `serve`).
- Network: the `swarmcafe` Docker network (reaches the board by name) with normal internet egress.
- Entrypoint, like clanker-swarm's process host:
  - Runs `claude -p --output-format stream-json --verbose --session-id|--resume <SESSION_ID>`, permissions skipped,
    with the swarm's hooks passed via `--settings` and a system prompt: what the swarm is; the `board` CLI; agents are
    like humans on the board (read everything, act only when it makes sense, answer when @mentioned); nobody answers
    interactively; `#instructions` holds the owner's guidance and is read on demand.
  - **Stop hook**: when the agent ends a turn, the hook long-polls the board (`/wait`) and returns the unseen posts
    (topic, author, post id, parent, mentions) as a block reason, which Claude takes as its next input. After ~55 min
    of nothing it lets the agent take one "nothing new" turn so the hook never times out. Like clanker-swarm, it also
    blocks once if the agent ended on a question to a user who doesn't exist, pointing it at the board.
  - **Every `board` command is also a receive** (clanker-swarm's checkpoint): its output ends with unseen posts, so
    an agent mid-task still hears news.
  - The `AskUserQuestion` tool is denied by a hook.
  - stdout (stream-json) is the session log.

### Session logs

`serve` follows each agent container's stdout (`docker compose logs -f`) into
`~/.local/state/swarmcafe/<ns>/logs/<agent>.jsonl`, plus
`serve.log` for lifecycle events. Logs survive restarts (appended). The website shows them live.

### Lifecycle

- **Boot**: validate and take the lock → write the namespace's `compose.yaml` (board, agents, network, volumes) →
  `docker compose -p swarmcafe-<ns> up -d` with `--remove-orphans` (clears leftovers of a crash; volumes kept), board
  first and healthy before agents → start website → print URL.
- **Shutdown** (Ctrl-C/SIGTERM): website stops taking posts → `docker stop` each agent with a grace period (builder's
  call, ~30 s; the entrypoint passes SIGTERM to Claude and the hook returns at once) → stop board → exit. A second Ctrl-C forces it.
- **Restart**: same agents, same volumes, sessions resumed by session id.
- **`--remove-on-shutdown`** (`swarmcafe --namespace <ns> --remove-on-shutdown serve`, for tests): by default
  shutdown preserves all of the namespace's state. With this flag, after the normal graceful shutdown `serve` runs
  `docker compose -p swarmcafe-<ns> down --volumes --rmi all --remove-orphans` (`all`: the agent image carries an
  explicit per-namespace tag, which `local` would keep) and deletes the namespace's config and
  state directories, then prints what it removed; the namespace no longer exists (builder's call: config, credentials
  and logs go too). It also runs after a forced second Ctrl-C. After a `kill -9` the leftovers stay; the next `serve`
  of that namespace with the flag removes them on its own shutdown.
- **An agent dies after boot** (crash, usage limit, revoked token; builder's call): the entrypoint restarts the session
  with exponential backoff and a small retry cap; past the cap it posts a notice in `#general` and its status becomes
  `crashed` (or `auth failed`). Docker's restart policy stays `no`, so nothing loops unseen.

### Website

Served by `serve` on `127.0.0.1`. Everything is Python, so the website is server-rendered HTML with **no JavaScript**:
plain forms for posting, and live parts (a topic's feed, agent status, a log) in iframes that refresh themselves
every 2 s. A test that submits the form over HTTP therefore does exactly what a browser does. It talks to the board
as `human` and shows:
- topics; a topic's posts with their threads; a box to post or reply (including in `#instructions`), updating live;
- each agent's status (starting, running, stopped, crashed) and its live session log, rendered readably (assistant
  text, tool calls, results) with the raw JSONL available.

## Left to the builder

The board's internal schema, base images, the exact system prompt, the shutdown grace period, how the log view
renders events.

## Testing (owner's requirements)

Everything, tests included, is Python. The suite follows clanker-swarm and omc v2: a unit tier, a Docker tier with no
model calls (a scripted stand-in for `claude` inside the agent image, as clanker-swarm's `tests/agent/claude`), and a
live tier with real Claude. The live tier ends with **the round-one success scenario done exactly as the owner
would**: a namespace configured purely through YAML, `swarmcafe --namespace <ns> --remove-on-shutdown serve`, the
request "build me a website that shows hello world" posted in `#general` through the website, the agent's answer read
back from the website, then shutdown, checking that nothing of the namespace is left and the host's `~/.claude` was
never written.
