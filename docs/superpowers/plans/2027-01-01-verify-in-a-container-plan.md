# Verify in a container of its own: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the whole suite and each `swarm run` have a new container for each run, in which a suite can start containers itself, and nothing
in it can become the machine's root.

**Architecture:** `run.Docker` gets a second kind of container, one for a single job. For a project whose suite starts containers, its first program is
`inside nest`, which makes namespaces without the machine's root and starts Docker in them. `run.suite` decides between that, the strict container and the
machine itself, and is the only thing that gates, the CI agent and the import call.

**Tech Stack:** Blood 0.0.26, C for the program inside (`src/inside/container.c`, static), Docker on the machine. Inside: Docker 29.9.2, slirp4netns 1.3.8, Compose 5.7.0, Buildx 0.38.1.

**Spec:** `docs/superpowers/specs/2027-01-01-verify-in-a-container-design.md` ("the record"). Where the two disagree, the record wins. What the
spike ran is in `.cache/spike/nested-containers/` (`init.py`, `tight.sh`, `nested.json`, `suite.sh`, `hole.py`), which isn't committed. Its folder `store/`
isn't needed and is left alone.

## Global Constraints

- **The machine's root is never mapped** into what the starter starts. What runs as the container's root (`inside nest`, `inside own`, `slirp4netns`) comes from the swarm's own
  folder, mounted read-only, and never from a project's image.
- A project that doesn't say that its suite starts containers gets exactly the options of `SAFE` in `src/run/docker.blood`, and no other.
- Never `--privileged`, and never the machine's Docker socket in a container.
- The swarm never changes the machine. `check` shows the command.
- Only the owner changes `devices` and `suite_in_container`. Both are only in `project.yaml`.
- No test in `just check` starts a process. What does has `@tag("slow")`, and with real containers also `@tag("docker")`.
- `check` and `verify` never ask a model.
- Every download has a fixed version and a SHA-256 in the repository.
- `docs/design/**` is only changed by Task 1, through `/apply-decision`.
- What people read is simple English. Comments say what the code can't.
- A single test runs with `./tools.sh tests <part of its file's or its own name>`. One build or test at a time among a task's own agents: parallel agents only edit.
- Scratch files go to `.cache/<task>/`.

## Review Focus

1. A suite is stopped while its nested containers write into the worktree as another user: the next run starts, and Git works there. Task 6.
2. An image, a command or a file in the worktree is made to fool what runs as root, such as a link from the worktree to `/etc`: `inside own` follows no link and leaves its
   folders' borders alone. Task 2.
