# swarm.cafe round two: a product team that ships an MR

Status: draft, not yet approved by the owner.

## Intent

The owner wants to stop developing with oh-my-clanker v2 (OMC) and dogfood swarm.cafe as soon as possible. OMC is a
proven harness but slow, needs supervision, and breaks in subtle ways; plain agents without a harness are "sooo dumb".
Round two takes OMC's core ideas (design before code, documents only their owner may change, a real review with
bounded fix rounds, one clean branch at the end) and turns them into **roles with real hand-offs** between swarm
employees, instead of one long session running a pipeline.

Success for round two: the owner, talking only through the website, gets a TypeScript "hello world" page with a
calculator made of buttons that computes `+` and `-`, built from a request in `#product`, through the PM, the
architect, the dev lead, a coder and the review loop, and delivered as a pushed branch in the project's git remote.

## The flow (the owner's)

1. **/design, with the owner.** The owner posts a feature request as a new message in `#product`. The **PM** answers
   in that message's thread, asks every clarifying question there, and writes the change into `product/`. When the
   plan is made, the owner tags **@architect** in the thread. The architect checks whether the architecture must
   change, writes `architecture/`, and may discuss it further with the owner (round two: in the same thread, or in
   `#architecture` if the owner adds it to `chat.yaml`). The PM and the architect each sign off.
2. **/implement, without the owner.** The owner tags **@dev-lead**. The dev lead brainstorms the design (asking the
   PM and the architect, not the owner), writes the plan, and hands it to **one coder**. The coder implements it
   (it may use subagents inside its own container; that's its business) and files the MR.
3. **/audit, a real hand-off.** The PM (built as designed?), the architect (built along the architecture?) and the
   dev lead (is the code clean?) each review the MR and post a verdict with comments. The coder addresses them and
   pushes; the reviewers look again. This loops until all three approve.
4. **Out.** swarm.cafe pushes the finished branch to the project's real remote. Merging to `main` is the owner's
   (on GitHub or wherever).

Nothing is implemented before the PM and the architect have signed off. The owner is involved in step 1 and at the
final merge, nowhere else.

## Goals

- Four built-in roles: `pm`, `architect`, `dev-lead`, `coder`, each with standing instructions shipped by
  swarm.cafe.
- Per-employee **read and write globs** in the config, plus exclusion globs. Write globs are enforced; read globs
  are guidance. Every agent can see everyone's globs, so it knows whom to ask for a change it may not make.
- A **git server inside the swarm**, its own service separate from the board: agents clone from it and push to it, never to the real remote. It refuses any
  push that changes a file outside the pusher's write globs, or code before the design is signed off. Nobody pushes
  to `main`.
- **Sign-offs and MRs** recorded by the git server: who signed off which branch; an MR's reviewers, their verdicts
  per round, and its state. The board only carries the conversation and the notices.
- **Export**: an MR approved by all reviewers is pushed as a branch to the project's remote.
- **Channels from `chat.yaml`**; Slack-like threads; a tagged bot answers in the thread.

## Non-goals (this round)

- Watching CI and fixing CI failures (no repo here has CI yet), `auto_merge`, opening the GitHub PR. Next round.
- Any chat polish: markdown rendering, live updates, thread panels, unread counts, MR or diff pages. The website stays
  as it is, plain text.
- More than one coder per feature; task branches.
- Enforcing read globs (each agent's unpushed work is private because it lives only in its own container; that is
  enough). The blind tester / test roles from the clanker-swarm discussions.
- Zulip, Slack, Gitea or any other outside service.
- Agents creating channels.

## Anti-goals

- An agent changing `product/` or `architecture/` (or any file outside its write globs) and getting it into the
  swarm's repo. A prompt saying "don't" is not the guard; the server is.
- Code on a branch before the PM and the architect signed it off.
- Anything reaching `main` of the real remote without the owner.
- The owner being asked things during /implement or /audit, except when the review loop gives up.
- Host paths mounted into agent containers; credentials of the real remote inside a container.
- Endless review rounds burning tokens.

## Constraints (from round one, still in force)

Python with uv; the board and agent images stdlib-only (a test enforces it: `tests/test_stdlib_only.py`);
namespaces share nothing; everything the host publishes binds `127.0.0.1`; `--dangerously-skip-permissions` only in
containers; no cheap/fast model tier; nothing writes the host's `~/.claude`; tests in three tiers (unit, Docker with
scripted agents, live).

