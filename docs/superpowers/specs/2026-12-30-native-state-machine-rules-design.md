# swarm.cafe as one native program, with its rules as machine files

*Design of the branch `feature/native-state-machine-rules`, agreed with the owner on 2026-12-30. It builds on
step 6b (several projects), which is in `main`.*

## 1. Why

- The workflow's logic is spread over Python functions, a document and a TLA+ model, and about 3,000 of the 4,300 lines of
  tools in `checks/` keep them equal. A mistake in a condition shows up in a test at best.
- apuntalo's branch `feature/state-machine-design` showed a better way: machine files in which every case is decided by
  exactly one line, checked and turned into code by a generator, with the logic in Blood, a language that compiles to native
  programs. A small change is answered there in seconds.
- The owner wants the same here, for all of the logic, without Python in the product.

## 2. Goals

1. The product is one native program written in Blood. No part of it that a user gets needs Python, also not in the containers.
2. The three machines (epic, story, task) are machine files. The transitions, the tables and diagrams of the ticket workflow and
   the data for the website's drawing are generated from them.
3. A missing or a double case stops the build and names the case.
4. What must always hold is proved on the generated transitions themselves, by Blood's package `verify`.
5. After a small change of a rule, all rule tests and scripted epics have answered in about 5 seconds. `just check`
   takes less than 10 seconds on a quiet machine and `just verify` less than 10 minutes (D13). These are targets.
6. For a user nothing else changes: the same commands, settings, database, chat and workflow, except that `clash` is gone.

**Not in this branch:** new features, the pages of the website (step 5), the human review step (step 5b), and support for
Macs.

**It would have failed if** saved data of an existing project were lost or changed its meaning, a rule lost its test without
anybody noticing, a user had to install a compiler or a library, or both a Python and a Blood version of the same part stayed.

## 3. Decisions

| # | Decision | Source |
|---|---|---|
| D1 | Everything is done in this branch. At its end there is no Python in the product | owner: "why is python still in this picture?", then A |
| D2 | SQLite is the only place where state is kept: each step reads its facts from it and writes its result to it. No state in memory "unless it becomes a bottleneck", since a swarm has "a different performance profile than apuntalo" | owner |
| D3 | It's the normal SQLite, built into the program, not `bsqlite` | follows from D1: `bsqlite` lacks what the schema and queries use |
| D4 | Machine files are the source of every transition. The rest is generated | owner |
| D5 | A few ordered groups, and exactly one line that applies within each. `clash` goes | owner |
| D6 | `verify` replaces TLA+ and TLC once it proves the same assumptions and catches the same broken workflows. Otherwise they stay | owner |
| D7 | The speeds of goal 5, and tests written anew in Blood from the rules, not translated | owner |
| D8 | The repository's own tools stay in Python. Replaced by D13 | owner |
| D9 | No related work comes in (steps 5 and 5b) | owner |
| D10 | Core first, then the outside in parallel, Python last | owner |
| D11 | It runs on Linux with an Intel or AMD processor. Macs with Apple chips are planned for: "not important right now, just plan for it" | owner, `decision 73` |
| D12 | `github-tests` and `e2e-tests` are manual tests, and the run neither starts them nor waits for them. What they show has to be shown without the real GitHub and real models wherever that is possible: "they should be unnecessary for almost everything you do here" | owner |
| D13 | Nothing stays in Python but `omc/`: the tests, the repository's tools and the scripted stand-ins are in Blood too. `just check` takes less than 10 seconds without skipping anything by a hash, and no test in it starts a program or opens a connection. Whatever is slower is in `just verify`, which takes less than 10 minutes. No new proofs, no more versions broken on purpose | owner, 2026-12-31 |
| D14 | The proofs run the product's own code. Storage is one interface, in memory for them and in SQLite for the product, and a test with random changes shows that both do the same | owner, 2026-12-31 |

## Decisions and the pages they change