3. The user's number is unusual: above 65535, inside of 100000 to 165535, or a group that is the same as a device's. The maps stay valid. Task 2.
4. `docker compose up --build` in a suite: it builds, since Buildx is there. Task 8.
5. The machine has Docker but not what nesting needs (an old version, cgroup v1, AppArmor's restriction): the project waits with the reason and the command, and never fails half way through an epic. Task 7.

## File structure

| File | What it does |
|---|---|
| `src/inside/nest.blood` (new) | the starter: `inside nest` and `inside nest --try` |
| `src/inside/maps.blood` (new) | which user numbers inside are which on the machine. Pure |
| `src/inside/own.blood` (new) | `inside own`: gives files back to the user |
| `src/inside/container.c` | the system calls for both |
| `src/run/nested.blood` (new) | the options of both kinds of container, as words for `docker`. Pure |
| `src/run/nested.json` (new) | the seccomp profile, built into the program as `inside` is (`src/tools/made.blood`) |
| `src/run/engine.blood` (new) | fetches the engine into the namespace's folder |
| `src/run/suite.blood` (new) | where a suite or a command of the CI agent runs, and what is cleaned after it |
| `src/run/docker.blood`, `containers.blood`, `running.blood` | the new functions of the service, and the end of such a job |

---

### Task 1: Apply decisions 81, 82 and 83

Complexity: medium
Conducted by the main session.

All three in one task, as the owner wants it, with one commit each.

**Files:**
- Modify: `docs/design/T08-isolation-and-limits.md`, `docs/design/T01-running-a-swarm.md`, `docs/decision-log.md`, through `/apply-decision`
- Modify: `src/tools/untested.toml`, the names of tests that are marked with a changed rule

- [x] **Step 1: `/apply-decision 81`** in a fresh agent: R8.2-1, R8.2-2, R8.2-4, T8.5. The CI agent keeps its access to the project's CI. "On your machine" in R8.5-1 and R8.5-3 stays.
- [x] **Step 2: `/apply-decision 82`** in a fresh agent: R8.4-1, T8.2, T8.5. Devices stay out of what an adopted repository can name by itself.
- [x] **Step 3: `/apply-decision 83`** in a fresh agent: R1.1-3, R1.2-1, T8.4. A project with the exception of decision 81 doesn't wait.
- [x] **Step 4: Links.** `just links-check`, then `/reconcile-links` for whatever it reports.
- [x] **Step 5: List each new rule** in `[rules]` of `src/tools/untested.toml` with `step = ""` and the reason "Its test comes with the code, in this branch". Tasks 4 to 8 take them out again. Commit.

### Task 2: The starter, tried on Ubuntu first

Complexity: high

**Files:**
- Create: `src/inside/nest.blood`, `src/inside/maps.blood`, `src/inside/own.blood`, `src/tests/nest.blood`, `src/tests/nest_real.blood`
- Modify: `src/inside/container.c`, `src/inside/main.blood`

**Interfaces:**
- Produces: `inside nest <uid> <gid> <groups, with commas, or ''> <store> <folder,folder…> <word>…`. It runs as the container's root, does the seven steps of the record's section 6, and ends with the exit code of the
  words. The engine is in `/opt/swarm/engine`. What goes wrong before the words start is one line on its error output, with exit code 1.
- Produces: `inside nest --try <uid> <gid>`: makes the cgroup, the namespaces and the maps, mounts a `/proc` and an overlay, and opens `/dev/net/tun`. Exit code 0, or 1 with one line for each thing that is refused, beginning with
  `user namespaces`, `cgroups`, `mounting` or `/dev/net/tun`.
- Produces: `inside own <uid> <gid> <folder>…`: every file in these folders that belongs to somebody else is the user's afterwards.
- Produces: `inside.maps.of(own: i64, more: Vec<i64>) -> Vec<(i64, i64, i64)>`: the lines of a map (inside, on the machine, how many), for 65536 numbers inside.

- [x] **Step 1: Write the failing tests** in `src/tests/nest.blood`, without processes:
  - `"the machine's root is nobody inside"`: for each of `of(1000, [])`, `of(1, [])`, `of(65534, [])`, `of(70000, [])`, `of(100000, [])`, `of(165535, [])` and `of(100, [998])`, no range on the machine holds 0, no two ranges overlap on either side, and the user's own number is itself.
  - `of(1000, []) == [(0, 100000, 1000), (1000, 1000, 1), (1001, 101001, 64535)]`.
  - `"only the group of a device is there too"`: `of(100, [998])` maps 100 and 998 to themselves and nothing else below 65536 on the machine.
  - `"a user inside of the usual range moves it"`: for `of(100000, [])` the other numbers begin at 200000.
- [x] **Step 2: Run** `./tools.sh tests nest`. Expected: fails to build, `inside.maps` doesn't exist.
- [x] **Step 3: Write `maps.blood`**, then `container.c` and `nest.blood`. `init.py` and `nested.json` of the spike show the order and the calls. Different from there:
  - It collects what has ended, as `inside_live` does, until the words have ended.
  - Before the engine starts, it mounts an empty file with mode 0 over `/dev/net/tun`, in the new mount namespace.
  - `slirp4netns` is waited for through `--ready-fd`, and the engine until `docker version` answers, 30 seconds at most each.
  - The engine gets `--data-root=<store>`, `--exec-root=/run/docker`, `--host=unix:///run/docker.sock` and the user's group. Its output goes to `/tmp/engine.log`, whose last 20 lines are shown when it doesn't start.
  - Before the words, and again after them: `docker rm --force --volumes` for all containers, then `docker volume prune --all --force` and `docker network prune --force`.
  - The words get `DOCKER_HOST=unix:///run/docker.sock`, `TESTCONTAINERS_HOST_OVERRIDE=127.0.0.1` and `TESTCONTAINERS_CONNECTION_MODE=docker_host`, no capabilities, and the user's number, group and groups of devices.
- [x] **Step 4: Write `own.blood`** with `openat` and `O_NOFOLLOW` for each folder on the way and `fchownat` with `AT_SYMLINK_NOFOLLOW`. It doesn't enter another mount than that of the folder it was given.
- [x] **Step 5: Run** `./tools.sh tests nest`. Expected: passes.
- [x] **Step 6: Write `src/tests/nest_real.blood`**, `slow` and `docker`, calling `docker run` with the words of `tight.sh` and the built `inside`:
  - `"what nesting needs is tried"`: `nest --try` ends with 0 with these options. With `SAFE` alone it ends with 1 and names `user namespaces`.
  - `"files are given back, and no link is followed"`: a folder has a file of 100000, a folder of 100033 with mode 0700, and a link to a file of root's outside. After `inside own`, the first two are the user's and that file is still root's.
- [x] **Step 7: Try it on Ubuntu 24.04**, as the runner `ec2-16` has it: in `.cache/task-2/`, the cloud image `https://cloud-images.ubuntu.com/releases/noble/release/ubuntu-24.04-server-cloudimg-amd64.img` in QEMU with KVM (from `nix-shell -p qemu cloud-utils`), with `docker-ce` from Docker's packages. Run `nest --try`, then the spike's `suite.sh` through
  `nest`: without changes, with `apparmor=unconfined`, and with `sysctl kernel.apparmor_restrict_unprivileged_userns=0` as well. Write down in `.cache/task-2/RESULT.md` which of them it takes and the exact refusals. Tasks 3 and 7 use that.
  When it can't work with both, the task has failed with that reason (the record's Risks).
