## T8 Isolation and limits

### T8.1 Swarms are isolated from each other

- [R8.1-1] A namespace isolates one swarm from every other. Swarms share nothing: each has its own projects, teams,
  settings, sign-ins, conversations, tickets and records.
  (owner 2026-12-27)
- [R8.1-2] A new namespace starts empty, with default settings.
- [R8.1-3] A namespace is removed only when you ask for it. Everything in it goes, and you're told what was removed.
- [R8.1-4] Within a swarm, each project has its own team, channels, messages, tickets, board and settings. All projects
  share the limits (T8.3), the provider accounts and `#help`.
  (owner 2026-12-27)

### T8.2 Your machine is isolated from the agents

- [R8.2-1] Only the CI agent works on your machine and has access to the project's CI.
- [R8.2-2] All other agents can't start programs on your machine, and the only files they can open are those of the project
  they work on. They can reach the services of your machine and its local network.
  (owner 2026-12-28)
- [R8.2-3] Agents can use the internet.
- [R8.2-4] Each agent has one container of its own and lives in it. It never gets or starts another one. Shutting the
  container down stops the agent.
  (owner 2026-12-28)

### T8.3 Limits

- [R8.3-1] You set the maximum number of coders, and how many runs of each test suite may go on at once on your
  machine. Both count for all projects together.
  (owner 2026-12-27)
- [R8.3-2] Work that doesn't fit waits its turn. When several projects have work, they take turns, one after the other,
  for free coders and for runs of the test suites. When only one has work, it gets everything. Within a project, its
  own order holds (T4.3).
  (owner 2026-12-27)
- [R8.3-3] When there's nothing to do, no agent works and nothing is spent.
  (owner 2026-12-28)

### T8.4 Tools

- [R8.4-1] The tools that a project needs to be built or checked are named in its settings, or for an adopted repository
  (T9.3) in the repository itself.
  (owner 2026-12-27)

### T8.5 Where the whole suite runs

- [R8.5-1] Check and the whole suite pass on your machine before the epic is pushed, and are then expected to pass in
  the project's own CI as well, where it has one. To reduce the load, for example with a busy swarm, a project with one
  repository and its own CI can turn off verify on your machine. Verify then runs only in that CI, where a push to the
  merge request triggers it. This is a project setting, and it's off unless you turn it on. The epic is a merge request
  either way.
  (owner 2026-12-27)
- [R8.5-2] Only you change that setting.
- [R8.5-3] For a project with several repositories, verify always runs on your machine.
  (decided 2026-12-28)
