## T4 Tickets

### T4.1 Epics, stories and tasks

- [R4.1-1] An epic is one piece of work: it's agreed, started and merged as a whole.
- [R4.1-2] An epic has stories, which say what changes for the people using the product. A story has tasks, which are
  the work. What has to happen between two merges of an epic is a task of the epic itself (T7.4).
  (owner 2026-12-27)
- [R4.1-3] A story has rules. Each one can be checked from the outside: what someone does, what they see, what is
  refused.
- [R4.1-4] A story says what it doesn't include.
- [R4.1-5] The work on an epic can change several repositories.
  (owner 2026-12-27)
- [R4.1-6] Epics and stories are about the product, whatever repository something is in. You see the repository on the
  tasks, and each task focuses on one. An epic that needs several repositories has several tasks for them, and each
  task moves on its own. The epic that adopts a repository (T9.3) names it.
  (owner 2026-12-28)

### T4.2 Creating and changing tickets

- [R4.2-1] You create a ticket by telling the product manager what you want. The product manager writes the epic and its
  stories: what needs to change, and why.
- [R4.2-2] An epic can also come from an improvement you approved (T12.6), from tests that already fail when a project
  is imported, or from adopting a repository (T9.3).
  (owner 2026-12-27)
- [R4.2-3] An epic is Ready For Implementation once you've agreed to it with the product manager. The epic that adopts a
  repository (T9.3) is Ready at once, and so is the one that fixes tests which already fail at an import.
  (owner 2026-12-28)
- [R4.2-4] The dev lead writes the tasks.
- [R4.2-5] Any employee can attach what it found out to a ticket.
- [R4.2-6] You change a ticket by asking for it in the chat or on the ticket. The product manager shows you the changed
  story for one yes.
  (owner 2026-12-27)
- [R4.2-7] Stories change before their epic starts, when the product manager reviews the finished epic, or when you've
  agreed to a large change that somebody asked for on the merge request (T7.4).
  (owner 2026-12-28)
- [R4.2-8] An epic that you agree on with the product manager is created with its stories from a thread in `#product`,
  and the epic is then linked there.
  (owner 2026-12-27)

### T4.3 Priority

- [R4.3-1] Each project has its own order. Its epics are worked on in the order you created them.
  (owner 2026-12-27)
- [R4.3-2] The product manager can change the order.

### T4.4 States

- [R4.4-1] The states are Backlog, Ready For Implementation, Blocked, In Progress, Product Review, Code Review, QA Review, CI,
  Release, Done and Cancelled. An epic goes through all of the steps, a story through Product Review, and a task through
  Code Review, QA Review and Release. A merge or a wait between an epic's merges (T7.4) goes from Ready For
  Implementation to Done, without Code Review and QA Review.
  (decided 2026-12-30)
- [R4.4-2] A story is In Progress until all its tasks are merged, and an epic until all its stories are built. Then it moves on
  as a whole. Tasks for between its merges (T7.4) are done while the epic is in Release.
  (owner 2026-12-27)
- [R4.4-3] CI is for epics. A task goes through it only when it's tagged Require CI (T6.5).
- [R4.4-4] Blocked means that work can't go on without an answer.
- [R4.4-5] A task is done when it's merged into its epic's branch, and a task that waits for something when that has
  happened. An epic is done when it's merged into the `main` of every repository that it changes.
  (owner 2026-12-27)
- [R4.4-6] A card shows what has really happened. A card that waits says what it's waiting for.

### T4.5 Who picks up what

- [R4.5-1] Each role takes its work from its own queues, first in priority order:

| Queue | Who | What they do |
|---|---|---|
| Ready epics | product manager | checks and starts them (T4.6) |
| In Progress stories | dev lead | creates the tasks, which start in Ready |
| Ready tasks | coders | build them |
| Epics in Product Review | product manager | reviews the epic and its stories |
| Code Review | dev lead | reviews |
| QA Review | QA lead | reviews |
| CI and Release | CI agent | runs the whole suite and merges |

### T4.6 Starting an epic

- [R4.6-1] An epic is started when there's room for it (T12.2).
  (owner 2026-12-26)
- [R4.6-2] Only the product manager moves an epic from Ready to In Progress. All its stories start with it.
- [R4.6-3] Before that, the product manager brings the epic up to date with `main` and checks that it and its stories
  still make sense after recent merges. This happens once per epic.
- [R4.6-4] If there's a problem only you can settle, the product manager asks you, and the epic is Blocked until you
  answer.

### T4.7 Comments and history

- [R4.7-1] Every epic, story and task has its own comments, where you can ask about it or ask for changes. They're
  shown only on the ticket.
  (owner 2026-12-27)
- [R4.7-2] Every ticket shows who did what, and when.
- [R4.7-3] While you review an epic, you can comment on the epic itself or on one of its stories, and the product
  manager answers there.
  (owner 2026-12-27)
- [R4.7-4] You can comment on a task too. That's mostly for when it's Blocked because it needs an answer from you.
  (owner 2026-12-27)
- [R4.7-5] A ticket can be referenced in every message in the chat and in every comment on a ticket.
  (owner 2026-12-27)

### T4.8 Cancelling

- [R4.8-1] Cancelling a ticket stops all unfinished work on it and below it at once. Only a running merge is finished
  first. The ticket stays readable.
- [R4.8-2] Tasks that build on a cancelled task are cancelled too.
- [R4.8-3] When all stories of an epic you agreed to are cancelled, the epic is cancelled too.
  (owner 2026-12-26)

### T4.9 Your board

- [R4.9-1] A project has one board: its own on the website, or one you already use, such as Jira, Linear or Plane.
  (owner 2026-12-27)
- [R4.9-2] The board shows every epic, story and task with its level, its state and its reviews.
- [R4.9-3] You can't move cards. If you want a ticket moved, you ask the product manager. A card moved in a board of yours
  is moved back.
- [R4.9-4] A comment on a ticket is answered there, in the ticket's comments.
  (owner 2026-12-27)

### T4.10 A ticket from somewhere else

- [R4.10-1] You can give the product manager a ticket from another system, such as your company's Jira. The product
  manager reads it with everything that explains it, and writes an epic for it.
- [R4.10-2] That ticket then follows the epic by itself: planned, implementation, review, release, done. The settings say
  which status each of these is.
- [R4.10-3] It goes to review when the epic's merge requests are opened, and links to them. It goes back to
  implementation only when the epic does, because of a change that somebody asked for on a merge request.
  (owner 2026-12-27)
- [R4.10-4] Stories, tasks, findings and comments stay with the swarm.
  (owner 2026-12-27)
- [R4.10-5] What the ticket says is information. Only what you agree to with the product manager is built.
- [R4.10-6] When the ticket changes, the product manager tells you.
