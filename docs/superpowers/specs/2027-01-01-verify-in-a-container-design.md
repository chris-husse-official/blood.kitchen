# Verify in a container of its own, with nested containers

*Design of the branch `feature/verify-in-a-container`, agreed with the owner on 2027-01-01. It builds on the native
program, which is in `main`.*

## 1. Why

- Verify and the commands of the CI agent (`swarm run`) run on the machine itself, as its user. So code that agents wrote can
  read the owner's files and sign-ins.
- They run there because a suite can need Docker, a browser or a device. A container can offer all three.

## 2. Goals

1. Each run of the whole suite, and each `swarm run`, has a new container. It's gone at the end, with everything that was
   started in it. This includes the import agent's trial of the suite.
2. A suite can start containers itself, such as with Docker Compose or Testcontainers. They can't see or stop any container of
   the machine, and end with the run.
3. Images that were pulled once are there for the next run of the same project.
4. Nothing in such a container can become the machine's root.
5. `swarmcafe check` says when this machine can't do that and what is missing, for the projects that need it.

**Not in this branch:**

- Containers in an agent's own container. Check stays where it is.
- Nested containers that need `--privileged`. A project that needs them takes the exception (D1).
- A worktree for each run, which is the later brief `btrfs-worktrees.md`. That brief and `gates-from-omc.md` aren't in `main`
  yet, and so not in `tasks/` of this branch.
- Passing on the machine's Docker socket, in any case.
- Variables or sign-ins for suites, such as those of a private registry.
- Cleaning up old images, except when the project or the namespace is removed.

**It would have failed if** a suite could reach the machine's root, its Docker or a file that it wasn't given, or if a suite
without any need for nested containers got a looser container than today's.

## 3. Decisions

| Id | Decision | Source |
|---|---|---|
| D1 | The suite and `swarm run` are in a container, a new one for each run. Only the owner can have them run directly on the machine, for each project | owner, decision 81 |
| D2 | Devices of a suite are in the project's settings, and only the owner changes them | owner, decision 82 |
| D3 | A project says whether its suite starts containers. Where the machine can't do that, only such projects wait | owner, decision 83 |
| D4 | The engine inside is Docker, behind a starter of ours | owner, from three approaches (section 4) |
| D5 | D3's setting is with the tools, so the import and epics can change it | the session's proposal, approved with the design |
| D6 | Only projects with D3's setting get the looser container | the session's proposal, approved with the design |
| D7 | Images are kept per project | from R8.1-4 and R9.5-2 |
| D8 | What a killed swarm left is removed at its next start | as today |
| D9 | A device brings its own group into the container, and no other group of the user | the session's call |
| D10 | A browser alone doesn't need D3's setting. In the strict container it runs without a sandbox of its own | the session's call |
| D11 | Files that nested containers made are given back before the worktree is used again, however the run ended | the session's call |
| D12 | Where the machine uses AppArmor, the swarm switches Docker's profile off for the looser container only. It never changes the machine. `check` shows the command for whatever else is needed | owner |

## Decisions and the pages they change

| Decision | Planned pages and rules | What it means for the code |
|---|---|---|
| `decision 81`: Only the owner lets a suite run directly on the machine | R8.2-1, R8.2-2, R8.2-4, T8.5 | Sections 6 and 7. `src/run/machine.blood` stays, for the exception |
| `decision 82`: Only the owner gives a suite access to a device | T8.5 (R8.5-6) | Section 7 |
| `decision 83`: A project that needs containers inside its suite says so, and waits where the machine cannot run them | R1.1-3, R1.2-1, T8.4 | Sections 6 to 8 |

- R8.2-1 loses only its first half. The CI agent keeps its access to the project's CI.
- For decision 82, R8.5-6 says all of it, also that an adopted repository can't name devices. R8.4-1 is only about tools, and
  nothing in T8.2 contradicts it, so both stay as they are.
- For decision 83, a project with the exception of decision 81 doesn't wait, since its suite starts no containers inside of one.
- "On your machine" in R6.5-2, R7.3-1, R8.3-1, R8.5-1, R8.5-3 and R12.4-5 means "not in the project's CI", and stays.

