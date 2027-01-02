# A faster verify: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the whole `verify` job of a pull request takes at most 8 minutes on the AWS machine with 16 cores.

**Architecture:** The kill tests are profiled by processor time, and their largest costs are made cheaper. The picture tests become a
part of the gate of their own, so no block of 512 tests waits for them. The other tests get as many workers as there are cores.

**Tech Stack:** Blood 0.0.26, SQLite, C (`src/tests/stand/saves.c`), `strace`. Scratch scripts are never committed.

**Spec:** `docs/superpowers/specs/2027-01-01-faster-verify-gate-design.md`

The branch has no decision entry and changes no page in `docs/design`, so there is no apply task and no links task.

## Global Constraints

- No test, kill or point where the swarm is killed is left out. `AT_LEAST`, `BEYOND` and the guard tests in
  `src/tests/survives_kills.blood` stay as they are.
- No time limit of a test is raised.
- What the product does doesn't change. A faster start of the swarm is welcome.
- No full run and no push to judge a step: a few of the slowest tests run again, and their processor time (user and system) is
  compared, not wall-clock time.
- A change that brings nothing is taken out again.
- No optimized build of `stand`.
- Scratch files are in `.cache/faster-verify/`. Single tests run with `./tools.sh tests --only "<part of the name>"`.

## Review Focus

- **A start that got faster by skipping work:** a swarm that was killed still has to bring everything up to date. Each kill test of the
  sample is green, and has the same kill points (Task 1, Step 5).
- **A connection that stays open too long:** when the harness keeps the database open, it must still see what another connection has
  just saved, and a database that is only made later (Task 1, Step 4).
- **A test that is in two parts, or in none:** every tag that a part has to itself is left out by `blood-tests-all` (Task 2, Step 1).
- **Several tags to leave out:** a test with only one of them is left out too (Task 2, Step 1).
- **A machine with few cores:** with fewer than 8, the three parts run one after the other (Task 2, Step 1).

---

### Task 1: Cheaper starts in the kill tests

Complexity: high

**Files:**
- Modify, as the profile says: `src/tests/life.blood`, `src/tests/detours.blood`, `src/tests/swarms.blood`, `src/tests/under.blood`,
  `src/tests/stand/stand.blood`, `src/tests/stand/saves.c`, or what the product does at its start
- Test: the tests in `src/tests/life.blood` and `src/tests/survives_kills.blood`
- Scratch: `.cache/faster-verify/profile.md` and a script that measures

**Interfaces:**
- Produces: `.cache/faster-verify/profile.md`, with the table of costs, before and after, and the time before the first test, which
  Task 3 reads.

The sample: "it survives every kill: main moves, 1 of 3", "it survives every kill: a story changes in the review, 3 of 4", and the slowest
part of "a release that waits for you while main moves".

- [x] **Step 1: Make the kill points visible.** A temporary change, never committed: `killed_on` in `src/tests/detours.blood` also writes
  its `Killed.at` to a file in `.cache/faster-verify/points/`, named after the way, the part and the run.
- [x] **Step 2: Measure the sample before any change.** Run each test once to build everything, then twice more. Note for each run the
  processor time of all its programs (user and system, from `RUSAGE_CHILDREN` or `/usr/bin/time`), the number of lives, the time per
  life, and the points. The report of `blood test --json` has to say `"cached": 0`, else the run wasn't real. Also note how long
  `tests` in `src/tools/blood.blood` takes until the first test begins, and which of its builds takes how long. Write it all to
  `profile.md`.
- [x] **Step 3: Split up the cost of one life.** Put time stamps (processor time of the process) around: loading until `main`, opening
  databases, `forgets_what_crashed`, `play` up to the kill, and in the harness `Look.now`, `changes` and `states`. Run one life with
  `BLOOD_THREADS=254` and with fewer, and count its system calls with `strace -f -c`. Write the table to `profile.md`, largest first.
  Take the time stamps out again.
- [x] **Step 4: Make the largest cost cheaper.** Where the change has behaviour of its own, write its test first. If the harness keeps the
  database open in `states`, this one goes into `src/tests/life.blood`: "the states are always the last saved ones". It asserts that
  the states are empty before there is a database, right once it's made, and right again after another connection has changed a
  ticket's `state`.
- [x] **Step 5: Run the sample again.** Each test is green. Its processor time is lower than before by more than the two runs of Step 2
  differ, else the change is taken out. Every point of the runs in Step 2 that both had is there. When one is missing, run the test
  once more. Missing twice, it's a lost kill, and the change is taken out or corrected.
- [x] **Step 6: Commit,** with the processor time before and after in the message.
- [x] **Step 7: Repeat Steps 4 to 6 with the next largest cost,** until the largest one left is below 10 % of a life, or nothing can be
  done about it without losing a kill. Write down which it is and why.
