# Step 4: the chat, and the team in it

Briefs: `tasks/step-4-chat-core.md` and `tasks/step-4-chat.md`, both built on this branch. Builds on step 3 (`bed3e82`).

## 1. Intent

You tell the product manager in the chat what you want, and it becomes an epic that gets built. You talk to any employee at
any time, and only those wake up who have a reason to.

It's built in two stages. **The core** (sections 5 to 7) saves, finds and hands out messages, with scripted employees. **The
team** (section 8) puts the real employees into it, gives tickets their comments, and replaces `swarmcafe tell`.

**Goals**

- Messages, tags, reactions and what everyone has read are in the database, and a saved message never changes.
- A tag wakes by code. An untagged message of yours costs at most one model call to decide who wakes up, and any number of
  untagged messages of employees at most one a minute.
- Every message is handled once, whenever the swarm was stopped or killed.
- A wish written in `#product` becomes an epic, is agreed to and gets built, all in the chat and on the tickets.
- You get an answer while every coder is busy.
- A message that changes a ticket has changed it before anyone answers.

**Not goals:** the website with its Activity page, any external chat, the engineering manager as an agent, migrating
existing databases (step 4b), removing `swarmcafe tickets` (step 5).

**It would be a failure if** a message was lost or handled twice, if employees that talk to each other cost model calls
without end, if a normal discussion stopped and waited for you, or if something you didn't agree to was built.

## 2. Decisions taken in the brainstorm

| Id | Decision | Source |
|---|---|---|
| B1 | You use the chat with stopgap commands. Writing goes through files in the namespace's folder, reading opens the database read-only, so both work whether the swarm runs or not. They have no rule in T1.1, and go once the website replaces them. | owner, scope question 1 |
| B2 | The limit on messages between employees is only there against endless loops: a setting, 50 by default. You're told by a line in `serve` and in `chat`. | owner, scope question 2, `decision 19` |
| B3 | A tag is the employee's name with hyphens for spaces, in upper or lower case. Two names with the same tag are refused in the settings, and an unknown tag is refused when the message is written. | owner, scope question 3 |
| B4 | The 12 examples of section 7 say who should wake up. | owner, scope question 4 |
| B5 | The chat is a package of its own on the same database, and scripted employees play it. | owner, approaches |
| B6 | The second part, `tasks/step-4-chat.md`, is built on this branch too. | owner |
| B7 | A ticket has comments. They are on the ticket only, not in the channels. An epic is created from a thread in `#product` and linked there. Where this record speaks of a ticket's conversation, it means its comments. | owner, in their own words, `decision 20` and `decision 25` |
| B8 | You're told things in fixed texts, without a model, under the name of whoever is responsible. | owner, question about the second part |
| B9 | The run may use Sonnet with medium effort at most for the wake-up examples and the chat tests, and to build one small epic from the chat to `main` at the end, again if it fails and had to be fixed. Nothing else of `e2e-tests`. | owner, approved with the design |
| B10 | Existing namespaces can't be opened by the new version, and are created again. | owner, approved with the design |
| B11 | You can always write on the website, in the chat and on tickets, whatever is connected. The website shows what is connected, and what you write is sent there too. An external chat only gets the chat, an external board only the tickets and their comments. Everything is stored here first, so comments and messages can share their tables. | owner, `decision 24`, which replaces 21 and 23 |

Everything else is a call of the session.

## Decisions and the pages they change