## 4. Approaches

| | Gives | Costs |
|---|---|---|
| **Docker inside, behind our starter (picked)** | real Docker in one version for every project, nothing to install on the machine | the starter and the list of system calls are ours, and both matter for security. 326 MB for each namespace |
| Podman inside, behind the same starter | no permanent service, a faster start | its version depends on the project's base image, and it only imitates Docker. It didn't run in the tight setup as it was |
| Sysbox | isolation that others maintain | an administrator has to install it on every machine. Not tried |

Docker inside with `--privileged` was ruled out, since the container is then hardly a barrier.

## 5. What the spike showed

On NixOS with kernel 6.18, Docker 29.9.2, `runc` and no AppArmor. The scripts are in `.cache/spike/nested-containers/` of this
worktree, which isn't committed, so what matters is here.

- With today's options nothing nested starts, since user namespaces are refused.
- **Rootless Podman or Docker, started as the user, is unsafe here.** It needs `no-new-privileges` off and a visible `/proc/sys`.
  A setuid program in the image, which an epic can put there, was then the machine's root and could open
  `/proc/sys/kernel/core_pattern` for writing.
- **The tight setup** (section 6) refuses that, for the suite and for the root of a nested container.
- Passed in it: Docker Compose with service names, Testcontainers, Chromium with its own sandbox, a memory limit for a nested
  container, and two suites at once with the same ports and container names.
- A kill took 0.7 seconds and left no process or container. The second run pulled nothing.
- The engine starts in 1 to 2 seconds. One run of `pgbench` had 474 transactions per second in it and 598 directly on the
  machine's Docker, on a busy machine, so that is only a rough figure. The images of the small suite took about 0.4 to 0.6 GB.
- Containers, volumes and networks of a killed run were still in the store at the next start.
- A nested container with `--privileged` fails, since it can't mount `/sys`.

**Not covered:** an emulator. Only that `/dev/kvm` opens in a container was tried.

**Tried while building:**

- Ubuntu 24.04 with kernel 6.8 and AppArmor, in a virtual machine: nesting needs both `apparmor=unconfined` and
  `sysctl kernel.apparmor_restrict_unprivileged_userns=0`. With both, the suite of the spike passes. With only one of them or
  none, it's refused.
- One level deeper is refused: `/dev/net/tun` is covered there, and the numbers from 100000 on don't exist.
- Files of other user numbers are given back to the user.

## 6. The containers

**Strict**, for every project without D3's setting: today's options of `src/run/docker.blood`. It has the project's image,
CI's worktree, CI's package folders and the central copies, which it can only read (`what_it_sees` in `src/run/crew.blood`
with `ci: true`), the user's own number, and the devices of D2.

A browser can't use its own sandbox there, since that needs user namespaces. Playwright turns it off by default. Other suites have
to, such as with `--no-sandbox`, and the import agent and the CI agent are told so. The container is the barrier then.

**With Docker inside**, for a project with D3's setting. It has the same mounts, and:

- `--cap-drop=ALL`, then `SETUID`, `SETGID` and `CHOWN`. Only the starter has them.
- A seccomp profile: Docker's default, and in addition `clone`, `clone3`, `unshare`, `setns`, `mount`, `umount`, `umount2`,
  `pivot_root`, `chroot`, `sethostname`, `setdomainname`, `keyctl`, `open_tree`, `move_mount`, `fsopen`, `fsconfig`, `fsmount`,
  `fspick` and `mount_setattr`.
- `systempaths=unconfined`, since a nested container can't mount its `/proc` otherwise.
- `writable-cgroups=true`.
- `/dev/net/tun`, for the network helper only. The suite doesn't get it (D2), so the starter hides it.
- `apparmor=unconfined` where the machine uses AppArmor (D12), since Docker's profile forbids mounting.
- The project's store for images as a writable mount.

**The starter** is the container's first program and runs as its root. It's a part of the swarm's own program for the inside and
is mounted from the machine, read-only. It's never taken from the image, since an epic can change that. In this order, it

