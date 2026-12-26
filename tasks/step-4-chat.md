# Step 4: you talk to the team

**Goal:** you tell the product manager what you want, and it becomes an epic that gets built.

**Builds on:** step 3.

## What to build

- **The built-in chat:** channels, threads, tags, reactions, unread messages and search. Messages never change.
- **Who wakes up:** tags and fixed cases by code, one model call for a message of yours, and at most one a minute for
  untagged messages of employees, over the whole swarm.
- **Checking what is relevant:** a woken employee goes through everything that is new for it, and decides.
- **Writing to an employee that's working:** a second session answers, and the working one gets the message with its next
  command.
- **The limit of 10 messages** between employees without a word from you.
- **`#instructions`** in every session.
- **Every ticket's thread**, with agreeing, approving, asking for changes and answering questions in it.
- **Telling you** when the team can't solve something, when an epic is merged, and when work waits for a usage limit. The
  waiting itself is there already.

## Not in this step

The website, and any external chat. Until step 5 you read and write on the command line.

## Documents

- `docs/architecture/chat.md`, `data.md` (section 6), `agents.md` (sections 4 to 6)
- Rules: T3.1, T3.2, T3.3, T3.4, T3.5, T3.6, T4.2, T4.7, T5.1, T5.2, T5.3, T5.4, T5.5, T7.4, R11.2-2, T11.3

## Done when

- A wish written in `#product` becomes an epic, is agreed to and gets built, all in the chat.
- Tests count the model calls: none for a tagged message, one for an untagged one of yours, and at most one a minute for
  any number of untagged messages of employees.
- You get an answer while every coder is busy.
- A message written while the swarm is stopped or restarting is handled afterwards, once.
- `e2e-tests` cover the wake-up calls, with examples of who should wake up and who shouldn't.

## To settle in the design

- The examples for the wake-up calls.