| Decision | Planned pages and rules | What it means for the code |
|---|---|---|
| `decision 19`: Employees stop talking among themselves only when they'd go on without end | R5.4-2 | `limits.thread_messages`, and section 6, "The limit" |
| `decision 20`: A ticket's conversation is on the ticket, not in the channels | R4.2-6, R4.2-8, R4.7-1, R4.7-3, R4.7-4, R4.7-5, R4.9-4, R5.1-5, R5.5-1, R5.5-2, R6.3-3, R7.4-4, R7.4-5, R10.2-2, R10.6-1, R10.6-2 | section 8, "Comments on tickets" and "From a wish to an epic" |
| `decision 21`: You can always write on a ticket on the website | none any more, overruled | nothing, `decision 24` holds |
| `decision 22`: Signing in is one integrated command, `swarmcafe login` | R1.1-1 | `swarmcafe login` in place of `auth`, see "Added during the implementation" |
| `decision 23`: An external chat makes only the chat read-only, an external ticket system only the tickets | none, replaced by `decision 24` | nothing |
| `decision 24`: You can always write on the website, and it's mirrored to what is connected | R10.1-4, R10.1-6 | nothing in this step: the website is step 5, the connectors step 8 |
| `decision 25`: Tickets have comments | T4.7, R4.7-1, R4.7-5, R4.9-4, R4.10-4, R5.5-1, R5.5-2, R6.3-3, R10.2-2, R10.6-1, R10.6-2 | the word in the help of `swarmcafe chat` |

R4.2-6, R7.4-4 and R7.4-5 say "in the chat", and a ticket's comments aren't part of the chat. They then allow
the ticket as well: for asking for a change, for your approval, and for being told of a merge when no thread is linked.

These architecture pages aren't protected and change with the code: `chat.md` (all sections), `data.md` §1, §6 and §8,
`agents.md` §4 to §6, `scheduling.md` §4 and §6, `connectors.md` §2 and §4 on tickets and their threads, `overview.md` where
it names messages, `testing.md` §2 on what `e2e-tests` test, and `website.md` §2, where nothing is read-only with an
external chat or board (`decision 24`). In `docs/implementation/build-order.md`, step 4
speaks of the comments on tickets. `tasks/step-5-website.md` says that `tell` is gone, and that the commands of `chat`
go with the website (B1).

The work also reached `repository.md` §2 (the worktrees of sessions), `data.md` §9 (signing in), `scheduling.md` §2,
`connectors.md` §1, `testing.md` §1 and on crashes, `tasks/step-6-github.md`, which says `login` now,
`tasks/step-5b-human-review.md`, where the link is a comment on the epic, and `tasks/step-8-connectors.md`, where you can
still write on the website (`decision 24`). The two briefs of this step go.

## 3. Approaches

- **A package of its own on the same database (picked).** `swarm_cafe/chat/` has its tables, inputs and decisions. It shares
  the numbering of everything saved, and the loop's thread stays the only writer. A message and what follows from it are
  saved together, and that can include what a ticket waits for. The cost is a second, smaller way in.
- **Inside the existing core.** One way in for everything, but that code expects a ticket almost everywhere.
- **A service with a database of its own.** Fully separate, but a message and the ticket it changes could no longer be saved
  together, which breaks "handled once".

## 4. The parts

| Part | New or changed |
|---|---|
| `chat/` | new. Saving what comes in, who follows what, who has to wake up, what a session gets to read, reading and searching |
| `store/schema.sql` | the chat's tables, their triggers and the search index. In `run`, what a run can be about, and that only one wake-up call is open at a time |
| `runner/` | the loop takes in your files, starts wake-up calls and sessions, and ends what a killed swarm left. The request of a wake-up call. One chat session for all roles, in place of the product manager's run for messages |
| `runner/texts/` | the text of the wake-up call, and what every role is told about the chat. The product manager has a part of its own |
| `runner/commands.py`, `runner/roles/` | the chat's commands for every role. The product manager's `say` goes, since `message` replaces it |
| `repo/worktrees.py` | a small worktree for each session. Today it's one for each ticket and one for all messages, so two sessions about the same ticket would share it. It can also begin with a copy of the files that somebody is working on |
| `core/` | `core/messages.py` with its table goes. What a message settles for a ticket, and what you're told, stay and use the chat |
| `scheduler/plan.py` | wake-up calls in the group of LLM transitions. Sessions go first when a message of yours woke them, else with the reviews. A session, and the answer to a question, are for one certain employee, not for any of a role. A coder's session doesn't count towards `limits.coders` |
| `settings.py` | `channels`, `limits.thread_messages`, tags |
| `cli.py` | `chat` with `read`, `write`, `react` and `search`. `tell` goes, and every text that names it |

