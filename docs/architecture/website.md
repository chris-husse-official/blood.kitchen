# Website

*Draft. How the website is connected to the swarm, and what it's made of. What the product promises is in
[T10](../design/T10-the-website.md).*

## 1. How it's connected

- The website is served by the swarm's own process and can only be opened on your machine. It refuses requests that come
  from other websites.
- It loads the data of a page once. After that, the swarm sends it every change.
- After a lost connection, it catches up on what it missed.
- The review page has a small server of its own until step 5b of the [build order](../implementation/build-order.md). It
  follows the same rules: only on your machine, and no requests from other websites.

## 2. What you can do on it

- You can write messages in the chat and on tickets, change the settings, and read everything else. Tickets are only
  changed by asking for it there, so the board has no buttons for that and its cards can't be moved.
- A message takes the same way as one from a connector: the core checks it, saves it and asks the workflow.
- You can always write, whatever chat or board is connected. The website shows what is connected, and what you write is
  sent there as well (see [Connectors](connectors.md#1-the-idea)).

## 3. The pages

| Page | What it shows |
|---|---|
| Activity | everything relevant to you, newest first |
| Board | epics, stories or tasks, with the opened ticket next to them |
| Channel | its messages, with the opened thread next to them |
| Employee | its role, its channels, and what it's doing now |
| Workflow | the three state machines |
| Run | what an agent did, live or afterwards |
| Speed | every time that has a limit, and why CI and reviews fail |
| Settings | the settings, and whether each connection works |
| Review | every screen that a branch changes, before and after, for you to approve or comment on |

- The layout is the prototype's, built new.
- There is one theme, a dark one. All colours are named values in one file, and no component has a colour of its own. So
  another theme is another set of values for the same names.

## 4. Drawing the workflow

- States, transitions and their explanations come from `src/flow/made/workflow.json`. It's made from the same files as the code
  that decides, so the drawing is never out of date (see [Workflow](workflow.md#4-defining-the-workflow)).
- For a ticket, the current state and the way there are marked, taken from its history.

## 5. Showing text safely

- Messages, tickets and records can only use a fixed list of formatting. Everything else is shown as plain text.

## 6. Building and testing it

- The finished website is part of the installation, so it's there right after installing.
- Every page and component has stories, which show it with made-up data. Each story has a committed picture that it has to
  match exactly, see [Testing](testing.md#9-pictures-of-the-website).
- Tests open every page in a real browser, with a swarm that has data in it.
