# Testing

*Draft. How swarm.cafe itself is tested.*

## 1. What runs where

| Gate | What it runs | When |
|---|---|---|
| `check` | what answers in seconds: lint, links, the quick tests, the state machines, the core with whole epics, the storage in memory against SQLite, the connectors' test suites in memory, whether every rule has a test, whether the constraints of the schema that need a test have one, whether every change of the schema has its migration, and the website's own checks | all the time |
| `check --full` | everything in `check`, every search of the workflow, and random epics that show that the search leaves nothing out | while you work on the code or the workflow |
| `verify` | everything in `check --full` but the comparison of the migrations with `main`, every test that plays the swarm, Git or other programs, the connectors' test suite over HTTP, many more random changes in both storages, whether each migration still fits its proof, the pictures of the website's stories, crashes of every scripted epic, every detour in whole epics, also killed after everything that it saves, a whole review of changed screens in a real browser, whether you approved every changed screen, three epics at once with scripted agents in real containers, and a swarm with real containers that is killed | in CI, for every epic, and in swarm.cafe's own repository before a push and after each merge |
| `just prove-all-migrations` | the proofs of all migrations, and migrations of fuzzed and recorded databases | in CI, in the job `migrations`: for a pull request that touches a migration, and after each merge |
| `e2e-tests` | real models and real agents | on a pull request once the owner approves them, before each release, and on demand |
| `github-tests` | the GitHub connector and small epics on the real GitHub | on demand, and before the push of a branch that changes the connector |

- `check` and `verify` never ask a model. All answers in them are scripted.
- That's enough for the workflow, because every transition is a yes or no in the end, whoever decides it. The tests go
  through both answers.
