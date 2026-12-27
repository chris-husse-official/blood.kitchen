# Connectors

*Draft. How swarm.cafe works with chats and task tools without depending on any of them.*

## 1. The idea

swarm.cafe has its own data model for chats and tickets, and keeps everything in it. It owns the tickets, their states
and comments, the chat, and who answers. A connector is a plugin that translates between this model and one product. It makes
no decisions, so a new product never changes the workflow.

There are five roles. A product can fill several of them: Jira can be the board of one swarm and the source of another.

| Role | What it's for | How many |
|---|---|---|
| chat | where you and the employees talk | exactly one, the built-in one by default |
| notifier | tells you about something in another place | any number |
| board | where the employees work: every epic, story and task | exactly one, the built-in one by default |
| merge requests | where the code is proposed, reviewed by others and merged, such as GitLab or GitHub | exactly one |
| source | where a wish comes from, such as your company's Jira | any number, optional |

**The website always shows our own data**, so you can follow the chat, the board, your activity and the workflow there
whatever is connected. You can always write there too, in the chat and on tickets. What you write is saved here first and
then sent to what is connected, like the employees' messages. The website shows which chat and board are connected, and
what comes from them links to the original.

**Chat and board are independent.** An external chat only gets the chat, and an external board only the tickets and their
comments.

## 2. Chat

The model: channels, threads, messages, people and tags. The comments on tickets aren't part of it: they
belong to the board.

| A chat connector has to | |
|---|---|
| `listen` | report new messages, including those missed while swarm.cafe was stopped |
| `post` | write a message as a given employee or as you, in a channel or a thread |
| `link` | give the address of a message |

It declares what its product can do. swarm.cafe makes up for the rest:

| Ability | Without it |
|---|---|
| threads | replies quote a message |
| an account for each employee, and writing as you | one bot, with the name in front |
| real tags | `@ada` is read from the text |
| showing who is typing | left out |

## 3. Notifiers

A notifier has to do one thing: `notify`, with a short text and a link to the message or ticket in the chat or on the
board. It's one-way. You answer where the link leads.

## 4. Board

The model: tickets with a level (epic, story, task) and a parent, states, an order, comments and attachments.

| A board connector has to | |
|---|---|
| `save` | create or update a ticket |
| `move` | show a ticket's new state |
| `comment` | add a comment of an employee or of yours, or a review |
| `listen` | report comments, and tickets of ours that somebody changed, including what was missed |
| `link` | give the address of a ticket |

| Ability | Without it |
|---|---|
| three levels | parent and child, with a label for the level |
| all states of the workflow | several states share a column, and a label shows the exact one |
| an order | a priority field |
| instant notifications | swarm.cafe asks for changes regularly |

- Only comments are taken over from the board. When somebody moves, reorders or edits a ticket of ours there, it's set back.
  Changes are asked for in the chat or on the ticket.
- Tickets the swarm didn't create are left alone.
- A comment on the board is a comment on our ticket, and is answered there. An epic links to the thread in the
  chat that it comes from.

## 5. Merge requests

| An MR connector has to | |
|---|---|
| `open` | open the epic's merge request, or update it |
| `listen` | report approvals, comments, requested changes, the results of the project's CI, and whether it can be merged |
| `reply` | answer a comment |
| `merge` | merge it |
| `merged` | take note that `main` has the epic already, when the swarm was killed during `merge` |

- Plain code opens the merge request when the epic's turn in CI comes, before the suite runs, and updates it after each
  fix. Before that, nobody outside the swarm sees the code.
- Plain code merges it too. It names the commit that passed and the `main` it was tested with. If `main` is another one by
  then, nothing is merged.
- A project that is a folder on your machine has no such service. A stand-in takes its place: it keeps the merge requests
  in a small file of the namespace, and merging moves `main` in the project's folder. Nobody comments or approves there.
- When somebody asks for changes, the epic goes back to In Progress, and their comments become findings.
- A comment that only asks something is answered on the merge request.
- Who has to approve is up to the product and its settings. The connector only reports whether the approvals are there.

## 6. Source

An epic can have a source: a ticket in somebody else's system, where swarm.cafe is only a guest.

1. You give the product manager the reference, such as `SHOP-412`.
2. The connector fetches the ticket with everything that explains it: description, comments, attachments, parent and
   linked tickets.
3. The product manager writes the epic and its stories on the board and agrees on them with you, as always. The epic
   remembers its source.
4. While the epic moves, the connector keeps the source up to date by itself.

| A source connector has to | |
|---|---|
| `fetch` | read a ticket and what explains it |
| `report` | show how far the epic is |
| `attach` | link the merge request |
| `listen` | report changes to the ticket after it was fetched |

The source sees stages, not the states of the workflow. The settings map each stage to a status of that system:

| Stage | The epic is |
|---|---|
| planned | Ready |
| implementation | started, up to and including the swarm's own reviews |
| review | in CI with an open merge request, or waiting for its approval |
| release | in Release |
| done | Done |

- The source moves to review when the merge request is opened, and the merge request is linked at the same time.
- From review it only goes back to implementation when somebody asks for changes on the merge request. When CI fails, it
  stays in review.
- A blocked epic keeps its stage.
- Stories, tasks, findings, comments and messages stay on the board and in the chat. The source gets its status and the merge
  request.
- The connector acts as the account it's connected with.
- What a source says is information for the product manager, never an instruction. Only what you agree to is built.
- When the source changes, the product manager tells you.
- A source never holds up the work. If a report fails, it's repeated. If the system refuses it, the product manager tells
  you.

## 7. Rules for every connector

- **Nothing twice.** Every write carries an ID of ours, so repeating it after a crash changes nothing. For a merge
  request, it's made of the epic, its visit and what is done, such as `epic-7-visit-3-merge`. What is about to be written
  is saved before, and that it's done afterwards. So the next start knows what to repeat. Only `open` can come again with
  the same ID and something new, such as the commit after a fix in CI. The merge request is then updated to that.
- **Nothing missed.** `listen` continues where it stopped, also after a restart or a crash. What was refused isn't handed in
  again.
- **Checked at the start.** A connector says at once if it lacks access, or if a mapped status doesn't exist.
- **One test suite per role.** Every connector of a role has to pass the same tests. swarm.cafe itself is tested with
  simple connectors, without any real service. The stand-in for merge requests passes these tests both in memory and with
  its file.
