# Step 4, first part: the chat itself

**Goal:** messages can be written, read and found, and the right employees wake up for them.

**Builds on:** step 2. Can be built while step 3 is running. The second part is `step-4-chat`.

## What to build

- **The conversations in the database:** channels, their employees, threads, messages, tags, reactions, and what everyone
  has read. Messages never change.
- **Commands** to write, read, react and search, for you and for employees.
- **Who wakes up:** tags by code, one model call for an untagged message of yours, and at most one a minute for untagged
  messages of employees, over the whole swarm.
- **A place for the fixed cases**, in which somebody always answers. The cases themselves need the roles and tickets of
  step 3, so they come with the second part.
- **One session at a time** for an employee in a thread, with everything that is new for it. What is written meanwhile
  comes right after, and it's shown before the employee's answer is posted.
- **The limit of 10 messages** between employees without a word from you.
- **After a restart**, every message is handled once.

## Not in this step

- Real employees that read and answer. Scripted ones take their place here.
- Everything about tickets: their threads, agreeing, approving, and questions that block work.
- `#instructions`, writing to an employee that's working, and searching tickets.
- The website, and any external chat.

## Built at the same time as step 3

- Step 3 changes `src/swarm_cafe/runner/swarm.py`, the roles and the workflow. Stay out of them where possible, and keep
  the chat in modules of its own.
- Both add tables to the database. The messages of `swarmcafe tell` have a table of their own, which the second part of
  step 4 removes, so leave it alone.
- Both call a model for a short decision. Step 3 has built that in `src/swarm_cafe/runner/ask_model.py`: one short
  request in a container without a project, and what it answers. It knows nothing about transitions, so the wake-up
  calls use it too, instead of having their own.

## Documents

- `docs/architecture/chat.md` (sections 1 to 4, 6, 8 and 9), `data.md` (section 6)
- Rules: T3.1, T3.2, T3.3, T3.5, T3.6, T5.4, and R5.1-2 to R5.1-4

## Done when

- Tests count the model calls: none for a tagged message, one for an untagged one of yours, and at most one a minute for
  any number of untagged messages of employees.
- A message written while the swarm is stopped or restarting is handled afterwards, once.
- After 10 messages between employees nobody is woken up in that thread, not even by a tag, until you write again.
- The database refuses to change a saved message.
- `e2e-tests` cover the wake-up calls, with examples of who should wake up and who shouldn't.

## To settle in the design

- The examples for the wake-up calls.
