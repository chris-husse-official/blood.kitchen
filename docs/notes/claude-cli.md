# Claude Code CLI spike (2.1.332) in a container

Observed 2026-12-22. Model `sonnet` (resolves to `claude-sonnet-5-5`). Tokens are never shown here.
Auth for the spike: the host's `claudeAiOauth.accessToken` only (read from `~/.claude/.credentials.json`, 423 min
left at start), passed as `CLAUDE_CODE_OAUTH_TOKEN` through the environment (`docker run -e CLAUDE_CODE_OAUTH_TOKEN`,
inherited, never on a command line). No credentials file mounted or copied.

## Step 1: install in `python:3.12-slim`, binary outside `$HOME`

```dockerfile
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates git jq && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 agent
USER agent
ENV HOME=/home/agent
RUN curl -fsSL https://claude.ai/install.sh | bash -s 2.1.332
USER root
RUN cp -L /home/agent/.local/bin/claude /usr/local/bin/claude && rm -rf /home/agent/.local /home/agent/.claude* \
 && /usr/local/bin/claude --version        # -> 2.1.332 (Claude Code)
USER agent
```

- The installer needs `curl` and `ca-certificates` (not in the slim image). Build took about 11 s.
- `~/.local/bin/claude` is a symlink to `~/.local/share/claude/versions/2.1.332`, one self-contained ~400 MB
  executable. `cp -L` to `/usr/local/bin/claude` works; the copy runs with no other files from `~/.local`.
- The installer prints a "~/.local/bin is not in your PATH" note; harmless once the binary is in `/usr/local/bin`.
- Delete `~/.local` and `~/.claude*` from the image layer so a fresh `HOME` volume starts clean.

## Step 2: first run with only `CLAUDE_CODE_OAUTH_TOKEN`

HOME was an empty named volume mounted at `/home/agent`, cwd `/`:

```
claude -p --output-format stream-json --verbose --dangerously-skip-permissions --model sonnet \
  --session-id <uuid> "say hi"
```

- Exit 0, reply `Hi! What can I help you with today?`. **No pre-seeded `~/.claude.json` is needed**, no
  `hasCompletedOnboarding`, no first-run prompt, no trust dialog. stderr empty.
- The CLI creates `~/.claude.json` itself (cached feature flags, `userID`; no `hasCompletedOnboarding`, no
  `oauthAccount`) and under `~/.claude/`: `projects/`, `sessions/`, `backups/`, `plugins/`, `remote-settings.json`,
  `policy-limits.json`.
- stream-json line types: `system/init` (carries `session_id`, `tools`, `slash_commands`, `apiKeySource:"none"`,
  `permissionMode:"bypassPermissions"`), `assistant`, `rate_limit_event`, final `result`
  (`subtype:"success"`, `result`, `total_cost_usd`, `num_turns`, `is_error`).
- `--session-id <uuid>` is honored (the init and the transcript file carry the supplied uuid). It must be a valid uuid.
- `--verbose` is required with `-p --output-format stream-json`.

## Step 3: invalid token (`CLAUDE_CODE_OAUTH_TOKEN=sk-invalid`)

Fresh empty HOME, same command as Step 2. **Exit code 1.** stderr is empty; everything is on stdout, as
stream-json lines (after `system/init`):

```
{"type":"system","subtype":"api_retry","attempt":1,"max_retries":10,"retry_delay_ms":625,"error_status":401,"error":"authentication_failed","session_id":"...","uuid":"..."}
{"type":"system","subtype":"api_retry","attempt":2,"max_retries":10,"retry_delay_ms":1181,"error_status":401,"error":"authentication_failed",...}
{"type":"assistant","message":{"model":"<synthetic>","role":"assistant","content":[{"type":"text","text":"Not logged in · Please run /login"}],...},"error":"authentication_failed","is_api_error_message":true,"api_error_status":401,"api_error_type":"authentication_error","api_error_origin":"first_party",...}
{"type":"result","subtype":"success","is_error":true,"result":"Not logged in · Please run /login","api_error_status":401,"api_error_type":"authentication_error","terminal_reason":"api_error","total_cost_usd":0,"num_turns":1,...}
```

(Only 2 retry events appeared; it gave up long before 10.) Run took about 2.4 s.

Without stream-json (`claude -p --model sonnet "say hi"`): stdout is exactly `Not logged in · Please run /login\n`
(the separator is U+00B7, bytes `c2 b7`), stderr empty, exit 1.

Suggested `AUTH_PATTERNS`: `Not logged in`, `Please run /login`, `authentication_failed`,
`"api_error_status":401`. Match the middle-dot-free parts to avoid encoding trouble.

## Step 4: Stop hook block keeps the `-p` session going: PASS

`--settings /mnt/spike/settings.json`:

```json
{"hooks":{"Stop":[{"hooks":[{"type":"command","command":"/mnt/spike/stop.sh","timeout":3600}]}]}}
```

`stop.sh` reads stdin, counts invocations, and for the first two prints
`{"decision":"block","reason":"HOOKMSG-<n>: reply with the single word PING<n>"}`, then prints nothing (allow); exit 0.
Prompt: `Reply with the word START.`

- The hook ran 3 times. A block's reason becomes the next user input and the model answers it. One `-p` process,
  one `result` line, `num_turns:3`, final `result` `PING2`.
