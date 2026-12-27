# Step 4: the chat, and the team in it, Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** You talk to the team in the chat and on tickets, a wish in `#product` becomes an epic that gets built, and only those wake up who have a reason to.

**Architecture:** A package `swarm_cafe/chat/` has the chat's tables, inputs and decisions. It shares the database, the numbering of events and the loop's thread with the core, so a message and what it settles are one transaction. The loop starts two new kinds of run: short wake-up calls to a model, and chat sessions of employees. Scripted employees play all of it first. Real models come last.

**Tech Stack:** Python 3.14 standard library, PyYAML, SQLite with FTS5, Git, Docker, ACPX (in the image only), TLA+/TLC, pytest.

**Spec:** `docs/superpowers/specs/2026-12-27-step-4-chat-core-design.md` ("the record"). Where this plan and the record disagree, the record wins.

## Global Constraints

- Only the loop's thread writes to the database. Every change is one transaction, together with what caused it.
- Time comes from a clock that is passed in. Nothing in `src/` but `cli.py` reads the real one.
- `check` needs no Docker. Neither `check` nor `verify` asks a model. Tests carry the markers of `pyproject.toml`: `docker` when they need Docker, `crash` when they kill the swarm at every point, `e2e` when they ask a model.
- Only Task 13 asks a real model, and only the tests it names (B9): Sonnet, medium effort at most, low for wake-up calls.
- `docs/design/**` is protected: only Tasks 1 to 3 change it, through `/apply-decision`.
- A saved message, tag or reaction never changes. Every input has an ID, and one that comes twice is saved once.
- Values from the record: `limits.thread_messages: 50`; failed tries pause 1 and 5 minutes and end after 3; collected messages get at most one call a minute; up to 5 earlier messages in a call; default channels `product: [product manager]` and `dev: [dev lead, coder, QA lead, CI agent]`.
- A refusal says what's wrong and what is possible (R1.1-5).
- What runs inside a container is in `src/swarm_cafe/inside/` and only uses Python's standard library.
- A rule that gets a test carries `@pytest.mark.rule(...)` there and leaves `checks/untested.toml` in the same commit. A rule of which a part needs a later step stays listed with that step, and its tests don't name it (R4.2-2, R4.7-2). A rule that depends on what a role decides is named by its test in `tests/e2e`.
- A constraint in the schema is named `like-this`, and `tests/store/test_constraints.py` breaks each new one directly.
- `pyright` is strict for `src` and `checks`. Lines have at most 120 characters.
- Every command that runs `uv` begins with `unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV;`. `<pytest>` below means `unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV; uv run --frozen python -m pytest`.
- Tests put their folders under pytest's `tmp_path`, never in `~/.swarmcafe`.
- Every task ends with a commit that names its files (`git add -- <path>…`) and has the attribution trailer. The architecture page that describes what a task builds changes in the same commit.

## Review Focus

- **Text that looks like something else:** `ada@example.com`, `@types/node` in code, `#12` in a code block, a search for `"a AND (b*"`. No tag, no reference, no search syntax. Tests in Task 5.
- **A name with letters beyond ASCII, such as `Jörg Müller`:** the tag is `@jörg-müller`, also typed as `@JÖRG-MÜLLER`. Test in Task 5.
- **An employee is renamed or removed while messages wait for it:** nothing crashes, nobody is woken up, and the messages stay readable. Test in Task 6.
- **Two messages of yours within a second, "yes" and "no, wait", on an epic that waits for your yes:** both are kept in order, and an answer about the first comes too late. Test in Task 10.
- **The machine's clock is put back:** a call still starts for a new message of yours, and collected ones don't wait longer than a minute from then. Test in Task 6.

## Files

| Path under `src/swarm_cafe/` | What it's for |
|---|---|
| `chat/team.py` | who is in the team, tags, channels. Pure |
| `chat/text.py` | finds tags and references in a text. Pure |
| `chat/saving.py` | saves messages, reactions and what was read, and refuses what isn't right |
| `chat/waking.py` | followers, the limit, who has to wake up, what a call or a session is about |
| `chat/reading.py` | threads, channels, conversations of tickets, what's new for you |
| `chat/search.py` | the search index over messages and tickets |
| `chat/chat.py` | `Chat`: the way in, and what the loop asks |
| `letters.py` | your files on their way to the swarm, in place of `inbox.py` |
| `runner/wake.py`, `runner/texts/wake.md`, `runner/texts/wake_examples.toml` | the request of a wake-up call, and reading its answer |
| `runner/roles/chat.py`, `runner/texts/chat.md` | a chat session, for every role |
| `core/told.py` | what you're told, moved from `core/messages.py`, which goes |
| `store/schema.sql`, `core/handin.py`, `core/runs.py`, `core/inputs.py`, `runner/swarm.py`, `runner/agent.py`, `runner/request.py`, `runner/commands.py`, `scheduler/plan.py`, `repo/worktrees.py`, `settings.py`, `cli.py`, `home.py` | changed |

---

### Task 1: Apply decision 19

Complexity: simple
Conducted by the main session.

**Files:** `docs/design/T05-talking-to-the-team.md`, `docs/decision-log.md` (by `/apply-decision`)

