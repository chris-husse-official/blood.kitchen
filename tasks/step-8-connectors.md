# Step 8: your own chat, board and tickets

**Goal:** the swarm works with the tools you and your company already use.

**Builds on:** steps 4 to 6.

## What to build

- **One external chat**, with everything it can't do made up for.
- **One external board**, with changes made there by hand set back, and comments taken over.
- **One notifier.**
- **One source**, such as your company's Jira: fetching a ticket with what explains it, and following the epic.
- **The start of a connector** that is connected later: a board first gets every epic, story and task once, as it is then,
  also the finished ones, and a chat the questions that are still open. After that, only what comes later is sent. Older
  lines of the outbox stay saved and are never sent.
- **The website with external tools:** it shows what is connected, and everything links to its original. You can still write
  in the chat and on tickets there, and what you write is sent to the connected chat or board.

Each of these can be a piece of work of its own.

## Not in this step

More than one product for each of them.

## Documents

- `docs/architecture/connectors.md`, `data.md` (section 7)
- Rules: T3.7, T3.8, T4.9, T4.10, T10.1, T11.2

## Done when

- Every connector passes the tests of its role, the same ones the built-in chat and board pass.
- A whole scripted epic runs with the external chat and board, and the website shows the same as they do.
- A ticket from the source follows its epic through all stages.
- After an outage of any of them, everything is brought up to date, with nothing missing and nothing twice.
- A connector that is connected late shows each ticket once as it is then, and sends no older line of the outbox.

## Try out first

- Each product with a real account: rights, limits, and noticing changes on a machine that can't be reached from the
  internet.

## To settle in the design

- Which product comes first for each of the four. You decide that.
