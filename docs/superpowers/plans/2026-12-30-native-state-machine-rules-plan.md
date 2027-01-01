# swarm.cafe as one native program: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** swarm.cafe's whole product as one static program in Blood, with its workflow as machine files, without a user noticing anything but that
`clash` is gone.

**Architecture:** Machine files are turned into pure Blood functions, which the core and the proofs both use. One SQLite database per project
holds all state, behind the same schemas and migrations. Everything outside (Git, Docker, GitHub, models) is a `service` with a real and a scripted layer.
What the Python version says to the outside is recorded first, and the new program has to say the same.
The recordings in `tests/said` are never deleted or thinned out, not even in Task 15 (the owner's word): they take hours, and later tests in Blood are written from them. `checks/said.py` stays with them.

**Tech Stack:** Blood 0.0.26, SQLite 3.55.0 with FTS5, libcurl and OpenSSL, all linked statically with musl. Nothing stays in Python (see below).

**Spec:** `docs/superpowers/specs/2026-12-30-native-state-machine-rules-design.md` ("the record"). Where the two disagree, the record wins.

## The owner's direction of 2026-12-31

It wins over everything below and over the record.

- **Nothing stays in Python**: not the product, its tests, `checks/`, `migrations/`, `ci/`, `reviews/`, `website/`'s scripts or the scripted stand-ins. Only `omc/` stays as it is, since oh-my-clanker ships it.
- **What runs comes first.** Task 6 ends with an epic that goes from a wish to Done with scripted answers. Then Tasks 7 to 13 are built side by side, each agent in its own packages.
- **No new proofs, no versions broken on purpose, no review per task.** The recordings are the test, with the tests that each task names. One review at the end, in `/audit`.
- `just check` runs after each part and stays under 10 s on a quiet machine, without skipping anything by a hash.
- `just verify` takes less than 10 minutes on a quiet machine at the end. This is part of Task 15.
- The recordings in `tests/said` stay. `checks/said.py` becomes Blood with the rest.
- Until everything is called by a command, lint's rule `unwired_export` is off (`src/blood-lint.json`). Task 15 switches it on again and removes what nothing calls.
- Tasks 9 to 15 were ticked together after the switch. Not done as written: old tests weren't rebuilt one by one, and Steps 2 to 4 of Task 15 (databases recorded in the middle of an epic, `from_python`) rest on the 26 recorded databases, which are the same after both migrations. `verify` hasn't run yet: the owner looks at it first.
- Task 15 also ports the tools and tests named above. Where a task says `tests/native/*.py` or `pytest`, it's a Blood test instead.

## Global Constraints

- Blood is pinned to 0.0.26, and every download is checked against a SHA-256 in the repository.
- The product runs on Linux x86-64. Processors: Blood's default (x86-64-v3). Nothing is done for older ones.
- No part of the product needs Python, a compiler or a library on the user's machine, also not in the containers.
- Commands, options, words, exit codes, settings, the database and `#help` stay as they are. Only `clash` goes.
- No migration and no upgrade loses saved data. Saved history that names `clash` stays and is still shown.
- Tests in Blood are written anew from the rules and the names of today's tests. Python code isn't translated line by line.
- Nothing in any task calls a model or the real GitHub. `e2e-tests`, `github-tests` and `try-task` are built, never run for real.
- Rules are pure: no SQL, clock or I/O in `flow`. Only `store` has SQL that reads or writes the workflow's state.
- What depends on the system is only in the package `sys`.
- After a small change of a rule, all rule tests and scripted epics answer in about 5 seconds. `just check` takes less than 10 seconds and skips nothing by a hash (the owner's word: whatever takes longer goes to `verify`) at the end.
- The program's words for people are simple English, as in the Python version. Test data has no real names and no secrets.
- `docs/design/**` is only changed by `/apply-decision` (Task 15). A doubt that would change a rule goes through `/answer-doubt`.
- Until Task 15 the Python product and its tests stay unchanged and green, except for the hooks that Task 1 needs.
- Scratch files go to `.cache/<task>/`. No more than one build or test at a time among a task's own agents: parallel agents only edit.

## Review Focus

1. A settings file with `on`, `yes`, `010`, comments or a mistake in it: it's read as PyYAML reads it, and the message names the same line. Task 12.
2. The machine is switched off or the swarm killed while a merge, a push or a migration is half done: it goes on, and nothing happens twice. Tasks 8, 11, 14.
3. GitHub answers with a limit, half an answer, a redirect or HTML instead of JSON: the swarm waits or says what's wrong, and never takes it for "nothing there". Task 11.
4. File names and texts with spaces, line breaks, emoji or bytes that aren't UTF-8, in repositories and in agents' output: kept, never a trap. Tasks 8, 9.
5. A database from the Python version in the middle of an epic, with an open question for a model and a `clash`: opened, answered, finished. Task 15.

## File structure

The Blood workspace is `src/` (`src/workspace.blood`), beside `src/swarm_cafe`, which goes in Task 15. A package per part:

| Package | What it holds | Replaces |
|---|---|---|
| `lite` | SQLite, libcurl and OpenSSL through one C file each. `vendor/` is git-ignored, filled by `checks/blood.py` | `sqlite3`, `requests`, `cryptography` |
| `machines` | the generator, a command. Reads `flow/spec/*.machine` | `checks/document.py`, `translate.py` (parts) |
| `flow` | `types.blood`, `facts.blood` (questions to `Facts`), `spec/*.machine`, `made/*.blood` (generated), `order.blood`, `ask.blood` | `workflow/` |
| `proof` | the models of `workflow.tla` and `epics.tla`, the shapes, the broken workflows | `checks/{tlc,shapes,broken,compare,replay}.py` later |
| `store` | opening, locks, migrations, loading `Facts`, saving effects. The SQL files move here in Task 15 | `store/`, `projects/store.py` |
| `core` | steps, hand-ins, runs, releases, waiting, what is shown and told, the scheduler | `core/`, `scheduler/` |
| `chat` | messages, waking, sessions, search | `chat/` |
| `sys` | processes, locks, files, terminal, clock, paths, certificates | |
| `repo` | Git, worktrees, epics' branches, LFS | `repo/` |
| `run` | Docker, images, agents, gates, slots, CI, releases | `runner/` (parts), `inside/` (the swarm's end). `runner/{talk,agent,alone}.py` are in `channel` and `agent` |
| `inside` | the second program, for containers | `inside/` |
| `hub` | merge requests: the interface, the stand-in, GitHub | `connectors/` |
| `projects` | settings, imports, adoption, archive, accounts, `#help` | `projects/`, `settings.py`, `home.py` |
| `roles` | the requests to each role and the questions to models | `runner/roles/`, `runner/{request,decide,wake}.py` |
| `app` | the outer loop, the watching process, all commands | `cli.py`, `src/swarm_cafe/talk.py`, `runner/{swarm,service}.py` |
| `tests` | the one test program, scripted layers, players | `tests/` for the product |

---

### Task 1: Record what the Python version says to the outside

Complexity: high

**Files:**
- Create: `tests/support/recorder.py`, `tests/said/` (the recordings), `tests/said/README.md`, `checks/said.py`, `tests/checks/test_said.py`
- Modify: `tests/support/fake_github.py` (a `main()` that serves by itself), `tests/support/swarms.py`, `tests/support/scripted_agent.py` only where a hook is needed

**Interfaces:**
- Produces: `recorder.recording(name: str) -> ContextManager[Recorder]`. It writes `tests/said/<name>.jsonl`, one line for each thing said:
  `{"to": "github|command|agent|model", "what": {...}, "answer": {...}}`, in the order in which it happened, per run of an agent.
- Produces: `checks.said.plain(line: dict) -> dict`, which replaces IDs, times, tokens, ports, commit hashes and temporary paths with numbered names (`<commit 1>`),
  the same name for the same value. `checks.said.differences(old: Path, new: Path, allowed: Path) -> list[str]`.
- Produces: `python -m tests.support.fake_github --repository <path> --port 0 --script <file>` prints `{"address": …}` as its first line. The script file has one JSON per line, whose
  `do` is the name of a public method of `FakeGitHub` (`comment`, `review`, `check`, `ends`, `push`, `slow`, …) with its arguments, read from standard input when the file is `-`.
- Produces: `python -m checks.said record [name…]`, with `--again` to record into `.cache/` and compare with what is committed, and `python -m checks.said compare <folder>`.
  It sets `GIT_CONFIG_GLOBAL` to `tests/support/gitconfig` and `GIT_CONFIG_NOSYSTEM=1` as `tests/conftest.py` does, so that this machine's name and address never get into a recording.

- [x] **Step 1: Write the failing tests** in `tests/checks/test_said.py`:
  - `test_the_same_value_gets_the_same_name`: two lines with the commit `"a"*40` and one with `"b"*40` give `<commit 1>`, `<commit 1>`, `<commit 2>`.
  - `test_a_changed_word_in_a_prompt_is_a_difference`, `test_another_header_is_a_difference`, `test_an_order_that_doesnt_matter_isnt_a_difference` (two runs that overlap).
  - `test_nothing_recorded_looks_like_a_secret`: no line in `tests/said/` matches `gh[pousr]_|github_pat_|sk-ant-|BEGIN .*PRIVATE KEY|eyJ[A-Za-z0-9_-]{10,}\.`, and no home folder or mail address but `@example.com`.
  - `test_two_recordings_of_the_same_epic_are_equal`: `plain()` of two runs has no differences.
- [x] **Step 2: Run** `uv run --frozen python -m pytest tests/checks/test_said.py -q`. Expected: fails, `checks.said` doesn't exist.
- [x] **Step 3: Build the recorder.** It wraps the connector's HTTP session, `subprocess`, the agent's two streams and the question to a model, in the tests' support code, not in the product. Of the environment only the names are saved.
- [x] **Step 4: Make `fake_github.py` a program** with the interface above. The tests that use it as a class stay as they are.
- [x] **Step 5: Record** each scripted epic of `tests/epics`, `tests/docker/test_whole_epic.py` (with the stand-in for containers) and `tests/runner/test_on_github.py`, `test_from_a_wish.py`, the whole of
  `tests/connectors/suite.py` on GitHub, the sign-ins (`test_github_login.py`, `test_login.py`), an import, an adoption, every role's request, every question to a model, and waking.
  Also what goes wrong: limits (403 and 429 with `retry-after`), 500, a closed connection, half a JSON, unknown fields, an agent that dies in the middle of a line.
- [x] **Step 6: Record how settings are read**: `tests/said/yaml/*.yaml` with PyYAML's result or its error and line beside each, at least one for each of `yes no on off y n ~ null 010 0x1f 1_000 1:30 .5 1e3 2026-12-30 "quoted" |, >, anchors, a double key, a tab, a wrong indentation, an empty file`.
- [x] **Step 7: Record how the core decides**: for each of `tests/core/test_random_releases.py`'s and `checks/compare.py`'s small shapes, the hand-ins, the transitions taken with every answer and its reason, and a dump of all tables (`tests/said/core/*.jsonl.gz`).
  Those shapes have repositories that don't need each other. So also record the releases of `tests/core/test_release_tasks.py` in which one needs another: one more repository is changed before the first merge, and one half way, each with and without a dev lead's plan.
- [x] **Step 8: Run** the tests of Step 1 and `uv run --frozen python -m checks.said record --again`. Expected: pass, and `no differences`.
- [x] **Step 9: Commit** `tests: record what the swarm says to GitHub, models and programs`.

### Task 2: The toolchain, the C libraries, and Blood in the gates

Complexity: high

**Files:**
- Create: `checks/blood.py`, `tests/checks/test_blood.py`, `src/workspace.blood`, `src/lite/{package,lite,web,sign}.blood`, `src/lite/{shim,web}.c`, `src/tests/{package,main}.blood`
- Modify: `checks/run.py`, `omc/bin/build`, `.github/actions/setup/action.yml`, `.gitignore`, `docs/implementation/build-order.md`, `checks/rules.py`

**Interfaces:**
- Produces: `checks.blood.ready() -> Path` (downloads Blood, the C sources and the musl sysroot into `.cache/blood/`, checks their hashes, builds the libraries once per hash into one archive, returns the program `blood`);
  `python -m checks.blood <words…>` runs it; `python -m checks.blood tests [--only <text>]` (with the same Git identity as `tests/conftest.py`); `python -m checks.blood release <file>` builds the static program.
- Produces, in `lite`: `open(path: str) -> Db`, `Db.script(sql: str)`, `Db.rows(sql: str, args: Vec<Val>) -> Vec<Row>`, `Db.run(sql: str, args: Vec<Val>) -> i64` (the new row's ID), `Db.transaction(work)`, `Db.twin() -> Db`,
  `enum Val { Null, Int(i64), Text(str), Bytes(Vec<u8>) }`, all `fails { Refused }` with `struct Refused { code: i32, why: str }`;
  `web.ask(r: Request) -> Response fails { NoAnswer }`; `sign.rs256(pem: str, text: Vec<u8>) -> Vec<u8> fails { BadKey }`.
- Produces: the test program: `test "[R4.8-1] a name in words" { … }`. A rule's ID in brackets marks its test, several are allowed. It's `blood test` with `--only`, each test apart from the others, and what failed with its reason, exit code 1.
- Produces: `checks.rules.tests()` also reads `src/**/*.blood`: rules from the brackets, `<Assumption> is refused` for a constraint's test.

- [x] **Step 1: Write the failing tests** in `tests/checks/test_blood.py`: a wrong hash is refused and leaves no file; a failing Blood test makes the part red and names the test; a trap in one shard is red for that shard and the others still report; a shard that is silent for 60 seconds is ended and red;
  a rule in brackets counts as tested; a second build without changes starts no compiler.
- [x] **Step 2: Run** `uv run --frozen python -m pytest tests/checks/test_blood.py -q`. Expected: fails, no `checks.blood`.
- [x] **Step 3: Implement `checks/blood.py`** with `checks.download.fetch`. curl is built without libpsl and brotli, only HTTP(S), with OpenSSL. SQLite's flags: `-DSQLITE_ENABLE_FTS5 -DSQLITE_THREADSAFE=2 -DSQLITE_DQS=0 -DSQLITE_OMIT_LOAD_EXTENSION`. Tests use `BLOOD_DEV_BACKEND=x64`, `--dev`, `--slot`.
- [x] **Step 4: Write `lite`** and its tests: both of today's schemas load; a refused insert gives `no-state-without-history`; text with a zero byte, emoji and 10 MB come back equal; a transaction that fails leaves nothing.
- [x] **Step 5: Test HTTPS and signatures** against a server on this machine with an authority made for the test: right, expired, for another host, and by an unknown authority; a redirect to another host doesn't take the token along; a signature is byte for byte the one of `openssl dgst -sha256 -sign`.
- [x] **Step 6: Add the parts** `blood-tests` (lane tests, `check`), `blood-build` (short, both) and `blood-lint` (`blood check` and `blood lint`, short, both) to `checks/run.py`, and the static program to `omc/bin/build`. CI's setup gets Clang 16 or newer and the cache `.cache/blood`.
- [x] **Step 7: Run** `python -m checks.blood tests` and `python -m checks.blood release .cache/task-2/swarmcafe && docker run --rm -v "$PWD/.cache/task-2:/p" busybox /p/swarmcafe --version`. Expected: all green, a version is printed.
- [x] **Step 8: Commit** `swarm: build and test Blood beside Python`.

### Task 3: The machine files and their generator

Complexity: high

**Files:**
- Create: `src/flow/spec/{epic,story,task}.machine`, `src/flow/{package,types,facts,ask,order}.blood`, `src/machines/{package,main,read,cases,write}.blood`, `src/flow/made/{epic,story,task}.blood`, `src/flow/made/{workflow.json,workflow.md}`, `src/tests/machines.blood`, `src/tests/flow.blood`

**Interfaces:**
- Consumes: `python -m checks.blood`, the recordings of the core (Task 1, Step 7).
- Produces: `flow.Facts` (a plain value with the fields of today's `Facts` in `workflow/types.py`, the same names), `flow.Ticket`, `flow.State`, `flow.Level`, `flow.Effect`.
- Produces: `struct Answer { applies: Option<bool>, reason: str }`, `enum Taken { Move(Transition), Stays(str), Waits(Vec<str>), Impossible(str) }`,
  `struct Choice { taken: Taken, asked: Vec<(str, Answer)> }`, `ask.choose(f: Facts) -> Choice`. `Waits` holds the names of the transitions that a model has to decide.
- Produces: `struct Transition { name: str, source: State, target: Target, effects: Vec<Effect>, new_visit: bool }`, `enum Target { To(State), WhereItWas }`.
- Produces: `python -m checks.blood machines [--check]`. `made/workflow.json` has per level: states (sentence, explanation, assumptions), transitions (source, target, effects, sentence, and for a model `applies_when`, `doesnt_apply_when`, `examples`).

- [x] **Step 1: Write the failing tests** in `src/tests/machines.blood`, each with a small machine file: a missing case is refused with the text `QaReview: no line applies when reviewed, clean, not requires_ci`; two lines for one case; a combination under `never` is left out; an unknown and an unused name;
  a state that can't be reached or can't reach the end; a missing sentence; `next` in the last group; a shared group for two states is checked in both.
- [x] **Step 2: Run** `python -m checks.blood tests --only machines`. Expected: fails to build, no package `machines`.
- [x] **Step 3: Build the generator.** The form of the files is that of the record's section 7. It's read with a small reader of its own, not a YAML package. It writes only when the hash of its inputs has changed.
- [x] **Step 4: Write the three machine files** from `docs/implementation/workflow.md` and `src/swarm_cafe/workflow/{epic,story,task,shared}.py`. The order of the groups follows the priorities there. For each pair without a priority the file says in a sentence why one comes first (stop before go, a person before an agent). The texts for models come from `runner/texts/transitions.toml` word for word.
- [x] **Step 5: Write `facts.blood`**: each fact is `fn <name>(f: Facts) -> Fact`, `struct Fact { is: Option<bool>, why: str }`. The reasons are today's, word for word, since they are saved and shown.
- [x] **Step 6: Test `choose`** in `src/tests/flow.blood`: for every recorded decision of Task 1 the same transition is taken, with the same answers and reasons for all others, except where `clash` applied; those are listed in `tests/said/allowed.toml` with the line of the machine file that decides them now.
  Also: an undecided model holds back later groups and not earlier ones; a line that is the same whatever the model says is taken; a `never` that turns up gives `Impossible` and nothing moves; every transition of `workflow.md` is reached by a test.
  For `order.blood` the tests have the names of `tests/workflow/test_order.py`, with its 200 random plans.
- [x] **Step 7: Run** `python -m checks.blood tests --only flow` and `python -m checks.blood machines --check`. Expected: green. Note the time from a changed line of a rule to the answer. It has to be under 5 seconds.
- [x] **Step 8: Add the short part** `machines` (`--check`) to `checks/run.py`. **Commit** `workflow: the machines as files, and what is made from them`.

### Task 4: The proofs

Complexity: high

**Files:**
- Create: `src/proof/{package,main,model,epics,shapes,broken}.blood`, `tests/checks/test_proofs.py`
- Modify: `checks/run.py`, `checks/broken.py` (only read by the test)

**Interfaces:**
- Consumes: `flow.ask.choose`, `flow.Facts`, the generated transitions.
- Produces: `python -m checks.blood prove <shape>|finishes <shape>|broken <Assumption>|epics` prints `{"states": n, "steps": n, "verdict": "proved|violated|unknown", "assumption": …, "way": […]}`.
- Produces, used again by Task 5: `Model.of(shape)`, `proof.start(shape: Shape, approval: flow.Approval) -> State`, `proof.offered(m: Model, s: State) -> Vec<Act>`, `proof.next(m: Model, s: State, a: Act) -> Option<State>`, `proof.facts(m: Model, s: State, ticket: u32, open: Open) -> flow.Facts`.

- [x] **Step 1: Write the failing test** `tests/checks/test_proofs.py`: the states of the four shapes are 12,628, 58,861, 10,156 and 2,379,839 and of both searches for `EpicFinishes` 11,903 and 953,274, those of `epics.tla` are what TLC says (run once with `checks.tlc`, then written into the test), and `broken` gives each of the 26 names of `checks/broken.py`.
- [x] **Step 2: Run** it. Expected: fails, no `prove`.
- [x] **Step 3: Build the model** from the state of `workflow.tla`. A step takes a hand-in and the transition after it as one, where TLA+ does. What the state doesn't hold (`Open`) is tried with every possible value. An action that changes nothing isn't offered. For the comparison with TLC, `clash` is a switch of the model, off in the product.
- [x] **Step 4: Port `epics.tla`** in the same way.
- [x] **Step 5: Port the 26 broken workflows**, each as one replaced fact or line. Without `clash`, `EpicNeverStuck` gets the same mistake in `interfered`.
- [x] **Step 6: Run** `test_proofs.py` with and without the switch. Expected: all counts equal with it; everything proved and every broken one caught without it. The numbers without it go into the test too.
- [x] **Step 7: Add the heavy parts** `proofs-states`, `proofs-finish`, `proofs-broken` (lane computation, both gates) with their inputs. The one with 2.4 million states needs 700 MB: one at a time.
- [x] **Step 8:** If one assumption isn't proved or one broken workflow isn't caught after the port was checked against `workflow.tla`, write it into the plan's Task 15 (TLA+ and TLC stay, without `clash`), and say so in the task's report. **Commit** `workflow: prove the machines themselves`.

### Task 5: The store

Complexity: high

**Files:**
- Create: `src/store/{package,open,lock,chain,migrate,facts,save,shared}.blood`, `src/tests/{store,constraints,migrating}.blood`, `src/proof/through_sql.blood`
- Modify: `checks/run.py`

**Interfaces:**
- Consumes: `lite`, `flow.Facts`, `proof` (Task 4). It reads the SQL files where they are, `src/swarm_cafe/store/` and `projects/shared*`; they are built into the program.
- Produces: `Store.open(path: str, holder: str) -> Store fails { InUse, NewerSchema, OlderSchema, WithdrawnSchema, MigrationFailed }`, `Store.empty() -> Store` (in memory, a copy of a ready one), `Store.transaction(work) fails { Refused }` with `struct Refused { assumption: str }`,
  `reading(path) -> Store` for a second reader, `CommitFacts.{add, of}` as in `store/commits.py` (the one second writer: a connection of its own, saved before the branch moves), `facts.load(db: Db, ticket: i64, repositories: Vec<str>) -> Facts`, `save.take(db: Db, event: i64, f: Facts, c: Choice, repositories: Repositories) -> Step` (the project's repositories and what each needs, for planning merges anew).
- Produces: `swarmcafe internal schema`, `internal chain`, `internal migrate <file> <copies>`, `internal record <folder>` for `migrations/` (not in `--help`).

- [x] **Step 1: Write the failing tests.** For each constraint and trigger name of both schemas `test "<name> is refused"` writes to the database directly (the names of `tests/store/test_constraints.py`), and for the trigger `repository_is_merged` also one of several repositories without the epic's turn, which no Python test shows. For migrating: every database in `tests/migrations/recorded` and `tests/projects/recorded` opens and has the same content in all tables as after Python's migration; a newer, a withdrawn and a locked one are refused with today's words; a kill at each saved step leaves the old or the new one and its copy.
- [x] **Step 2: Run** `python -m checks.blood tests --only store`. Expected: fails to build.
- [x] **Step 3: Build opening, locks and migrations.** The lock is the same file and kind of lock (`flock`), so a Python and a Blood swarm never have a database open together. WAL and the pragmas are those of `store/db.py`.
- [x] **Step 4: Build `facts.load`** and test it against the facts recorded in Task 1, field by field.
- [x] **Step 5: Build `save`**: every effect of the machine files writes the rows that Python writes, compared with the recorded dumps of all tables.
- [x] **Step 6: Build `through_sql`**: every state of the small shape is put into a database, every step is taken there with `load`, `choose` and `save`, and the state read back equals `proof.next`. Heavy part `compare-blood` in both gates, `compare-blood-larger` in `verify`.
- [x] **Step 7: Run** `--only store`, `--only constraints`, `--only migrating` and the small comparison. Expected: green, the small one in no more time than Python's `compare` (57 seconds). **Commit** `store: open, migrate, read and save in Blood`.

### Task 6: The core and the scheduler

Complexity: high
Conducted by the main session.

**Files:**
- Create: `src/core/{package,core,inputs,handin,late,runs,releasing,waiting,shown,told,turns,plan}.blood`, `src/tests/{handin,late,cancel,releasing,news,runs,waiting,plan,epics}.blood`, `src/tests/play.blood`

**Interfaces:**
- Consumes: Tasks 3 and 5.
- Produces: `Core.new(store: Store, clock: …, repositories: Repositories) -> Core`, `Core.hand_in(given: Input) -> i64 fails { NotAllowed }`, `Core.refusals(given: Input) -> Vec<str>`, `Core.step_once(ticket: i64) -> Option<Step>`, `Core.run_until_quiet() -> Vec<Step>`, `Core.questions() -> Vec<LlmQuestion>`, and all other
  public functions of `core/core.py` under the same names. `enum Input` has a case for each class of `core/inputs.py` with the same fields.
- Produces: `plan.decide(there: Snapshot) -> Plan` as in `scheduler/plan.py`.
- Produces, for tests: `play.epic(script: str) -> Played`, which plays a whole epic with scripted answers in memory. The state is behind a number (`struct There { id: u32 }`), so that a new field doesn't build all tests again.

- [x] **Step 1: Write `play.blood` and the tests of the main way** of an epic: from a wish to Done with two stories and three tasks, with the list of transitions that `tests/epics/test_main_epic.py` expects.
- [x] **Step 2: Run** `python -m checks.blood tests --only epics`. Expected: fails to build.
- [x] **Step 3: Write the types** (`inputs.blood`, `Step`, `Work`, `Waiting`, `Shown`, `Told`) and build them, before any agent starts.
- [x] **Step 4: Four agents that only edit, in parallel**, each `Complexity: high`, each with its files and the names of today's tests for it: (a) hand-ins and late results (`test_handin`, `test_late`, `test_notes`, `test_passing_on`); (b) runs, waiting, what is shown and told (`test_runs`, `test_stuck`, `test_open_epics`); (c) releases, commits of an epic, news from merge requests (`test_release_tasks`, `test_random_releases`, `test_epic_commit`, `test_news`, `test_sorted_changes`); (d) cancelling, turns and the scheduler (`test_cancel`, `tests/scheduler`).
- [x] **Step 5: One build and fix pass**, then all recorded histories of Task 1, Step 7 are played: the same steps, reasons and content of all tables, except what `allowed.toml` lists.
- [x] **Step 6: The gaps:** `play` goes through every transition of the three machines at least once, and the test names those that no epic takes. A hand-in with an ID that was already used counts once. A step that the database refuses leaves the ticket where it was and is reported once. The merge of one of several repositories is refused at the hand-in without the epic's turn (`not_yet` in `core/releasing.py`), which no Python test shows. Every test that the head of `src/proof/possible.blood` names from tests/core has one with the same name in src/tests.
- [x] **Step 7: Run** all Blood tests, twice in another order. Expected: green, under 5 seconds after a changed rule. If it's slower, cut the packages now, before more is built on them. **Commit** `core: tickets, hand-ins, releases and the scheduler in Blood`.

### Task 7: The chat

Complexity: medium

**Files:**
- Create: `src/chat/{package,chat,team,text,saving,reading,search,settling,questions,waking,sessions}.blood`, `src/tests/chat.blood`

**Interfaces:**
- Consumes: `store`, `core.Told`, `core.questions`.
- Produces: `Chat` with the public functions of `chat/chat.py` under the same names; `Newer { messages: Vec<Message> }` as an error of `hand_in`; `waking.Pauses`.

- [x] **Step 1: Write the failing tests** for the 134 names in `tests/chat`, above all: a tag wakes at once; a person's message asks a model; messages of employees wait for a batch, at most one a minute; everybody involved follows a thread; an answer that was overtaken by a new message is refused with those messages; a failed call is tried again after the same pauses; a killed session doesn't send twice; search finds parts of words with accents and never fails on `"`, `*` or `AND`.
- [x] **Step 2: Run** `python -m checks.blood tests --only chat`. Expected: fails to build.
- [x] **Step 3: Build it**, with the recorded conversations of Task 1 as a second test: the same wake-ups, prompts and rows.
- [x] **Step 4: Run** again. Expected: green. **Commit** `chat: messages, waking and search in Blood`.

### Task 8: The system, Git and worktrees

Complexity: high

**Files:**
- Create: `src/sys/{package,process,files,locks,clock,places,terminal,certificates}.blood`, `src/sys/linux.c`, `src/repo/{package,git,versions,folders,worktrees,epics,remote,lfs,central,settings_repository}.blood`, `src/tests/{system,repo,merging,lfs}.blood`

**Interfaces:**
- Produces: `service Processes { start(c: Command) -> Running fails { NotStarted } }`, `struct Command { words: Vec<str>, folder: str, env: Vec<(str, str)>, input: Input, limit: Option<Seconds>, keeps: Vec<Lock> }`, `Running.lines() -> …`, `Running.end()` (the whole group, first politely, then hard); `Lock.take(path, wait: bool) -> Option<Lock>`; `service Clock`; `Point.reached(name: str)`, where the crash tests end the program.
- Produces: `repo.Git`, `Worktrees`, `Epics` with the public functions of `repo/{git,worktrees,epics,remote,lfs,central}.py` under the same names.

- [x] **Step 1: Write the failing tests** from the 185 names of `tests/repo` on real repositories in temporary folders. Always also: a file name with a line break, one that isn't UTF-8, a link out of the worktree (never followed), hooks and `.gitattributes` filters in a worktree (never run), a repository without a commit, and a remote that hangs (ended at the limit).
- [x] **Step 2: Run** `python -m checks.blood tests --only repo`. Expected: fails to build.
- [x] **Step 3: Build `sys`**, only with calls to the system in `linux.c`. Output is read as bytes and becomes text with replaced characters only when shown. A process started by the swarm never inherits another's lock or pipe.
- [x] **Step 4: Build `repo`.** The recorded calls of `git` (arguments, environment names, input) are the same as Python's.
- [x] **Step 5: Kill it at each `Point`** of a merge, a rebase, a new worktree and a push, then start again: the same end as without a kill (names of `tests/repo/test_merging.py`, `tests/support/killed.py`).
- [x] **Step 6: Run** again. Expected: green. **Commit** `repo: the system and Git in Blood`.

### Task 9: Docker, the program in the containers, and agents

Complexity: high

**Files:**
- Create: `src/run/{package,docker,image,containers,machine,slots,channel,agent,halting,record,commands,tool}.blood`, `src/inside/{package,main,ask,gate,live,end}.blood`, `src/tests/{containers,agent,slots,tool}.blood`, `tests/native/test_containers.py` (real containers, starts the program)

**Interfaces:**
- Consumes: `sys.Processes`, `repo.Worktrees`.
- Produces: `service Docker` with the functions of `runner/docker.py`; `Containers.of(run: RunFacts) -> Container`; `Agent.start(request: Request) -> Session`, with the events `Said`, `Used`, `Ended`, `Trouble`; `slots.wait(gate: Gate) -> Option<Slot>`, exit codes 10 (failed) and 11 (stepped back) as today.
- Produces: the channel: one JSON per line on the input and output of `docker exec -i <container> /swarm/inside <verb>`: `{"ask": n, "verb": …, "words": […], "files": {…}}`, answered by `{"to": n, "ok": …, "text": …, "ends": …}`. A file is at most 1 MiB. A container only speaks for the run it was started for.

- [x] **Step 1: Write the failing tests** with the scripted agent and `acpx.py` as they are, from `tests/runner/test_{agent,containers,image,machine,record,halting,tool,sessions,recovery}.py`: also half a line, a line of 5 MB, bytes that aren't UTF-8, and an agent that never answers.
- [x] **Step 2: Run** `python -m checks.blood tests --only containers`. Expected: fails to build.
- [x] **Step 3: Build Docker, images and agents.** The arguments of `docker`, `claude` and ACPX and the messages of the protocol equal the recordings. An image is built again when the hash of `inside` changes. Python goes from the image, except where a project's tools want it.
- [x] **Step 4: Build `inside` and the channel.** No socket and no folder of locks is mounted any more.
- [x] **Step 5: Build the slots.** The process of `docker exec` inherits the lock and writes its output into a file that the swarm follows, never into a pipe.
- [x] **Step 6: Write `tests/native/test_containers.py`** (marker `docker`, so in `verify`): the swarm is killed with SIGKILL while a gate writes a line every 100 ms. The lock is held until the gate has ended, and a second swarm gets the slot only then. A container can't ask for another run, can't see other slots, and has no way to the machine's files (names of `test_isolation.py`, `test_slots.py`).
- [x] **Step 7: Run** both. Expected: green. **Commit** `run: containers, agents and slots in Blood`.

### Task 10: Check, CI, building an epic and releasing it

Complexity: high

**Files:**
- Create: `src/hub/{package,merge_requests,stand_in}.blood`, `src/tests/hub_suite.blood`, `src/run/{gates,ci,project_ci,epic_work,interference,release,crew,desk}.blood`, `src/tests/{gates,ci,epic_work,release,interference}.blood`

**Interfaces:**
- Consumes: Tasks 6, 8 and 9, `hub.MergeRequests` (the interface and the stand-in are written here, GitHub in Task 11).
- Produces: `service MergeRequests` with the functions of `connectors/merge_requests.py`, `hub/stand_in.blood`; `Gates.run`, `EpicWork.go_on(epic)`, `Release.go_on(epic)` as in `runner/`.

- [x] **Step 1: Write the failing tests** from `tests/runner/test_{gates,ci,project_ci,epic_work,release,interference,several_repositories,colleagues,busy,crew}.py` and `tests/connectors/test_stand_in.py`. Above all: a result counts only for the tree it ran on; an epic over two repositories where the second merge is refused stays in Release; `main` moves during a release; a kill between a push and its saved line pushes once.
- [x] **Step 2: Run** `python -m checks.blood tests --only release`. Expected: fails to build.
- [x] **Step 3: Build it.** The suite for merge requests is written once (`src/tests/hub_suite.blood`, a function that takes a layer), from `tests/connectors/suite.py`, and the stand-in passes it.
- [x] **Step 4: Run** again. Expected: green. **Commit** `run: check, CI and releases in Blood`.

### Task 11: GitHub

Complexity: high

**Files:**
- Create: `src/hub/{heard,file,github,api,token,login}.blood`, `src/tests/github.blood`

**Interfaces:**
- Consumes: `lite.web`, `lite.sign`, `service MergeRequests`, the suite of Task 10, `python -m tests.support.fake_github` (Task 1).
- Produces: `github.layer(address: str, signed_in: SignIn)`, a layer of `MergeRequests`; `login.with_app`, `login.with_account`; `token.for_app(app: App, now: Moment) -> Token`.

- [x] **Step 1: Write the failing tests:** the suite of all connectors against the fake GitHub, and the names of `test_github.py`, `test_github_token.py`, `test_github_login.py`.
- [x] **Step 2: Run** `python -m checks.blood tests --only github`. Expected: fails to build.
- [x] **Step 3: Build it**, then compare each recorded conversation: method, path, query, headers and body equal, the order of what depends on each other too. What PyGithub sends without need (its own user agent, say) goes into `allowed.toml` with a reason. The user agent is `swarm.cafe`, with nothing about the user.
- [x] **Step 4: What goes wrong**, each with the recorded answer: 401 with a token that has just run out (one new token, one more try), 403 and 429 with and without `retry-after`, 404 for a repository that isn't seen, 500 three times, HTML instead of JSON, a body that ends early, a page that is missing in a list of pages, a clock that is a minute wrong. None of them is ever taken for an empty list.
- [x] **Step 5: A token never appears** in an error, a log, the chat, the arguments of a process or a redirect to another host.
- [x] **Step 6: Run** again. Expected: green. **Commit** `hub: GitHub in Blood`.

### Task 12: Settings, projects and imports

Complexity: high
Conducted by the main session.

**Files:**
- Create: `src/projects/{package,yaml,settings,home,secrets,projects,store,adding,looking,importing,adopting,archive,backup,takeover,turns,accounts,outages,help}.blood`, `src/tests/{yaml,settings,projects,importing,takeover}.blood`

**Interfaces:**
- Consumes: Tasks 5 to 11.
- Produces: `yaml.read(text: str) -> Node fails { Wrong { line: u32, why: str } }` (YAML 1.1 as PyYAML's safe loader), `yaml.changed(text: str, path: Vec<str>, value: Value) -> str` (everything else stays, byte for byte), `Settings.read(home) -> Settings fails { WrongSettings }`, `Home`, `Projects` with the public functions of `projects/projects.py`.

- [x] **Step 1: Write the failing tests for `yaml`** from the recorded files of Task 1, Step 6: the same values, or the same line of the mistake. A changed value keeps comments, order and quotes.
- [x] **Step 2: Build `yaml` and `settings`** in this session, with the 47 names of `tests/settings`. Run `--only yaml` and `--only settings`. Expected: green.
- [x] **Step 3: Three agents that only edit, in parallel**, each `Complexity: high`: (a) projects, archive, deletion, turns, accounts, outages; (b) looking, importing, adopting; (c) the settings repository's use, backup, secrets, takeover, `#help`. Each gets the names of its tests in `tests/projects`.
- [x] **Step 4: One build and fix pass.** Secrets keep their files' form and rights (0600). A takeover of each recorded namespace in `tests/projects/recorded` gives the same databases and files as Python's.
- [x] **Step 5: Kill** an import, an adoption, a deletion and a takeover at each `Point`. Expected: the same end as without a kill, and nothing of another project is touched.
- [x] **Step 6: Run** `--only projects`, `--only importing`, `--only takeover`. Expected: green. **Commit** `projects: settings, imports and adoption in Blood`.

### Task 13: Roles, questions to models, sign-ins and commands

Complexity: high
Conducted by the main session.

**Files:**
- Create: `src/roles/{package,request,texts,forms,shared,coder,dev_lead,qa_lead,product_manager,ci_agent,chat,importer,assistant,decide,wake}.blood`, `src/app/{package,main,words,login,claude,talk,tickets,projects,letters}.blood`, `src/tests/{roles,decide,wake,commands}.blood`

**Interfaces:**
- Consumes: everything before.
- Produces: `Role.request(f: RunFacts) -> Request`, `Role.command(verb: str, words: Vec<str>, files: …) -> Said`, `decide.ask(q: LlmQuestion) -> Vec<(str, bool)>`, `service Provider { login, agent, trouble }` as in `providers/`, `app.main(words: Vec<str>) -> i32`.

- [x] **Step 1: Write the failing tests:** each recorded prompt and question to a model is the same word for word; each command an agent can use with right, missing and wrong words gives today's answer; `--help` of each command and each exit code equals what Python prints (recorded with the terminal 80 and 200 wide).
- [x] **Step 2: Three agents that only edit, in parallel**, each `Complexity: high`: (a) the requests and commands of the roles; (b) questions to models and waking, with `made/workflow.json` in place of `transitions.toml`; (c) the commands of `cli.py`, `src/swarm_cafe/talk.py` and the sign-ins with `claude_program.py` and the fake GitHub.
- [x] **Step 3: One build and fix pass.** The texts of `runner/texts/` and the pages of `docs/design` and `docs/architecture` are built in. The pages are written into the namespace's folder at each start, and the assistant's container can only read them.
- [x] **Step 4: Run** `--only roles`, `--only decide`, `--only wake`, `--only commands`. Expected: green. **Commit** `app: roles, sign-ins and commands in Blood`.

### Task 14: The whole swarm

Complexity: high
Conducted by the main session.

**Files:**
- Create: `src/app/{serve,watch,swarm,service,wake_calls}.blood`, `src/tests/{swarm,crash,whole_epics}.blood`, `tests/native/{conftest,test_whole_epic,test_two_projects,test_crashes,test_said}.py`, `tests/native/manual/{test_e2e,test_github,test_try_task}.py`, `src/app/try_task.blood`
- Modify: `checks/run.py`, `justfile`, `ci/release.py`, `.github/workflows/release.yml`

**Interfaces:**
- Consumes: everything before.
- Produces: `swarmcafe serve`: the watching process starts `swarmcafe internal swarm` and restarts it after exit code 101 or a signal. `internal swarm --leave-out <project>` leaves a project out until the next start.

- [x] **Step 1: Write the failing tests** `tests/native/test_said.py`: every recorded epic of Task 1 is played by the new program with the scripted agent and the fake GitHub, and `checks.said.differences` is empty except for `allowed.toml`. Expected at first: fails, no `serve`.
- [x] **Step 2: Build the outer loop** from the names of `tests/runner/test_{swarm,told,wake_calls,from_a_wish,whole_epic}.py`: one thread for the cores of all projects, each project's error ends only its own loop and is told in `#help`.
- [x] **Step 3: Build the watching process**, with a trap built in for tests (`SWARM_TRAP_AT=<point>:<project>`, only in test builds): one trap: everything goes on; two in a row on the same project: that one is left out, `#help` says why, the others finish their epics; a new start tries it again; Ctrl-C ends both, and the exit code is today's.
- [x] **Step 4: Crashes:** the main epic and a conversation are killed after everything that is saved (`check --full`), every other scripted epic too (`verify`), with real SIGKILL and files on disk. Expected: the same end each time.
- [x] **Step 5: Real containers** (`verify`): three epics at once, two projects, the swarm killed in the middle, halted and continued agents, isolation, each from the names in `tests/docker`.
- [x] **Step 6: Let it run** for 30 minutes with scripted epics in a loop: memory, open files and processes don't grow after the first 5 minutes.
- [x] **Step 7: Write the manual tests** anew for `just e2e-tests`, `just github-tests`, `just try-task`, with what the Python ones test. For the gates, `test_manual_ones_start` runs each against the scripted ones up to its first question. None is run for real.
- [x] **Step 8: Releases:** `ci/release.py` attaches `swarmcafe-linux-x86_64` and its `.sha256`, built from the tested commit. The text names Linux, and processors from about 2013 on. `tests/ci` covers both, also a failed upload (no release without its files).
- [x] **Step 9: Run** all Blood tests, `pytest tests/native -m "not docker"` and then `-m docker`. Expected: green. **Commit** `app: the whole swarm in Blood`.

### Task 15: The switch

Complexity: high
Conducted by the main session.

**Files:**
- Create: `src/tests/from_python.blood`, `tests/said/from_python/*.db.gz`
- Delete: `src/swarm_cafe/**/*.py`, the product's tests in `tests/{chat,cli,connectors,core,crash,docker,e2e,epics,github,projects,repo,runner,scheduler,settings,store,workflow}`, `checks/{compare,replay,translate,document,names,definitions,coverage,try_task}.py` with their tests, and `checks/{tlc,shapes,broken}.py`, `docs/implementation/*.{tla,cfg}` if Task 4 proved everything
- Move: `src/swarm_cafe/store/{schema.sql,migrations}` to `src/store/sql/`, `projects/{shared.sql,shared_migrations}` to `src/store/shared/`, `runner/texts` to `src/roles/texts`, recorded databases that stay in use to `tests/migrations/recorded` and `tests/said`
- Modify: `migrations/`, `checks/{rules,run,stamp,untested.toml}`, `pyproject.toml`, `omc/bin/build`, `justfile`, `.github/`, `docs/implementation/{workflow,build-order}.md`, `docs/architecture/{workflow,overview,scheduling,data,testing,agents,website}.md`, `omc/AGENTS.md` (only the path of `schema.sql`), `.gitnexusignore` (the folders that move), `tests/conftest.py` (without `checks.coverage` and the product's core; the Git identity stays), `website/` where it reads the workflow

- [x] **Step 1: Before anything is deleted, save the lists** of rules and assumptions with a test in Python (`checks.rules.tests()`), and the names of all Python tests with their files, as `tests/said/python/*.json`. They're committed, since they and the recordings are what later tests in Blood are written from.
- [x] **Step 2: Record databases with the Python version** in the middle of an epic: at each state of the epic, with an open question to a model, blocked by a `clash`, in the middle of a release over two repositories, with a halted agent and an open conversation.
- [x] **Step 3: Write the test `from_python`**: the new program opens each one and goes on to Done. The open question is answered under its old name. The one blocked by a `clash` is answered and starts its state again with a new visit. The history before that is unchanged and shown.
- [x] **Step 4: Run** it. Expected: green. Only then go on.
- [x] **Step 5: Move what `migrations/` and the fake GitHub import from the product:** `store/versions.py` to `migrations/versions.py`, `Git` and its errors into `tests/support/`, `jwt`, `cryptography` and PyYAML as development packages. `just migration` records its databases with `swarmcafe internal record`.
- [x] **Step 6: Delete Python's product and its tests**, and the tools that only compared copies. `swarmcafe` in `pyproject.toml` goes. The heavy parts in `checks/run.py` get their new inputs.
- [x] **Step 7: Compare the lists** of Step 1 with today's: a rule or assumption that had a test has one in Blood. What is missing gets its test now, and nothing new goes into `untested.toml`.
- [x] **Step 8: Move the generated tables and diagrams** into `docs/implementation/workflow.md` between marks, and update the pages that the record names.
- [x] **Step 9: Apply `decision 73`** with `/apply-decision 73` in a fresh agent, in a commit of its own. T1.2 says that swarm.cafe runs on Linux with an Intel or AMD processor, and lists nothing that is missing. A new rule gets its test in brackets, in Task 2's test program.
- [x] **Step 10: Run** `just links-check` and `/reconcile-links`.
- [x] **Step 11: Look for what is left:** `git grep -nE "swarm_cafe|python" -- src docs/architecture docs/implementation .github justfile` names only the repository's tools and the scripted stand-ins.
- [x] **Step 12: Measure** and write into the report: the time from a changed rule to its answer (goal: about 5 seconds), and of all Blood tests together. A goal that is missed is said, with the slowest five parts.
- [x] **Step 13: Commit** by name, `swarm: Python goes, the native program takes over`.

## What this plan decided

- The record's step 4 runs side by side there. Here Tasks 8 to 13 come one after the other, since each is gated by itself, and agents work side by side inside a task.
- `decision 73` is applied at the switch, as the record says, and not first.
- 15 tasks is the most that is allowed. TLA+ that has to stay is dealt with inside Task 15 and needs no task of its own.
