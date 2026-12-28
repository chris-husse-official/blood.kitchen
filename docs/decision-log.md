# Design decision log

*Scratch space: decisions recorded and not yet carried through, trimmed once applied on main. Written only through
`just decisions`. Next: 29*

### 27 Each agent lives in one container of its own

**Context.** The swarm starts two new containers for every run, every check and every question to a model: 494 in one run of the Docker tests. The idea was that each agent has a container, not that a new one is started for each task.
**Decision.** Each agent instance has one container and lives in it. It never gets or starts another one in its lifetime. Shutting the container down stops the agent.
**Automated.** false
**Affected.** R8.2-4, R8.3-3, [Vision](design/README.md#Vision)
**Status.** recorded 2026-12-28 · applied 2026-12-28

### 28 No firewall around the agents

**Context.** A second container beside each one blocks the machine and its local network, to keep to R8.2-2: agents cannot reach the services of your machine. The owner never asked for a firewall. They were told that without it agents can reach these services, and that R8.2-2 changes.
**Decision.** There is no firewall. Nothing blocks the agents from the services of your machine or its local network.
**Automated.** false
**Affected.** R8.2-2
**Status.** recorded 2026-12-28 · applied 2026-12-28
