# Design decision log

*Scratch space: decisions recorded and not yet carried through, trimmed once applied on main. Written only through
`just decisions`. Next: 84*

### 81 Only the owner lets a suite run directly on the machine

**Context.** The whole suite and the commands of the CI agent are to run in a container of their own, so that nothing that agents wrote runs directly on the owner's machine. Some suites may not be able to run in a container at all, such as one that needs a phone that is plugged in. The choice was between no exceptions and an exception for each project.
**Decision.** The whole suite and the commands that the CI agent runs are in a container, a new one for each run, which is removed with everything in it at the end. An agent still has only one container of its own. For a project whose suite can't run in a container, there is an exception that only the owner can turn on: that project's suite and those commands then run directly on the machine.
**Automated.** false
**Affected.** R8.2-1, R8.2-2, R8.2-4, R8.5-4, R8.5-5
**Status.** recorded 2027-01-01 · applied 2027-01-01

### 82 Only the owner gives a suite access to a device

**Context.** A suite in a container can need a device of the machine, such as an emulator that needs `/dev/kvm`. Devices are named in the project's settings, and the question was who may change that: only the owner, or agents as well, as with the tools.
**Decision.** The devices that a project's suite may use are named in the project's settings, and only the owner changes them. Without that, a suite gets none.
**Automated.** false
**Affected.** R8.5-6
**Status.** recorded 2027-01-01 · applied 2027-01-01

### 83 A project that needs containers inside its suite says so, and waits where the machine cannot run them

**Context.** A suite in a container may start containers itself, and not every machine can do that. Many suites never need it. The choice was between starting the swarm with a warning, refusing to start it, and letting only the projects that say they need it wait.
**Decision.** A project's settings say whether its suite starts containers, next to its tools, so the import and epics can change that. On a machine that can't run containers inside a container, only the projects that say so wait, before any work is spent on them. All others go on.
**Automated.** false
**Affected.** R1.1-3, R1.2-1, R8.4-2, R8.4-3
**Status.** recorded 2027-01-01 · applied 2027-01-01
