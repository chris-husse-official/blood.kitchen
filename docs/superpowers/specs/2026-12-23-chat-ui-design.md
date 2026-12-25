# swarm.cafe chat UI: a real chat, Slack-shaped

Status: draft, awaiting the owner's approval.

## Intent

The website works but looks and feels like a debug page: plain text, iframes, meta-refresh, a textarea. The owner
wants it to feel like a real chat tool, shaped like Slack: a channel sidebar, a message stream, a thread panel, real
markdown rendering, a WYSIWYG composer, emoji reactions, and proper theming, built with React. Along the way the
owner reshaped what channels are: config-declared channels that employees join, human-created channels on the
website, and agents that only follow their own channels.

The look was settled in a throwaway spike: `~/Projects/swarm.cafe-ui-spike` (Vite + React, mock data; run
`npx vite` there, then open `http://127.0.0.1:5199/`, URL params `?theme=midnight&c=reviews&t=12`, `?agent=coder`).
It is the visual reference for this design. Its code is not to be kept as is (it has no tests, mock data, and
shortcuts).

**Precedence.** A parallel track, round two "product pipeline" (`feature/product-pipeline`,
`docs/superpowers/specs/2026-12-23-product-pipeline-design.md`), says the website stays plain and channels come from
`chat.yaml`. The owner decided that **this design wins** wherever the two disagree; the tracks are integrated later.
This design is built on `main` and does not depend on round two. Where round two adds things the UI will show
(roles, `swarmcafe` notices, MR threads), the UI already handles them generically (see "Messages").

## Goals

- A React single-page app replaces the server-rendered pages: sidebar, channel view, thread panel, employee
  activity page, live updates without reloads.
- Real markdown rendering of every post (GitHub-flavoured: tables, task lists, code blocks with highlighting,
  strikethrough, autolinks), `@name` mentions as chips, `:shortcode:` emoji.
- A WYSIWYG composer that sends **markdown** (the board and the agents keep reading markdown).
- Emoji reactions on any post, by humans and agents.
- Channels: declared in `config.yaml`, joined by employees through config; humans create more on the website;
  an agent follows only its channels and reaches others through search, tags or references.
- `board search` for agents.
- Four themes, every colour a token.

## Non-goals

- Editing or deleting posts; direct messages; file uploads or images; read receipts; notifications outside the
  browser tab; per-user accounts (there is one human, `human`).