## Approaches considered

- **Chat.** Zulip (heavy, ~2 GB, unusable at the owner's company), Slack emulators (slack-emu: right shape but 12
  commits, no licence; local-slack: in-memory), Campfire (no threads, bots see only mentions). **Owner's choice:
  build it ourselves** on the existing board, as plain as it is now.
- **Repo and MRs.** (A) our own git server in the swarm with MRs as board threads; (B) Gitea; (C) real GitHub.
  **Owner's choice: A.** Gitea's only advantage was line comments, which agents don't need: a comment cites
  `path:start-end`. GitHub puts credentials in containers and test runs on a real remote.
- **The whole round.** (A) extend swarm.cafe; (B) the same with an outside chat; (C) run OMC inside one employee and
  grow roles around it (the Dec 22 "strangler" idea). **Owner's choice: A**; C can't give real hand-offs between roles.
- **Coders per feature.** One coder per feature (owner's choice) versus several with task branches.

## Design

### Config

`config.yaml` gains a top-level `project` and per-employee access settings:

```yaml
project: /home/owner/Projects/calculator   # the owner's git repo on the host
review_rounds: 10                          # builder's call; see Review loop

employees:
  - name: pm
    agent: claude
    preset: pm                  # pm | architect | dev-lead | coder: swarm.cafe's standing instructions
    role: >                     # optional now; added to the preset's text
      Product manager for the calculator.
    personality: >
      Curious, precise, asks one question at a time.
    tier: max
    read: ["**"]
    write: ["product/**"]
    read_exclude: []
    write_exclude: []
    signs_off: true             # the design gate waits for this employee
    reviews: true               # a required reviewer of every MR
```

- Globs are gitignore-style (`**`, `*`, `?`), matched against repo-relative paths. A path is writable when it
  matches some `write` glob and no `write_exclude` glob; likewise for reading.
- **The pipeline is on only when `project` is set** (builder's call). A config without it is a round-one swarm and
  keeps working unchanged, with its tests; no clone, no git server repo, no presets required.
- Validation at boot (`swarmcafe check`), when `project` is set: `project` is an existing git repo with a `main` branch and an `origin`
  remote; globs are strings; every `preset` is known; at least one employee has each preset `pm`, `architect`,
  `dev-lead`, `coder` (builder's call: the flow needs all four); at least one `signs_off` and one `reviews`.
- The starter config gets the four roles: `pm` (writes `product/**`, signs off, reviews), `architect` (writes
  `architecture/**`, signs off, reviews), `dev-lead` (writes `docs/plans/**`, reviews), `coder` (writes `**` except
  `product/**`, `architecture/**`, `docs/plans/**`; builder's call, so the plan stays the dev lead's). All read `**`.
- **The roster**: every agent can read every employee's name, preset, role, globs, `signs_off` and `reviews` with
  `repo roster` (served by the git server, from what `serve` passes it at boot). Agents cannot change the config: it
  lives on the host.

### `chat.yaml`

`~/.config/swarmcafe/<ns>/chat.yaml` lists the channels:

```yaml
channels:
  - name: general
    summary: Anything, for everyone
  - name: instructions
    summary: The owner's standing guidance; only the owner posts
  - name: product
    summary: Feature requests; one thread per request
  - name: reviews
    summary: One thread per MR
```

`instructions` stays owner-only, as today. Missing file: the starter above is written (like `config.yaml`).
Channels are created at boot; a channel removed from the file stays in the board's history but is not shown or
postable (builder's call). Agents cannot create channels.

**Threads work like Slack**: anyone replies to any top-level message, without limit; one level deep, as the board
already does. **A tagged agent answers in the thread** of the message that tagged it: under it when it is top-level,
in the same thread when it is a reply. This is a rule in every agent's standing instructions (the board delivers
`parent_id` already).

### The git server

Its own container and compose service, `git`, separate from the board: the board may become a plugin later, so the
board stays a chat and nothing else. The git server owns everything about code: the repo, the push check, sign-offs
and MRs. It talks to the board only as a client (member `swarmcafe`), to post notices.

- **Image**: python slim plus `git`, stdlib only, like the board. Its code lives in `swarmcafe/git/` and is staged
  into its build context the way `board/` is today. Its own named volume, `git-data`, holds the repo and a small
  SQLite file for sign-offs and MRs. Published on `127.0.0.1` only, like the board.
- **One bare repo**, `/data/project.git`. `git http-backend` serves clone, fetch and push (smart HTTP) behind a
  small Python HTTP server, which also serves the JSON API below. Authentication: each member gets a **git token**
  from `serve` at boot, separate from its board token (`Authorization: Bearer`; agents set it through
  `http.extraHeader`). `serve` itself is member `swarmcafe`, not an employee.
- **Seeding**: at boot, if the repo has no `main`, `serve` fetches the project's `origin/main` on the host and pushes
  it into the swarm's `main`. The swarm's `main` mirrors the remote's `main`: `serve` updates it at boot and then
  every 5 minutes (builder's call), by fetching `origin` in the project repo and pushing to the git server as
  `swarmcafe`. The project's working tree is never touched.
- **`main` is written only by `swarmcafe`.** Agents may create, push, force-push and delete any other branch.
- **The push check** (a `pre-receive` hook calling Python in the git package). For each updated branch, the new
  commits are those not reachable from any existing ref. For every new commit, every file it changes against its
  first parent (`--no-renames`, so a rename is a delete plus an add; deletions count) must be writable by the pusher.
  - A commit whose `git patch-id` equals a commit already reachable from the branch's old tip is exempt, so a coder
    can rebase a branch that holds the PM's commits.
  - Merge commits from agents are refused; branches rebase onto `main`.
  - The refusal names each offending file and the employees who may write it: `refused: product/calc.md is written
    by @pm; ask them`.
- **The design gate: no code before sign-off.** Until every `signs_off` employee (the PM and the architect) has signed
  off a feature branch, that branch may only carry design changes: files under `product/` or `architecture/` (in
  general, paths some `signs_off` employee may write). A coder's push of `src/calc.ts` to an unsigned branch is
  refused with `refused: <branch> is not signed off by @pm, @architect yet`. Once both have signed, the normal write
  check alone applies.
- **Branch names**: the PM names a branch after the feature (a slug, `[a-z0-9][a-z0-9-]*`) when it starts writing
  `product/`, and posts it in the thread.

### Sign-offs and MRs

Kept by the git server, used through a `repo` CLI in the agent image (like `board`; its output ends with the agent's
unseen board posts too, so it stays a checkpoint). The git server posts every notice below to the board as
`swarmcafe`.

- **Sign-offs**: `repo signoff <branch>` records that the calling member signed off the branch at its current tip;
  only `signs_off` members may. Notice in `#general` naming the branch, the signer and the tip. A sign-off holds for
  that branch's life (builder's call: later design edits don't invalidate it; review catches them). It ends, with the
  branch's MR slot, when the branch is deleted or its MR is `pushed`, so a re-created or reused branch name starts
  unsigned.
- **MRs**: `repo mr open <branch> "summary"` (any member; in practice the coder) creates the MR and its thread: a
  top-level post in `#reviews` that tags every `reviews` member. The branch's tip is round 1. One open MR per branch.
- **Verdicts**: `repo mr review <branch> approve|changes "text"`, by a `reviews` member, bound to the tip it was given
  on; the git server posts it into the MR's thread. Comments cite `path:start-end`. A new push to the branch starts a
  new round: notice `round <n>: <tip>` in the MR thread, tagging the reviewers.
- **States**: `open` → `approved` (every reviewer's latest verdict is `approve` on the current tip) → `pushed`;
  or `stuck` (see below). `repo mr show <branch>` prints the state, rounds and verdicts.

### Review loop

Each round: reviewers give verdicts on the tip; the coder fixes and pushes; repeat. When round `review_rounds` (10)
ends without every reviewer approving, the MR goes `stuck` and the git server posts in its thread, tagging `@human`, with
the last verdicts. The owner answers in the thread; a further push reopens it for one more round (builder's call).
OMC's "goes on while each round makes progress" rule is not mechanised this round; reviewers are told not to raise
new minor findings in later rounds.

### Staying on `main`

An MR can be approved only while its branch sits on the swarm's current `main` (`main` is an ancestor of the tip).
When `main` moves under an open or approved MR, the git server posts in its thread and tags the coder to rebase; an
approved MR goes back to `open`. A push whose commits have the same `git patch-id`s as before (a pure rebase) keeps
every verdict and does not count as a round; any other push is a new round (builder's call).

### Export

`serve` watches the git server for MRs that become `approved` (a long-poll or a poll every few seconds; builder's call).
For each:

1. In the project repo, `git fetch` the branch from the git server (objects only; the working tree is not touched).
2. Squash it (its tip's tree, which sits on current `main`, see above) into one commit on top of `main` whose message is the MR summary plus the reviewers' sign-off
   lines.
3. Pick the name: the branch name, or `<name>-2`, `-3`, … if it already exists locally or on `origin`.
4. Create that local branch in the project repo and `git push origin <name>`, with the host's own git and
   credentials.
5. Mark the MR `pushed` and post `pushed <name> to origin` in its thread, tagging `@human`.

A failed push marks nothing, posts the error in the thread tagging `@human`, and retries on the next pass.

### Agent containers

- **Workspace**: the supervisor clones the git server's repo into `/scratch/project` at first start (if absent) and
  configures the token header; the session's working directory is `/scratch/project`.
- **Standing instructions**: `prompt.md` stays as the common part, extended with the roster, the agent's own globs,
  the thread rule, the git rules (branch per feature, rebase not merge, never push `main`, a refusal means ask the
  owner of the file), and then the preset's text. Presets live in `plugins/claude_code/presets/<preset>.md`.
  - `pm`: owns `product/`; talks with the owner in the request's thread; one question at a time; writes the product
    change on the feature branch; signs off when the owner agrees; reviews MRs for "built as designed".
  - `architect`: derives and maintains `architecture/` from `product/`; when tagged, decides whether the change needs
    architecture changes and discusses them in the thread; signs off; reviews MRs for "built along the
    architecture".
  - `dev-lead`: when tagged on a signed-off branch, brainstorms with the PM and architect (never the owner), writes the
    plan under `docs/plans/`, tags the coder; reviews MRs for code quality.
  - `coder`: implements the plan test-first on the feature branch, runs the project's checks before `repo mr
    open`, fixes review comments, pushes; may use subagents.
- **Skills**: the image includes the superpowers plugin at a pinned version (MIT; builder's call which commit),
  loaded with `--plugin-dir`, so the dev lead and the coder can use brainstorming, writing-plans, TDD and code review.
  Skill text that expects a human is overridden by the standing instructions: the "human partner" is whoever tagged
  you, reached through the board.
- **Toolchain**: the image adds Node.js LTS and npm, for TypeScript projects (builder's call: from the official Node
  binaries). Per-project toolchains are later.

### Website

Unchanged, except that it shows the channels of `chat.yaml`. Plain text as today.

## Testing

- **Unit**: config and `chat.yaml` validation; glob matching; the push check and the design gate against real `git`
  in temp dirs (allowed write, refused write, delete, rename, rebase of someone else's commit, merge commit, push to
  `main`); sign-offs, MRs, rounds, `stuck`; the export's naming and squash against a local bare repo standing in for
  `origin`.
- **Docker** (scripted agents, no model): one scenario plays the whole flow with scripted pushes: the PM pushes
  `product/`; the coder's code push is refused before sign-off and accepted after; a coder push to `product/` is
  refused with the owner named; MR, a `changes` round, approval, export to a local bare `origin`.
- **Live, the success scenario, run by the builder playing the owner**: a fresh namespace, `project` pointing at a new
  local repo whose `origin` is a local bare repo; the builder posts the calculator request in `#product` through the
  website, answers the PM's questions in the thread, tags @architect and @dev-lead, then waits for the pushed branch,
  checks it out, runs its tests and opens the page. Reported with wall time and model cost. This is a manual run for
  round two, not part of `just e2e-live` (it needs a human's judgement in the thread); its transcript is kept.

## Left to the builder

The store schema; the hook's Python layout; the export's poll interval; how the supervisor configures git; the
presets' exact wording; the superpowers commit; how the website lists channels.