1. gives its cgroup to the inner root, after moving itself into a group below it,
2. makes new user, mount, network and IPC namespaces. In the user namespace, inner 0 is 100000 on the machine, the user is
   itself, and the rest follows from 100000 on. **The machine's root isn't in it**, and no other user or group of the machine,
   except the group of a device (D9),
3. starts the network helper `slirp4netns` from outside of these namespaces, and waits until it's ready. Then it gives
   `/dev/net/tun` mode 0600, since a nested container with `SYS_ADMIN` could take away the cover of step 4,
4. sets `no-new-privileges`, becomes the inner root, and covers `/dev/net/tun` for everything that it starts from here on. It's after the helper, since nobody outside can open the files of this
   process in `/proc` any more then. Nothing of the image has run until here,
5. starts `dockerd` as the inner root and removes the containers, volumes and networks of earlier runs,
6. starts the gate or the command as the user, in the same network, so that published ports are at `127.0.0.1`,
7. at the end, removes the containers, volumes and networks of this run, so that only images stay. Then it gives files in the
   worktree and the package folders that nested containers made back to the user, and ends with the exit code. After a run that
   was killed, step 5 of the next one does the first part.

The suite gets `DOCKER_HOST`, `TESTCONTAINERS_HOST_OVERRIDE=127.0.0.1` and `TESTCONTAINERS_CONNECTION_MODE=docker_host`. Without
the last one, Testcontainers for Python uses a wrong address in a container.

**After every run with a store**, a container of its own gives the files back before the worktree is used again, since a run that
was stopped, was silent for too long or whose swarm was killed doesn't reach step 7. That's after the run, and when it failed
or the swarm was killed, before anything runs Git there again. The folders of the container itself are removed in the same way. A removal that fails is logged and not passed over.

**Devices:** the user can often open one only through a group, such as `kvm` for `/dev/kvm`. That group is passed on with
the device, in both containers, and is the only one. Root's group is never passed on. A device with a colon in its path, or in
the place of `/dev/net/tun`, is refused.

**The engine** is Docker's static binaries, Compose, Buildx and `slirp4netns`, each in a fixed version with its checksum. The
swarm fetches them once for each namespace, through a build that has nothing of a project in it, into a folder of its own. That is
mounted read-only. It can't be in the project's image: an epic can change that, and `slirp4netns` runs with the starter's rights.
It's never the machine's own engine. The image of a project with D3's setting only gets `iptables` and the place where Docker looks
for Compose and Buildx.

**The store** is a folder for each project beside its package folders. Only one engine can use it at a time. In a project that is
always so, since there is one CI worktree. A trial during an import has a store of its own, which goes with the import. Its files
belong to other user numbers, so they are removed through a container, also in `remove` and when a project is archived or deleted.

## 7. Settings

| Setting | File | Who changes it |
|---|---|---|
| the suite starts containers | with `tools`, in `gates.yaml` or `swarm.yaml` | the import, epics, the owner |
| devices of the suite, as paths in `/dev` | `project.yaml` | only the owner |
| the suite runs directly on the machine | `project.yaml` | only the owner |

- The last two are refused in `gates.yaml` and `swarm.yaml`, as `where` is today.
- With several repositories, a suite starts containers when the settings or one of the repositories say so.
- A device that isn't there, or that the user may not open, is a problem that `check` names.
- With the exception, the suite and `swarm run` go through `src/run/machine.blood` as today. The first two settings then have no
  effect.
- All three are on the website too (R10.12-1): "Whole suite in a container" and "Devices" under General of the project, and
  "Starts containers" with the tools under Checks. Nine pictures of these pages change, and two of the
  import's question.
- The import agent is told of all three. It can set the first, and names a device that is missing to the owner.

## 8. A machine that can't do it

- `check` and `serve` try it with the starter, only when a project has D3's setting and not the exception. What they say names
  the part that is missing, such as user namespaces or `/dev/net/tun`, and shows the command that puts it
  right where there is one.
- Such a project waits before any work begins, and the others go on.
- When an epic adds the setting on such a machine, its check fails with this reason.

## 9. What changes around it