| Decision | Planned pages and rules | What it means for the code |
|---|---|---|
| `decision 72`: the older rules follow what several repositories, importing and adopting changed | R4.4-1, R4.2-8, R4.1-6, R2.1-10, R9.2-3 | Applied on `main` with step 6b. This branch only builds what the rules now say |
| `decision 73`: swarm.cafe runs on Linux, and is planned for Macs with Apple chips | T1.2 | One static program for Linux on x86-64. What depends on the system is in one package (section 10) |

Pages that aren't protected and change with the code: `docs/architecture/workflow.md` (sections 2, 3, 4, 6, 7, 9), `overview.md`
(sections 2, 4, 5, 6), `scheduling.md` (section 3, on slots, and section 6, on an error that ends the process), `data.md` (clash, how it's opened), `testing.md`, `agents.md` (section 7:
the socket and the folder with the slots), `website.md` (section 4: where the explanations come from),
`docs/implementation/workflow.md` (generated tables, no `clash`, its links to the models) and `build-order.md` (the tools for swarm.cafe's own
project). `omc/AGENTS.md` names the path of `schema.sql`, and follows when that moves. `repository.md` names neither Python nor the socket, and stays. `workflow.tla`, `epics.tla` and their configurations go when section 9 allows it (D6).

## 5. Approaches

- **Core first, then the outside in parallel (chosen).** The hardest logic is proven early, and everything after it has fast
  tests. Real Docker and GitHub come only in the second half.
- **One thin line through everything first.** Surprises from the outside come early, but the core's types keep changing under all
  other parts, and parallel work starts late.
- **Porting file by file.** Easy to compare, but it keeps a structure made for Python. The owner turned translating down in
  apuntalo.

## 6. What the spike showed

The code is in `.cache/spike/blood/` in this worktree. It's throwaway, never committed, and may be read but not built on.

| Question | Result |
|---|---|
| Blood | 0.0.26, "early pre-alpha", no compatibility promised. Release builds need Clang 16 or newer |
| SQLite 3.55.0 in a Blood package, through a small C file | all of `schema.sql` loads (58 tables, 110 triggers, 12 views, FTS5). A refused insert gives the name of the check that refused it, `no-state-without-history` |
| `verify` with the whole of `workflow.tla`, ported by hand | the same numbers of states as TLC for all four shapes and both searches for `EpicFinishes`: 12,628, 58,861, 10,156, 2,379,839, 11,903 and 953,274. The two largest took 18 s and 8 s on one core, TLC 226 s and 241 s with three workers. The largest needs 700 MB |
| Broken workflows | 5 of 5 tried were caught, one of them by `EpicFinishes`. 26 exist |
| Ordered groups with one line each | a missing and an overlapping line are found in under 2 ms, with the case |
| Rebuilding | with `BLOOD_DEV_BACKEND=x64`, `--dev` and `--slot`: 0.5 s after a changed rule, 3 s after a new field in the state, for 800 lines |
| HTTPS and RS256 | libcurl and OpenSSL built in: GitHub answers, an expired certificate is refused, a signature works |
| One static program | `--target x86_64-unknown-linux-musl` with `BLOOD_MUSL_SYSROOT`: 8 MB, runs in an empty container |

What it taught:

- Alpine's static `libpsl` and `libbrotli` can't be linked (they hold LTO objects), and the order of static libraries can't be
  chosen. curl is therefore built without what isn't needed (cookies' public suffixes, brotli), and the libraries become one archive.
- A static program finds no certificates by itself. It looks at the usual places of the distributions and at `SSL_CERT_FILE`,
  and says what is missing when there are none.
- A new database with the whole schema takes about 20 ms, a copy of a ready one about 9 ms on a busy machine. Tests share one
  for each process and undo what they did.
- In `verify`, a step that changes nothing must not be offered, or fairness is judged differently than in TLA+.

**Not covered:** `epics.tla`, the other 21 broken workflows, Blood's HTTP server, a program that runs for days, and Docker from Blood.

## 7. Machine files

`src/flow/spec/{epic,story,task}.machine`. A file has:

- **states**, each with its sentence, its explanation and the names of the assumptions that hold there
- **facts**: a name and one sentence. A fact is yes or no. One marked `model` can also be undecided. It has the texts that a
  model gets: applies when, doesn't apply when, examples
- **never**: combinations of facts that can't be true together, each with the reason
- **effects**: a name and one sentence
- **groups**: for each state the shared ones first (what somebody else did to a merge request, `cancel`, `ask`), then its own. A
  shared group is written once, with the states it holds for

```yaml
QaReview:
  - { when: not reviewed, stay: the QA lead hasn't reviewed it }
  - { name: qa-approved, when: reviewed and clean and not requires_ci, to: Release, do: [Pass] }
  - { name: qa-approved-to-ci, when: reviewed and clean and requires_ci, to: Ci, do: [Pass] }
  - { name: qa-findings, when: reviewed and not clean and not needs_plan, to: InProgress, do: [LoseApprovals] }
  - { name: qa-findings-to-lead, when: reviewed and not clean and needs_plan, to: Blocked, do: [LoseApprovals, Question] }
```

**How a ticket is asked.** The groups decide in order. In each, exactly one line applies: it takes a transition, stays with
a reason, or passes on to the next group (`next`). The last group has no `next`.

**A model's fact that is undecided.** When the group's line is the same whatever the model says, it's taken. Otherwise the ticket
waits for the model, and no later group decides. So a later one is held back as today, and an earlier one isn't.

**What is saved stays as it is.** The groups only say what is taken. For the history, every transition that leaves the state still
gets its answer and its reason, also those of later groups. That costs nothing, since the facts are pure. All that a model
can decide in a state still goes into one call. Saved questions and answers still name transitions, so one that was open before the
update can be answered after it. A fact marked `model` therefore belongs to the transitions that it decides.

**Every transition keeps** its name, whether it starts a new visit, the state that `answered`, `drop-wanted` and `reopen-wanted` go back to, and
the reasons that are saved and shown. A reason may name what it's about ("task 12 isn't merged yet"): the fact's function gives
these words along with yes or no.

**The generator refuses a file** when a combination of the facts named in a group has no line or more than one, except those
under `never`; when a state can't be reached or can't reach the end; when a name isn't defined or isn't used; or when a sentence is
missing. If a combination under `never` turns up while the swarm runs, the step isn't taken, the ticket stays, and it's reported as an
error of the swarm: on the ticket, and in a line of `serve`, as every step that is refused. It never picks one.

**It writes** the Blood functions, the tables and diagrams of `docs/implementation/workflow.md` between marks (what is around them stays
written by hand), and one JSON file for the website and the models' questions. That replaces `runner/texts/transitions.toml`. The generated files are committed. `check` fails
when they aren't up to date. It runs each time and writes only what differs.

**Where two transitions could clash today**, the files need an order. It follows the priorities there are. For a pair without one,
the builder picks the order that loses nothing (stop before go, a person's word before an agent's) and writes the reason
into the file. When a rule of `docs/design` would change by that, it's a design doubt.

**`clash` goes** as a transition, from the machines, the document, the models and `defined_move`. Saved history that names it stays as
it is and is still shown. A ticket that an older version blocked by a clash can still be answered, and starts its state again with a new visit.

## 8. The core

- **A step** is one transaction, as today: load the facts of a ticket, ask its machine, carry out the effects, write the
  history and what has to be sent. Then every open ticket that may move is asked again, until nothing moves, always in the same order.
- **The rules are pure.** `Facts` is a plain value. The functions of the facts, the generated transitions and the effects take
  values and return values. Only the store reads and writes SQL. So the state could later be kept in memory without touching a rule (D2).
- **Both schemas stay** (`schema.sql` of a project and `shared.sql` of the swarm), with all constraints, triggers and migrations. The
  program runs the same migration files. An existing database of any earlier version opens and is migrated as today, and a namespace
  from before there could be several projects is taken over (`docs/architecture/data.md`, section 11). The only change of the schema is what `clash` needs, if
  anything, as a normal proved migration.