- [x] **Step 8: Try one level deeper** on this machine: `nest --try` inside of `nest`, in a container of the inner Docker. Write the result into the same file. When it's refused, Task 8 writes into the docs that this repository takes the exception when the swarm builds itself. Nothing is built for it.
- [x] **Step 9: Stop the virtual machine, remove its image, and commit.**

### Task 3: Containers for one job, and the engine

Complexity: high

**From Task 2, as built:**
- `src/run/nested.json` is there already. `inside` is a library (`src/inside/inside.blood`), and its verbs are in `src/inside/main/main.blood`, built as `inside.main.main` by `made.blood`.
- `nest` needs a fresh, writable `/run` and `/tmp` in its container. The store and the folders have to belong to the user who is passed in. It puts `/opt/swarm/engine` at the end of the words' `PATH`.

**Files:**
- Create: `src/run/nested.blood`, `src/run/nested.json`, `src/run/engine.blood`, `src/tests/nested.blood`, `src/tests/engine_real.blood`
- Modify: `src/run/containers.blood`, `src/run/docker.blood`, `src/run/running.blood`, `src/run/image.blood`, `src/tools/made.blood`, `src/sys/places.blood`, `src/projects/settings.blood` (the field of `Tools`), and every stand-in of `run.Docker` in `src/tests/` and `src/manual/`
- Test: `src/tests/nested.blood`, `src/tests/image.blood`, `src/tests/docker_commands.blood`, `src/tests/engine_real.blood`

**Interfaces:**
- Consumes: `inside nest`, `inside nest --try` and `inside own` from Task 2, and its `RESULT.md`.
- Produces in `projects.settings`: `Tools` has `pub containers: bool = false`.
- Produces in `run`:
  - `pub struct Alone { pub devices: Vec<str> = [], pub store: Option<str> = .None, pub gives_back: Vec<str> = [] }`. `store`: None is the strict container. `gives_back`: folders in which nested containers can have written.
  - in `service Docker`: `fn run_alone(whose: Whose, name: str, folder: str, mounts: Vec<Mount>, image: Image, how: Alone, job: Job) -> Running fails { ContainersFailed }`, `fn give_back(whose: Whose, folders: Vec<str>) -> () fails { ContainersFailed }`, and
    `fn cannot_nest(whose: Whose) -> Vec<str>`, which is empty when it can.
  - `Where` has `Alone(Container, Alone)`. Its end is `Docker.stop`, then `give_back` when there is a store, also when the job ended by itself.
