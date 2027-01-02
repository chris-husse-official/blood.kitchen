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
| `listen` | report approvals, comments, requested changes, and what somebody else did to the branch or the merge request |
| `reply` | answer a comment |
| `merge` | merge it |
| `merged` | take note that `main` has the epic already, when the swarm was killed during `merge` |
| `landed` | say whether the service has merged it, and what `main` became |
| `close` | close it without a merge |
| `renew_approvals` | withdraw the approvals and ask the same people again |
| `checks` | say what the project's CI has found on a commit, as heard last |
| `log`, `run_again` | give the ends of the failed jobs' logs, and run only those again |
| `pushed`, `accept`, `put_back` | say what the swarm pushed last, take somebody else's commits as known, and put the swarm's own commit back in their place |
| `draft`, `end_draft`, `drafts` | open and close a merge request that is only for the project's CI, on a branch of its own, and say which are left |
| `needs` | say what `main` requires: approvals, checks, branches that are up to date, and how something may be merged |

- Plain code opens the merge request once check and the whole suite have passed on your machine, and updates it when they
  have passed again after a fix. Before that, nobody outside the swarm sees the code.
- With `where: project` for `verify`, the whole suite runs in the project's CI instead. So the merge request is opened and
  updated once check has passed, and the code of a task that requires CI is seen earlier, in its draft
  ([scheduling](scheduling.md), section 3).
- Plain code merges it too. It names the commit that passed and the `main` it was tested with. If `main` is another one by
  then, nothing is merged.
- Of a remote that isn't GitHub, the swarm only knows Git. A stand-in takes the place of the service: it keeps the merge
  requests in a small file of the project, and merging pushes `main`. Nobody comments or approves there.
- **Several repositories.** Each has a connector of its own, for GitHub or a stand-in, and so has `gates`. An epic has a
  merge request in each repository that it changes, and each names the others with a link. It's updated in all of them
  before anything is merged. Each one on GitHub has a thread that asks what is new, and they share one file.
- Every piece of news says which repository it's from. An approval counts for that repository alone, and the epic waits
  until each one that requires approvals has them. What the swarm answers goes to the merge request that it's about.
- They're merged one after the other, as the tasks of the release say. Before each merge, plain code looks once more
  whether its approvals are there and its `main` is the one that was tested. If not, nothing is merged.
- When somebody merges one of them by hand, its merge is done, and the release goes on with the others.
- When somebody asks for a small change, the epic goes back to In Progress, and what they wrote becomes a finding.
- A model says how much is wanted. When it isn't sure, the change isn't small, and you're asked in the chat. Until you've
  answered, nothing is built or merged. Whoever wants the change is told that it's being looked at, and later what you
  decided, with your words when you turn it down. No tag of the chat goes with them
  ([workflow](../implementation/workflow.md)).
  - When it can be meant in two ways, what you say goes with it into the finding.
  - When it needs much rework or changes the direction, and you agree, the product manager changes the stories with you
    first. Then the dev lead plans what they say now. A no to the new text turns the change down as well.
- When a review asks for changes and doesn't say which, the swarm asks under it once. The epic waits until there is an
  answer, or until the review is withdrawn.
- A model is asked once about each comment whether it asks something, or says what the project always requires of a
  merge or a release, in whatever state the epic is. Both are saved as a comment on the epic and wake the dev lead. What
  the dev lead answers there also goes under it on the merge request. No question holds up the merge.
- Who has to approve is up to the product and its settings. The connector only reports whether the approvals are there.
  When the service requires none, it reports that too for an epic that waits for one, so the epic goes on.
- When somebody has changed the epic since it was pushed last, its approvals are withdrawn before the push, and the same
  people are asked again. A new version of `main` alone changes nothing about them.
- **Somebody else's commits** block the epic, and you say what becomes of them. Until that is done, nothing is pushed or
  merged for it, and the next epic gets its turn.
  - When you want them, what they change comes on top of the epic as one commit. Then come all reviews and CI again.
    Changes to protected files are left out: the product manager gets them in its review, and you're told the files.
    Where a file has changed here too, it stays as it is, and what was meant is planned like any other finding.
  - When you don't, the swarm's own commit is put back. The connector only does that while the branch is at the commit you
    were told about. When there are newer ones, you're asked again.
- When somebody closes the merge request or deletes its branch, you choose between opening the same one again and
  cancelling the epic. When somebody merges it, the epic is done. A task's merge that is running is finished first.
- The same goes for the draft of a task, while the task is in CI. Commits that you want become part of the task, which goes
  back to a coder and is reviewed again. When they come once the task doesn't need the draft any more, you're told, and
  they stay on its branch.