- The program does all that `core`, `workflow`, `store`, `scheduler` and `chat` do now, including late results, the visits, hand-ins with
  an ID that count once, waking by tags and batches, and search.
- Only one thread at a time uses the core of a project: whoever wants something from it takes its lock and has it for one call
  (`src/run/desk.blood`). In Python the others handed their calls to the loop's thread and waited, which came to the same. The one exception stays too: what is known about a commit is
  saved by the epic's own thread, over a connection of its own, before the branch moves.

## 9. The proofs

- A search in Blood (`src/proof`) goes through every state that an epic of a given shape can come into. It takes every step with the
  product's own code: what is refused, what a transition needs and changes, plans, reviews, merges in parts, and whose turn it is (D14).
  The product does the same over rows that it has read from SQLite. Only the storage differs.
- A state holds what matters about the epic. For each, the search makes rows, and tries everything that can come in, with every value that is
  possible where the state doesn't say one.
- There are shapes with one and with several repositories. Several epics on their way into `main` are searched on their own. The names of
  the assumptions are those of the ticket workflow. All 26 broken workflows are caught by the assumption that they name. The mistakes are in
  the search only, and the product knows nothing of them.
- **How TLA+ was replaced (D6).** First the model was a port of `workflow.tla` and `epics.tla` with `clash` in it. It reached as many states as
  TLC on all shapes, kept every assumption and caught the 26 broken workflows. TLA+, TLC and `clash` went with that. Since D14 the search
  runs the product's code, which tells more states apart, so its numbers are its own and no longer those of TLC.
- **What the search takes for granted is shown by two others:**
  - That a state says everything that matters: random epics are followed to their end, and in every state on the way everything is tried on the real rows
    and on those of the search. Both have to lead to the same (`proofs-through`).
  - That SQLite does what the storage in memory does: the same random changes go to both, also wrong ones, and both have to hold the same rows
    (`src/tests/storage.blood`). This takes the place of the two parts that took every step in a real database. Triggers and constraints have tests of
    their own, and the scripted epics run in SQLite with all of them.
- A crash between a merge and saving it is tried by the tests, not by the search. That decisions and SQL get packages of their own is a later step
  (`tasks/one-workflow-code.md`).

## 10. The outside

Each is an interface (`service` in Blood) with a real and a scripted implementation, and one test suite that both pass where that is
possible: Git and Git LFS, Docker, the project's gates on this machine, GitHub, the provider's sign-in, the model for short questions, the
clock and the system.

- **Commands** such as `git`, `docker`, `gh`, `claude` are started as today, with the same protections: no settings or hooks from a
  worktree, no links followed, time limits, and whole groups of processes ended.
- **GitHub** is reached with libcurl and OpenSSL, and an app's tokens are signed with OpenSSL. No encryption of Blood's own is used.
- **The program inside the containers** is a second static program in Blood. It replaces the Python files in `inside/`, so images no
  longer need Python for the swarm. An image is built again when that program changes, as today.
- **How containers reach the swarm:** the swarm starts that program with `docker exec -i` and keeps its input and output open. Agents'
  commands and check's wait for a slot go through this channel, no longer through a socket and locks that are mounted. The locks of the slots
  stay on the machine, so other swarms still respect them. The process of `docker exec` for a gate inherits its lock and lives as long as
  the gate in the container does. Its output can't go into a pipe that only the swarm reads: once the swarm is killed, the next line would end
  `docker exec` and free the slot, while the gate goes on. So the promise of `docs/architecture/scheduling.md` holds: a gate that goes on after the swarm was killed keeps
  its slot until it's gone. A test kills the swarm to show it. The same protections hold: a container can only speak for the run it was
  started for, and sees nobody else's slots.
- **What depends on the system** (locks, processes, terminals, places of certificates, paths) is in one package with one implementation
  for Linux. A Mac would need a second one, a program for ARM Linux in its containers, and tests there. Nothing else should have to change.
