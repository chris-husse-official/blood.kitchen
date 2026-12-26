# Step 4, second part: you talk to the team

**Goal:** you tell the product manager what you want, and it becomes an epic that gets built.

**Builds on:** step 3, and `step-4-chat-core`, which brings the messages, the commands and who wakes up.

## What to build

- **Real employees in the chat:** a woken employee goes through everything that is new for it, decides what is relevant,
  and answers, does something about it, or does nothing.
- **The fixed cases** in which somebody always answers, even without a tag.
- **Writing to an employee that's working:** a second session answers, and the working one gets the message with its next
  command.
- **`#instructions`** in every session.
- **Every ticket's thread**, with agreeing, approving, asking for changes and answering questions in it. Until now that
  happens on the command line.
- **Searching tickets**, together with the messages.
- **Telling you** when the team can't solve something, when an employee fails to answer, when an epic is merged, and
  when work waits for a usage limit. The waiting itself is there already, and until now `serve` prints a line for each.
- **Removing what the chat replaces:** `swarmcafe tell`, with its inbox, and the table and the module for its messages,
  which nothing else uses. The product manager's `say` becomes a message in the chat. `swarmcafe tickets` stays until
  the website shows the tickets (step 5).

## Not in this step

The website, and any external chat. Until step 5 you read and write on the command line.

## Documents

- `docs/architecture/chat.md` (sections 1 to 7 and 9), `data.md` (section 6), `agents.md` (sections 4 to 6)
- Rules: T3.4, T4.2, T4.7, T5.1, T5.2, T5.3, T5.5, T7.4, R11.2-2, T11.3

## Done when

- A wish written in `#product` becomes an epic, is agreed to and gets built, all in the chat.
- You get an answer while every coder is busy.
- A message that changes a ticket has changed it before anyone answers.
- `e2e-tests` cover the fixed cases, and a woken employee that has nothing to say stays silent.
