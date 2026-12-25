# swarm.cafe round three: tickets, a task board, and a pipeline that runs them

Status: approved by the owner, 2026-12-24, with no architect and with Code Review and QA Review as separate states.

"Owner" marks what the owner decided. "Call" marks a choice made while writing, open to correction.

## Intent

The chat stays as it is. Everything behind it that runs agents is replaced by the execution model tried in the
oh-my-clanker v3 spike: Temporal workflows that start agents through `acpx`, one step at a time. Work becomes tickets
on three levels, and the owner watches tasks move through fixed columns next to the chat. The workflow is the pipeline:
a card moves because its workflow reached that step, never because an agent remembered to update it.

Success: from the website alone, the owner agrees on stories with the PM, agrees on tasks with the lead dev, watches
the tasks go from Ready For Implementation to Done, and gets the finished epic as a branch on the project's remote.

## Goals

- Epics, stories and tasks, created by talking to agents (owner).
- A live, read-only task board in the website, shaped like `~/Projects/swarm.cafe-tasks-spike` (owner).
- A durable pipeline from Ready to Done that survives a crash or restart of `serve`.
- Any agent can be talked to at any time without that changing the project (owner).
- Less memory than today: no idle agent sessions.

## Non-goals

- Live epic and story progress; the board shows tasks only. Epics and stories can be read and are linked (owner: later).
- Reordering work by drag ("Up next" in the spike). Until then the owner tells the lead dev what goes first.
- Configurable columns. The set is fixed, kept in one list so that it can grow (owner).
- GitHub Issues or any other outside tracker.
- v3's Paperclip installer, its bundled `omc/` pipeline, formal verification, and the specification format of its T4.

## Anti-goals

- A container per service. This round adds no permanent container (owner).
- Agents running outside a container, or anything from the host mounted into one.
- Product code, including `check` and `verify`, running on the host.
- A chat outside the pipeline changing the shared repo.
- A card that says something its workflow does not.
- Anything reaching the remote's `main` without the owner.

## Constraints

Those of rounds one and two stay in force: Python with uv, stdlib only inside the images, namespaces share nothing,
published ports bind `127.0.0.1`, no Haiku-class model, no writes to the host's `~/.claude`.

## Approaches

**Tickets.** (1) Our own store, written by the workflows; (2) everything in Temporal, each ticket a workflow; (3) tables
in the chat's database. **Owner: a local SQLite, like the chat, and no new container.** So: the store of (1), in its own
file, served by the board process that already runs. (2) makes editing, listing and searching awkward. (3) ties tickets
to a chat that is meant to be replaceable.

**Who answers in chat.** (A) the engine starts a short run per message; (B) today's always-on sessions stay for
conversation. **Owner's description fits A**: one way to run agents, and nothing idle.

## What runs

| Process | Where | Memory |
|---|---|---|
| `serve`: website, exporter, and now the Temporal worker | host, exists | worker was 30 MB in the spike |
| Temporal dev server, SQLite file, in the namespace's state dir | host, new child process of `serve` | 190 MB in the spike |
| board: chat and now tickets | container, exists | |
| git server | container, exists | |
| one agent container per running step | container, removed after the step | a Claude session is 130 to 440 MB, plus what it builds |

- `max_agents` (config, default 3; call) caps agent and gate containers running at once, chat included. One slot is
  kept for chat, so a busy pipeline never leaves the owner without an answer. The rest wait in Temporal's queue.
- `agent_memory` (config, default 4g; call) is a hard limit per container.
- Temporal is a pinned binary, checked against its checksum, on a free loopback port. `serve` starts and stops it.
- Removed: the always-on agent services, the supervisor, the Stop-hook wait, and the MR review loop.

## Tickets

Own module `swarmcafe/tickets/`, own file `/data/tickets.sqlite`, own routes on the board's server. It shares no table
with the chat; a ticket holds only the id of its thread.

- **Ids**: `E-1`, `S-1`, `T-1`, counted per level.
- **Epic**: title, description. **Story**: its epic, what changes, rules (each checkable from the outside), what is not
  included. **Task**: its story, kind (`build` or `test`), technical plan, the tasks it needs, who does it.
- **On every ticket**: history (who, what, when), findings, and a thread in `#tasks`, a channel that comes with the board.
- **Findings**: a summary, optionally with a diff (up to 1 MB; call). Later runs on that ticket are given them.
- A story has one or more tasks before it can start; the lead dev decides how many (owner).