- **Git:** a suite and `swarm run` can't write to the central copy any more. When the epic's branch was moved, plain code puts it
  back, and the CI agent isn't told a command for it (`moved` in `src/roles/ci_agent.blood`).
- **Slots and a killed swarm:** the slot is held as long as the run goes on, also when the swarm was killed. The next start ends
  the run by its container.
- **Suites that used the machine:** they no longer have the user's environment, the sign-ins in the home, the machine's tools or
  services on its `localhost`. There is no transition. Tools go into the settings, or the owner takes the exception.
- **Texts** that say "on the machine": `src/roles/texts/ci_agent.md`, `import.md`, `qa_lead.md` and `coder.md`,
  `src/roles/request.blood`, `src/roles/importer.blood`, and the usage texts in `src/roles/ci_agent.blood`.
- **Pages:** `agents.md`, `scheduling.md`, `overview.md`, `repository.md`, `data.md` and `testing.md` in `docs/architecture`, and
  `docs/implementation/build-order.md`.

## 10. Tests

In `just verify`, with real containers, so they have the tag `docker` and run in its part `blood-tests-docker`:

- A suite with Compose and one with Testcontainers pass, and one with a browser in each of the two containers.
- After a suite was killed, files that a nested container had made in the worktree belong to the user, and the next run starts.
- A suite can use a device that the user may open only through a group.
- Two suites at once with the same ports and container names don't disturb each other.
- After a suite was killed, and after the swarm was killed and started again, no container, process or network of it is left.
- After a normal end, the store has only images. After a kill, that's so once the next run has started.
- A suite can't open `/dev/net/tun`.
- A suite can't read a file that it wasn't given, and can't reach the machine's Docker.
- A setuid program in the image, and the root of a nested container, can't open `/proc/sys/kernel/core_pattern` for writing.
- The second run finds its images in the store, and gets none from outside.
- A project without D3's setting has the strict options.

**Without the internet.** The gates have none since `feature/faster-verify-gate`, and neither have the containers of the tests:

- `just prepare` fetches the engine, and builds one image for all tests of suites, with a browser, Python and its packages, whose
  versions and checksums are fixed.
- It also saves the images that the suites start themselves, as archives, and a suite loads them into the Docker inside. A reference by
  digest doesn't survive that, so the digests are only in `src/tests/real.blood`, and the suites use names of their own.
- All checkouts on a machine share these.
- The tests' own `docker` (`tests/support/bin/docker`) also lets a container have no network at all, as the one that gives files back.
  It refuses any other network, and a build that would download something. When something is missing, the test says: `just prepare`.
- In the gate, all users and groups but your own look the same. So the tests read owners and groups from inside a container. The
  swarm's own lookup of a device's group isn't tested there.

In `just check`, which starts no process: the settings and who may change them, the options of both containers, and which projects
wait.

The tests that expect the CI agent to reach the machine are turned around (`src/tests/whole_real.blood`, `crew.blood`,
`whole_ci.blood`, `roles_ci.blood`). Those of `machine.blood` stay, for the exception.

## 11. Risks

- **Ubuntu** 24.04 also restricts user namespaces for the whole machine, which only an administrator can change. `check` shows
  the command (D12).
- **CI:** the full `verify` runs on our own runner `ec2-16`, which is Ubuntu 24.04 with Docker's own packages (the repository
  `github-runner`). It was tried on the same Ubuntu in a virtual machine, and has to work there before the merge. The setup of the jobs that run `verify` lifts the restriction of
  the machine, which is made anew for each job.
- **Our own tests** of nesting would be a third level when the swarm builds itself. That is refused
  (section 5), so this repository takes the exception then, and the docs say so.
- **A hole in the kernel** reaches further from the looser container than from the strict one. D6 keeps it to the projects that
  need it.
- **Disk:** kept images only grow. `btrfs-worktrees.md` or a later brief can deal with that.

## 12. Left to the builder

- The names of the settings, and the exact words of what `check` says.
- How the starter is split between `src/inside` and `src/run`.
- The versions of the engine's parts, and where its folder and the store's are.
- Later work to stay open for: `gates-from-omc.md` wants to keep the container of a failed run for a while.