- `verify` needs Docker, and `check` doesn't. Neither ever connects to anything that isn't on this machine.
  [Section 3](#3-what-a-test-may-use) has the rules.
- What they need from the internet, such as packages, Blood, the C libraries and the images for containers, is downloaded
  before, by `just prepare`, which is part of no gate. Run it once in a new checkout, and again when a gate says so: when something
  is missing, the gate fails at once. `just prepare check` only gets what `check` needs.
- In most tests of `verify`, a stand-in starts the agents and check as ordinary processes. The scripted project's whole
  suite runs on the machine, as it always does.
- Both need Node for the website. `verify` also needs Nix for the browser that draws its pictures, and Git LFS for the
  pictures themselves.
- `just migration` and `just prove-all-migrations` need Java 21 or newer for CQL, and `make` with a C compiler to
  build E, which CQL uses, once. Both are in Git LFS, in `migrations/lfs/`. When one isn't there, `check`
  fails. `just prepare` downloads it, to be committed: the newest CQL, and the E that CQL can read.
- What `check --full` and `verify` add to `check` are the heavy parts. [Section 8](#8-heavy-parts-and-passedlock) says when
  they run.
- A gate leaves core 0 free for everything else on your machine. In CI it takes all cores. [Section 7](#7-staying-fast) says how
  it shares them out.
- `verify` proves and tries no migration. Whoever changes the schema runs `just migration`, which does both with the new one.
  `check` refuses a change without it, and the job `migrations` proves it again on the pull request.
- You never have to run `just prove-all-migrations` yourself, but you can. It makes no migration and changes no file.
- The connectors' test suites are written once for each kind of connector, and every connector of that kind passes the
  same one. The stand-in for merge requests does so in memory and with its file. The GitHub connector does so with a fake GitHub, in memory in
  `check`, and in `verify` also as a web server on the same machine. It answers as the real one was seen to.

**`github-tests`** show that it does. They ask no model and take a few minutes. They are part of no gate and don't run in CI,
which has no sign-in for the test project. The only secret that CI keeps is the one for `e2e-tests`, and only the two steps
that run them can read it.

- They only ever use the repository `swarm-cafe/test-project`, and `swarm-cafe/test-project-2` for an epic over two
  repositories. While that one doesn't exist, this test is skipped and says so. The swarm signs in as an app from the file that
  `SWARM_GITHUB_APP` names, and once more with your own account. The colleague is always your own account, from `gh`.
- The connector passes the suite of all connectors there. Four small epics with scripted agents get into `main`: one by
  itself, one after an approval, one after a requested change, and one after a failed job has run again.
- Every run has branches of its own, also in place of `main`. At the end, also after a failure, its pull requests are
  closed, its branches are gone and the rules of the repository are as they were. After a run that was killed, the
  next one in the same checkout does that first.
- Only one run at a time may go on. On the same machine, a second one is refused before it begins. Nothing prevents one on
  another machine, so don't start any there meanwhile.
- When the real GitHub answers differently, the fake one is corrected first, so that the gates find the mistake too.

## 2. When `e2e-tests` run

- **On a pull request**, they wait until the owner approves them there, with "Review deployments" at its checks. Without that, they
  never run and cost nothing. After a new push they wait again, for the new commit, and a run of the commit before ends.
- The result shows on the pull request, but it's no required check, so it never stops a merge.
- A pull request from a fork or of Dependabot never runs them and never gets the sign-in.
- **Before each release**, they have to pass, unless they have already passed on a pull request with exactly the same files.
- Otherwise they only run when somebody starts them, with `just e2e-tests`.
- They take their sign-in from `CLAUDE_CODE_OAUTH_TOKEN` when it's set, as in CI. Otherwise they use the one that Claude
  Code has on this machine, so you don't have to do anything. They only read it, anew for each test, and never save or
  renew it. Without one, or when it would end sooner than a test usually takes, that test fails before it begins and
  says so.
- They always use Sonnet with medium effort at most, and lower effort where that's enough. The models in the swarm's
  settings don't matter for them.
- They need Docker, and Go and Rust for three of the imports. What the machine doesn't have of these two, they get from Nix, in
  the same fixed version of nixpkgs as the browser for the pictures.
- All of them take at most 20 minutes together. The longest is the small epic from a wish to `main`, so it starts first, and
  the others run beside it, up to 14 programs at once. They share the images of their containers.
- A test fails as soon as it's clear that it can't pass any more, and at the latest after its own time limit.
- When a model doesn't answer a short question at all, the question is asked once more. A wrong answer counts at once.
- With a part of a name, as in `just e2e-tests import`, only the tests with that in their name run.

They test:

- every LLM transition, with the examples from its definition
- the wake-up calls, with other messages than the examples in [Chat](chat.md#3-first-step-who-has-to-wake-up): at least
  one for each of them, and some calls with several threads at once
- the chat, with real employees: whoever always has to answer does, one that has nothing to say stays silent, a wish in
  `#product` becomes an epic, and a comment on a story changes it. The product manager only asks you about the product,
  and a coder asks the dev lead about the implementation
- every role, with a real agent that has to use its commands and hand in a complete result. All others are scripted. The
  QA lead gets a test that can't fail and has to find it, and the CI agent has to tell a minor error from a real problem
- one task, built by a real coder up to the merge into its epic's branch. When the coder asks something, the test fails
- one small epic with two stories, built by real agents from your wish in the chat to `main`. You only say yes to it
- the import of small projects: with Node, with Python, with Go, with Rust and a release workflow, without tests, and with
  a test that fails. What the agent hands in has to run, and the requirements have to name how the project is released
- a coder that is halted in the middle and goes on with the same session in another container

When a model decides wrongly in real use, that case becomes a new example.

`just try-task <repository> <task-file>` has a real coder build a task of yours in the same way. It serves a copy of
the repository to this machine, made anew each time. So the repository itself stays as it is, and at the end you get the command
that fetches the result.

## 3. What a test may use

These rules hold for every test in `check` and `verify`. There are no exceptions.

- **No test connects to anything that isn't on this machine.** That includes Git, SSH, package managers, image
  registries and names such as `example.com`. A remote is a folder or a server on this machine.
- A test that containers can reach the internet reaches a server on this machine that stands in for it.
- **The gates enforce this**, and so does `./tools.sh tests`. All that they start is on a network of its own in Linux,
  which has nothing but this machine's loopback, so a connection to anywhere else fails at once. Docker's service isn't
  on it. So the tests start containers on a network of Docker without a way out, where they only reach each other, and their
  builds of images get a proxy that isn't there, so package managers can't download anything.
- **Programs of others are behind an interface**, such as ACPX. Everything else is tested with a stand-in for
  that interface, which answers at once.
- The real ACPX only runs in a few small tests of the interface itself. They test nothing else, and no other test
  starts it.
- Still to come is the interface itself, and one test suite that both the real ACPX and the stand-in pass:
  [ACPX behind an interface](../../tasks/acpx-behind-an-interface.md).
- **No test waits for time to pass**, or for a limit to run out. It waits for what it needs to happen, or moves a clock of its own.
  Only a test about the waiting of a real program waits for it, and nothing else is in that test.
- **The real thing is only in the test that is about it.** A test with real containers only checks what needs a real
  container. Whether an epic ends as it should is tested without them.
- **One test answers one question**, and starts from a state that is prepared for it. It isn't a long story of several
  commands.

**Scripted agents**

- A scripted agent plays any role, behind the same interface as a real one. So whole epics run in seconds, including
  findings, questions and failures.
- Tests can move the time forward, so nothing waits for a time limit or a usage limit.

## 4. Crashes

- The swarm is killed after every single step of an epic and started again. The epic has to end the same way, with
  nothing lost and nothing sent twice.
- It's really killed, after everything it saves. A crash while it recovers from the last one is tested too.
- In memory, `verify` tries a crash after each commit for the main epic, which goes through every state but
  Blocked and Cancelled, for every detour, such as findings, questions, failures and cancelling, and for several epics at once.
- The running swarm is killed too, with its agents, its Git and its CI: after everything it saves and everything it does
  outside its database. `verify` does so in every detour of a single epic.
- One way has all that is said on it too: a comment on a story, questions to you, one that you pass on, and a coder that
  answers while all coders are busy. Each message has to be there once and be handled once, however often it was killed.
- The swarm is killed after everything it saves while a project is added, gets another repository, is archived, taken back or
  deleted, and while an import ends.
- A conversation is also killed on its own, without tickets, and once more while it recovers.
- After a stop, and after a kill and a restart, nothing that CI started is left on the machine. `verify` tests that with
  a server that was started in the background.

## 5. Isolation

- From inside a container, tests try to reach your files, Git's own files in the central copy, Docker, the slots and
  who holds them, and the commands of other roles. Every attempt has to fail.
- An agent may change the `.git` file of a worktree, or put a link in its place. Tests show that this leads the swarm
  nowhere.
- Nothing of a run is left in its container for the next one: no process, no file and no sign-in. Tests leave all of
  these behind and look for them afterwards.
- Only the CI agent works on the machine. Every other role tries its commands, its worktree and its package folders, and
  gets to none of them.

## 6. Rules and assumptions

- Every rule in `docs/design` has a test that names it, or is on [a list](../../src/tools/untested.toml) with the reason
  why it has none and the step of the [build order](../implementation/build-order.md) that brings one. Otherwise `check`
  fails. It also fails when a rule on the list has a test by now.
- A rule that depends on what a role decides is named by its test in `e2e-tests`.
- Every assumption marked "(code)" has a test that names it, or is on the same list.
- For every constraint in the database that has a name, and for every one between several columns, a test writes to the
  database directly and tries to break it. It has to be refused. Without such a test, `check` fails. A `CHECK` on a single
  column, foreign keys, `NOT NULL` and plain `UNIQUE` need none.
- Every assumption is either a constraint or on the list with the reason why the database can't check it.
  It has a step there when a later one will test it.
- Every check of the [workflow](workflow.md) in sections 6 and 7 has a test that breaks something and sees it fail.

## 7. Staying fast

- Proofs of migrations run when a migration is made and in CI's job `migrations`, not in `check` or `verify`. `verify`
  only compares what they are about with what was proved, which takes less than a second.
- The tests on fuzzed and recorded databases run in that job too. They use the same seeds each time. `just migration`
  tries new ones, and so does the full run on `main`. A failure names its seed, so it can be repeated.
- **`check` takes less than 10 seconds on a machine that has nothing else to do**, so it can run after every change. It skips
  nothing that belongs to it: whatever takes longer is in `verify`.
- **No test in `check` starts a program or opens a connection.** The system refuses it there, and the test fails and says why.
  A test that has to, or takes long for another reason, has `@tag("slow")` and only runs in `verify`. By hand,
  `./tools.sh tests --only <words>` runs those with these words in their file or name.
- A test that needs an empty database gets a copy of a finished one, since making the schema takes three times as long.
- `check` leaves out the heavy parts too. On a pull request, it says which of them are outdated.
- `verify` skips a heavy part while nothing it reads has changed.
- Tests that don't depend on each other run side by side.
- **The parts of a gate run in two lanes at the same time**, and each lane has as many cores as the gate may use:
  - **Tests:** all tests, also the crashes, the detours and those with real containers. Blood runs 512 tests at a time, and the
    next ones start only once the slowest of them has ended. So the slowest run beside all others, as two parts of their own:
    those with real containers (`@tag("docker")`), and those about the website's pictures (`@tag("storybook")`). Most of
    these build Storybook and draw some stories, and the others are two whole reviews of changed screens in a browser. With fewer
    than 8 cores, the three parts run one after the other.
  - **Computation:** the searches of the workflow, and the random epics that they are compared with. It runs at the lowest priority, so it only takes what the tests leave
    idle. Its number of cores also limits how much memory the searches take together.
- In each lane, the longest part that still fits starts first.
- **The short parts** start at once and count in no lane: types, lint, links, the look at the migrations, the approvals,
  and the website's own checks and pictures.
- **The number of workers follows the machine**, in CI too. The part with all other tests gets one for every core, although it
  counts for only its share of the lane: the tests with containers beside it mostly wait, and leave their cores idle. For the same reason,
  those with containers get up to 6 workers and count for 4. Each part has its own workers. They aren't shared with other programs of Blood on
  the machine, since a part that starts while others work would have too few until its end.
- The tests with real containers share one image, which `just prepare` builds. Only tests about images build
  their own, from what is already on the machine.

## 8. Heavy parts and passed.lock

This is how swarm.cafe's own repository keeps its CI fast. The heavy parts are the searches of the
workflow, and the random epics that they are compared with.

- When a heavy part passes on your machine, `passed.lock` gets the hashes of all files it read. You commit that file.
- **A heavy part is outdated when a file that it reads has changed.** The scheduler of the gates is in no
  list, since the number of workers changes no result.
- **On a pull request**, the heavy parts don't run. CI compares `passed.lock` with the files, and fails when a part is
  outdated. `just verify` brings all of them up to date.
- **The migrations are proved and tried on a pull request**, in the job `migrations`, when its branch adds, changes or removes a
  migration, or changes what runs, proves or tries them. The example counts as a migration too. Otherwise the job says that there is
  nothing to do, and passes at once. `passed.lock` has no record of them, so a migration with a made-up proof can't be merged.
- **A change of the swarm's other code doesn't start these proofs and tests**, although the epics in the recorded databases go on
  with that code. If such a change stops an epic from going on there, only the full run after the merge finds it. Then there is no
  release.
- `just merge` opens the pull request of a pushed branch, and GitHub merges it when `check`, `verify` and `migrations` have
  passed. It may be behind `main`, but not in conflict with it. `just merge` ends when the branch is in `main`.
- **After the merge**, `release.yml` runs everything in full on `main`, whatever `passed.lock` says, one run at a time. Of the
  waiting runs only the newest stays, and it covers all merges before it. A made-up record in `passed.lock`, or two
  changes that don't fit together, are only found there, when they are already in `main`.
- That run also tries every migration on fuzzed databases with two new seeds. So it can find a mistake in a migration that is
  already in `main`. **Before its release**, a new branch replaces it with one under a new number, which starts from the same
  version. **After its release**, swarms may have used it, so the owner is asked. `check` refuses to change a migration in `main`,
  to use its number again, or to remove a released one.
- **A release also needs `e2e-tests`**, the fourth job there. It runs nothing when they have already passed on a pull request with
  exactly the same files. Whoever wants that approves them on the pull request ([section 2](#2-when-e2e-tests-run)). When GitHub
  doesn't say whether they passed, they run.
- When only `e2e-tests` fails, GitHub can repeat this job alone, and the release follows when it passes.
- **When all four pass**, the tested commit gets a tag and a GitHub release,
  `vYYYY.MM.DD.BuildNumber`: the UTC date and the number of the run. The program is built from that commit before, and attached
  with its checksum. When the build or an upload fails, there is no release. Failed and replaced runs leave gaps in the numbers.
- **When one fails**, there is no release, and merging goes on. The next green run releases everything since the last release.
- **The owner can release without `e2e-tests`**: they start the workflow `release` by hand on `main` and tick "Release without
  e2e-tests". It releases the newest commit there. `check`, `verify` and `migrations` run in full and have to pass, and the
  release notes say that it was released without `e2e-tests`. On another branch it releases nothing. An agent never does this on
  its own.
- Repeating an old run whose commit is in a release creates nothing. Don't repeat one while another is waiting, since it
  takes the waiting one's place.
- When `passed.lock` has a conflict, take either side and run `just verify`.
- `just ci-setup` puts the protection of `main`, the repository's security settings and the approval of `e2e-tests` in place.
  Run it before the first pull request: without it, `e2e-tests` would start with each push.

These limits only end a run that hangs. They are the same on your machine and on a pull request, but `migrations` has its
limit only in CI. On GitHub's machines, which only have 4 cores, `verify` has 120 minutes:

| Gate | Limit |
|---|---|
| `check` | 10 minutes |
| `verify` | 20 minutes |
| `migrations` | 20 minutes |

On `main`, where nothing is left out, each of them has 30 minutes.

A `check` is to be done within 5 minutes ([R12.4-2](../design/T12-keeping-work-flowing.md)). The limits are much longer because
two checks and a `verify` can run at the same time on your machine, and share the cores, and because GitHub's machines have
only a few.

In CI, `verify` runs on a machine of our own with 16 cores when the branch is in this repository. Pull requests from forks and
those of Dependabot always get one of GitHub's, and our machines refuse them. The `verify` of a release and
`e2e-tests` always run on such a machine of our own. All other jobs run on GitHub's machines.

## 9. Pictures of the website

- Every story has a picture in `web/pictures/`, in Git LFS. `verify` draws all stories again and fails when one differs by
  even one pixel. `just pictures` updates them.
- The browser and the fonts come from one fixed version of nixpkgs, so every machine draws the same pictures.
- A story that looks like its picture is drawn once. One that is new or looks different is drawn ten times, and is refused when
  these aren't all the same. So a story whose look depends on the timing never gets a picture.
- When a branch changes pictures, you review them with `/review-screens`. Your answers are committed with the branch, in
  `docs/reviews/screens/`.
- What the server sends to a page and takes from it is described once, in `src/site/data.blood`. The types in
  `web/src/data.ts` say the same for the pages, and `check` fails when the two differ. So no
  story can use data that the server can't send.
- `verify` fails while a changed picture has no approval or closed comment from you. An approval only holds for the two pictures
  you saw, so a new picture on the branch or on `main` needs a new one.