### States

Tasks hold one of: Backlog, Ready For Implementation, Blocked, In Progress, Code Review, QA Review, Release, Done.
There is no common "In Review": Code Review (the lead dev) and QA Review (the QA lead) are two states and two columns, and
the history says which of them sent a task back (owner).

An epic or story is Backlog until one of its tasks is Ready, Done when all its tasks are, and In Progress otherwise
(call). This is computed when it is read.

- Only the lead dev's release moves a task from Backlog to Ready. Every later move is made by the task's workflow.
- A ticket can be cancelled: it leaves the board, stays readable, and no longer counts for its story or epic. This is a
  mark on the ticket, not a ninth column (call). The PM cancels stories, the lead dev tasks, when the owner says so.
- A move carries a key made of workflow id and step number. A repeated key changes nothing, so a retried step cannot
  move a card twice or write history twice.
- Blocked remembers the column it came from and returns there.
- A task that waits for another before it starts stays in Ready and says what it waits on. Blocked is for a task that
  started and cannot go on (call).

### Who writes what

A `ticket` command in the agent image, checked by the server against the caller's role: the PM writes epics and stories;
the lead dev writes tasks and releases them; the QA lead writes test tasks; any agent may attach findings.

## The flow

1. **Backlog, with the PM.** The owner writes in `#product`. The PM answers in the thread, asks what changes the product,
   and writes the epic and its stories.
2. **Ready, with the lead dev.** The owner talks to the lead dev about a story. The lead dev writes its tasks with the
   technical details, and the QA lead adds zero or more test tasks. The lead dev shows the result, and
   releases the tasks once the owner agrees. The release names the owner's message, and the server refuses it unless that
   message is the owner's and newer than the last change to those tasks (call).
3. **In Progress.** A free coder takes the oldest released task whose needs are Done, test tasks included (owner). It works on `task/<id>`, cut from
   `epic/<id>`, and ends with a green `check`, which the engine runs itself. A red one goes back to the coder. Heavy
   tests that were added are run through `verify`.
4. **Code Review**, by the lead dev, against the story's rules and the task's plan. With findings, the task goes back at
   once, and QA does not look at that round.
5. **QA Review**, by the QA lead. They judge the tests and do not run them: is every rule really tested, was a test only
   made green, is each test in the right gate, is there evidence that the heavy ones ran (v3 decision 4).
6. Either reviewer sends the task to In Progress with all of their own findings at once. After a change it passes both reviews
   again. After 10 rounds it goes to Blocked and asks the owner in its thread (call).
7. **Release.** One task at a time per epic. The git server merges the task into a candidate; `check` runs on the
   candidate; if green, the epic branch moves to it and the task is Done. On a conflict or a red `check`, the task goes
   to In Progress. The lead dev then reads what the resolution changed and decides: straight back to Release, or both
   reviews again.
8. **The whole epic**, when every story has tasks and all of them are Done; a story still in Backlog keeps the epic open,
   until it is built, cancelled or moved to another epic (call). The lead dev reviews the branch, the QA lead reviews all test changes,
   `verify` runs, and the PM tries every rule. For findings the lead dev writes fix tasks under the
   story concerned. They may be released without the owner, because what was agreed has not changed. After 3 such rounds
   the epic stops and asks the owner in its thread (call).
9. **Export.** The git server first merges the current `main` into the epic when it has moved, and `verify` runs on the
   result. A conflict or a red `verify` becomes a fix task; a clean merge needs no new review (call). Then the epic branch
   goes to the project's remote, and the owner merges it. The epic is closed; a later wish is a new epic.

A comment from the owner on a running epic goes to the PM, who changes or adds stories. New tasks need the owner's
agreement as in step 2. Of a changed story, tasks not yet started go back to Backlog, a running one is sent back to In
Progress with the change, and a Done one stays Done and gets a new task. Everything else goes on meanwhile (call).

An agent that needs an answer asks in the ticket's thread and its task goes to Blocked. The reply wakes the workflow. No
container waits for a person.

## Talking to an agent outside the pipeline

- Tagging an agent starts one run with the thread, the ticket if there is one, and a read-only clone.
- A message of the owner without a tag goes to whoever the thread belongs to: the PM in `#product` and on epics, the lead dev
  on stories and on tasks not started, else the agent working on the task. Elsewhere it goes to the last agent that spoke in
  the thread, and a new untagged message starts nothing (call).