- **An error in the program** ends the loop of one project only, as today, when it's an ordinary failure. Some errors in Blood (traps, such as
  an index out of range) always end the whole process. So `serve` is a small process that only watches, and the swarm is its child. After a trap
  it starts the swarm again, which goes on as after any crash. When the same project was being worked on at two traps in a row, that
  project is left out and `#help` says why. The others go on. The next start tries it again.

## 11. Commands, build and releases

- `swarmcafe` has the same commands, options, words and exit codes. The texts for models (`runner/texts/`) are built into the program unchanged, except `transitions.toml` (section 7).
- **The assistant's documentation** (`docs/design` and `docs/architecture`) is built in too, since only the program is installed. Today it's
  read from the checkout. The program writes it into a folder of the namespace at each start, and the assistant's container can only read it there.
- **The settings are read as before.** PyYAML follows YAML 1.1, where `yes` and `on` are a yes and `010` is 8. Blood's package `yaml` is
  marked "early" and follows YAML 1.2.2, where they aren't. So a file that a user has could change its meaning. The program reads such
  values as PyYAML does. While Python is still there, what it reads from a set of files, also wrong ones, is recorded, and the new program has to
  read the same and name the same line. When it changes a setting, everything else in the file stays, also comments.
- The Blood workspace is `src/`, with a package for each part. The C sources of SQLite, curl and OpenSSL are pinned by their hashes
  and downloaded for the build, as the other tools are. Blood itself is pinned to 0.0.26 by its hash. It's only updated on purpose, in a
  branch of its own.
- A release on GitHub has the static program with its checksum, built from the tested commit. The release of the Python version attached no file. It's the only thing to install. How it's updated stays as
  it is: by hand.
- The release uses Blood's default for processors (x86-64-v3, about 2013 and later). Its text says so in one sentence. Nothing else is done
  for older ones: the owner doesn't want them supported.
- The containers in which swarm.cafe builds itself get Blood and Clang (`docs/implementation/build-order.md`), and so do CI's jobs
  (`.github/actions/setup`).

## 12. Tests and gates

- **One test program** for all tests in Blood, built with the fast backend, on as many processors as the gate may
  use. A crash or a minute of silence is red for that test only, and the others go on.
- The type of the state is hidden from the tests behind a number, so a new field doesn't build all of them again.
- Scripted agents play whole epics against the real core and SQLite in memory, with scripted outsides. The crash tests really kill the
  program after everything it saves, as `docs/architecture/testing.md`, section 4 says.
- **Everything that `testing.md` promises stays**, unless this record says otherwise: isolation, a test for each rule and each
  constraint, the gaps of the machines, the GitHub suite, and real containers in `verify`.
- **`check` and `verify` never use a GitHub app or a model**, as today: GitHub is the fake one there, and all answers are scripted. The whole
  branch, the push included, is gated by these two. `github-tests` and `e2e-tests` are manual (D12).
- **The same conversation as before.** The Python version is known to work with the real GitHub and real models. So the new program is compared with
  what Python says to them, without calling either:
  - Before anything is ported, the Python version plays the scripted epics and the connectors' suite against the fake GitHub and the scripted agent.
    A recorder saves every request to GitHub (method, path, headers, body), every start of `claude`, ACPX, `gh`, `git` and `docker`
    (arguments, names of the variables, input), every message of the agents' protocol, and every prompt, word for word.
  - The new program plays the same and has to say the same, in the same order where the order matters. Only what differs in each run is replaced
    first: IDs, times, tokens, ports, temporary paths. An intended difference (no `clash`, no Python in a container) is on a list with its reason.
  - The answers are compared too: both programs get the same ones, also errors, limits, broken connections, half a line and unknown
    fields, and have to end with the same content in the database.
  - The fake GitHub (`tests/support/fake_github.py`) is a web server, and the scripted agent (`tests/support/scripted_agent.py`) a program
    that speaks over standard input. They were used as they are until the new program said the same as the recordings. Then they were
    written in Blood too (D13), and the recordings are what they're held against. So it was with the stand-ins for
    ACPX and for `claude setup-token`, now `acpx.blood` and `claude.blood` in `src/scripted`.
  - TLS, certificates and signatures are tested against a server on this machine with a certificate authority made for the test. Signatures are
    compared with those that `openssl` makes.
  - The recordings hold no secret and no real name. They're committed, and stay as the tests' expectations after Python is gone.