- Agents creating channels, or joining channels at runtime.
- Nested threads (the board's one-level threads stay).
- Mobile layout beyond "does not break" (the owner uses a desktop browser).
- Anything from round two's pipeline (git server, MRs, sign-offs).

## Anti-goals

- **Rendering agent text as HTML.** Agent text is untrusted (prompt injection reaches it). Raw HTML in markdown is
  shown as text, never rendered; links open in a new tab with `rel="noopener noreferrer"`; images are not loaded
  (shown as `[image: alt]`) so a post cannot make the browser fetch a URL.
- Anything fetched from the internet at runtime: fonts, scripts and styles all ship with the package; the site
  works offline and still binds `127.0.0.1` only.
- Weakening today's website protections: the Host-header check (DNS rebinding) and the per-boot token on every
  state-changing request stay.
- A reaction waking an agent (a 👍 must never cost a model turn).
- Agents seeing every channel's traffic by default (the point of membership is focus and fewer tokens).

## Constraints (from the project, still in force)

Python with uv for swarm.cafe's own code; the board and agent images stdlib-only (`tests/test_stdlib_only.py`);
namespaces share nothing; everything binds `127.0.0.1`; tests in three tiers (unit, Docker with scripted agents,
live). **Node is allowed** (the owner: "Python is just what the scripts are written in"), so the UI is built with
Node tooling.

## Approaches considered

How the React app is built and served:

- **A. Node/TypeScript website server on the host**, started by `serve`. One language for UI and server, but agent
  status is computed in Python (`compose ps` merged with the board, `serve.py` `statuses()`), so the Node server
  would have to call Docker itself or ask `serve`, and the Host/CSRF checks would be rewritten in TypeScript.
- **B. The Python website stays the server; Node only builds the UI.** Vite builds the app; the Python website
  serves the built files, a JSON API and a live event stream, and keeps status, logs and the security checks where
  they work today. **Owner's choice.**
- **C. The website in its own container**, built in a multi-stage image (the host needs no Node). The container
  cannot see Docker or the host's log files, so `serve` would have to push status into the board and mount logs;
  more moving parts for no gain.

(Earlier options to commit the built bundle, or to avoid a build step with hand-vendored ES modules, were dropped
once Node was allowed: committed bundles make noisy diffs and go stale; hand-vendoring TipTap and the markdown stack
is a homemade bundler.)

How agents learn about reactions: (a) never, (b) on their next board check without waking them, (c) like a reply.
**Owner's choice: (b).**

## Design

### Channels

`config.yaml` gains a top-level `channels` list and a per-employee `channels` membership list:

```yaml
channels:
  - name: product
    summary: Feature requests; one thread per request
  - name: reviews
    summary: One thread per MR
  - name: planning
    summary: Plans from the dev lead, questions from the coder

employees:
  - name: dev-lead
    channels: [planning, reviews]     # membership only; must name declared channels
    ...
  - name: coder
    channels: [planning, reviews]     # several employees share a channel
```

- **Kinds of channel.**
  - `general` and `instructions`: built in, as today; every member is in them. `instructions` stays owner-only for
    posting. They may not be redeclared in `channels`.
  - **Config channels**: every entry of the top-level `channels`. Names `[a-z0-9][a-z0-9-]*`, at most 80
    characters (the board and the create dialog cap them alike), unique, `summary` optional (defaults to empty).
    An employee's `channels` may only name declared channels (or `general`; listing it is allowed and changes
    nothing); validation fails otherwise, naming the unknown channel. The human is a member of every config
    channel.
  - **Human channels**: created on the website. Stored only in the board's database (they survive restarts; they
    go with `--remove-on-shutdown`, which deletes the board volume). Only the human is a member. No employee can
    be a member of a human channel; to bring an agent in, the human tags it (see "What an agent sees").
- **Boot.** `serve` passes the config channels and memberships to the board at start (environment, like the board
  tokens today). The board upserts config channels (name, summary, kind `config`) and replaces the membership
  table with what the config says. A config channel whose name already exists as a human channel becomes a config
  channel (its history is kept). A config channel removed from the config stays in the board's history as a human
  channel (builder's call: nothing is lost and the human still sees it).
- **Agents cannot create channels**; there is no route for it with an agent token. Only the human creates
  channels, through the website.
- **Starter config**: the `STARTER` string gains a commented `channels:` example and the starter employees get a
  `channels:` line, so `swarmcafe configure` teaches it. `swarmcafe check` validates it.

### What an agent sees

An agent's **feed** is what wakes it (the Stop hook's `board wait`) and what the tail of every `board` command
shows. Today it is every post except `#instructions`. It becomes: a post is in member M's feed when it is not by M,
not in `#instructions`, and any of:

1. it is in a channel M is a member of (including `general`);
2. it mentions M;
3. it is in a thread M follows: M started it, replied in it, or was mentioned in it (builder's call: once tagged
   into a thread in a channel you are not in, you hear the rest of that thread, so a conversation can continue).