- Produces: `run.nested.words(how: Alone, user: (u32, u32), groups: Vec<u32>, has_apparmor: bool, engine: str) -> Vec<str>`, the options of `docker run` beside names, labels and mounts.
- Produces: `run.engine.ready(home: sys.Home) -> str needs { … } fails { run.ContainersFailed }`: the folder with the engine and `inside`, fetched when it isn't there. `sys.Home.engine() -> str` is `engine` in the namespace, `sys.ProjectHome.store() -> str` is `ci-store` in the project.

- [x] **Step 1: Write the failing tests** in `src/tests/nested.blood`, without processes:
  - `"a suite without containers of its own gets the strict options"`: `words(Alone {}, (1000, 100), [], false, "/e")` has `--cap-drop=ALL`, `--security-opt=no-new-privileges`, `--read-only` and `--user=1000:100`, and no `--cap-add`, `--device`, `seccomp`, `systempaths`, `apparmor` or `writable-cgroups`. With `has_apparmor` it's the same.
  - `"what nesting needs, and nothing more"`: with a store, the words beside mounts are exactly `--cap-drop=ALL`, `--cap-add=SETUID`, `--cap-add=SETGID`, `--cap-add=CHOWN`, `--security-opt=seccomp=/e/nested.json`, `--security-opt=systempaths=unconfined`, `--security-opt=writable-cgroups=true`, `--device=/dev/net/tun`, `--read-only`, `--pull=never`, `--user=0:0`. `--security-opt=apparmor=unconfined` comes only with `has_apparmor`.
  - `"a device brings its own group and no other"`: `Alone { devices: ["/dev/kvm"] }` with groups `[998]` has `--device=/dev/kvm` and `--group-add=998` in the strict container. With a store, 998 is in the words of `inside nest`.
  - `"nothing is privileged"`: no words of either kind contain `privileged` or `docker.sock`.
  - `"the system calls are Docker's and 19 more"`: in `nested.json`, the last group allows exactly the 19 names of the record's section 6, and no other group has one of them.
  - in `src/tests/image.blood`, `"only a suite with containers needs more in the image"`: with `containers: false` the Dockerfile is what it was before this task, letter for letter. With `true` it installs `iptables` and links `/usr/local/lib/docker/cli-plugins/docker-compose` and `docker-buildx` to `/opt/swarm/engine`.
- [x] **Step 2: Run** `./tools.sh tests nested`. Expected: fails to build.
- [x] **Step 3: Write `nested.blood`, `nested.json`** (from the spike) and the field of `Tools`. `made.blood` writes the profile into the program as it does for `inside`.
- [x] **Step 4: Write `engine.blood`.** It's a `docker build --output=type=local,dest=<folder>` of a Dockerfile with `FROM scratch` at its end and `ADD --checksum=sha256:…` for the four downloads: Docker 29.9.2 (`download.docker.com/linux/static/stable/x86_64/`), slirp4netns 1.3.8, Compose 5.7.0 and Buildx 0.38.1 from their releases on GitHub.
  The folder's name has a hash of the Dockerfile and of `inside`. It's filled beside its place and then renamed, under a lock, and older ones are removed when no container runs.
- [x] **Step 5: Write `run_alone`, `give_back` and `cannot_nest`** in `docker.blood`. `run_alone` is an attached `docker run` with the container's name and labels, so that `clean` finds it, and the job's output and `keeps` as in `Machine.start`. `give_back` runs `inside own` in an image made `FROM scratch`, with `--network=none`, `--read-only`, `--cap-drop=ALL` and the capabilities `CHOWN`, `DAC_OVERRIDE` and `FOWNER`. `cannot_nest` runs `inside nest --try` in that image with the words of a suite with a store.
  Whether the machine has AppArmor is in `docker info --format={{.SecurityOptions}}`.
- [x] **Step 6: Extend `src/tests/docker_commands.blood`** with `"a container for one job"`: the words for both kinds, from its start to its end, and that a job that is killed ends with `rm --force --volumes`, and then `own` when it has a store.
- [x] **Step 7: Write `src/tests/engine_real.blood`** (`slow`, `docker`): `"the engine is fetched once"`: `ready` twice gives the same folder, the second time without a build, with `dockerd`, `docker`, `docker-compose`, `docker-buildx`, `slirp4netns` and `inside` in it. `"this machine can nest"`: `cannot_nest` is empty.
- [x] **Step 8: Run** `./tools.sh tests nested`, `image`, `docker_commands` and `engine_real`. Expected: all pass. Commit.

