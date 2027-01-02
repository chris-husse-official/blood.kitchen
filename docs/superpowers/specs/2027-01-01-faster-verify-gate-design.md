# A faster verify

*Design of the branch `feature/faster-verify-gate`, from the brief `tasks/faster-verify.md`. The owner approved it on 2027-01-01.
Where it differs from the brief, this page wins.*

## 1. Why

The `verify` job of pull request #2 took 10:11 on the AWS machine with 16 cores: 550 s for the gate, and about 60 s for the rest.
That is too long to wait for at the end of each feature.

## 2. Goals

1. The whole `verify` job of a pull request takes at most 8 minutes on that machine. So the gate may take about 420 s.
2. Every test that ran before still runs, and each kill test still kills at all the points where it did before.
3. No time limit of a test is raised for it.

**Done when** the `verify` job of this branch's own pull request is green within 8 minutes. The brief asked for three runs in a row.

**If it misses 8 minutes,** what helped is merged all the same. The owner gets the new time and the next most expensive tests.

**Not in this branch:**

- leaving out tests, kills or points where the swarm is killed, or skipping tests because their files haven't changed
- larger or more machines
- `check` and the job `migrations`
- changes to what the product does. A faster start of the swarm itself is welcome.

## 3. What is known

From CI's run of #2:

| Part of the gate | Tests | Time |
|---|---|---|
| `blood-tests-all` | 2665 | 550 s |
| `blood-tests-docker` | 53 | 372 s |
| `pictures` | | 52 s |
| `blood-lint` | | 22 s |
| `blood-build` | | 19 s |

From a full run on the development machine before #2, the 120 slowest tests by file. It is wall-clock time with many tests side by
side. Processor time per test wasn't measured:

| File in `src/tests/` | Tests among the 120 | Sum |
|---|---|---|
| `survives_kills.blood` | 65 | 1944 s |
| `whole_real.blood` | 14 | 1006 s |
| `replay.blood` | 15 | 391 s |
| `cli_two_projects.blood` | 2 | 337 s |
| `tools_pictures.blood` | 4 | 295 s |

- **The idle cores alone aren't enough.** 4 cores are free for the last 178 s of CI's gate. If the other tests could use them fully,
  that would save about 45 s of the 130 s.
- **So the kill tests have to get cheaper.** According to the brief, one start of the swarm there costs about 0.12 s of processor
  time. Where that goes isn't known.
- **Blood runs 512 tests at a time**, and the next ones start only once the slowest of them has ended. `blood test` has no option
  for that.

## 4. Decided by the owner

| # | Decision | Source |
|---|---|---|
| D1 | The slow steps are found through processor time and other metrics. They are made faster, a few of the slowest tests run again to see whether it helped, and the work moves on. No full run and no push to judge a single step | owner: "you dont need a whole run to know that" |
| D2 | The design below, with the changed "done when" and what happens when it misses 8 minutes | approved with `/design` |
| D3 | No test in `check` or `verify` ever connects to anything that isn't on this machine, without exceptions | owner, after the first audit (section 12) |
| D4 | Tests use a stand-in for ACPX. Only a few small tests about ACPX itself start the real one. The interface for it is a branch of its own: `tasks/acpx-behind-an-interface.md` | owner, after the first audit |
| D5 | The tests with containers and those of the pictures are made cheaper, by only using the real thing where the test is about it. "Three epics at once" stays with real containers | owner, after the first audit |

## Decisions and the pages they change

None. No rule and no page in `docs/design` changes. R12.4-2 gives `verify` a limit of 30 minutes and a goal of 5, and 8 minutes are in
between.

`docs/architecture/testing.md` isn't protected. Its section 7, "Staying fast", describes the lanes and the parts of the tests, and
changes with them.

## 5. Approaches

- **Make the most expensive tests cheaper, and use the idle cores (chosen).** It goes where most of the time is.
- **Only share the cores better.** Little work, but it saves about 45 s at best.
- **Fewer kills or fewer tests.** The quickest gain, but the brief rules it out, since tests would get lost.

## 6. The kill tests

**First the profile.** Three or four of the slowest kill tests run on their own, such as "a story changes in the review, 3 of 4",
"a release that waits for you while main moves" and "main moves, 1 of 3". Measured for each:

- the processor time, user and system, of all programs that it starts, and the number of starts
- how the processor time of one start splits up: loading the program, opening databases, reading what was saved, playing on to the
  next kill, and the work of the harness itself

Suspects in the harness, none of them measured before this branch:

