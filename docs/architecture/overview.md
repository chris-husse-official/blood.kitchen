# Overview

*Draft. The parts of swarm.cafe, what each one does, and how they work together. What the product promises is in
[the design](../design/README.md).*

## 1. The parts

| Part | What it does | What it never does |
|---|---|---|
| core, with the chat | keeps all data, runs the workflow, writes the history | talk to a model or an outside service |
| scheduler | decides what runs next, within the limits | change a ticket |
| runner | sets up worktrees, starts agents, isolates them, records what they do | decide what they work on |
| connectors | translate to and from the chat, the board, merge requests and sources | make decisions |
| website | shows everything, and takes your input | keep data of its own |

## 2. One process, one database

- All five parts run in one process, with one SQLite database. Only agents and test runs are separate.
- The chat, with the comments on tickets, is a part of the core with a package of its own.
- Only the core writes to the database, and only the workflow moves a ticket. So nothing can get past the workflow.
- When an LLM transition has to be decided, the core saves the question and waits, like for any other work. The runner
  asks the model, and the core saves the answer.

## 3. How something happens

A review that has just been finished, as an example:

1. The agent hands in its review.
2. The core saves the review, the new state, the history and everything that has to be sent out. All of it is saved
   together, or nothing is.
3. The scheduler sees that there is new work, and the runner starts the next agent.
4. The connectors send what is waiting: the board moves the card and shows the review.

After a crash, this continues where it stopped. What wasn't sent yet is sent then.

What comes from outside takes the same way in: a connector hands a message, a comment or a merge request's review to
the core, the core saves it, and the workflow asks its transitions again. What you write in the chat or on a ticket can
answer what a ticket waits for. Then both are saved together. See [Chat](chat.md).

## 4. How agents reach the swarm

- An agent uses a small command-line tool: read a ticket, hand in a result, ask a question, search, write a message.
- The core checks every command. Each role can only do what it's there for: a coder can't change a story.
- An agent only acts on what it was started for. What is handed in too late, because the ticket has moved on, is
  saved with its old visit and moves nothing.
- Agents never reach the database or a connector.

## 5. Where things run

- Agents run in containers, one for each agent, and check runs in them too. From there they reach the internet, the
  services of your machine and of its local network, and agents also the swarm's command-line tool. They can't start
  programs on your machine. The only files of your machine they see are the project's worktrees, its history, which they
  can only read, the package folders from the settings, and the machine's slots.
- The files of the slots are empty. Who holds a slot is noted down in a folder that no container sees, because it names
  other swarms too.
- The whole suite runs directly on your machine, and so does what the CI agent has to try there. The CI agent itself is in
  a container. See [Agents](agents.md).
- Worktrees are on your machine and are set up before an agent starts. See [Repository](repository.md).

## 6. What it's built with

| For | We use |
|---|---|
| all parts but the website | Python |
| the state machines | python-statemachine |
| the data | SQLite |
| the settings | YAML, read with PyYAML |
| agents of any provider and model | ACPX |
| isolation | Docker |
| projects on GitHub | PyGithub |
| large files of a project | Git LFS, only on machines with a project that uses it |
| the website | React, and React Flow for the workflow |
| drawing and comparing the website's pictures | Storybook, Playwright, and Chromium from Nix |
| checking the workflow | TLA+ and TLC, only in `check --full` and `verify` |
| proving migrations | CQL, which uses the prover E, only where proofs run |

## 7. The other documents

| Document | What it covers |
|---|---|
| [Workflow](workflow.md) | how the state machines work, and the rules for defining them |
| [Data](data.md) | what is saved |
| [Agents](agents.md) | how agents work on tickets |
| [Repository](repository.md) | worktrees, branches and merges |
| [Chat](chat.md) | how messages in the chat and on tickets reach the employees, and who answers |
| [Scheduling](scheduling.md) | what runs when, and what limits it |
| [Website](website.md) | how it's connected, and what it's made of |
| [Testing](testing.md) | how swarm.cafe itself is tested |
| [Connectors](connectors.md) | chat, notifiers, board, merge requests and sources |