- **The manual tests are written anew too.** `just e2e-tests`, `just github-tests` and `just try-task` keep their names and what they test, and
  drive the new program. The run builds them and makes sure that they compile and start against the scripted ones, but never runs them for real.
  This branch is pushed without `github-tests` and `e2e-tests`, by the owner's word (D12). For later branches `docs/architecture/testing.md`,
  sections 1 and 2 stay as they are.
- **What only the real ones can show** is whether GitHub or a model has changed since the Python version was last tried on them. That isn't
  something this branch changes.
- **No rule loses its test:** before Python is deleted, the list of rules with a test is compared with today's. A rule may only be missing if it's
  in `untested.toml` today.
- Only the proofs are heavy parts, which are skipped when none of their files has changed. `passed.lock` says with which files they passed, in place of
  `dvc.lock`. All tests that play the swarm, Git or other programs run each time in `verify`, and the quick ones in `check`.
- In most whole swarms of the tests, Git is one that starts no program. Random commands go to it and to the real one, and both have to do the same.
- The tools are the program `src/tools`, called by `./tools.sh` and the `just` commands, and use the product's own packages (D13). The databases that were
  recorded with the Python version stay.

## 13. The order of the work

1. The recordings of the Python version (section 12), the toolchain, the workspace, the C libraries and the gates. Python's tests keep running until step 6, so until then `clash` and the
   hand-written tables stay in `docs/implementation/workflow.md`, and the generated ones are kept beside the machine files.
2. The machine files, the generator, the proofs, and the store.
3. The core: facts, effects, hand-ins, waiting, chat, scheduler. It's done when scripted epics run through every transition.
4. In parallel, with agents that only edit and one build for all of them: Git and worktrees; Docker, the program inside and agents; check, CI and
   release; GitHub; projects, imports and settings; roles, sign-ins and commands.
5. The whole swarm: the outer loop, several projects, crashes, isolation, and the scripted epics in real containers. The manual tests are
   written here (section 12).
6. The switch: the 26 databases that the Python version recorded, also in the middle of epics, are opened and migrated by the new program with the same
   content as by the old one. Then everything in Python is deleted but `omc/` (D13), TLA+ too when section 9 allows it, the generated tables move into the document, the pages are updated, and `decision 73` is applied, in one task.

The plan has at most 15 tasks. More need the owner's yes, with the reason.

Both programs are never in use together: `main` has the Python version until the branch is merged. Changes that
land in `main` meanwhile are taken in by a rebase, and what they change in Python is built in Blood too. When they change what Python says to GitHub, models or
programs, the recordings are made again with it.

## 14. Risks

| Risk | What is done about it |
|---|---|
| A bug in Blood, which is young | pinned version, the constraints in the database as a second guard, crash tests, the same scripted epics before the switch. Python stays in Git's history |
| It becomes slow to build when it's large | measured from step 3 on, against goal 5. The packages are cut so that a change rebuilds little |
| The real GitHub or a real model behaves differently than the scripted ones | the recorded conversations of section 12: the new program says what the Python version says. The final report says whether the manual tests have run |
| Behaviour that only the Python code knows | the rules, the architecture pages and the names of today's tests are the list of what has to be there. Something no page mentions is looked up in the code, and kept |
| Branches in progress collide with it | step 5b waits. Step 5 goes on in the browser only, and its server part is built on this |

## 15. Left to the builder

The exact syntax of the machine files, how the packages are cut, the names of internal commands, how threads and waiting are done in Blood, how
SQL is written, how shards are balanced, and which C options are used, within the limits above.