- `watches` in `src/tests/life.blood` reads every table of the project's database after each commit.
- `comes_to` there opens the database at each point, only to read the states of the tickets. A comment in that file says that
  opening takes longer than reading all of it.
- Each life runs with `BLOOD_THREADS=254` (`There.lives` in `src/tests/swarms.blood`).

**Then the largest part is made cheaper,** and the same tests run again. Then the next largest, until nothing is left that is worth
it. A change that brings nothing is taken out again. Processor time is compared, not wall-clock time, since other work runs on the
development machine.

**What was made cheaper:** after a commit, only the changed tables are read, and a life asks its database through one connection. What had
ended is found through a map. Git in memory answers more commands, so a life with two repositories starts 5 programs instead of 41. In the
product, the swarm's start looks at processes and files with fewer calls to the system, and reads a project's settings three times instead
of five. Over the sample that took about 43 % off the processor time, and it was lower in all 18 comparisons. Fewer threads brought
nothing.

**The proof that no kill is lost:** for each test in the sample, the list of points where it killed (`died-of`, which `killed_on` in
`src/tests/detours.blood` returns as `Killed.at`) has the same points before and after. Single runs differ, by which of the
threads comes first, so the sample ran six times in each state, before and after in turns. A point that all runs before had and that
is missing in every run after a change is a lost kill, and the change is taken out or corrected.

There was none. But some single runs of "main moves, 1 of 3" lack points that all six runs before had, mostly five, and up to 11. In nearly
all of these runs the chat is killed more often beside the tickets (about 85 kills instead of 79), so the 20 kills after the end of the part
are used up a little earlier. Nearly all of the points missed at that end are among those that part 2 killed at, in the one run of it that
was recorded. The others are steps of the chat that come while the tickets are in another state.

The guards stay as they are: `AT_LEAST`, "each part of every way has a test" and "all parts of a way together are killed wherever a swarm
is that is killed on all of it" in `src/tests/survives_kills.blood`, and `BEYOND` in `src/tests/life.blood`.

An optimized build of the program that they start stays out. It took 23 % off one kill test, but building it costs about 400 s of
processor time.

## 7. The tests of the pictures

The slowest of `src/tests/tools_pictures.blood` took 103 s on a busy machine, with the 45 stories of that time, and holds up its block
of 512. The file has six tests, all with `@tag("slow")` and a limit of 400 s: four about the pictures and two whole reviews, which draw
no story. Since the website came there are 293 stories. Each of the four draws all of them once or twice, and each new or different one
nine more times, since a picture has to look the same ten times from the start:

| Test | Drawings |
|---|---|
| a colour changed by too little to see | 707: all once, and the 46 that show the colour nine more times |
| missing, left over and other pictures | 622: all twice, and two of them nine more times each time |
| a broken story | 291: all once |
| a story that looks another way each time | 602: all twice, one of them nine more times, and another nine more times since this change |

So splitting a test would only build Storybook and draw the stories once more.

With 293 stories the first test hit its limit in the full `verify`, and the part took 674 s. So the drawing itself was made cheaper, which
also helps the part `pictures`. Of the 0.87 s that one drawing took on a quiet machine, 0.39 s was the wait for 500 ms without a request.

- **A real condition replaces that wait.** All requests are answered, and after that two frames were drawn, the fonts and pictures are
  there, the page is idle, no timer of up to 500 ms is left, and the page has asked for nothing else. It takes 0.03 s. A story that only
  gets its final look after a timer, an answer and a picture is now part of the last test.
- **The browser starts one process for each drawing instead of three.** The other two were for the suggestions of its address bar
  and for a page kept ready. That takes about 17 % off the processor time.
- **The tests draw six stories at a time instead of four,** since a drawing still waits part of its time. The part keeps its two workers
  and its share of two cores.

Alone, the first test took 124 s afterwards, still with four at a time, and the whole part 236 s instead of 373 s. What the part takes
beside all others only shows in the full `verify`.

They get a tag and a part of their own in `src/tools/parts.blood`, beside the others, as the tests with containers have. That part
starts at the beginning of the gate. Every test is still in exactly one part.

What the tree asks of that:

- **The lane has to have room.** `blood-tests-docker` and `blood-tests-all` together take all cores of the lane `Tests`
  (`.Fixed(8, 4)` and `.Without(4)`), and `Plan.starts` in `src/tools/gate.blood` lets a part wait that doesn't fit. A part without
  `cores` counts as all of them. So the new part gets a share of its own, which `blood-tests-all` gives up (`.Without(6)`). Otherwise it only starts when
  one of them has ended, or both, depending on its share. With fewer than 8 cores (`FEW`) the parts run one after the other, as the
  two do now. The test "the tests with containers run beside all others, and with few cores before them" in
  `src/tests/tools_gate.blood` says that those two take exactly all cores and that the others leave out only `docker`, and changes
  with it.
- **`blood-tests-all` has to leave out two tags.** `--without` of `./tools.sh tests` and `Wanted.without` in
  `src/tools/blood.blood` take one.
- **The tests are built once more.** `tests` in `src/tools/blood.blood` gives each tag a slot of its own (`tests-$tag`), so that the
  parts don't wait for each other's builds. The new part so builds its tests beside the other two at the beginning of the gate. Before
  the website came, that took the part about 54 s on the busy development machine. What the three builds cost beside each other only
  shows in CI.
- **The name `pictures` is taken** by the part that compares the stories with their pictures.

## 8. The idle cores

`blood-tests-all` gets more workers from the start, so it can use what the tests with containers leave idle. `Part.workers` in
`src/tools/gate.blood` already is separate from `Part.cores`, so nothing has to be handed over while the gate runs.

The tests with containers took 372 s of the 420 s, so they may get only a little slower. If a test comes near its time limit, the
number of workers goes down, not the limit up.

## 9. The time before the first test

`tests` in `src/tools/blood.blood` builds two programs (`stand` and `program`) and the tests before the first one runs, and before
them the program of the scripted agents when what it's made from has changed. In a local run that took about 54 s.
CI's share isn't known. It is measured with the profile, and changed only if it turns out to be one of the largest costs.

## 10. How it's checked

- After each change: the sample of section 6, or the tests that the change touches.
- For sections 7 and 8: the tests of the gate (`src/tests/tools_gate.blood`, `tools_blood.blood`), and the number of tests over all
  parts, which is the same as before.
- Once at the end: the whole `verify` in `/audit`, then CI on the pull request, which shows the time on AWS.

## 11. Left to whoever builds it

Which changes the profile leads to, the name of the new tag and part, and the numbers of workers.

## 12. After the first audit

CI's `verify` was red, and the slow tests were measured again by kind. The owner then decided D3 to D5. Where this section differs
from those above, it wins.

- **Containers:** they took most of their time in waiting for the real ACPX, which starts Node several times and waits a second after each answer,
  and in downloads. They now mount the stand-in in its place (`tests.real.stand_in`), and no test builds a Rust project. The
  tests in `halting_real.blood` and the one about the versions in the image keep the real one.
- **Pictures:** the four tests that draw use a copy of `web/` with the stories of two components, 7 instead of 293, and four
  drawings at a time. What they check is the same. The part `pictures` of the gate still draws every story.
- **A network without the internet:** `tools.sh` starts `gate` and `tests` through `src/tools/alone.pl`, in a network
  namespace that only has the loopback. Docker's service is outside of it, so the tests find `tests/support/bin/docker` first, which
  puts containers on an internal network of Docker, and gives builds a proxy that isn't there. A program that ignores the proxy
  could still connect in a build, but no build of a test has one. In a container of the swarm, Docker refuses the namespace, so the
  check of this repository can't run there yet. That was tried. `docs/implementation/build-order.md` names it as open.
- **`just prepare`** downloads what the gates need, before them. CI runs it as a step of its own. With `SWARM_OFFLINE`, which the gates
  set, whatever would download fails at once and names that command.
- **One image:** the swarm adds a line to a project's setup that installs `just`, so each test with a whole swarm built an image of its
  own. CI showed that, since there nothing of it was cached. They now get the shared one, which has `just` already. Only "the
  commands from start to end" and the tests about images still build one, from steps that `just prepare` has run.
- **Workers:** all programs of Blood on a machine share a pool of workers, and a run keeps the few that it got at its start. The runs
  of tests switch that off (`BLOOD_JOBSERVER=0`). Those with containers get up to 6.
- **The red test in CI**, "a whole epic is followed in the browser": the likely cause is that Chromium gives up requests when a
  network of the machine comes or goes, as with every container. The tests start it so that it doesn't notice
  (`src/tests/stand/netlink.c`). To find the cause if it comes back, CI also keeps what a failed swarm left behind and what the
  browser saw (`.cache/swarm-that-failed`, `.cache/website/whole/`), a failed swarm prints its whole reason, and what Playwright says
  is shortened to the failures.