### Task 4: The three settings

Complexity: medium

**Files:**
- Modify: `src/projects/settings.blood`, `src/projects/settings_reader.blood`, `src/projects/settings_texts.blood`, `src/run/gates_there.blood`
- Test: `src/tests/settings.blood`, `src/tests/gates.blood`

**Interfaces:**
- Consumes: `Tools.containers` from Task 3.
- Produces: `Settings` has `pub devices: Vec<str>` and `pub contained: bool`. In `project.yaml`: `devices: []` and `suite_in_container: true`. In `tools` of `gates.yaml` and `swarm.yaml`: `containers: false`.
- Produces: `gates_in` gives `tools.containers` as true when the settings or an adopted repository say so, and always as false when `settings.contained` is false.

- [x] **Step 1: Write the failing tests** in `src/tests/settings.blood`, each marked with the rule that Task 1 made for it:
  - `"only you let a suite out of its container"`: without the line `contained` is true. `suite_in_container: false` in `project.yaml` makes it false. In `gates.yaml`, and in `verify` there, it's refused with "isn't allowed here, only you change that, in project.yaml".
  - `"only you name devices"`: `devices: [/dev/kvm]` is read. In `tools` of `gates.yaml` it's refused with the same words. `kvm`, `/etc/passwd`, `/dev/../etc/passwd`, `/dev` and `/dev/net/tun` are refused, each with the reason.
  - `"a project says that its suite starts containers"`: `tools: {containers: true}` is read, and `containers: 3` is refused.
  - in `src/tests/gates.blood`, `"one repository that starts containers is enough"`: two adopted repositories, of which one has `containers: true`, give true. With `suite_in_container: false` they give false.
- [x] **Step 2: Run** `./tools.sh tests settings`. Expected: fails to build.
- [x] **Step 3: Write it**, with what each setting means beside it in `settings_texts.blood`:
  - `devices: []                      # of this machine, for the whole suite, such as /dev/kvm`
  - `suite_in_container: true         # false: the whole suite runs on this machine itself and can open all your files`
  - `containers: false              # true: the whole suite starts containers itself, such as with Docker Compose`
- [x] **Step 4: Take the covered rules out of `untested.toml`, run** `./tools.sh tests settings` and `./tools.sh tests gates`. Expected: pass. Commit.

### Task 5: The suite and `swarm run` go into their container

Complexity: high

**From Task 3, as built:**
- `Where.Alone(Container, Alone, Whose)` has a third part. `run.engine.ready(home, variables)` and `run.docker.Real(variables, home)` have a second one; tests pass `tests.real.home()`.
- `Running.kill` and `Running.ended` return `run.Over { code, left }`. `left` has a line for each thing that the container left behind. `watched` in `gates.blood` and `heard` in `ci_agent.blood` write them into their logs. Test here that they arrive there, since only now they start such containers.
- `run_alone` doesn't add the container's own folder to `gives_back`. The caller does.

**Files:**
- Create: `src/run/suite.blood`, `src/tests/suite.blood`
- Modify: `src/run/gates.blood` (`in_slot`), `src/roles/ci_agent.blood` (`runs`, `moved`, `RUN`, `VERIFY`), `src/outer/import_tries.blood` (`runs`), `src/swarm/loops.blood` (`shop_of`), `src/run/crew.blood`
- Test: `src/tests/suite.blood`, `src/tests/roles_ci.blood`, `src/tests/whole_ci.blood`, `src/tests/importing.blood`

**Interfaces:**
- Consumes: `Docker.run_alone`, `Alone`, `ProjectHome.store()`, `Settings.devices`, `Settings.contained`, `Tools.containers`.
- Produces: `pub struct Suite { pub home: sys.ProjectHome, pub settings: projects.settings.Settings, pub machine: run.machine.Machine, pub whose: Whose }` and
  `pub fn Suite.start(s: Suite, tools: projects.settings.Tools, image: Option<Image>, job: Job) -> Running needs { … } fails { BuildFailed, ContainersFailed }`. Gates and the CI agent call it, and nothing else starts a job of theirs. `Gates` has `machine` only for that.