Reused from step 3: `ask_model` for the call, the setting `transitions` for its model, the way `inbox.py` writes a file
whole or not at all, `told` with its keys for what you're told once, the pauses and provider waits of `runs.py`, and the
small worktrees for runs that only look.

## 5. What is saved

- **Channels and their employees** come from the settings at every start. A channel that is no longer declared can still be
  read and searched, but takes no new message. An employee that's gone is never woken up.
- **A message:** its number, where it is, author, text, and the message it replaces. It's either in a thread of a channel,
  whose first message is the thread, or in the conversation of a ticket. Below, "thread" means both where nothing else is
  said. A replaced message must be in the same thread and by the same author.
- **References:** `#12` in a text refers to ticket 12. When there is no such ticket, it's just text.
- **Tags** are saved with the message. `@` starts one only at the beginning of a word and outside code. `@human` is you, by
  the name that you have in the chat (vocabulary of the design's README): no employee can have it. It wakes nobody, and
  shows up in `chat` as something for you.
- **Reactions:** who, which message, which emoji. The same one twice counts once. It wakes nobody and isn't a message, so it
  doesn't count towards the limit.
- **Read:** for an employee, which session handled a message. For you, up to where you have read each thread. `chat read`
  leaves that in a file like a message, since it can't write itself.
- **Wake-ups:** who, for which message, by a tag or by which call, and the session that handled it.
- **Calls:** which messages they covered, whom they chose, each failed try and its reason, and the record.

A message, tag or reaction can't be changed or deleted: triggers refuse it. Every input has an ID, so one that comes twice
is saved once.

**Refused, with the reason and what is possible:** an empty message, an unknown channel, thread, ticket or tag, and an
employee that starts a thread in a channel that is neither its own nor `#general` (R3.2-4). It can answer in any thread, and
write on any ticket. Your commands check this before they write the file. When it only shows up later, `serve` says it.

## 6. Who wakes up

**Followers.** In a channel: its employees, and in a thread also everyone who wrote or was tagged there. Of a ticket's
conversation: only those who wrote or were tagged there, and whoever works on the ticket.

**With a tag:** exactly the tagged employees, saved together with the message. No model is asked. Nobody is woken up by
their own message. This also holds where somebody always answers.

**Without a tag, where somebody always answers** (section 8): that employee, by code.

**Any other without a tag:** the message waits for a call.

- One of yours starts a call at once, which takes along everything that waits.
- Without one, a call starts when at least a minute has passed since the last call began. That time is in the database, so a
  restart doesn't shorten it.
- Only one call runs at a time. A message of yours that comes meanwhile gets the next one, at once.
- Nothing waits: no call.

**The request** has the waiting messages by thread, up to 5 messages before them, the followers with their roles, the
definition and the examples of section 7. The answer is JSON: for each message, the names to wake up, usually none. An
answer that misses a message, or names somebody who doesn't follow it or wrote it, is a failed try. After 1 and 5 minutes
it's tried again. After the third time you're told, and it's tried again at the next start or when something new is written.
While the model's provider can't be used, calls wait and that's no try.

**A session** is for one employee. It holds all threads that have something new for that employee when it starts, unless
another session of the same employee holds them.

- New is everything in what it follows that it hasn't handled and didn't write. A wake-up starts the session, and all that
  is new comes along.
- Its commands for the chat are `message`, `thread`, `search` and `react`. Agents that work on a ticket get them too.
- A message to a thread in which somebody else wrote since the session last saw it isn't saved. The session gets what is new
  instead, and decides again. The exception is a message of yours that a model still has to decide on (section 8): it isn't
  shown yet and holds nothing up, and the next session gets it with its outcome.
- When it ends, everything it was shown counts as handled, in one transaction. What came later stays new, and its wake-ups
  start the next session.
- A session that fails or breaks off handles nothing. It's tried again like a call, and the next one is told what was
  already posted. The third time you're told.

**The limit.** It counts the employees' messages in a thread since your last one. Once there are `limits.thread_messages`,
nobody is woken up there, and its untagged messages wait for no call. Tags wait. Your next message starts the count again,
and the waiting tags wake up whom they name. A session that is already running may still post. It never stops the work on a
ticket: a question to a colleague is still answered. You're told once in `serve`, and `chat` lists the thread for as long as
it holds.

**Restart.** At the start, open calls and sessions of a killed swarm are ended as interrupted, which is no try. Then
everything goes on from what is saved.

## 7. The examples

They are in the request. The principles: when you ask something, somebody wakes up, and usually only one. When it's unclear
who, it's the product manager. Between employees it's nobody, unless a message clearly needs somebody who isn't tagged.

| # | Where | Who writes what | Who wakes up |
|---|---|---|---|
| 1 | `#general` | you: "The login page is slow." | product manager |
| 2 | `#general` | you: "Why do we use SQLite and not Postgres?" | dev lead |
| 3 | `#general` | you: "Do we test what happens when the disk is full?" | QA lead |
| 4 | `#general` | you: "What is everyone working on?" | everyone in the channel |
| 5 | `#general` | you: "Nice work today, thanks!" | nobody |
| 6 | a thread where the dev lead just explained something to you | you: "And what if two of them run at once?" | dev lead |
| 7 | the same thread | you: "Ok, makes sense." | nobody |
| 8 | `#dev` | coder: "The cache is in, check takes 40 seconds now." | nobody |
| 9 | `#dev` | coder: "The plan says to delete the old table, but the import still reads it." | dev lead |
| 10 | `#dev` | coder: "I turned off the upload test, it fails now and then." | QA lead |
| 11 | a thread of the dev lead and a coder | dev lead: "Agreed, then we do it that way." | nobody |
| 12 | `#dev`, with the product manager in it | QA lead: "The story doesn't say what happens to orders without an address." | product manager |

`e2e-tests` ask about other messages, at least one for each of the 12, and some calls with several threads at once.

## 8. The team

### Comments on tickets

- Every epic, story and task has them. They're shown on the ticket only, never in a channel. Writing one doesn't depend
  on which chat or board the swarm uses (`decision 24`).
- Notes, reviews and findings stay what they are, and aren't repeated in them (R6.3-3).

### From a wish to an epic

1. You write in `#product`. The product manager asks what it has to know, in that thread.
2. It writes the epic with its stories. The epic is linked to the thread, and the product manager says there which tickets
   it wrote. A thread can have several epics. An epic that comes from any other thread or from a ticket is linked to that.
3. You comment on the epic or on a story, and the product manager answers there. What it changes, it shows you there for one
   yes.
4. Your yes counts on the epic. It also counts in the linked thread of a channel, when exactly one of its epics waits for
   you. A comment on the ticket that an epic comes from is only about that ticket and those below it.

### What a message settles

As with `tell` today: when a ticket waits for your agreement, your approval or your answer, a message of yours on it is
saved as that in the same transaction, and a model decides what it means. A message on an epic that waits for nothing counts
for the one ticket below it that asks you. When several ask, it counts for none, and the product manager is told which they
are, so it can ask you and refer to them.

Whoever has to answer the message starts only after that is decided and the ticket has moved, and is told what it changed.
When the model can't decide after three tries, the session starts anyway and is told that too.

### Who always answers

| Where you write without a tag | Who answers |
|---|---|
| `#product`, an epic or a story | the product manager |
| a task that a coder is working on | that coder |
| any other task | the dev lead |

This is only for messages of yours. With several employees of a role, it's the one with the fewest runs.

It also holds when your message answers a question that the ticket waits for (R5.1-5 has no exception). The work goes on
first and never waits for the reply, which can be one line that says what happens next. Who replies follows from the
ticket's state after your message was processed. If the reply fails, you're told, and the ticket isn't blocked again.

### A session of a real employee

- **It's given** its role's instructions, its name and personality, `#instructions`, the new messages by thread, the tickets
  they're on or refer to, what they changed, and what a session that broke off has already done. Of a long thread it gets
  the beginning and the latest part, and can read the rest with `thread`.
- **It works** in a small worktree of its own: on the ticket's newest commit, or on `main`. What it changes there is thrown
  away (R5.3-1).
- **It can** use the chat, look at tickets and leave notes (R5.3-2). The product manager can also write epics, set their
  order, cancel, and hand in your yes, as it can today.
- **It must answer** when it was tagged or always has to answer. If it ends without a word there, it's reminded once in the
  same session. Then it's a failed try. After the third you're told why (R5.5-4). A session that a model woke may stay
  silent.
- **Limits:** `answer_minutes`. Sessions don't count as coders, so they never wait for one.

### Writing to an employee that's working

- It answers in a second session, which gets the end of the first one's record. When the messages are about the same epic or
  about no ticket, it also gets a copy of the first one's files as they are now. Otherwise, or when they can't be copied, it
  works on the newest commit of the ticket or on `main`.
- When the message is on the ticket it's working on, the first session gets it with the reply to its next command, once.
  That doesn't count as handling it.

### Questions that block work

- `swarm ask` puts the question on the ticket as a message that tags whom it asks. `swarm answer` and `swarm pass` put
  theirs there too. How the ticket is blocked and goes on stays as it is.
- The tagged employee answers (R3.3-2), as the ticket's work and with `swarm answer` or `swarm pass`. So this tag starts no
  session, or the question would be answered twice. The same holds when a question is passed on by a tag of yours.
- Your answer is your message on the ticket. When you're asked and tag an employee, and the model finds no answer in it, the
  question is passed on to that employee (R5.5-3).
- You can also pass it to an employee who passed it on before (R5.5-3 has no exception). The core and the trigger
  `a-question-never-comes-back` then refuse that only when an employee does it, and `workflow.md` says so. When the model in
  TLA+ has this ban, it changes too.
- When you tag the employee who asked, it's a question back and not passed on. The tag starts a normal session of that
  employee, who explains it on the ticket. The question stays with you, and the ticket stays Blocked until you answer.
- Both cases have a test in `check`.

### `#instructions`

- A channel that is always there. Only you can write in it, and it wakes nobody.
- Every run that starts gets all of it: sessions, tasks, plans, reviews and CI, but not the short requests to a model. A
  message that was replaced is left out. To take one back, replace it with one that says so.

### What you're told

Fixed texts, each once, that say what happened, what it holds up and what you can do. They wake nobody, don't count towards
the limit, and `serve` prints them too.

| What | Where | From |
|---|---|---|
| an epic is merged | the thread it's linked to, or else the epic | product manager |
| an epic waits for your approval before it's merged (R7.4-4) | the epic | product manager |
| the team can't solve something, or an employee failed to answer | the ticket, or the thread it's about | product manager |
| a thread reached the limit | that thread | engineering manager |
| a usage limit or a refused sign-in, with what waits and until when; something in the way in the project's folder; a wake-up call that fails | `#general` | engineering manager |

The engineering manager is only a name until step 7. No other employee can have it, and a tag for it is refused as unknown
unless the settings have one.

## 9. Settings and commands

```yaml
channels:                        # everyone is in #general
  product: [product manager]
  dev: [dev lead, coder, QA lead, CI agent]
limits:
  thread_messages: 50            # between employees without a word from you
```

Refused at the start: `general` and `instructions` in `channels`, a name that isn't made of lowercase letters, digits and
hyphens or doesn't begin with a letter, an employee that doesn't exist, two employees with the same tag, an employee
called `human`, and one called `engineering manager` that has another role. When your own `employees` leave out one that
the default channels name, the default channels leave it out too.

```
swarmcafe chat                               what's new for you, also on tickets, and which threads have stopped
swarmcafe chat read "#dev"                   the latest threads of a channel
swarmcafe chat read 42                       the thread of message 42
swarmcafe chat write "#general" "<text>"     a new thread
swarmcafe chat write 42 "<text>"             an answer in the thread of message 42
swarmcafe chat read "#12"                    the comments on ticket 12
swarmcafe chat write "#12" "<text>"          a comment on ticket 12
swarmcafe chat write 42 --replaces 57 "…"    a correction of message 57
swarmcafe chat react 42 👍
swarmcafe chat search "<words>"
```

`write` says whether the running swarm takes the message in now or the next start does. `swarmcafe tickets 12` ends with the
comments on ticket 12. Search finds messages and tickets that have all the words, newest first. A message comes with its
author, its number, and its channel or ticket. A ticket is found by its title and its latest text, rules or plan. Whatever
is typed is taken as words, never as search syntax.

## 10. Tests

**`check`**

- Calls are counted: none for a tag, one for an untagged message of yours, at most one a minute for 200 untagged messages of
  employees over several threads and a restart.
- Every refusal of section 5, every setting that is refused, and every constraint, broken directly in the database.
- Two sessions of one employee in different threads, a message that comes while an answer is prepared, a tag at the limit,
  and your message after it.
- Failed calls and sessions, answers in a wrong form, and a provider at its usage limit.
- In `check --full`: killed after everything that is saved, also during the recovery: each message is handled once, and nothing is posted
  twice.
- For each role, a session with its commands, and every command that it's refused.
- Each line of the tables in section 8, a message that settles something for each thing a ticket can wait for, and that the
  answer never starts before it's settled.
- `#instructions` in every kind of run, and not from anybody but you.
- Rules that get a test: T3.1 to T3.6, T4.2, T4.7, T5.1 to T5.5, R6.3-3, R7.4-4 and R7.4-5 as far as they're about the
  chat, R11.1-3, R11.2-2 and T11.3. Those that are in `checks/untested.toml` leave it. A rule can't be there and have a
  test, so one that still needs a later step stays there, its reason says for what, and its tests don't name it: R4.2-2
  (step 7) and R4.7-2 (step 5). A rule that depends on what a role decides is named by its test in `e2e-tests` instead.

**`verify`:** with scripted employees, from a wish in `#product` to a merged epic, with comments on a story, questions, a
question passed on, and an answer from a second session while all coders are busy. It's killed after everything it saves.
One employee runs in a real container.

**`e2e-tests`:** the wake-up examples on Sonnet with low effort. On medium effort at most: the lines of "Who always
answers", an employee that has nothing to say and stays silent, a wish that becomes an epic, and the small epic from the
chat to `main`. The tests that use `tell` today move to the chat. The run starts only these (B9), the small epic last.

They need nothing from you: they use the sign-in that Claude Code has on the machine, or `CLAUDE_CODE_OAUTH_TOKEN` where it's
set. They only read the access token, anew for each test, and never save, show or renew it. A test fails at its start
when that sign-in would end sooner than the test usually takes. The swarm's own sign-in is for a real swarm only.

## 11. Left to the builder

The names of tables, modules and constraints, the wording and layout of the output, how many threads `chat read` shows, how
the search index splits words, and the wording of the request to the model.

## Added during the implementation: `swarmcafe login`

Decision 22, the owner's: you sign in with `swarmcafe login`, which does everything itself. It takes the place of
`swarmcafe auth`, which goes.

- **At a terminal**, `swarmcafe login claude` runs `claude setup-token` in a pseudo-terminal of its own. That opens your
  browser, where you agree, and Claude Code gets the answer on a local port. `login` takes the token out of its output,
  tries it with a short request as `auth` did, and saves it. The token is never shown.
- **When no browser opens**, `login` shows the link. If the page then gives you a code, you can type it in.
- **Without a terminal** it reads a token from standard input, as `auth` did, for machines nobody sits at.
- **Without Claude Code on the machine** it refuses and says how to go on.
- **Tried out** (`.cache/spike/login/`, 2.1.357): it runs under a pseudo-terminal, opens the browser, listens on
  127.0.0.1, shows the link and asks for a code. Not tried: how it prints the token, since that needs your agreement in
  the browser. So the output of that part is taken from what is known of the token, `sk-ant-oat01-…`, and an output without
  one is a refusal.