- [x] **Step 1:** Run `/apply-decision 19` in a fresh agent. Expected: R5.4-2 says that the limit is only against endless loops, is a setting with 50 as its default, that nobody is woken up there until you write again, and that you're told.
- [x] **Step 2:** Run `<pytest> tests/checks/test_rules.py -q`. Expected: all pass.

### Task 2: Apply decision 20

Complexity: medium
Conducted by the main session.

**Files:** `docs/design/T04-tickets.md`, `T05-talking-to-the-team.md`, `T07-the-whole-epic.md`, `T10-the-website.md`, `docs/decision-log.md`, `checks/untested.toml`

- [x] **Step 1:** Run `/apply-decision 20` in a fresh agent. Expected: R4.7-1, R4.9-4, R5.1-5 and R10.2-2 speak of a ticket's conversation, which is on the ticket only. R4.2-6, R7.4-4 and R7.4-5 allow the ticket beside the chat. Where R5.5-1, R5.5-2, R6.3-3 and T10.6 say "thread" for a ticket's conversation, only the word changes, if at all. R10.6-2 keeps its condition for Task 3.
- [x] **Step 2:** List each new rule in `checks/untested.toml`: step `"4"` with the reason "There is no chat yet", or step `"5"` with "There is no website yet" when it's about Activity. Run as in Task 1 and commit `checks/untested.toml` if it changed.

### Task 3: Apply decision 21

Complexity: simple
Conducted by the main session.

**Files:** `docs/design/T10-the-website.md`, `docs/decision-log.md`

- [x] **Step 1:** Run `/apply-decision 21` in a fresh agent. Expected: R10.6-2 has no condition any more. R10.1-4 still says that the chat on the website is read-only with an external chat.
- [x] **Step 2:** Run `<pytest> tests/checks/test_rules.py -q`. Expected: all pass.

### Task 4: The links

Complexity: simple
Conducted by the main session.

- [x] **Step 1:** Run `just links-check`. Expected: no problems. Otherwise run `/reconcile-links` and commit what it changed.

### Task 5: Messages are saved, read and found

Complexity: high