- In stream-json each reason appears as a synthetic user message, before the model's reply:
  `{"type":"user","message":{"role":"user","content":[{"type":"text","text":"Stop hook feedback:\nHOOKMSG-1: reply with the single word PING1"}]},...,"isSynthetic":true}`
  Sequence: assistant `START` -> user (synthetic) `Stop hook feedback:\n<reason>` -> assistant `PING1` -> user
  `Stop hook feedback:\n<reason 2>` -> assistant `PING2` -> `result`.
- After the first block a `{"type":"system","subtype":"notification","key":"stop-hook-error","text":"stop hook problem · ctrl+o to see"}`
  line appears (once, though the hook exited 0 with valid JSON). Informational; do not treat as failure.
- Hook stdin JSON: `session_id`, `transcript_path` (absolute, `/home/agent/.claude/projects/-/<uuid>.jsonl`), `cwd`,
  `prompt_id`, `permission_mode`, `effort`, `hook_event_name:"Stop"`, `stop_hook_active` (false on the first call,
  true on the later ones), `last_assistant_message`, `background_tasks`, `session_crons`.
- Transcript: `$HOME/.claude/projects/<cwd with / replaced by ->/<session-uuid>.jsonl` (cwd `/` gives `-`). It is
  written during the run (53 lines after this one; 26 for the plain "say hi" run), `0600`, owner agent.
- `--resume <uuid>` (same HOME volume, new container, no `--settings`): exit 0, same `session_id` in every line, and
  the model answered `START` to "What single word did you reply with first in this conversation?". The resumed
  conversation continued in the same transcript file (it grew, no new file).

## Step 5: host-side check and `--plugin-dir`

Host, `CLAUDE_CONFIG_DIR=$(mktemp -d)`, token via env, cwd the temp dir:

- `claude -p --no-session-persistence --model sonnet "Reply with the word OK."` -> `OK`, exit 0. It printed
  `Warning: no stdin data received in 3s, proceeding without it ... redirect stdin explicitly: < /dev/null` to
  stderr: always give `-p` runs `< /dev/null` (or `docker run` without `-i`, which is already the case).
- `~/.claude` and `~/.claude.json` compared by path/mtime/size before and after (24815 entries): the credentials
  file and all config are untouched. The only differences were transcripts of other Claude sessions running on the
  host at the same time (other projects' `projects/*/*.jsonl` and their `subagents/`), none from this run.
  A snapshot diff on a busy host will show those; compare only what matters (`.credentials.json`, `.claude.json`,
  `settings*.json`, `plugins/`).
- The temp config dir received its own `backups/ plugins/ policy-limits.json* projects/ remote-settings.json sessions/`.
- Plugin: `plug/.claude-plugin/plugin.json` = `{"name":"swarmcafe","version":"0.0.1","description":"spike"}` and
  `plug/skills/configure/SKILL.md` (frontmatter `description:`; body "Reply with exactly the word CONFIGURED-OK and
  nothing else."). `claude -p --no-session-persistence --model sonnet --plugin-dir <plug> "/swarmcafe:configure"`
  -> `CONFIGURED-OK`, exit 0. So `/<plugin-name>:<skill-dir-name>` invokes a plugin skill in `-p` mode.

## Other findings

- `--dangerously-skip-permissions` only inside containers (init shows `permissionMode:"bypassPermissions"`; it did
  not refuse while running as uid 1000).
- A run costs about USD 0.02 on first call (cache creation of about 5.7k tokens), tiny prompts are cheap.
- Build host is NixOS: `#!/bin/bash` shebangs fail; use `#!/usr/bin/env bash` in host scripts.

## `--include-partial-messages` stream shape (verified 2026-12-23, Claude Code 2.1.332, sonnet)

Observed with `claude -p --output-format stream-json --verbose --include-partial-messages` on the host (throwaway
`CLAUDE_CONFIG_DIR`, token through the environment), prompt "run `echo hi; echo "board reply 7 ok"`". Between the usual
`system`, `assistant`, `user` and `result` lines come lines
`{"type": "stream_event", "event": <Anthropic Messages API streaming event>, "api_message_id": ..., "parent_tool_use_id": null, "session_id": ..., "uuid": ...}`
(`message_start` lines also carry `ttft_ms` and `thinking_display`). Per message: `message_start`, then per content
block `content_block_start` / `content_block_delta`… / `content_block_stop`, then `message_delta`, `message_stop`. The
complete `assistant` line is printed before the block's `content_block_stop`. A Bash call, verbatim:

```
{"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "id": "toolu_…", "name": "Bash", "input": {}, "caller": {"type": "direct"}}}
{"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": ""}}
{"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": "{\"command\": \"echo hi;"}}
{"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": " echo \\\"board reply 7"}}
{"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": " ok\\\""}}
{"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": "\", \"description\": \"Print two"}}
…
{"type": "content_block_stop", "index": 0}
```

Text blocks stream as `content_block_start` (`{"type": "text", "text": ""}`) and `text_delta` deltas. The input
JSON arrives in fragments (the first one empty); `command` comes first, then `description`; quotes inside the
command are escaped as `\"`.

The typing detector (`swarmcafe.agent.typing`) decodes the `command` string as far as it has arrived and fires on
`board reply <id> ` or `board post <topic> ` at the command's start or after an unquoted shell separator: in the live
tier a real agent wrote `board react 1 eyes; board reply 1 "Four."; board react 1 white_check_mark` as one Bash call.
The supervisor does not echo `stream_event` lines.