- [x] **Step 1: Write the failing tests** in `src/tests/suite.blood`, with the stand-in for `run.Docker`:
  - `"each run has a container of its own"`: two jobs give two names, `suite-<the job's name>`, and both are gone after their end. Mounts are those of `what_it_sees` with `ci: true`.
  - `"only who starts containers gets a store"`: `store` is None, or `home.store()` with `containers: true`. `gives_back` is then CI's worktree, CI's package folders and the container's own folder.
  - `"the exception runs on the machine"`: with `contained: false` the job goes to `Machine.start`, and `run.Docker` isn't asked for a container.
  - `"an import's suite isn't the project's"`: its container has no project in `whose`, its image has, and its store is in the import's own folder.
- [x] **Step 2: Run** `./tools.sh tests suite`. Expected: fails to build.
- [x] **Step 3: Write `suite.blood` and call it.** In a container the program of the gate is `[INSIDE, "gate"]`, as for check. The file that keeps the slot stays with the `docker` program on the machine, so a run that outlives a killed swarm keeps its slot.
- [x] **Step 4: A branch that was moved** (`moved` in `ci_agent.blood`): plain code puts it back in every case, and the refusal says "It's put back, and your files stay as they are. Hand in again". The command with `git update-ref` is gone.
- [x] **Step 5: Turn the tests around** that expect the CI agent on the machine: `roles_ci.blood`, `whole_ci.blood`. In `whole_ci.blood`, the branch is moved by the test itself, since `swarm run` can't any more.
- [x] **Step 6: Run** `./tools.sh tests suite`, `roles_ci`, `whole_ci` and `importing`. Expected: pass. Commit.

### Task 6: Nothing is left

Complexity: medium

**From Task 5's review**, to do here:
- `src/tests/suite.blood`: a case that goes through `Gates.run` with `contained: false`, since the choice of `g.program` over `[INSIDE, "gate"]` in `gates.blood` has no test.
- `src/tests/whole_ci.blood` no longer asserts that the tree that the CI agent sees at its start is that of the failed verify in `gate_run`. Put it back, such as with `swarm run 'git rev-parse HEAD^{tree}'` in the script.
- An import's container is called `suite-<project>-<job>`, since containers without a project share their names.

**From Task 3, as built:** `left` of `run.Over` says whether giving back failed. `ci-foreign` is only removed when it did not.

**From Task 2's review**, to do here: in `src/inside/container.c`, `gives` keeps two files open per level of folders, so a tree of about 500 levels can't be given back. Raise the soft limit of open files to the hard one in `inside_own`. Also move the helper `maps` above the comment of `inside_apart`.

**Files:**
- Modify: `src/run/suite.blood`, `src/swarm/recover.blood`, `src/outer/loop.blood`, `src/outer/removing.blood`, `src/outer/importing.blood`, `src/app/app.blood` (`remove`), `src/projects/archive.blood`
- Test: `src/tests/suite.blood`, `src/tests/archive_there.blood`

**Interfaces:**
- Consumes: `Docker.give_back`, `Suite` from Task 5.
- Produces: `pub fn run.suite.takes_back(home: sys.ProjectHome, whose: Whose) -> () needs { … } fails { ContainersFailed }`: gives back what a run with a store left, when there is the file `ci-foreign` in the project's folder. `Suite.start` writes that file, with the folders in it, before such a run, and removes it after they were given back.
- Produces: `pub fn run.suite.remove_store(home: sys.ProjectHome, whose: Whose) -> () needs { … } fails { ContainersFailed }`.

- [x] **Step 1: Write the failing tests** with the stand-in:
  - `"what a killed swarm left is given back before Git runs there"`: with `ci-foreign` there, `recover` asks for `clean`, then `give_back` with its folders, then anything of Git. Without the file, `give_back` isn't asked for.
  - `"a store goes with its project"`: deleting and archiving a project and `swarmcafe remove` give the store back and then remove it. A `give_back` that fails refuses the removal with Docker's reason, and a second try works.
  - `"an import that is thrown away takes its store along"`.
- [x] **Step 2: Run** `./tools.sh tests suite`. Expected: these fail.
- [x] **Step 3: Write both functions and call them**: after `Docker.clean` in `recover.blood`, `loop.blood`, `removing.blood` and `app.blood`, and before an import's folder is removed. `tidy` of an archived project removes `ci-store` too.
- [x] **Step 4: Run** `./tools.sh tests suite` and `archive_there`. Expected: pass. Commit.