- [x] **Step 8: Take out the temporary change of Step 1.** `git diff` shows nothing of it. Then run
  `./tools.sh tests --only "all parts of a way together are killed wherever"` and `./tools.sh tests --only life`. Both are green.

### Task 2: The picture tests in a part of their own

Complexity: medium

**Files:**
- Modify: `src/tools/parts.blood`, `src/tools/blood.blood` (`Wanted.without`, `tests`), `src/tools/main/main.blood` (`tests` and the help),
  `src/tests/tools_pictures.blood`, `docs/architecture/testing.md` (section 7)
- Test: `src/tests/tools_gate.blood`, `src/tests/tools_blood.blood`

**Interfaces:**
- Produces: `Wanted.without: Vec<str> = []`. On the command line `--without docker,storybook`, with a comma between tags. The tag
  `storybook`, and the part `blood-tests-storybook`.

- [x] **Step 1: Write the failing tests.**
  - In `src/tests/tools_gate.blood`, the test "the tests with containers run beside all others, and with few cores before them" becomes "the
    tests with containers and those of the pictures run beside all others, and with few cores one after the other". With `own` for the
    parts `blood-tests-docker` and `blood-tests-storybook`:

    ```blood
    assert std.text.join(docker.words, " ").contains("tests --tag docker ") && std.text.join(storybook.words, " ").contains("tests --tag storybook ")
    assert std.text.join(others.words, " ").contains("tests --without docker,storybook ")
    for cores in [16u64, 15, 8] { assert docker.takes(cores) + storybook.takes(cores) + others.takes(cores) == cores }
    for cores in [4u64, 2] { assert docker.takes(cores) == cores && storybook.takes(cores) == cores && others.takes(cores) == cores }
    ```

    It also starts a `tools.gate.Plan` of these three parts with 16 cores, and all three start at once. With 4, one does.
  - In `src/tests/tools_blood.blood`, "those with a tag and those without it are all there are" gets a third test in its workspace, with
    `@tag("storybook")`, which is red as the other two are. `tag: .Some("docker")` finds only the first, and
    `without: ["docker", "storybook"]` only the one without a tag.
- [x] **Step 2: Run them.** `./tools.sh tests --only tools_gate` and `./tools.sh tests --only "those with a tag"`. Expected: they don't
  compile yet, or fail.
- [x] **Step 3: Leave out several tags.** `Wanted.without` is a list, and `tests` adds `--skip-tag` for each. `--without` is split at commas,
  and an empty tag is a `tools.Usage` error. Change the help.
- [x] **Step 4: Add the part.** All six tests of `src/tests/tools_pictures.blood` get `@tag("storybook")` beside `@tag("slow")`.
  `blood-tests-storybook` has the lane `.Tests`, the gate `verify`, `cores: .Fixed(8, 2)` and `seconds: 120`. `blood-tests-all` has
  `cores: .Without(6)`. The comment there says why both are on their own.
- [x] **Step 5: Run the tests of Step 2 again.** Expected: all are green.
- [x] **Step 6: Run the new part alone.** `./tools.sh tests --tag storybook --workers 2` ends with `6 passed, 0 failed`. Note the time, and
  the time until its first test begins.
- [x] **Step 7: Change section 7 of `docs/architecture/testing.md`:** the picture tests are a part of their own too, and why.
- [x] **Step 8: Commit.**

### Task 3: Workers for the idle cores, and the time before the first test

Complexity: medium

**Files:**
- Modify: `src/tools/parts.blood`. Only if Step 4 says so: `src/tools/blood.blood`
- Test: `src/tests/tools_gate.blood`

**Interfaces:**
- Consumes: the part `blood-tests-storybook` and the `cores` of Task 2, and `.cache/faster-verify/profile.md` of Task 1.

- [x] **Step 1: Write the failing test** in `src/tests/tools_gate.blood`: "all other tests have a worker for each core". For 16, 15, 8 and 4
  cores, `its_workers` of `blood-tests-all` is the number of cores, while `takes` stays as Task 2 has it.
- [x] **Step 2: Set `workers: .All`** for `blood-tests-all`. Run `./tools.sh tests --only tools_gate`. Expected: green.
- [x] **Step 3: See whether the containers suffer.** Run "three epics at once in real containers" and "the commands from start to end" beside
  the kill tests (`./tools.sh tests --tag kills`), once with `--workers 10` for the kill tests and once with as many as there are
  cores. Both are green each time. If the slower of the two takes over 10 % longer with more workers, use the largest number with
  which it doesn't, as `.Without(<n>)`, and change the test of Step 1 with it. Note the load of the machine, since other work runs
  there.
- [x] **Step 4: Look at the time before the first test** in `profile.md`. Change it only if one build takes more than 20 s when nothing has to
  be built anew, or the same thing is built twice. Otherwise write one line in the commit's message on why it stays.
- [x] **Step 5: Commit.**
