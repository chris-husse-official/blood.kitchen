## T8 Isolation and limits

### T8.1 Swarms are isolated from each other

- [R8.1-1] A namespace isolates one swarm from every other. Swarms share nothing: each has its own team, settings,
  sign-ins, conversations, tickets and records.
- [R8.1-2] A new namespace starts empty, with default settings.
- [R8.1-3] A namespace is removed only when you ask for it. Everything in it goes, and you're told what was removed.

### T8.2 Your machine is isolated from the agents

- [R8.2-1] Only the CI agent works on your machine and has access to the project's CI.
- [R8.2-2] All other agents are shut off from your machine. They can't start programs there or reach its services, and the
  only files they can open are those of the project they work on.
- [R8.2-3] Agents can use the internet.

### T8.3 Limits

- [R8.3-1] You set the maximum number of coders, and how many runs of each test suite may go on at once on your machine.
- [R8.3-2] Work that doesn't fit waits its turn.
- [R8.3-3] When there's nothing to do, no agent runs.

### T8.4 Tools

- [R8.4-1] If a project needs a tool to be built or checked, you add it in the swarm's settings.

### T8.5 Where the whole suite runs

- [R8.5-1] A project setting says where the whole suite runs: on your machine, which is the default, or in the project's
  own CI. The epic is a merge request either way.
- [R8.5-2] Only you change that setting.
