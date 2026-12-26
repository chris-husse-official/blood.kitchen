# Build order

*Draft. The order in which swarm.cafe is built. After each step something works that can be tried, or that tests prove.*

| Step | What is built | What works afterwards | Described in |
|---|---|---|---|
| 1 | the database, the state machines, and the comparison with the model | scripted epics run to Done and survive crashes | [Data](../architecture/data.md), [Workflow](../architecture/workflow.md), [The ticket workflow](workflow.md) |
| 2 | the worktree manager, containers, starting agents, their commands, and gates with slots | a real agent builds one task | [Repository](../architecture/repository.md), [Agents](../architecture/agents.md) |
| 3 | the scheduler, all roles but the engineering manager, and CI and Release with a local stand-in for GitHub | a wish on the command line becomes an epic that is built, tested on your machine and merged into the `main` of your project's folder | [Scheduling](../architecture/scheduling.md), [Repository](../architecture/repository.md) |
| 4 | first part: the built-in chat and the wake-up calls, with scripted employees | messages are written and found, and wake up the right employees | [Chat](../architecture/chat.md) |
| 4 | second part: the team in the chat, and every ticket's thread | you talk to the product manager, and it becomes an epic | [Chat](../architecture/chat.md) |
| 4b | proved migrations of the database | the schema can change without losing or damaging your data | [Data](../architecture/data.md) |
| 5 | the website | you see and follow everything there | [Website](../architecture/website.md) |
| 5b | the role that decides whether a human has to look, and reviews in the workflow | changed screens wait for you, everything else goes through | [Website](../architecture/website.md) |
| 6 | the GitHub connector, projects that are on GitHub, and the whole suite in a project's own CI | the swarm merges into a real `main` on GitHub | [Connectors](../architecture/connectors.md) |
| 7 | the engineering manager, time limits and measuring | improvements are proposed, and stuck work gets moving | [Scheduling](../architecture/scheduling.md) |
| 8 | connectors for an external chat, a board, notifiers and a source | it works with the tools of your company | [Connectors](../architecture/connectors.md) |

- Every step has a brief in `tasks/`, named after its number.
- Step 4 has two briefs: `step-4-chat-core` can be built while step 3 is running, and `step-4-chat` comes after both.
- The prototype is in the Git remote `prototype`, on the branch `spike/prototype`. It's only a reference, above all for the
  website's layout and its dark theme.
- Every step brings its tests, as described in [Testing](../architecture/testing.md). From step 2 on, that includes
  `e2e-tests`.
- From step 6 on, the swarm can build the rest of itself.