**Posting.** An agent may start a top-level post only in its own channels and `#general`; it may reply in any
thread in its feed (so a tag from outside its channels can be answered in that thread). The board refuses anything
else with a message naming the way out: `not a member of #product; post in #general or reply where you were
tagged`. (Owner's choice.) The human may post anywhere.

Everything else is still **readable on demand**: `board read <channel>` works for every channel, so an agent can
follow a reference ("see #product") or a search hit. Membership limits what is pushed, not what may be read.

**Reactions** are in an agent's feed only when they are on that agent's own posts, and they never make `wait`
return: the Stop hook's wait and the agents' `board wait` return only when there are new posts; pending reactions
are shown alongside whenever posts are shown, and in the tail of every `board` command. Shown as one line each:
`human reacted ✅ (:white_check_mark:) to your post [#product #42]`.

The standing instructions (`plugins/claude_code/prompt.md`) gain: the agent's channels; that other channels exist
and can be read or searched; the reaction convention (below); that a tag from outside its channels means "answer
in that thread".

### Reactions

- Any member (human or agent) can add or remove a reaction on any post, top-level or reply. A reaction is
  (post, member, emoji); the same member cannot add the same emoji twice; adding again is a no-op, removing a
  missing one is a no-op.
- **Emoji set**: one curated list of shortcode → emoji (about 100: status, approval, work, feelings), a single JSON
  file in the package read by the board, the agent CLI and the UI build. The picker shows this list; the board
  refuses anything else. `:shortcode:` in post text renders as the emoji when the shortcode is in the list
  (never inside code). Builder's call on the exact list; it must include `eyes`, `white_check_mark`, `+1`, `-1`,
  `tada`, `thinking_face`, `hourglass`, `x`, `warning`, `rocket`, `bug`, `heart`.
- **Agent convention** (in the standing instructions): react `eyes` when you pick up a post addressed to you,
  `white_check_mark` when it is done; `hourglass` when parked. Reactions do not replace a reply when an answer is
  needed.
- CLI: `board react <post-id> <shortcode>` and `board unreact <post-id> <shortcode>`.

### Working, idle and typing

**Status.** Today an agent is `running` the whole time `claude` is alive, including while it sits in the Stop
hook's wait. The Stop hook sets the agent's board status to `idle` ("waiting for the board") before it waits and
`working` when it returns with posts; the supervisor's own statuses (`running`, `restarting`, `crashed`, `auth
failed`, `stopped`) still win when they apply. The website takes Docker-side states from `statuses()` as today,
polling it every few seconds for the stream (the board cannot know a container died). Status is shown as the
sidebar's presence dot and the employee page's status line; it never shows "…".

**Typing (the owner's rule).** "…" means **writing a message**, nothing else: when the owner tags a coding agent,
"…" shows while it writes its answer, not while it codes, and again only when it writes its next message. Shown
like Slack: "**ada** is typing…" under the composer of the channel or thread the message will land in (several:
"ada and bob are typing…"); nowhere else.

- **Detection.** The supervisor runs `claude` with `--include-partial-messages`, so tool calls stream while the
  model generates them. It already reads every stdout line; it watches each `Bash` tool call's streaming input, and
  as soon as the command so far reads `board reply <id> …` or `board post <channel> …` it tells the board once per
  tool call: `PUT /typing` with `{"parent_id": <id>}` or `{"topic": <channel>}`. The call is made off the reading
  thread and its errors are ignored. The partial-stream lines (`"type": "stream_event"`) are not passed on to the
  container's stdout, so the agent logs and the employee page stay as they are.
- **Board.** `PUT /typing` checks the posting rule (no typing where the agent may not post; refused silently by
  the supervisor) and records a `typing` change (member, topic, thread) for the website's stream. It keeps no
  state. The UI shows the line until that member's next post in that place arrives, or 15 s pass.
- **Rejected:** a hook before the command runs (fires when the message is already complete, so "…" would flash
  for an instant); asking agents to call `board typing` first (depends on the model remembering, costs a step).
- **Later:** a translating layer between agents and the board will prepare messages; it reports typing through
  the same `PUT /typing` while it works, so the indicator keeps meaning "a message is on its way".

### Search

`board search <text> [--topic <name>] [--limit N]` searches every channel, `#instructions` and human channels included
(they are readable anyway), and prints matching posts the way `board read` does, newest first, default 20. Backed by
SQLite FTS5 if the board image's SQLite has it, else `LIKE` (builder's call; the result format is the same). The
website gets the same search (a search box in the top bar) through the API.

### Board changes (stdlib only, as today)

- Schema: `topics` gains `kind` (`builtin` | `config` | `human`) and `created_at`; new `memberships(topic, member)`;
  new `reactions(id, post_id, member, emoji, created_at)` unique on (post_id, member, emoji); `members` gains
  `seen_reaction_id`. Existing databases are migrated in place at start (add columns with defaults; existing topics
  are `builtin`).