**Files:**
- Create: `src/swarm_cafe/chat/__init__.py`, `chat/team.py`, `chat/text.py`, `chat/saving.py`, `chat/reading.py`, `chat/search.py`, `chat/chat.py`
- Modify: `src/swarm_cafe/settings.py`, `store/schema.sql`, `core/core.py`, `core/steps.py` (the ticket's index), `docs/architecture/chat.md` §2, §8, §9, `docs/architecture/data.md` §1 and §6
- Test: `tests/chat/conftest.py`, `tests/chat/test_text.py`, `tests/chat/test_saving.py`, `tests/chat/test_reading.py`, `tests/chat/test_search.py`, `tests/settings/test_settings.py`, `tests/store/test_constraints.py`

**Interfaces:**
- Consumes: `core.steps.new_event`, `insert`; `store.db.Store`; `core.inputs.NotAllowed`, `need`
- Produces, in `chat/team.py`:
  ```python
  HUMAN = "human"          # your tag and your name as an author
  @dataclass(frozen=True)
  class Member: name: str; role: str; tag: str
  @dataclass(frozen=True)
  class Team:
      members: tuple[Member, ...]
      channels: Mapping[str, tuple[str, ...]]   # names of employees; has `general` with everyone, and `instructions` with nobody
      limit: int                                # thread_messages
      def tagged(self, tag: str) -> Member | None: ...
  def tag_of(name: str) -> str: ...             # casefold, each run of spaces becomes one hyphen
  ```
- In `chat/text.py`: `def tags(text: str) -> list[str]` and `def references(text: str) -> list[int]`, both in order and without repeats
- In `chat/chat.py`:
  ```python
  @dataclass(frozen=True)
  class Place: channel: str | None = None; thread: int | None = None; ticket: int | None = None
      # a new thread: only `channel`. A thread: `channel` and `thread`. On a ticket: only `ticket`
  @dataclass(frozen=True)
  class Post: id: str; author: str; place: Place; text: str; replaces: int | None = None; run: int | None = None
  @dataclass(frozen=True)
  class React: id: str; author: str; message: int; emoji: str
  @dataclass(frozen=True)
  class Seen: id: str; place: Place; until: int
  class Chat:
      def __init__(self, store: Store, clock: Callable[[], datetime], team: Team, changed: Callable[[], None]): ...
      def hand_in(self, given: Post | React | Seen) -> int: ...
  ```
- In `chat/reading.py`, each with a `sqlite3.Connection` first, so they also work beside the swarm: `place_of(con, message) -> Place | None`, `messages(con, place) -> list[Message]`, `threads(con, channel, last) -> list[Thread]`, `new_for_you(con) -> list[Message]`. `Message` has `id, author, place, text, replaces, replaced_by, reactions, woken, at`
- In `chat/search.py`: `find(con, words: str, last: int = 50) -> list[Found]`, where `Found` is a `Message` or a ticket with its number, level, title and matching text. `index_ticket(con, ticket)` runs in the transaction that saves a new version
- `Core.chat: Chat`, and `Core.__init__` takes `team: Team` (default: nobody)
- `Settings.team: Team`

**Tables:** `chat_message` (id = its event, `channel`, `thread`, `ticket`, `author`, `text`, `replaces`, `used_as`, `told`, `run`), `chat_tag` (`message`, `employee`, `wakes`), `chat_reaction` (`message`, `author`, `emoji`, all three the key), `chat_seen` (one row for each place), and `chat_search` (FTS5, `unicode61 remove_diacritics 2`). Constraints: `a-message-stays` (messages, tags and reactions, on update and delete), `a-message-has-one-place`, `a-thread-stays-in-its-channel`, `a-correction-is-by-the-same-author` (and in the same place).

- [x] **Step 1:** Write `tests/chat/test_text.py`:
  ```python
  @pytest.mark.parametrize(("text", "found"), [
      ("@dev-lead and @QA-Lead, look", ["dev-lead", "qa-lead"]),
      ("ask @coder. Or (@coder)", ["coder"]),
      ("write to ada@example.com", []),
      ("`@types/node` and\n```\n@coder\n```", []),
      ("@JÖRG-MÜLLER", ["jörg-müller"]),
  ])
  def test_tags(text, found): assert tags(text) == found

  def test_references():
      assert references("as in #12, #13 and #12") == [12, 13]
      assert references("`#12` or issue#4 or #dev") == []
  ```
- [x] **Step 2:** Run `<pytest> tests/chat/test_text.py -q`. Expected: it fails, since there is no `swarm_cafe.chat`. Implement `chat/text.py`. Run again. Expected: all pass.
- [x] **Step 3:** Write the tests of the settings: the defaults of section 9 give `team.channels["dev"]` with four names; own `employees` without a `CI agent` leave it out of the default `dev`, while naming it in your own `channels` is refused. Refused, each with its place: `general`, `instructions`, `Dev`, `2nd`, an unknown employee, `QA lead` beside `qa-lead`, an employee called `human`, one called `engineering manager` with another role, and `thread_messages: 0`.
- [x] **Step 4:** Implement `chat/team.py`, and `channels` and `limits.thread_messages` in `settings.py`. Run `<pytest> tests/settings -q`. Expected: all pass.
- [x] **Step 5:** Write `tests/chat/test_saving.py`. One test for each refusal of section 5 that checks the reason and what it says is possible: an empty text, unknown channel, thread, ticket and tag, a channel that's no longer declared, an employee's new thread in a channel that isn't its own (allowed in `#general`), `#instructions` from an employee, and a correction of somebody else's message or in another thread. And: the same `Post` twice gives the same number and one row; the same reaction twice gives one row; an employee may answer in any thread and write on any ticket.
- [x] **Step 6:** Write the tables and triggers, `chat/saving.py` and `Chat.hand_in`. Add a case for each new constraint to `tests/store/test_constraints.py`. Run `<pytest> tests/chat tests/store -q`. Expected: all pass.
- [x] **Step 7:** Write `tests/chat/test_reading.py` (a thread in order; a replaced message knows its correction; `Seen` hides what is older and never moves back; a comment on a ticket is in `new_for_you` and in no channel) and `tests/chat/test_search.py` (all words needed; `Muller` finds `Müller`; `"a AND (b*"` is three words and no error; a ticket is found by its title, text, rule and plan, and after a new version no longer by the old text; newest first).
- [x] **Step 8:** Implement `chat/reading.py` and `chat/search.py`. Run `<pytest> tests/chat tests/core -q`. Expected: all pass. Mark T3.1, R3.2-2, R3.2-4, R3.3-1, R3.3-3, R3.5-1 and R3.6-1 where these tests prove them, and commit.

### Task 6: Who has to wake up

Complexity: high

**Files:**
- Create: `src/swarm_cafe/chat/waking.py`
- Modify: `chat/chat.py`, `chat/saving.py`, `store/schema.sql`, `core/runs.py`, `core/inputs.py`, `core/core.py`, `docs/architecture/chat.md` §3, §4 and §6
- Test: `tests/chat/test_waking.py`, `tests/chat/test_calls.py`, `tests/chat/test_sessions.py`, `tests/store/test_constraints.py`

**Interfaces:**
- Consumes: Task 5's `Chat`, `Team`, `Place`, `Message`
- Produces:
  ```python
  # chat/waking.py
  def followers(con, team: Team, place: Place) -> list[Member]
  def at_the_limit(con, team: Team, place: Place) -> bool
  def always_answers(con, team: Team, message: Message) -> Member | None   # None for all in this task; Task 10 fills it
  @dataclass(frozen=True)
  class Call: messages: tuple[Message, ...]; by_you: bool; not_before: datetime | None
  @dataclass(frozen=True)
  class SessionWait: employee: str; by_you: bool; messages: tuple[Message, ...]; must: frozenset[int]; not_before: datetime | None
      # `messages`: all that is new for it, but for threads another session of it holds. `must`: those it has to answer
  # chat/chat.py, on `Chat`
  def call(self) -> Call | None                       # what the next call would be about
  def start_call(self, id: str, run: RunFacts) -> int
  def end_call(self, run: int, ending: RunEnded, chosen: Mapping[int, Sequence[str]] | None) -> None
  def sessions(self) -> list[SessionWait]             # who could start now
  def start_session(self, id: str, run: RunFacts, employee: str, messages: Sequence[int]) -> int
  def newer(self, run: int, place: Place) -> list[Message]   # by others, not shown to it yet; now they are
  def end_session(self, run: int, ending: RunEnded) -> None
  ```
  `RunFacts` has `provider, model, effort, file`. `Post.run` names the session that writes it. `hand_in` raises `Newer(messages)`, a `NotAllowed`, when `newer` isn't empty, and then saves nothing.

**Tables:** `run` loses `messages` and gets `chat TEXT CHECK (chat IN ('call', 'session'))`, so a run is about exactly one of work, question and chat. Its index `one-open-run-of-messages` becomes `one-call-at-a-time`. New: `chat_shown` (`run`, `message`), for a call the messages it covers; `chat_wake` (`message`, `employee`, `why` in `tag`, `always`, `model`, `call`, `dropped`); `chat_called` (`message` the key, `run`); `chat_handled` (`employee`, `message`, `run`); `chat_holds` (`employee`, `place`, together the key, `run`), whose rows go when the run ends: `one-session-in-a-thread`. Step 3's table `message` and its run stay usable until Task 10: they keep a column `messages` until then.

- [x] **Step 1:** Write `tests/chat/test_waking.py` with these tests: a tag wakes only the tagged, and the message waits for no call; nobody is woken by their own message, also with their own tag in it; a tag brings an employee into a thread of a foreign channel, and it follows that thread afterwards; followers of a ticket's conversation are only those who wrote or were tagged there and who works on it; a reaction wakes nobody and doesn't count; an employee who is gone from the team is never woken, and its old messages can still be read.
- [x] **Step 2:** Write `tests/chat/test_calls.py`:
  ```python
  @pytest.mark.rule("R5.1-3")
  def test_your_message_takes_the_collected_ones_along(chat):
      chat.a_call_ends()
      chat.says("coder", "#dev", "The cache is in")
      assert chat.call().not_before == chat.now + timedelta(minutes=1)
      chat.you("#general", "Is it slow?")
      call = chat.call()
      assert call.by_you and call.not_before is None and len(call.messages) == 2

  def test_200_messages_in_ten_minutes_are_at_most_ten_calls(chat):
      assert chat.play(messages=200, minutes=10, restart_after=100).calls <= 10
  ```
  More tests: no call when nothing waits; one call at a time, and a message of yours during it gets the next one at once; after the third failed try no call until something new is written or the swarm starts again; a clock that was put back an hour delays collected messages by at most a minute.
- [x] **Step 3:** Write `tests/chat/test_sessions.py`: a session gets all that is new in what the employee follows; two sessions of one employee in different threads are possible, in the same one the database refuses it; what comes during a session starts the next one; `hand_in` with newer messages raises `Newer` with them, and the second try is saved; a failed session handles nothing, waits 1 and then 5 minutes, and is given up after the third; an interrupted one is no try.
- [x] **Step 4:** Write the tests of the limit with `thread_messages: 3`: after three messages of employees neither a tag nor a call wakes anyone there; other threads go on; your message starts the count again and the waiting tag then wakes; a running session may still post (R5.4-2).
- [x] **Step 5:** Run `<pytest> tests/chat -q`. Expected: the new tests fail. Implement the tables and `chat/waking.py`. The minute between two calls for collected messages counts from the last started call in the database. When that start lies in the future, the minute counts from now.
- [x] **Step 6:** Run `<pytest> tests/chat tests/core tests/store -q`. Expected: all pass. Mark R3.2-1, R3.2-3, R3.5-2, R5.1-2, R5.1-3, R5.4-1 and R5.4-2, and commit.

### Task 7: The commands of the chat

Complexity: medium

**Files:**
- Create: `src/swarm_cafe/letters.py`
- Modify: `src/swarm_cafe/cli.py`, `home.py`, `runner/swarm.py` (takes the files in)
- Test: `tests/cli/test_chat.py`, `tests/cli/test_letters.py`

**Interfaces:**
- Consumes: `Chat.hand_in`, `chat/reading.py`, `chat/search.py`
- Produces: `letters.put(folder: Path, what: Mapping[str, Any], id: str) -> None` and `letters.read(folder: Path) -> list[Letter]` with the guarantees of `inbox.put` and `inbox.read`; `Home.chat: Path`; `saving.refusal(con: sqlite3.Connection | None, team: Team, given: Post | React) -> str | None`, which the commands and `Chat.hand_in` share

- [x] **Step 1:** Write `tests/cli/test_chat.py`, each through `cli.run`: every command of section 9 with the swarm stopped and while it runs; `write` says "The swarm takes it in now." or "The next start of the swarm takes it in."; two messages written one after the other arrive in that order; every refusal is said before a file is written; `read` marks as read, and `chat` then doesn't list it; `read "#12"` shows the ticket's conversation, and `write "#12"` comments on it; a text with quotes, line breaks and an emoji arrives unchanged; beside a message, `read` shows who was woken up; `chat` lists a thread at the limit until you write there.
- [x] **Step 2:** Write a test in `tests/cli/test_letters.py` that a file read twice, as after a crash between saving and removing, gives one message. When the swarm refuses a file because the channel is gone, it says so and removes the file.
- [x] **Step 3:** Run both. Expected: they fail. Implement. The help of `chat` says that the website replaces it, as that of `tickets` does.
- [x] **Step 4:** Run `<pytest> tests/cli -q`. Expected: all pass. Commit.

### Task 8: The wake-up calls

Complexity: high

**Files:**
- Create: `src/swarm_cafe/runner/wake.py`, `runner/texts/wake.md`, `runner/texts/wake_examples.toml`
- Modify: `runner/swarm.py`, `scheduler/plan.py`, `tests/support/scripted_agent.py`, `docs/architecture/scheduling.md` §4 and §6
- Test: `tests/runner/test_wake.py`, `tests/runner/test_wake_calls.py`, `tests/scheduler/test_order.py`

**Interfaces:**
- Consumes: `Chat.call`, `start_call`, `end_call`, `followers`; `ask_model`; `Settings.transitions`; `Chat.team`
- Produces:
  ```python
  # runner/wake.py
  @dataclass(frozen=True)
  class Asked: message: Message; before: tuple[Message, ...]; candidates: tuple[Member, ...]   # without the author
  def request(asked: Sequence[Asked]) -> str
  def answers(text: str, asked: Sequence[Asked]) -> dict[int, tuple[str, ...]] | None      # None: a failed try
  ```
  The model answers `{"42": ["dev-lead"], "43": []}` with tags. In a scripted swarm, `wakes: dev-lead, coder` in a message's text says who is chosen, and nobody without it.

- [x] **Step 1:** Write `wake_examples.toml` with the 12 examples of section 7 word for word, and a test that the request has all of them and that `docs/architecture/chat.md` §3 lists the same.
- [x] **Step 2:** Write `tests/runner/test_wake.py`: the request groups by thread, has at most 5 earlier messages for each, and indents all text of messages; `answers` takes a fenced block; it gives None when a message is missing, there twice or unknown, for a name that isn't a candidate, the author, and anything but lists of texts.
- [x] **Step 3:** Write `tests/runner/test_wake_calls.py` on a scripted swarm, counting the runs with `chat = 'call'`: none for a tag, one for an untagged message of yours, one for several collected ones. A wrong answer three times tells you, and a new message tries again. At a usage limit the call waits and no try is counted. A call that is running when the swarm is killed is asked again after the start.
- [x] **Step 4:** Implement. A call is a `Wait` with the key `wake`, `Group.MODEL` and the role of the swarm itself. A call without candidates for any of its messages isn't made: the messages count as called, with nobody chosen.
- [x] **Step 5:** Run `<pytest> tests/runner tests/scheduler -q`. Expected: all pass. Commit.

### Task 9: Sessions of employees

Complexity: high

**Files:**
- Create: `src/swarm_cafe/runner/roles/chat.py`, `runner/texts/chat.md`
- Modify: `runner/agent.py`, `runner/swarm.py`, `runner/commands.py`, `runner/request.py`, `runner/roles/__init__.py`, `runner/roles/shared.py`, `scheduler/plan.py`, `repo/worktrees.py`, `tests/support/scripted_agent.py`, `tests/support/swarms.py`, `docs/architecture/agents.md` §4 to §6
- Test: `tests/runner/roles/test_chat.py`, `tests/runner/test_sessions.py`, `tests/repo/test_worktrees.py`, `tests/scheduler/test_order.py`

**Interfaces:**
- Consumes: `Chat.sessions`, `start_session`, `newer`, `end_session`, `hand_in`
- Produces:
  ```python
  # runner/agent.py
  class ChatRun(Session)            # its key is `chat-<run>`, which begins the ID of all it hands in
  # runner/roles/chat.py
  class Chats:                      # a `Part` for ChatRun, for every role
      commands: message, thread, search, react, ticket, note
  class ChatCommands:               # the first four, which every other run gets too
  # scheduler/plan.py
  Wait.person: str | None = None    # only this employee can do it. A coder's session has `counts=False`
  Wait.counts: bool = True          # towards the maximum number of coders
  # repo/worktrees.py
  def small(self, name: str, commit: str, files_of: Path | None = None) -> Checkout   # a copy of the files of a working employee
  def drop_small(self, name: str) -> None
  ```
  `SwarmUnderTest` gets `you(where: str, text: str) -> None`, `said(where: str) -> list[tuple[str, str]]` with authors and texts, and `sessions(employee: str) -> list[int]`. In a scripted swarm, a block of `sh` in a message addressed to an employee is what its session does. Without one, it answers "Fine" when it has to.

**Commands:** `swarm message "#dev" "…"`, `swarm message 42 "…"`, `swarm message "#12" "…"`, with `--replaces 57`; `swarm thread 42`, `swarm thread "#12"`; `swarm search "…"`; `swarm react 42 👍`.

- [x] **Step 1:** Write `tests/runner/roles/test_chat.py`: each command with its reply and its misuse; `message` with newer messages answers with them and "Nothing is sent yet. This was written meanwhile:", and the same command again sends it; the four commands also work in the run of a task, a plan, a review and CI, and are no longer in `LATER`; what only another role can do is refused in a session.
- [x] **Step 2:** Write `tests/runner/test_sessions.py`: the request has the instructions of the role and of the chat, name and personality, the new messages by thread with their numbers, and the tickets they're on or refer to; a long thread is given with its first 5 and last 20 messages, and says how to read the rest; one that must answer and doesn't is reminded once, then it's a failed try, after the third you're told why (R5.5-4); one that a model woke may end silently; a run that broke off is followed by one that is told what was already posted, and nothing is posted twice.
- [x] **Step 3:** Write the scheduler's tests: a session that a message of yours started comes before everything, one between employees with the reviews; with `coders: 1` and a busy coder, a coder's session starts; it takes the named employee, and waits when just that provider can't be used.
- [x] **Step 4:** Write the tests of `small`: two sessions about one ticket have two folders; with `files_of` the copy has uncommitted and new files, but none that Git ignores, and the original doesn't change; what a session changes is gone afterwards (R5.3-1).
- [x] **Step 5:** Run them. Expected: they fail. Implement. Sessions run with `limits.answer`. At the start, `recover` ends open sessions as crashed.
- [x] **Step 6:** Run `<pytest> tests/runner tests/scheduler tests/repo -q`. Expected: all pass. Mark R3.3-2, R5.1-1, R5.1-4, R5.3-1, R5.3-2, R5.5-4 and R11.1-3, and commit.

### Task 10: Tickets have conversations, and `tell` goes

Complexity: high

**Files:**
- Modify: `src/swarm_cafe/chat/waking.py`, `chat/saving.py`, `core/handin.py`, `core/inputs.py`, `core/runs.py`, `store/schema.sql`, `runner/swarm.py`, `runner/roles/product_manager.py`, `runner/roles/chat.py`, `runner/request.py`, `runner/commands.py`, `runner/texts/*.md`, `cli.py`, `home.py`, `core/waiting.py` if a decision's text names `tell`
- Create: `core/told.py`
- Delete: `core/messages.py`, `inbox.py`, `tests/cli/test_tell.py`, `tests/core/test_messages.py` (its cases move to `tests/chat/test_settling.py`)
- Test: `tests/chat/test_settling.py`, `tests/chat/test_always_answers.py`, `tests/runner/test_from_a_wish.py`, `tests/runner/test_instructions.py`, and every test that uses `tell`

**Interfaces:**
- Consumes: Tasks 6 and 9
- Produces:
  ```python
  # core/handin.py
  def settle(con, event: int, ticket: int, text: str, id: str) -> Use | None    # what `_tell` did for a ticket
  # chat/waking.py
  def settled(con, message: int, questions: Collection[LlmQuestion]) -> bool     # nothing about it is still being decided, or it was given up
  # core/inputs.py
  WriteEpic.wished_in: int | None    # a message; the new epic is linked to its thread or ticket in the same transaction
  # chat/reading.py
  def linked_epics(con, place: Place) -> list[int]
  def instructions(con) -> list[str] # without those that were replaced
  ```
  Table `chat_epic` (`epic` the key, `message`). `Tell`, `Say`, `MessagesRun` and the command `say` go, and so do `run.messages` and the table `message`.

- [x] **Step 1:** Write `tests/chat/test_settling.py` from the cases of `tests/core/test_messages.py`: your message on a ticket counts as an agreement, an approval or an answer. On an epic with exactly one ticket below that asks you, it counts for that one; with two, for none, and the session is told both. In a linked thread it counts for the epic when exactly one linked epic waits for you, and with two for none. "Yes" and then "No, wait" are kept in order, and the answer about the first comes too late.
- [x] **Step 2:** Write `tests/chat/test_always_answers.py`: each line of the table in section 8, with two product managers the one with fewer runs, a tag instead of it, an employee's message without it, and that no call is made. When your message settled a question, a reply still comes, and its failure doesn't block the ticket again (R5.1-5).
- [x] **Step 3:** Write `tests/runner/test_from_a_wish.py` on a scripted swarm: a wish in `#product`, a question back and your answer in that thread, an epic that is linked there, a comment on a story that the product manager answers on that story with a new version, your yes on the epic, and the start. A second wish in the thread becomes a second linked epic. A session starts only after the ticket has moved, and its request says what your message changed. After three failed decisions it starts anyway and is told so.
- [x] **Step 4:** Write `tests/runner/test_instructions.py`: every kind of run in `runner/roles/__init__.py` and every session has the text of `#instructions` in its request; a wake-up call and a decision don't; a replaced one is left out; an employee can't write there (T3.4).
- [x] **Step 5:** Run them. Expected: they fail. Implement `settle` and the fixed answers. Give the product manager's `epic`, `order`, `cancel` and `agreed` to its chat session, where `agreed` still needs the epic's number.
- [x] **Step 6:** Remove `tell` with all it had. `SwarmUnderTest.tell` becomes `you("#product", …)` or `you("#<ticket>", …)`. Every text that says `swarmcafe tell` names the matching `swarmcafe chat write` now. Run `grep -rniE "swarmcafe tell|MessagesRun|swarm say|inbox" src tests docs/architecture docs/implementation`. Expected: nothing.
- [x] **Step 7:** `swarmcafe tickets <number>` ends with the ticket's conversation. Test it in `tests/cli/test_tickets.py`.
- [x] **Step 8:** Run `<pytest> tests -q -m "not tlc and not crash and not detours and not gaps and not docker and not e2e"`. Expected: all pass. Mark T3.4, R4.2-6, R4.7-1, R5.1-5, R5.2-1, R6.3-3 and R7.4-4 as far as these tests prove them, and commit.

### Task 11: Questions on tickets, a busy employee, and what you're told

Complexity: high

**Files:**
- Modify: `src/swarm_cafe/core/handin.py`, `core/told.py`, `store/schema.sql`, `runner/swarm.py`, `runner/agent.py`, `runner/roles/shared.py`, `runner/roles/chat.py`, `chat/saving.py`, `chat/waking.py`, `docs/implementation/workflow.md`, `runner/texts/transitions.toml` where it repeats `workflow.md`, `docs/architecture/chat.md` §5 and §6
- Test: `tests/core/test_passing_on.py`, `tests/chat/test_questions.py`, `tests/runner/test_busy.py`, `tests/runner/test_told.py`, `tests/store/test_constraints.py`

**Interfaces:**
- Consumes: `settle`, `ChatRun`, `Told`
- Produces: `chat.saving.add(con, event, author, place, text, *, tags: Mapping[str, bool] = {}, told: str | None = None)`, where a tag's value says whether it wakes; `Told.place: Place` and `Told.author: str`

- [x] **Step 1:** Write `tests/chat/test_questions.py`: `ask`, `answer` and `pass` each leave one message on the ticket in the same transaction, and `ask` and `pass` tag whom they name; that tag starts no session, and the question is answered once; a question to you is in `new_for_you`.
- [x] **Step 2:** Write in `tests/core/test_passing_on.py`: you're asked and write "@dev-lead decide that", the model says that `answered` doesn't apply, and the question is passed on to the dev lead, also when the dev lead had passed it to you. That tag's own wake-up is dropped. When the model says that it applies, it's an answer, and the dev lead also gets a session. "@coder what do you mean?" to the coder who asked passes nothing on, starts a session, and the ticket stays Blocked. An employee still can't give a question back.
- [x] **Step 3:** Change `_pass_on` and the trigger `passed_on_is_allowed`: they refuse a role that has passed the question on before only when `by_role` isn't `owner`. `workflow.md` then says "except to you, or by you". The model in TLA+ doesn't know who is asked, so it stays as it is. Passing on after the model's no happens in the transaction that saves its answer.
- [x] **Step 4:** Write `tests/runner/test_busy.py`: a coder is held in a task, you write on that task, and its second session answers meanwhile. That session's request has the end of the first one's record, and its files have what isn't committed yet. The held one gets your message with the reply to its next command, once, and the message still counts as handled only by the session.
- [x] **Step 5:** Write `tests/runner/test_told.py`: each line of the table in section 8 "What you're told" is one message in the right place from the right author, also after a restart; it says what happened, what it holds up and what you can do; it wakes nobody and doesn't count towards the limit; `serve` prints it too. A usage limit is told in `#general` while no model can be asked, with how much waits and until when.
- [x] **Step 6:** Run them. Expected: they fail. Implement. A told message has the ID `told-<key>`, which makes it come once.
- [x] **Step 7:** Run `<pytest> tests -q -m "not tlc and not crash and not detours and not gaps and not docker and not e2e"`. Expected: all pass. Mark R5.5-1 to R5.5-3, R7.4-5, R11.2-2 and T11.3, and commit.

### Task 12: The whole way, and every crash

Complexity: high

**Files:**
- Create: `tests/chat/test_crashes.py`, `tests/docker/test_chat.py`
- Modify: `tests/runner/test_whole_epic.py`, `tests/docker/test_whole_epic.py`, `tests/docker/test_crashes.py`, `docs/architecture/overview.md`, `connectors.md` §2 and §4, `website.md` §2, `testing.md` §2, `scheduling.md`, `data.md` §8, `docs/implementation/build-order.md`, `tasks/step-5-website.md`, `checks/untested.toml`

- [x] **Step 1:** Write `tests/chat/test_crashes.py` in the way of `tests/crash/`: a conversation with tags, collected messages, a call, two sessions, a correction and a reaction is killed after every commit and again during the recovery. It has to end with the same messages, each handled once by each employee, and with none posted twice.
- [x] **Step 2:** Extend `tests/runner/test_whole_epic.py` with the way of section 10, marked `crash`: from a wish in `#product` to a merged epic, a comment on a story, a question to you, one passed on, and an answer of a coder while all coders are busy. It's killed at every point that `Swarm.reached` names.
- [x] **Step 3:** Write `tests/docker/test_chat.py`, marked `docker`: a scripted employee in a real container reads a thread, answers and searches; after a kill the next start answers once.
- [x] **Step 4:** Run `<pytest> tests/chat/test_crashes.py tests/runner/test_whole_epic.py -q` without a choice of markers and `<pytest> tests/docker/test_chat.py -m docker -q`. Expected: all pass. Fix what they find where it's caused.
- [x] **Step 5:** Bring the pages up to date as the record's section "Decisions and the pages they change" says. `tasks/step-5-website.md` says that `tell` is gone and that the commands of `chat` go with the website.
- [x] **Step 6:** Run `grep -n 'step = "4"' checks/untested.toml`. Expected: only rules that Task 13 proves (R4.2-6, R5.1-4, R5.1-5, R5.2-1 to R5.2-3, R5.3-2 or R11.3-1, as far as a role decides them). Commit.

### Task 13: Real models

Complexity: high

**Files:**
- Create: `tests/e2e/test_wake_ups.py`, `tests/e2e/test_chat.py`
- Modify: `tests/e2e/test_roles.py`, `tests/e2e/test_a_small_epic.py`, `src/swarm_cafe/runner/texts/wake.md`, `runner/texts/chat.md`, `runner/texts/*.md`, `checks/untested.toml`

- [x] **Step 1:** Write `tests/e2e/test_wake_ups.py`, on `sonnet low`: at least one new message for each of the 12 examples, none of them with the words of the example, and two calls with three threads each. For instance, in the kind of 1: you in `#general`, "Signing up takes forever on my phone." wakes the product manager. In the kind of 8: the coder in `#dev`, "Renamed the module, everything is green." wakes nobody.
- [x] **Step 2:** Write `tests/e2e/test_chat.py`, on `sonnet medium`: each line of "Who always answers" gets an answer in the right place; an employee who was woken by the model for something that isn't its business stays silent; a wish in `#product` becomes a linked epic with stories, and the product manager says so in the thread; a change asked for on a story gives a new version and asks for a yes. A question about the implementation is asked of the dev lead and not of you.
- [x] **Step 3:** Move the product manager's test in `test_roles.py` and `test_a_small_epic.py` from `tell` to the chat. The small epic begins with a wish in `#product`, and its yes is written on the epic.
- [x] **Step 4:** Run `just e2e-tests -k "wake_ups or test_chat"`. When a model decides wrongly, correct the text it reads, never the expectation, and run only the failed ones again. Expected: all pass.
- [x] **Step 5:** Run `just e2e-tests -k small_epic`, last. Expected: it passes, and the epic is in `main`. After a failure, fix the cause and run it again.
- [x] **Step 6:** Take the rules that these tests name out of `checks/untested.toml`, run `<pytest> tests/checks/test_rules.py -q`, and commit.

### Task 14: Apply decision 22

Complexity: simple
Conducted by the main session.

**Files:** `docs/design/T01-running-a-swarm.md`, `docs/decision-log.md`

- [x] **Step 1:** Run `/apply-decision 22` in a fresh agent. Expected: R1.1-1 speaks of `swarmcafe login`, and says that it does the whole sign-in itself. Run `<pytest> tests/checks/test_rules.py -q` and `just links-check`. Expected: all pass.

### Task 15: `swarmcafe login`

Complexity: high

**Files:**
- Create: `src/swarm_cafe/providers/claude_login.py`
- Modify: `src/swarm_cafe/cli.py`, `providers/__init__.py`, `providers/claude.py`, `home.py`, `runner/swarm.py`, `checks/try_task.py`, the scripted provider in `tests/support`, `tasks/step-6-github.md`, `docs/architecture/data.md` §9, and every test and text that says `swarmcafe auth`
- Test: `tests/cli/test_login.py`, `tests/cli/test_commands.py`, `tests/providers/` where the tests of `claude.py` are

**Interfaces:**
- Consumes: the record's section "Added during the implementation"; `trial`, `Home.save_sign_in`
- Produces: `Provider.login(self, show: Callable[[str], None], ask: Callable[[str], str]) -> str`, which gives the token or raises `NoLogin(text)` with what's wrong and what is possible. `how_to_sign_in` goes, or only says how to go on after a refusal. `Cli.login(name)` replaces `Cli.auth(name)`.

- [x] **Step 1:** Write `tests/cli/test_login.py` with a stand-in program `claude` on the `PATH` that behaves like the real one in a pseudo-terminal: it draws with escape sequences and a spinner, shows the link inside such sequences, and prints a token. Cases: the browser opened, and the token is saved after the trial; the link is shown whole; a code typed in reaches the program; a token is found although escape sequences or a line break at the terminal's width are in it; the program fails, ends without a token, or isn't there, each a refusal that says what is possible and saves nothing; Ctrl-C and a time limit of 10 minutes leave no process behind; the token is in no output, no error and no argument of a process; without a terminal a token from standard input is saved; `swarmcafe auth` is unknown.
- [x] **Step 2:** Run it. Expected: it fails. Implement with the standard library (`pty`, `os`, `select`). The pseudo-terminal is wide enough that nothing wraps. The program gets no more of the environment than it needs, and never the swarm's.
- [x] **Step 3:** Replace `swarmcafe auth` everywhere. Run `grep -rn "swarmcafe auth\|setup-token" src tests checks docs/design docs/architecture docs/implementation tasks`. Expected: only where `login` runs `setup-token`, and the page that describes it.
- [x] **Step 4:** Run `<pytest> tests/cli tests/providers tests/runner/test_swarm.py tests/runner/test_told.py tests/checks -q`, in parts side by side. Expected: all pass. Mark R1.1-1 and commit. Never run the real `claude setup-token` to its end, and never touch the machine's own sign-in.