### Task 7: What `check` says, and what agents are told

Complexity: medium

**From Task 4**, to do here:
- An import loses `containers: true`: `src/outer/import_done.blood` drops it where the result is saved, where it's read back, and in `gate_files`, and `src/roles/importer.blood` leaves it out too. Carry it through (R8.4-2), with a test that an import's `gates.yaml` has it.
- `src/projects/settings_reader.blood`: `devices` or `suite_in_container` in a group of `project.yaml` itself, such as an entry of `repositories`, gets the usual "there is no such setting" and not "only you change that, in project.yaml".
- `./tools.sh tests tests.looking` runs only that file. `tests looking` runs every test with the word in its name.
- From Task 6's review: call `run.suite.takes_back` also before Git reads CI's worktree right after a run, in `runs` of `ci_agent.blood` (`tree(shop)`) and before `s.now` in `shop.blood`, so that the reason is Docker's and not Git's. In `src/tests/cli_commands.blood`, the stand-in notes `remove_images` too, and the test asserts that giving back comes first. A blank line between `maps` and the comment of `inside_apart` in `container.c`. `tests.suite.verifies` doesn't need `std.sys.Env`.

**Files:**
- Modify: `src/outer/looking.blood`, `src/run/shop.blood` or where an epic's image is built for its check, `src/roles/importer.blood`, `src/outer/import_work.blood`, `src/roles/request.blood`, `src/roles/texts/ci_agent.md`, `import.md`, `qa_lead.md`, `coder.md`, `.github/actions/setup/action.yml`, `.github/workflows/ci.yml`, `.github/workflows/release.yml`
- Test: `src/tests/looking.blood`, `src/tests/epic_work.blood`, `src/tests/texts_of_roles.blood`, `src/tests/importing.blood`

**Interfaces:**
- Consumes: `Docker.cannot_nest`, `GatesThere.tools.containers`, `Settings.devices`, `Settings.contained`, `.cache/task-2/RESULT.md`.
- Produces: looks about `containers in the suite` and `devices`, both with `outside: true`, so that the project waits and is tried again.

- [x] **Step 1: Write the failing tests**, each marked with the rule that Task 1 made for it:
  - `"only a project that needs them waits for nested containers"`: two projects, of which one has `containers: true`, and a stand-in whose `cannot_nest` gives `["user namespaces are restricted by AppArmor"]`. That one doesn't start and the look has this text. The other one starts. With `suite_in_container: false`, both start and `cannot_nest` isn't asked.
  - `"a device that can't be opened is named"`: `/dev/kvm` that isn't there, and one that the user may not open, give "devices: /dev/kvm isn't there" and "devices: you may not open /dev/kvm. Its group is kvm". A project with the exception isn't asked about devices.
  - `"an epic that needs nested containers fails its check where there can't be any"`: its `swarm.yaml` gets `containers: true`, and the failed check has the reason.
- [x] **Step 2: Run** `./tools.sh tests looking`. Expected: these fail.
- [x] **Step 3: Write it.** For AppArmor's restriction the look ends with the command from `RESULT.md`, and with the line for `/etc/sysctl.d/` that keeps it. The look comes before that about the tools, and while it has a problem no image is built for the project.
- [x] **Step 4: The texts for agents.** `ci_agent.md`, `request.blood` and the usages: the suite and `swarm run` are in a container of their own, a new one each time, with the project's tools. What one command starts or installs is gone for the next. Git can only be read there. `import.md` and `importer.blood`: `containers: true` for a suite that
  starts containers, a browser without its own sandbox (`--no-sandbox`) when the suite doesn't start any, and `swarm needs` only for a device or for a suite that can't be in a container, which the owner then sets. `qa_lead.md` and `coder.md`: "If one can only run with the whole suite, leave it out". The recordings of these texts are made anew.
- [x] **Step 5: CI.** The setup of the jobs that run `verify` gets a step that runs the command from `RESULT.md` on GitHub's and our own machines, with a comment that says why.
- [x] **Step 6: Run** `./tools.sh tests looking`, `epic_work`, `texts_of_roles` and `importing`. Expected: pass. Commit.