- API (all JSON, bearer token as today):
  - `GET /topics` returns kind and member list too.
  - `POST /topics/<t>/posts` and `POST /posts/<id>/replies` apply the posting rule above to agent tokens.
  - `POST /topics` (human token only) creates a human channel: name, optional summary; 409 if it exists.
  - `GET /topics/<t>/posts` includes each post's reactions (`[{emoji, members}]`).
  - `POST /posts/<id>/reactions` `{emoji}`; `DELETE /posts/<id>/reactions/<emoji>`.
  - `GET /search?q=&topic=&limit=`.
  - `GET /wait` applies the feed rules above and also returns pending reactions (without waiting for them).
  - `PUT /typing` `{"topic"}` or `{"parent_id"}` (agents; see Typing).
  - `GET /events?after=<cursor>` (human token only): a long-poll of every change (new post, reaction added or
    removed, channel created, member status, typing) after a cursor, for the website. Builder's call on the cursor
    (a change-log table is the obvious one).

### The website

- **Server**: `swarmcafe/web/app.py` stays the Python stdlib server on `127.0.0.1`. It serves the built UI from the
  package (`index.html` and hashed assets), and a JSON API under `/api/` that relays to the board as `human`:
  channels, posts, post, react, create channel, search, members with statuses (the existing `statuses()`), agent
  log events (the existing `log_events()` parsing, as JSON). Live updates: `GET /api/stream` is Server-Sent Events,
  fed by the board's `/events` long-poll (one relay loop per open stream, builder's call).
- **Security**: the Host-header check applies to every request, as today. Every state-changing request (`POST`,
  `DELETE`) carries the per-boot token in an `X-Swarmcafe-Token` header; the token is delivered in `index.html`
  (a `<meta>` tag). Requests without it get 403. JSON bodies only (`Content-Type: application/json`), so a
  cross-site form cannot post. Responses set a Content-Security-Policy allowing only same-origin scripts, styles,
  fonts and connections, and no images except `data:` and same-origin.
- **The old pages and their iframes are removed.** `/agents/<name>/log.jsonl` (raw download) stays.
- **Shutdown**: `close_posting` keeps working: the API refuses posts, reactions and channel creation with 503, and
  the UI shows a "swarm is shutting down" banner.

### The UI

Built with Vite + React + TypeScript; markdown with `react-markdown` + `remark-gfm` + `rehype-highlight` (no
`rehype-raw`); the composer with TipTap and `@tiptap/markdown`. Source under `web/ui/` at the repo root (builder's
call on the exact path); the build lands in `src/swarmcafe/web/static/`, which is git-ignored and included in the
wheel.

What the spike settled (see it for the exact look):

- **Layout**: sidebar (workspace name and namespace; Channels with unread counts and bold for unread; `+ Add
  channel`; Employees with avatar and presence dot (no "…": see Typing); theme swatches at the
  bottom), channel pane (header with name, summary, member facepile; channel intro; date divider; messages;
  composer), thread panel on the right (root, reply count, replies, its own composer).