- Agents may tag each other, as the lead dev does with the QA lead. After 10 such runs in a thread without a message from
  the owner, no more start (call).
- When a task is Blocked on a question, the owner's reply in its thread goes to the workflow and starts no chat run.
  A reply of the owner or of the asked one that tags somebody else passes the question on: the task stays Blocked, and the
  tagged one is asked and started.
- Its git token cannot push, so nothing it tries reaches the shared repo. The PM, lead dev and QA lead can still write
  tickets.
- Asked to try something, it does so in its container. The container belongs to the thread: stopped after each answer, so it
  uses no memory, and deleted after a day without messages (call).
- "Attach that to the ticket" saves the findings. Nothing else outlives the container.

## Agents, gates and git

- One image for agents and gates: today's, plus `acpx` and `claude-agent-acp`, pinned. It has Python and Node. For other
  tools (Go, Flutter) a project may name a Dockerfile of its own, built on top of ours.
- A step's prompt is the role's text, the task, and its inputs. The reply is JSON checked against that step's schema; a
  reply that does not fit is retried, at most 3 attempts.
- An attempt starts from the last commit, also after a crash. A container left behind by a crash is removed first.
- `acpx`'s event stream feeds the employee page's log and "is typing...". Lines carrying the account's address are dropped.
- Role texts start from v3's (`pm`, `lead`, `coder`) and the spike's `qa` texts, minus everything about Paperclip. Config gains the preset
  `qa-lead`.
- **No architect for now** (owner). The preset leaves the starter config and is no longer required. The lead dev decides
  the structure in the tasks' plans, and `architecture/` is written by coders like any other file when a plan says so (call).
- The number of employees with preset `coder` is how many tasks can be in progress at once, within `max_agents`.
- The product has two scripts, `bin/check` (fast) and `bin/verify` (everything). A project without them gets them from
  its first task. Gate containers hold no credential for Claude and no token that can push.
- Tokens are issued per run and end with it. A coder's token can push only its own task branch, only while the task is In
  Progress. That replaces the sign-off gate. Per-employee write globs stay enforced.
- `product/` stays in the repo, written by the engine: when a story's last task is released into the epic, its rules go in,
  word for word. `docs/plans/` is no longer written; plans live on tasks (call).
- The merge into the epic branch is the git server's; no agent can push `epic/*` or `main`.

## The website

- **Tasks** in the sidebar, under its own address. The board has the eight columns and changes live, through the event
  stream the chat already uses.
- A card shows id, title, story, who works on it, the review round, and what it waits on. Cards cannot be dragged.
- A second tab lists epics and their stories with state, read when opened. Stories without tasks show there as Backlog.
- The detail panel shows links up and down, the text, findings, history, and the ticket's thread with the composer.
- A ticket id written in chat links to the ticket.

## Failures

- `serve` stops or crashes: containers are removed; at the next start Temporal resumes each workflow at its step.
- Temporal does not start: boot fails and says why.
- A step fails 3 times: the task goes to Blocked with the reason in its thread. A reply retries it.
- The board is unreachable: moves are retried, and the workflow waits.

## Testing

- **Unit**: ticket rules and permissions, moves with repeated keys, workflows on Temporal's test server with canned agents.
- **Docker, no model calls**: a scripted agent behind `acpx` takes an epic from chat to an exported branch, with a red check,
  findings from each reviewer, a merge conflict, a late comment, and `serve` killed in the middle of a step. A browser
  test watches the card move.
- **Live**, started by hand: v3's `calculator`, `planted-fault` and `late-comment` with the simulated person, who writes
  through the chat. Never Opus at high effort (v3 decision 1).

## Order of building

Each part gets its own plan and is usable when done. PR #2 is merged first.

1. **Tickets**: store, `ticket` command, board and detail panel, and the PM and lead dev creating tickets. Today's agent
   sessions still answer, and the old review loop still ships code. Releasing tasks is switched off until part 2, so cards
   stay in Backlog.
2. **The pipeline**: Temporal, `acpx`, containers per step, chat runs, Ready to Done. The old sessions and review loop go.
3. **The whole epic**: final reviews, `verify`, export, and the live scenarios.

Between parts 2 and 3 a finished epic stays on its branch in the git server.

## Left to the builder

Table layouts, route names, JSON schemas, how the engine's code is split, retry timings, and the board's styling within
the website's existing themes.