- A service can refuse a merge although all that is known is right, such as when a conversation is still open there or the
  way to merge isn't allowed any more. The epic then goes back to CI. As long as the reason stays the same, the pauses
  before the next try grow to 5 minutes, and from the second time on you're told once, with the service's reason.
- Some refusals stay the same until a person changes something, such as when the swarm may not push to `main` or no way to
  merge is allowed that it can use. Then the epic is blocked at once, and you're asked. It lets others through meanwhile.
- When the service can't be reached, that is an answer of its own, and says nothing about the epic. No connection, an
  error of the service itself and a reached limit all count as that. A refusal is an answer about the epic, and a sign-in
  that no longer works is neither.

**GitHub**

- A thread of its own asks what is new, about every 30 seconds and only while a pull request is open. It asks with the
  tag of the last answer, so when nothing is new, it costs nothing of GitHub's limit. While GitHub is away, the pauses
  grow to 5 minutes. Opening or updating a pull request wakes the thread.
- What it hears goes into `github.db`, a small file of the project, for all its repositories. `listen` and `checks` only
  read there, so the swarm's loop never waits for the network.
- For each author of something new, it asks GitHub whether they may write to the repository. Of all others, and of bots,
  it only saves the ID, never a word.
- A comment counts as it was when it was read first, whatever happens to it later.
- A review that requests changes is one piece of news, together with what it says about single lines. It's withdrawn when
  somebody dismisses it, or when its author approves.
- What the swarm writes there ends with its ID in a comment that GitHub doesn't show. By that ID it's found again after a
  crash, and by the ID that GitHub gave it, it isn't taken for somebody else's.
- What will be pushed is saved before the push. Until the push is done, both the old and the new commit count as the
  swarm's. Any other commit on the branch is somebody else's. That is told even when the pull request is closed too, or
  when there is none yet because opening it failed.
- The branch of a draft is only deleted while it's at a commit of the swarm. GitHub checks that itself in the moment of the
  deletion. With somebody else's commits on it, the branch stays, and they are told.
- A merge counts as the swarm's when it had begun to merge exactly that commit, and the account that pushed the commit has
  merged it. Any other one was done by hand, also when an attempt of the swarm failed before.
- When `main` requires checks, only those count. Otherwise, all that appear do. A skipped or neutral check has passed.
  What `main` requires is read before every look at the checks, and saved together with them.
- A run of GitHub's own CI that begins again shows none of its jobs for a moment, not even those that had passed. So as
  long as such a run goes on, what is missing isn't taken for passed.
- GitHub runs the CI again with every push, also of a commit that has passed before, such as when somebody else's commits
  are dropped. Then only the new runs count, and until they're there, nothing is merged. When none has begun after 10
  minutes, those from before count again.
- GitHub gives no reason when it refuses to delete a branch at a commit where it isn't any more. It says that something
  went wrong. So the connector looks where the branch is then.
- GitHub doesn't always find a pull request that was opened just before. So for the first 10 seconds in which the connector
  asks about one, it asks again when it isn't found. After that, a missing one is an answer.
- Who pushed, closed or deleted is what GitHub says. It knows a push a second or two after the commit is there. Until
  then, the name in the commit is told.
- A pull request that was closed before GitHub noticed the last push to its branch can't be opened again. Then the epic
  gets a new one.
- With your own account, everything works the same, only that GitHub lets nobody approve their own pull request.
- If GitHub doesn't let the swarm withdraw approvals, it says so on the pull request and only counts later ones.
- An epic is merged by a rebase, or by squashing where a repository allows no rebase. Both give one commit.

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
  the same ID and something new, such as the commit after a fix in CI. The merge request is then updated to that. Where
  the service keeps no ID of ours, the connector looks at what is there before it writes: the pull request of the
  branch, the ID in a comment, the merge.
- **Nothing missed.** `listen` continues where it stopped, also after a restart or a crash. What was refused isn't handed in
  again.
- **Starts when it's connected.** A connector starts at the moment when it's connected.
  - A new board first gets every epic, story and task once, as it is now, also the finished ones
    ([R4.9-2](../design/T04-tickets.md)).
  - A new chat first gets the questions that are still open.
  - After that, both get only what comes later. Older lines stay saved and are never sent.
- **Checked at the start.** A connector says at once if it lacks access, or if a mapped status doesn't exist.
- **One test suite per role.** Every connector of a role has to pass the same tests. swarm.cafe itself is tested with
  simple connectors, without any real service. The stand-in for merge requests passes these tests both in memory and with
  its file, and the GitHub connector with a fake GitHub: a web server on the same machine, with a real repository behind
  it. On demand, the GitHub connector passes them on the real GitHub too, once as an app and once with your own account
  ([testing](testing.md#1-what-runs-where)).