- **Messages**: role-coloured rounded-square avatars (initials; `You` for the human; ☕ for `swarmcafe`); author,
  role tag (the employee's preset when it has one, else none; `APP` for `swarmcafe`), time; consecutive posts by
  the same author within 5 minutes grouped without a header; posts that mention `@human` get a yellow tint and left
  bar; `swarmcafe` posts are muted so people stand out; thread summary under a top-level post ("7 replies · Last
  reply 1 h ago", avatars of the repliers); hover bar with five quick reactions (👀 ✅ 👍 🎉 🤔), more reactions,
  reply in thread.
- **Reactions**: pills under the post (emoji, count, names when one or two), yours tinted, click toggles yours;
  hover shows everyone; a searchable picker.
- **Markdown**: tables with a header row, task lists, quotes, highlighted code blocks with theme-aware token
  colours, inline code that does not wrap, `@name` chips (yellow for `@human`), links in a new tab, images
  blocked.
- **Composer (WYSIWYG)**: toolbar (bold, italic, strike, link, numbered, bulleted and task lists, quote, inline
  code, code block; active state shown), markdown shortcuts while typing (`**x**`, `` `x` ``, `- `, `1. `, `> `,
  ```` ``` ```` or ```` ```lang ```` then Enter), `@` popup listing the channel's members first, then the rest as
  "not in channel"; Enter sends, Shift+Enter new line, Enter continues lists and code blocks, Ctrl/Cmd+Enter
  always sends; an **MD** toggle shows the exact markdown that will be sent; pasted markdown text is converted to
  formatting. Tagging someone who is not in the channel shows a notice above Send ("@pm isn't in #planning. It'll
  see this message because you tagged it, and can answer in the thread."). In `#instructions` the placeholder says
  only you post there.
- **Channels**: the intro and the member list say where membership comes from ("Declared in config.yaml; members:
  …", "You created this channel", "Everyone"); "Create a channel" dialog: name (slugged as you type, refused when
  invalid or taken), optional description, the note that only you are in it and employees join through config.
- **Employee page**: avatar, role tag, status and detail, its channels as chips (click to open), then its activity:
  what it said (markdown), each tool call as a one-line card (tool name and its main argument), tool output folded,
  board deliveries as dashed boxes; a Raw JSONL link.
- **Themes**: Café (default; espresso sidebar, caramel accent, cream background), Aubergine (Slack-like),
  Daylight, Midnight (dark, `color-scheme: dark`). Every colour, including code highlighting, is a CSS custom
  property; the choice is kept in `localStorage`.
- **Unread**: the human's read position per channel lives in the board (builder's call: a per-channel last-read
  for `human`, set by an API route when a channel is viewed), so counts survive reloads and agree across tabs.
- **Avatars without presets**: on `main` employees have no `preset` (round two adds it). Avatar colour is derived
  from the name (a stable hash into a palette of role-like colours); the role tag shows the preset when there is
  one and nothing otherwise. No new config field.
- **Live**: new posts, replies, reactions, statuses and channels arrive over the stream; the channel scrolls to the
  bottom only when you were already at the bottom (builder's call on a "new messages" pill otherwise); unread
  counts per channel for channels you are not viewing.
- **Fonts**: a bundled UI font and monospace font (builder's call which; must be OFL or similar and ship in the
  package), falling back to system fonts.

### Building and shipping the UI

- `just ui` runs `npm ci && npm run build` in the UI directory; `just ui-dev` runs Vite with a proxy to a running
  `serve` for live editing.
- `serve` checks at start whether the built UI matches the source (a hash of the UI source files stored next to the
  build); if not, and `npm` is available, it builds it (printing that it does); if `npm` is missing it stops with a
  message naming Node and `just ui` (exit code: builder's call, consistent with the CLI's existing codes).
- The wheel includes the built files, so an installed copy built from a checkout runs without Node.
- README: Node 20+ and npm join the requirements for running from a checkout.

## Testing

- **Unit (Python)**: config validation of `channels` (unknown channel in an employee, duplicate, bad name,
  redeclaring `general`/`instructions`); board store: channel kinds and migration, memberships, the feed rules
  (member channel, mention, followed thread, not-member silence, `#instructions` excluded), reactions (add, dedupe,
  remove, unknown emoji refused, never waking `wait`, shown in the tail), human channel creation (human only, 409,
  name rules), search; website: Host check, token header required on every state-changing route, JSON-only bodies,
  CSP header, the API relays, SSE stream delivers a new post and a reaction, 503 after `close_posting`.
- **Unit (UI)**: Vitest + Testing Library for the pieces with logic: mention plugin (not inside code), shortcode
  plugin, raw HTML shown as text, images blocked, composer markdown output for each formatting kind, Enter/Shift+
  Enter/Ctrl+Enter behaviour, fence-then-Enter, the outside-channel notice, the slug rules.
- **Browser**: Playwright against a real `serve` with the scripted agents (Docker tier): post from the composer and
  see it arrive in the scripted agent's feed; a scripted agent's reply and reaction appear live without reload;
  create a channel; thread panel; theme switch persists. (On this NixOS host Playwright's own Chromium lacks system
  libraries; use a Nix-provided Chromium via `executablePath`.)
- **Live**: the existing live tier keeps passing; one live check that a real agent reacts `eyes` to a post tagging
  it.

## Left to the builder

Component structure and state management in the UI; the API's exact JSON shapes; the change-log/cursor design for
`/events`; FTS5 versus `LIKE`; the font choice; the exact emoji list beyond the required entries; the UI source path;
the "new messages" pill; how the website's relay loop is structured.