### Task 8: Real suites, and the pages

Complexity: high

**Still open from the tasks before:**
- `R8.5-4` is still in `untested.toml`. Task 5 built it, so mark the tests in `src/tests/suite.blood` and here that show it.
- `swarm run` of the CI agent shows the starter's raw line when the machine can't run nested containers. Give it the reason and the command, as the suite does in `shop.blood`.
- The engine's folder is 326 MB. Use `tests tests.<file>` to run the tests of one file only.

**From Task 5:** besides "three epics at once in real containers", no test of `whole_real.blood` was run since the suite is in a container. Those that read process numbers on the machine, or expect the CI agent there, are turned around here.

**From Task 2, as built:** a nested container with `SYS_ADMIN` can unmount what covers `/dev/net/tun`, so the device also gets mode 0600 there. `"a suite sees only what it was given"` tries that too: such a container unmounts the cover and still can't open the device. `"no other role reaches the machine"` is now marked `[R8.2-2]`. One level deeper is refused, so the pages say that this repository takes the exception when the swarm builds itself.

**Files:**
- Create: `src/tests/suite_real.blood`, `src/tests/stand/nested/` (the small suites: Compose, Testcontainers for Python, a browser)
- Modify: `src/tests/whole_real.blood`, `src/tests/crew.blood`, `src/tools/untested.toml`
- Modify: `docs/architecture/agents.md` (5 and 7), `scheduling.md` (3), `overview.md` (5), `repository.md` (3), `testing.md` (1, 4, 5), `docs/implementation/build-order.md`

**Interfaces:**
- Consumes: everything above. All tests have `slow` and `docker`, so they run in the part `blood-tests-docker`.

- [x] **Step 1: Write the tests** in `src/tests/suite_real.blood`, through `Suite.start` with the real Docker, on images with pinned versions:
  - `"compose, testcontainers and a browser"`: a suite that runs `docker compose up --detach --build` with a service that it builds and one with a published port, one with Testcontainers, and one with Chromium and its own sandbox, each end with 0. Chromium with `--no-sandbox` also ends with 0 in the strict container.
  - `"two suites with the same ports and names"`: both run at once with port 5432 and the container name `same-name`, and both end with 0.
  - `"images stay, and nothing else"`: after a normal end, the store has images and no container, volume or network. The second run prints no `Pulling`.
  - `"a killed suite leaves nothing"`: it's killed while a nested container writes into the worktree. Within 10 seconds no container with its label and no process with its store in the command line is there, every file in the worktree is the user's, and the next run ends with 0.
  - `"a suite sees only what it was given"`: it can't read a file beside the worktree, `/var/run/docker.sock` isn't there, `docker ps` doesn't show a container of the machine, and `/dev/net/tun` can't be opened.
  - `"no program in the image becomes the machine's root"`: an image with a setuid copy of a program that opens `/proc/sys/kernel/core_pattern` for writing and closes it again without writing. It's refused in the suite, and for root in a nested container. The same program without the starter, with the same options, gets through, or the test proves nothing.
  - `"a device of a group"`: a suite with `devices: [/dev/kvm]` can open it, and one without can't. Without that device on the machine, the test is skipped and says so.
- [x] **Step 2: Extend `src/tests/whole_real.blood`**: `"[R8.2-1] no other role reaches the machine"` now includes the CI agent, whose `swarm run 'touch …'` outside of the project fails. `"nothing that the CI agent started is left"` is about containers. A swarm that is killed during a suite with nested containers and started again leaves none of them, and the epic gets to Done. `crew.blood` is turned around in the same way.
- [x] **Step 3: Run** `./tools.sh tests suite_real`, then `whole_real` and `crew`. Expected: pass. When one takes more than a minute, split it, since `verify` has a limit of 30 minutes and a goal of 10.
- [x] **Step 4: The pages** say how it is now, from the record's sections 6 to 9: both containers, the starter and why the engine isn't in the image, the store, the settings, what a machine needs, and the result of Task 2's Step 8 for this repository. No page still says that the suite runs on the machine itself, except for the exception.
- [x] **Step 5: `untested.toml`** has none of Task 1's rules any more. `grep -rn "on the machine itself" docs/architecture docs/implementation src/roles` only finds the exception. Commit.
