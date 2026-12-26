# Overview

*Draft. The parts of swarm.cafe, what each one does, and how they work together. What the product promises is in
[the design](../design/README.md).*

## 1. The parts

| Part | What it does | What it never does |
|---|---|---|
| core | keeps all data, runs the workflow, writes the history | talk to a model or an outside service |
| scheduler | decides what runs next, within the limits | change a ticket |
| runner | sets up worktrees, starts agents, isolates them, records what they do | decide what they work on |
| connectors | translate to and from the chat, the board, merge requests and sources | make decisions |
| website | shows everything, and takes your input | keep data of its own |

## 2. One process, one database

- All five parts run in one process, with one SQLite database. Only agents and test runs are separate.
- Only the core writes to the database, and only the workflow moves a ticket. So nothing can get past the workflow.
- When an LLM transition has to be decided, the core saves the question and waits, like for any other work. The runner
  asks the model, and the core saves the answer.

## 3. How something happens

A review that has just been finished, as an example:

1. The agent hands in its review.
2. The core saves the review, the new state, the history and everything that has to be sent out. All of it is saved
   together, or nothing is.
3. The scheduler sees that there is new work, and the runner starts the next agent.
4. The connectors send what is waiting: the board moves the card, and the chat gets a message.

After a crash, this continues where it stopped. What wasn't sent yet is sent then.

What comes from outside takes the same way in: a connector hands a message, a comment or a merge request's review to
the core, the core saves it, and the workflow asks its transitions again.

## 4. How agents reach the swarm

- An agent uses a small command-line tool: read a ticket, hand in a result, ask a question, search, write a message.
- The core checks every command. Each role can only do what it's there for: a coder can't change a story.
- An agent only acts on what it was started for. What is handed in too late, because the ticket has moved on, is
  saved with its old visit and moves nothing.
- Agents never reach the database or a connector.

## 5. Where things run

- Agents run in containers. From there they reach the internet and the swarm's command-line tool, but no programs or
  services of your machine. The only files they see there are those of the worktree they were given.
- Only the CI agent runs directly on your machine.
- Worktrees are on your machine and are set up before an agent starts. See [Repository](repository.md).

## 6. What it's built with

| For | We use |
|---|---|
| all parts but the website | Python |
| the state machines | python-statemachine |
| the data | SQLite |
| agents of any provider and model | ACPX |
| isolation | Docker |
| the website | React, and React Flow for the workflow |
| checking the workflow | TLA+ and TLC, only in `check` |
| proving migrations | CQL, only when one is written |

## 7. The other documents

| Document | What it covers |
|---|---|
| [Workflow](workflow.md) | how the state machines work, and the rules for defining them |
| [Data](data.md) | what is saved |
| [Agents](agents.md) | how agents work on tickets |
| [Repository](repository.md) | worktrees, branches and merges |
| [Chat](chat.md) | how messages reach the employees, and who answers |
| [Scheduling](scheduling.md) | what runs when, and what limits it |
| [Website](website.md) | how it's connected, and what it's made of |
| [Testing](testing.md) | how swarm.cafe itself is tested |
| [Connectors](connectors.md) | chat, notifiers, board, merge requests and sources |
