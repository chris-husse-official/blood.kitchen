-- The database of swarm.cafe: docs/architecture/data.md, sections 1 to 6 and 8, and what still has to be sent.
--
-- A constraint named LikeThis protects the assumption of that name in docs/implementation/workflow.md. One named like-this
-- protects the history and the way it's written.
--
-- One step is one transaction: a new event, a line in `move` and then the change of each ticket that moves, and the row
-- in `step` at the very end. Writing that row checks the whole epic.

-- ---- what everything else points to --------------------------------------------------------------------------------

-- One growing number for everything that is saved, so that results and steps have one order.
CREATE TABLE event (
  id INTEGER PRIMARY KEY,
  at TEXT NOT NULL,
  input TEXT UNIQUE -- the id its caller gave it, so the same input is recognised when it comes twice
) STRICT;

-- The moves that exist, filled from the machines in the code at every start. A new ticket comes from ''.
CREATE TABLE defined_move (
  level TEXT NOT NULL,
  from_state TEXT NOT NULL,
  name TEXT NOT NULL,
  to_state TEXT NOT NULL,
  PRIMARY KEY (level, from_state, name, to_state)
) STRICT, WITHOUT ROWID;

-- ---- tickets --------------------------------------------------------------------------------------------------------

CREATE TABLE ticket (
  id INTEGER PRIMARY KEY,
  level TEXT NOT NULL CHECK (level IN ('epic', 'story', 'task')),
  parent INTEGER REFERENCES ticket (id),
  epic INTEGER NOT NULL REFERENCES ticket (id), -- an epic's own id
  state TEXT NOT NULL,
  came_from TEXT, -- the state it was blocked in
  counts_as TEXT NOT NULL GENERATED ALWAYS AS (coalesce(came_from, state)) VIRTUAL, -- a blocked ticket is still there
  question INTEGER REFERENCES result (id), -- the one a blocked ticket waits for
  visit INTEGER NOT NULL REFERENCES step (id) DEFERRABLE INITIALLY DEFERRED, -- the step that started it
  step INTEGER NOT NULL REFERENCES step (id) DEFERRABLE INITIALLY DEFERRED, -- the last one that moved it
  waits_for TEXT,
  waits_since INTEGER REFERENCES event (id) DEFERRABLE INITIALLY DEFERRED,
  -- only an epic
  priority INTEGER, -- its place in the order
  source TEXT, -- the ticket of another system it comes from, such as SHOP-412
  from_improvement INTEGER NOT NULL DEFAULT 0 CHECK (from_improvement IN (0, 1)),
  approval TEXT NOT NULL DEFAULT 'none' CHECK (approval IN ('none', 'owner', 'merge_request')), -- before its merge
  turn INTEGER NOT NULL DEFAULT 0 CHECK (turn IN (0, 1)), -- in CI and Release
  -- only a task
  requires_ci INTEGER NOT NULL DEFAULT 0 CHECK (requires_ci IN (0, 1)),

  CHECK (
    CASE level
      WHEN 'epic' THEN state IN ('backlog', 'ready', 'in_progress', 'product_review', 'code_review', 'qa_review', 'ci',
        'release', 'blocked', 'done', 'cancelled')
      WHEN 'story' THEN state IN ('backlog', 'ready', 'in_progress', 'product_review', 'blocked', 'done', 'cancelled')
      ELSE state IN ('ready', 'in_progress', 'code_review', 'qa_review', 'ci', 'release', 'blocked', 'done', 'cancelled')
    END
  ),
  CHECK (came_from IS NULL OR came_from NOT IN ('blocked', 'done', 'cancelled')),
  CHECK ((level = 'epic') = (parent IS NULL) AND (level = 'epic') = (epic = id)),
  CHECK ((level = 'epic') = (priority IS NOT NULL)),
  CHECK (level = 'epic' OR source IS NULL AND from_improvement = 0 AND approval = 'none' AND turn = 0),
  CHECK (level = 'task' OR requires_ci = 0),
  CHECK ((waits_for IS NULL) = (waits_since IS NULL)),
  CHECK (question IS NULL OR state = 'blocked'),
  CONSTRAINT BlockedKnowsTheWayBack CHECK ((state = 'blocked') = (came_from IS NOT NULL)),
  CONSTRAINT OneEpicAtATime CHECK (
    turn = 0 OR state IN ('ci', 'release') -- one in Release without its turn waits there, see `step_is_checked`
  )
) STRICT;

CREATE INDEX ticket_epic ON ticket (epic, level);
CREATE INDEX ticket_parent ON ticket (parent);
CREATE UNIQUE INDEX OneTaskPerWorktree ON ticket (epic)
  WHERE level = 'task' AND state IN ('in_progress', 'code_review', 'qa_review', 'ci', 'release');
CREATE UNIQUE INDEX OneEpicAtATime ON ticket (turn) WHERE turn = 1;

-- ---- versions of what a ticket says ---------------------------------------------------------------------------------

CREATE TABLE version (
  ticket INTEGER NOT NULL REFERENCES ticket (id),
  number INTEGER NOT NULL,
  event INTEGER NOT NULL REFERENCES event (id),
  title TEXT NOT NULL,
  text TEXT NOT NULL, -- of a task: its plan
  PRIMARY KEY (ticket, number)
) STRICT, WITHOUT ROWID;

-- The rules of a story. A rule keeps its number from version to version.
CREATE TABLE rule (
  story INTEGER NOT NULL,
  version INTEGER NOT NULL,
  number INTEGER NOT NULL,
  text TEXT NOT NULL,
  PRIMARY KEY (story, version, number),
  FOREIGN KEY (story, version) REFERENCES version (ticket, number)
) STRICT, WITHOUT ROWID;

-- What belongs to a version of a task's plan: the tasks it builds on, the rules it covers, the findings it fixes.
CREATE TABLE builds_on (
  task INTEGER NOT NULL,
  version INTEGER NOT NULL,
  other INTEGER NOT NULL REFERENCES ticket (id),
  PRIMARY KEY (task, version, other),
  FOREIGN KEY (task, version) REFERENCES version (ticket, number)
) STRICT, WITHOUT ROWID;

CREATE TABLE covers (
  task INTEGER NOT NULL,
  version INTEGER NOT NULL,
  rule INTEGER NOT NULL,
  PRIMARY KEY (task, version, rule),
  FOREIGN KEY (task, version) REFERENCES version (ticket, number)
) STRICT, WITHOUT ROWID;

CREATE TABLE fixes (
  task INTEGER NOT NULL,
  version INTEGER NOT NULL,
  finding INTEGER NOT NULL REFERENCES finding (id),
  PRIMARY KEY (task, version, finding),
  FOREIGN KEY (task, version) REFERENCES version (ticket, number)
) STRICT, WITHOUT ROWID;

CREATE INDEX fixes_finding ON fixes (finding);

-- Where a task works, and what is done in it. One without a row works in the project's first repository.
CREATE TABLE task_place (
  task INTEGER NOT NULL,
  version INTEGER NOT NULL,
  repository TEXT, -- NULL: it only waits
  kind TEXT NOT NULL CHECK (kind IN (
    'work',
    -- the others belong to the epic, and are only done while it's released
    'merge',  -- its repository is merged into `main`
    'wait',   -- something has to happen outside of the swarm
    'change'  -- something that couldn't be built before the merges it builds on
  )),
  command TEXT, -- succeeds once a wait is over; NULL: you say it
  PRIMARY KEY (task, version),
  FOREIGN KEY (task, version) REFERENCES version (ticket, number),
  CONSTRAINT TaskWorksInOneRepository CHECK ((kind = 'wait') = (repository IS NULL)),
  CHECK (command IS NULL OR kind = 'wait')
) STRICT, WITHOUT ROWID;

-- Your yes to one version of an epic or a story.
CREATE TABLE agreement (
  ticket INTEGER NOT NULL,
  version INTEGER NOT NULL,
  event INTEGER NOT NULL REFERENCES event (id),
  PRIMARY KEY (ticket, version),
  FOREIGN KEY (ticket, version) REFERENCES version (ticket, number)
) STRICT, WITHOUT ROWID;

-- ---- results --------------------------------------------------------------------------------------------------------

-- What work left behind, and what somebody said. It belongs to a visit of its ticket.
CREATE TABLE result (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  ticket INTEGER NOT NULL REFERENCES ticket (id),
  visit INTEGER NOT NULL REFERENCES step (id) DEFERRABLE INITIALLY DEFERRED,
  version INTEGER, -- the version of the ticket it was made for
  kind TEXT NOT NULL CHECK (kind IN (
    'commit', 'check', 'ci', 'review', 'question', 'reply', 'approval', 'merge', 'cancel',
    'agreement',    -- what you said about an epic and its stories
    'failure',      -- work that ended without anything to hand in
    'room',         -- the swarm says there is room for the epic
    'main_checked', -- the product manager compared the epic with main
    'main_in',      -- main was brought into the epic's branch
    'waited'        -- what a task waited for has happened
  )),
  role TEXT, -- who it comes from
  employee TEXT,
  ok INTEGER CHECK (ok IN (0, 1)), -- passed, approved, merged, or without a problem
  sha TEXT, -- the commit it's about, or that was made
  tree TEXT, -- the content that check ran on: Git's id of the whole tree
  merged TEXT, -- the commit that a task became on the epic's branch
  branch TEXT,
  base TEXT, -- the version of main: what CI ran on, what was brought in, or what the epic was merged into
  tested TEXT CHECK (tested IN ('machine', 'project')), -- where CI ran the whole suite: here, or only in the project's own
  text TEXT,
  output TEXT,
  seconds REAL,
  changed_tests TEXT CHECK (json_type(changed_tests) = 'array'), -- the existing tests that were changed or removed
  small_fixes TEXT CHECK (json_type(small_fixes) = 'array'), -- what the CI agent fixed itself
  asked TEXT, -- the role a question is for
  question INTEGER REFERENCES result (id), -- the one a reply answers
  place TEXT CHECK (place IN ('chat', 'merge_request')), -- where an approval was given
  late INTEGER NOT NULL DEFAULT 0 CHECK (late IN (0, 1)), -- its work had ended already, so it's only kept
  other_main INTEGER NOT NULL DEFAULT 0 CHECK (other_main IN (0, 1)), -- main had moved in the moment of the merge

  FOREIGN KEY (ticket, version) REFERENCES version (ticket, number),
  CHECK (ok IS NOT NULL OR kind NOT IN ('check', 'ci', 'review', 'approval', 'merge', 'main_checked', 'main_in')),
  CHECK (sha IS NOT NULL OR kind = 'check' AND ok = 0 AND tree IS NOT NULL -- a hand-in that check refused
    OR kind NOT IN ('commit', 'check', 'ci', 'review', 'approval')
      AND (kind NOT IN ('merge', 'main_in') OR ok = 0)),
  CHECK (text IS NOT NULL OR kind NOT IN ('question', 'reply', 'agreement', 'failure')),
  CHECK (kind <> 'commit' OR branch IS NOT NULL),
  CHECK (kind <> 'review' OR role IS NOT NULL AND changed_tests IS NOT NULL), -- whether the list is complete, only a test knows
  CHECK (other_main = 0 OR kind = 'merge' AND ok = 1),
  CHECK ((kind = 'question') = (asked IS NOT NULL)),
  CHECK ((kind = 'reply') = (question IS NOT NULL))
) STRICT;

CREATE INDEX result_ticket ON result (ticket, visit);

-- The tests a commit names for the rules of its story.
CREATE TABLE rule_test (
  result INTEGER NOT NULL REFERENCES result (id),
  story INTEGER NOT NULL REFERENCES ticket (id),
  rule INTEGER NOT NULL,
  test TEXT NOT NULL,
  PRIMARY KEY (story, rule, result, test)
) STRICT, WITHOUT ROWID;

CREATE TABLE finding (
  id INTEGER PRIMARY KEY,
  event INTEGER NOT NULL REFERENCES event (id), -- the result it's part of, or the step that made it one
  ticket INTEGER NOT NULL REFERENCES ticket (id),
  what TEXT NOT NULL CHECK (what <> ''),
  place TEXT NOT NULL CHECK (place <> ''),
  fix TEXT NOT NULL CHECK (fix <> ''),
  needs_plan INTEGER NOT NULL DEFAULT 0 CHECK (needs_plan IN (0, 1)), -- a coder can't fix it within the plan
  -- the files that don't fit with main, and those of them that only the product manager may change
  conflicts TEXT NOT NULL DEFAULT '[]' CHECK (json_type(conflicts) = 'array'),
  protected TEXT NOT NULL DEFAULT '[]' CHECK (json_type(protected) = 'array'),
  solution TEXT, -- the commit in which the product manager solved the protected ones
  repository TEXT, -- what it's about; NULL: nobody said it
  -- by you, with the review of a visit that ended in a clash, by a task that was done already, or by the solution alone
  settled TEXT CHECK (settled IN ('accepted', 'dropped', 'covered', 'solved')),
  settled_by INTEGER REFERENCES event (id),
  covered_by INTEGER REFERENCES ticket (id), -- that task
  CHECK ((settled IS NULL) = (settled_by IS NULL)),
  CHECK ((settled IS 'covered') = (covered_by IS NOT NULL)),
  CHECK (solution IS NULL OR protected <> '[]'),
  CHECK (settled IS NOT 'solved' OR solution IS NOT NULL)
) STRICT;

CREATE INDEX finding_event ON finding (event);
CREATE INDEX finding_ticket ON finding (ticket);

-- The approvals of a ticket that still count. They are removed when they no longer do.
CREATE TABLE passed (
  ticket INTEGER NOT NULL REFERENCES ticket (id),
  who TEXT NOT NULL CHECK (who IN ('product_manager', 'dev_lead', 'qa_lead', 'ci', 'approval')),
  result INTEGER NOT NULL REFERENCES result (id),
  PRIMARY KEY (ticket, who)
) STRICT, WITHOUT ROWID;

-- A change somebody asks for on the merge request, in a comment or in a review that requests changes. It belongs to the
-- epic, not to a visit.
CREATE TABLE change_request (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  epic INTEGER NOT NULL REFERENCES ticket (id),
  kind TEXT NOT NULL DEFAULT 'comment' CHECK (kind IN ('comment', 'review')),
  author TEXT NOT NULL,
  text TEXT NOT NULL, -- of a review: empty when it doesn't say what should change
  -- a model says that a comment asks for no change, and its author withdraws a review. You decline what isn't small, or
  -- it becomes part of the stories
  state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'no_change', 'withdrawn', 'finding', 'declined', 'stories')),
  finding INTEGER REFERENCES finding (id),
  news INTEGER, -- the number that the connector gave it, for an answer to it
  asks INTEGER CHECK (asks IN (0, 1)), -- whether a comment asks something; NULL: no model has said it yet
  repository TEXT, -- the one whose merge request it's on; NULL: the epic has only one
  size TEXT CHECK (size IN ('small', 'unclear', 'large')), -- how much it changes; NULL: nobody has sorted it yet
  question INTEGER REFERENCES result (id), -- the last one that asked you about it; NULL: you haven't been asked
  answered INTEGER REFERENCES event (id), -- since when you've decided on it; NULL: you haven't
  CHECK ((state = 'finding') = (finding IS NOT NULL)),
  CHECK (state <> 'no_change' OR kind = 'comment'),
  CHECK (state <> 'withdrawn' OR kind = 'review'),
  CHECK (asks IS NULL OR kind = 'comment'),
  CHECK (question IS NULL OR size IS NOT NULL AND size <> 'small'),
  CHECK (state NOT IN ('declined', 'stories') OR answered IS NOT NULL)
) STRICT;

-- What somebody else did to the branch or the merge request of an epic, or of a task that is there as a draft.
CREATE TABLE interference (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  ticket INTEGER NOT NULL REFERENCES ticket (id),
  what TEXT NOT NULL CHECK (what IN ('commits', 'closed', 'branch_deleted', 'merged')),
  who TEXT NOT NULL,
  sha TEXT, -- what the branch is after the commits, or what was merged
  commits TEXT NOT NULL CHECK (json_type(commits) = 'array'), -- their titles
  question INTEGER REFERENCES result (id), -- the last one that asked you about it; NULL: you haven't been asked yet
  repository TEXT, -- NULL: the epic has only one
  CHECK (what <> 'commits' OR sha IS NOT NULL)
) STRICT;

CREATE INDEX interference_ticket ON interference (ticket);

-- An epic whose merge request somebody else merged.
CREATE TABLE merged_by_hand (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  epic INTEGER NOT NULL UNIQUE REFERENCES ticket (id),
  who TEXT NOT NULL,
  sha TEXT NOT NULL, -- what it became in main
  passed_ci INTEGER NOT NULL CHECK (passed_ci IN (0, 1))
) STRICT;

-- A repository of an epic that is in `main`. When the epic changes it again after that, it has to be merged again.
CREATE TABLE repository_merged (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  epic INTEGER NOT NULL REFERENCES ticket (id),
  repository TEXT NOT NULL, -- empty: the only one of a project whose repositories have no names yet
  sha TEXT NOT NULL, -- what it became in `main`
  by_hand INTEGER NOT NULL CHECK (by_hand IN (0, 1)), -- by somebody else
  other_main INTEGER NOT NULL DEFAULT 0 CHECK (other_main IN (0, 1)) -- main had moved in the moment of the merge
) STRICT;

CREATE INDEX repository_merged_epic ON repository_merged (epic);

-- An epic that is Ready without your yes to its text: it fixes the tests that failed at an import, or adopts a repository.
CREATE TABLE approved_by_import (
  epic INTEGER PRIMARY KEY REFERENCES ticket (id),
  event INTEGER NOT NULL REFERENCES event (id),
  holds_up INTEGER NOT NULL CHECK (holds_up IN (0, 1)) -- no other epic starts before it's merged or cancelled
) STRICT;

-- What the swarm knows about a commit that it made, since the commit itself only says what changed.
CREATE TABLE commit_fact (
  repository TEXT NOT NULL,
  sha TEXT NOT NULL,
  ticket INTEGER NOT NULL REFERENCES ticket (id),
  work INTEGER REFERENCES work (id),
  employee TEXT,
  unfinished INTEGER NOT NULL DEFAULT 0 CHECK (unfinished IN (0, 1)), -- saved when its work was stopped
  fix TEXT CHECK (fix <> ''), -- what CI fixed with it
  PRIMARY KEY (repository, sha)
) STRICT, WITHOUT ROWID;

CREATE INDEX commit_fact_ticket ON commit_fact (ticket);

-- An epic that needs approvals on its merge request, although the project asks for none there. From then on, only those count.
CREATE TABLE approval_needed (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  epic INTEGER NOT NULL REFERENCES ticket (id),
  instead_of TEXT NOT NULL CHECK (instead_of IN ('none', 'owner')) -- what `ticket.approval` was before
) STRICT;

CREATE INDEX approval_needed_epic ON approval_needed (epic);

-- Protected files that the product manager changed on an epic's branch, outside of a task.
CREATE TABLE protected_change (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  ticket INTEGER NOT NULL REFERENCES ticket (id),
  work INTEGER NOT NULL REFERENCES work (id),
  sha TEXT NOT NULL,
  files TEXT NOT NULL CHECK (json_type(files) = 'array' AND files <> '[]'),
  check_failed TEXT -- what check said about it; NULL: it passed
) STRICT;

CREATE INDEX protected_change_ticket ON protected_change (ticket);

-- A question that somebody else has to answer. The last one has it.
CREATE TABLE passed_on (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  question INTEGER NOT NULL REFERENCES result (id),
  by_role TEXT NOT NULL,
  to_role TEXT NOT NULL,
  text TEXT NOT NULL CHECK (text <> ''), -- why
  CHECK (by_role <> to_role)
) STRICT;

CREATE INDEX passed_on_question ON passed_on (question);

-- What somebody found out about a ticket. It moves nothing.
CREATE TABLE note (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  ticket INTEGER NOT NULL REFERENCES ticket (id),
  role TEXT NOT NULL,
  employee TEXT,
  text TEXT NOT NULL CHECK (text <> '')
) STRICT;

CREATE INDEX note_ticket ON note (ticket);

-- The files with uncommitted changes in the project's folder, each time they are others. Before the first one: none.
CREATE TABLE project_folder (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  files TEXT NOT NULL CHECK (json_type(files) = 'array'),
  error TEXT CHECK (error <> '') -- what else is in the way there, such as an unfinished merge, or why nobody can look
) STRICT;

-- The versions of main we know of. The last one is the latest.
CREATE TABLE main_version (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  sha TEXT NOT NULL
) STRICT;

-- Who works on a ticket. It's over when the work was handed in, failed or was stopped.
CREATE TABLE work (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  ticket INTEGER NOT NULL REFERENCES ticket (id),
  visit INTEGER NOT NULL REFERENCES step (id) DEFERRABLE INITIALLY DEFERRED,
  role TEXT NOT NULL,
  employee TEXT NOT NULL,
  ended INTEGER REFERENCES event (id)
) STRICT;

CREATE UNIQUE INDEX OneAgentAtATime ON work (ticket) WHERE ended IS NULL;

-- ---- runs -----------------------------------------------------------------------------------------------------------

-- An agent that was started for a piece of work or for the chat, or a model that was asked to decide
-- something. In the chat, a call asks a model who has to wake up, and a session is an employee that was woken up.
-- What happened in it is in its file.
CREATE TABLE run (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  work INTEGER REFERENCES work (id),
  question INTEGER REFERENCES llm_question (id),
  chat TEXT CHECK (chat IN ('call', 'session')),
  ticket INTEGER REFERENCES ticket (id), -- NULL: the chat can be about several, or about none
  employee TEXT NOT NULL,
  role TEXT NOT NULL,
  provider TEXT NOT NULL,
  model TEXT NOT NULL,
  effort TEXT, -- NULL: the provider's own default
  file TEXT NOT NULL,
  started TEXT NOT NULL,
  ended TEXT,
  how TEXT CHECK (how IN ('handed_in', 'asked', 'failed', 'interrupted')),
  why TEXT, -- it failed or was interrupted, when no result of a ticket says it
  cost REAL,
  CHECK ((ended IS NULL) = (how IS NULL)),
  CHECK (ended IS NOT NULL OR why IS NULL),
  CHECK ((work IS NOT NULL) + (question IS NOT NULL) + (chat IS NOT NULL) = 1),
  CHECK ((chat IS NULL) = (ticket IS NOT NULL))
) STRICT;

-- A run that was stopped in the middle, and whose session can go on with the same account.
CREATE TABLE halted (
  run INTEGER PRIMARY KEY REFERENCES run (id),
  account TEXT NOT NULL,
  folder TEXT NOT NULL, -- of the session's files
  ended INTEGER REFERENCES event (id) -- when it went on or was given up; NULL: it's still stopped
) STRICT;

CREATE UNIQUE INDEX "one-open-run" ON run (work) WHERE ended IS NULL;
CREATE UNIQUE INDEX "one-open-run-of-a-question" ON run (question) WHERE ended IS NULL;
CREATE UNIQUE INDEX "one-call-at-a-time" ON run (chat) WHERE chat = 'call' AND ended IS NULL;

-- A gate that ran, such as check. A pass counts for the same content everywhere.
CREATE TABLE gate_run (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  ticket INTEGER NOT NULL REFERENCES ticket (id),
  run INTEGER REFERENCES run (id), -- the one that asked for it
  gate TEXT NOT NULL,
  command TEXT NOT NULL,
  tree TEXT NOT NULL,
  ok INTEGER NOT NULL CHECK (ok IN (0, 1)),
  waited REAL NOT NULL, -- seconds until it had a slot
  seconds REAL NOT NULL, -- without the waiting
  file TEXT NOT NULL
) STRICT;

CREATE INDEX gate_run_tree ON gate_run (tree);

-- A ticket whose last try failed, and when the next one may start.
CREATE TABLE pause (
  ticket INTEGER PRIMARY KEY REFERENCES ticket (id),
  until TEXT NOT NULL
) STRICT;

-- Only from older versions: a provider that couldn't be used then. All projects share that now, in `shared.sql`.
CREATE TABLE provider_wait (
  provider TEXT PRIMARY KEY,
  reason TEXT NOT NULL CHECK (reason IN ('usage_limit', 'sign_in')),
  until TEXT, -- NULL: until somebody signs in again
  CHECK ((reason = 'sign_in') = (until IS NULL))
) STRICT, WITHOUT ROWID;

-- Only from older versions: when the last problem of a provider began.
CREATE TABLE provider_trouble (
  provider TEXT PRIMARY KEY,
  began INTEGER NOT NULL REFERENCES event (id) -- the end of the first run that had it
) STRICT, WITHOUT ROWID;

-- ---- what models decide ---------------------------------------------------------------------------------------------

-- All LLM transitions that are possible at one moment are one question. It can also be whether a comment on the merge
-- request asks something, together with them or alone.
CREATE TABLE llm_question (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  ticket INTEGER NOT NULL REFERENCES ticket (id),
  visit INTEGER NOT NULL REFERENCES step (id),
  about INTEGER NOT NULL REFERENCES event (id), -- the newest thing it's about; the answer is too late once there is a newer one
  transitions TEXT NOT NULL CHECK (json_type(transitions) = 'array'),
  given TEXT NOT NULL CHECK (json_valid(given)), -- what the model gets to read
  comment INTEGER REFERENCES change_request (id) -- does this one ask something? Of a review: how much does it change?
) STRICT;

CREATE INDEX llm_question_ticket ON llm_question (ticket, visit);
CREATE INDEX llm_question_comment ON llm_question (comment);

CREATE TABLE llm_answer (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  question INTEGER NOT NULL UNIQUE REFERENCES llm_question (id),
  answers TEXT NOT NULL CHECK (json_type(answers) = 'object') -- yes or no for each transition
) STRICT;

-- ---- the chat -------------------------------------------------------------------------------------------------------

-- It's in a thread of a channel, whose number is that of its first message, or a comment on a ticket.
CREATE TABLE chat_message (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  channel TEXT,
  thread INTEGER REFERENCES chat_message (id),
  ticket INTEGER REFERENCES ticket (id),
  author TEXT NOT NULL, -- 'human', the name of an employee, or `<login> on GitHub`
  text TEXT NOT NULL CHECK (text <> ''),
  replaces INTEGER REFERENCES chat_message (id),
  used_as TEXT CHECK (used_as IN ('agreement', 'approval', 'answer')), -- the result with the same id says for which ticket
  told TEXT, -- the key of what you're told with it, once
  run INTEGER REFERENCES run (id), -- the one that wrote it
  news INTEGER, -- the number that a connector gave it, when it was asked on the merge request of this ticket
  CONSTRAINT "a-message-has-one-place" CHECK (
    (channel IS NULL) = (thread IS NULL) AND (channel IS NULL) <> (ticket IS NULL)
  ),
  CHECK (news IS NULL OR ticket IS NOT NULL)
) STRICT;

CREATE INDEX chat_message_thread ON chat_message (thread);
CREATE INDEX chat_message_channel ON chat_message (channel);
CREATE INDEX chat_message_ticket ON chat_message (ticket);
CREATE INDEX chat_message_replaces ON chat_message (replaces);
CREATE INDEX chat_message_author ON chat_message (author);
CREATE INDEX chat_message_used ON chat_message (ticket) WHERE used_as IS NOT NULL;

-- Where an epic comes from: the thread of this message, or the ticket it's on. In that thread your yes
-- counts for the epic too. What you say on that ticket is only about the ticket itself.
CREATE TABLE chat_epic (
  epic INTEGER PRIMARY KEY REFERENCES ticket (id),
  message INTEGER NOT NULL REFERENCES chat_message (id)
) STRICT;

CREATE INDEX chat_epic_message ON chat_epic (message);

CREATE TABLE chat_tag (
  message INTEGER NOT NULL REFERENCES chat_message (id),
  employee TEXT NOT NULL, -- or 'human'
  wakes INTEGER NOT NULL CHECK (wakes IN (0, 1)),
  PRIMARY KEY (message, employee)
) STRICT, WITHOUT ROWID;

CREATE INDEX chat_tag_employee ON chat_tag (employee);

-- Who has to wake up for a message. It's over once that employee has handled the message.
CREATE TABLE chat_wake (
  message INTEGER NOT NULL REFERENCES chat_message (id),
  employee TEXT NOT NULL,
  why TEXT NOT NULL CHECK (why IN ('tag', 'always', 'model')), -- 'always': somebody always answers there
  call INTEGER REFERENCES run (id), -- the one that chose it
  dropped INTEGER REFERENCES event (id), -- what made it needless
  PRIMARY KEY (employee, message),
  CHECK ((why = 'model') = (call IS NOT NULL))
) STRICT, WITHOUT ROWID;

CREATE INDEX chat_wake_message ON chat_wake (message);

-- What a call is about, or what a session got to read.
CREATE TABLE chat_shown (
  run INTEGER NOT NULL REFERENCES run (id),
  message INTEGER NOT NULL REFERENCES chat_message (id),
  PRIMARY KEY (run, message)
) STRICT, WITHOUT ROWID;

CREATE INDEX chat_shown_message ON chat_shown (message);

-- The messages for which it's settled who has to wake up without a tag, and in which call a model said so. No model is
-- asked when nobody could wake up, or when it's a question or an answer that a ticket's own work goes on with.
CREATE TABLE chat_called (
  message INTEGER PRIMARY KEY REFERENCES chat_message (id),
  run INTEGER REFERENCES run (id) -- NULL: no model was asked
) STRICT;

-- What an employee has gone through, and in which session. Everything else that it follows is new for it.
CREATE TABLE chat_handled (
  employee TEXT NOT NULL,
  message INTEGER NOT NULL REFERENCES chat_message (id),
  run INTEGER NOT NULL REFERENCES run (id),
  PRIMARY KEY (employee, message)
) STRICT, WITHOUT ROWID;

-- The threads and tickets of the open sessions.
CREATE TABLE chat_holds (
  employee TEXT NOT NULL,
  place INTEGER NOT NULL, -- the number of a thread, or that of a ticket below zero
  run INTEGER NOT NULL REFERENCES run (id)
) STRICT;

CREATE UNIQUE INDEX "one-session-in-a-thread" ON chat_holds (employee, place);

CREATE TABLE chat_reaction (
  message INTEGER NOT NULL REFERENCES chat_message (id),
  author TEXT NOT NULL,
  emoji TEXT NOT NULL CHECK (emoji <> ''),
  PRIMARY KEY (message, author, emoji)
) STRICT, WITHOUT ROWID;

-- Up to where you have read a thread or the comments on a ticket.
CREATE TABLE chat_seen (
  thread INTEGER UNIQUE REFERENCES chat_message (id),
  ticket INTEGER UNIQUE REFERENCES ticket (id),
  until INTEGER NOT NULL REFERENCES chat_message (id),
  CHECK ((thread IS NULL) <> (ticket IS NULL))
) STRICT;

-- The words of each message, by its number, and of the latest version of each ticket, by its number below zero.
CREATE VIRTUAL TABLE chat_search USING fts5 (title, text, tokenize = 'unicode61 remove_diacritics 2');

-- ---- history --------------------------------------------------------------------------------------------------------

CREATE TABLE step (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  epic INTEGER NOT NULL REFERENCES ticket (id),
  ticket INTEGER NOT NULL REFERENCES ticket (id), -- the one whose transition was taken
  name TEXT NOT NULL,
  asked TEXT NOT NULL CHECK (json_type(asked) = 'object') -- every transition that was asked, its answer and why
) STRICT;

-- A line for each ticket that a step moved.
CREATE TABLE move (
  step INTEGER NOT NULL REFERENCES step (id) DEFERRABLE INITIALLY DEFERRED,
  ticket INTEGER NOT NULL REFERENCES ticket (id) DEFERRABLE INITIALLY DEFERRED,
  name TEXT NOT NULL,
  from_state TEXT NOT NULL, -- '' for a new ticket
  to_state TEXT NOT NULL,
  PRIMARY KEY (ticket, step, from_state)
) STRICT, WITHOUT ROWID;

CREATE INDEX move_step ON move (step);

-- When an epic got its turn in CI and Release. It gives it up with the step that leads out of them, or in Release.
CREATE TABLE turn (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  epic INTEGER NOT NULL REFERENCES ticket (id),
  gives_up INTEGER NOT NULL DEFAULT 0 CHECK (gives_up IN (0, 1)) -- it waits in Release, and lets others go first
) STRICT;

-- Epics that swapped their places in the order, as they came before and after it.
CREATE TABLE reorder (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  role TEXT NOT NULL, -- who changed it
  old_order TEXT NOT NULL CHECK (json_type(old_order) = 'array'),
  new_order TEXT NOT NULL CHECK (json_type(new_order) = 'array')
) STRICT;

-- A step the database refused: a bug in the core, with everything that led to it.
CREATE TABLE refusal (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  ticket INTEGER NOT NULL REFERENCES ticket (id),
  assumption TEXT NOT NULL,
  transition TEXT NOT NULL,
  facts TEXT NOT NULL CHECK (json_valid(facts))
) STRICT;

-- What still has to be sent, saved together with the change it comes from.
CREATE TABLE outbox (
  id TEXT PRIMARY KEY,
  event INTEGER NOT NULL REFERENCES event (id),
  kind TEXT NOT NULL,
  payload TEXT NOT NULL CHECK (json_valid(payload)),
  sent_at TEXT,
  given_up INTEGER REFERENCES event (id), -- the step after which it isn't sent any more, such as a merge without success
  CHECK (sent_at IS NULL OR given_up IS NULL)
) STRICT, WITHOUT ROWID;

-- The last news of each connector that was dealt with, so that listening goes on behind it. What that news led to is saved
-- in the same transaction.
CREATE TABLE connector_position (
  connector TEXT PRIMARY KEY,
  number INTEGER NOT NULL
) STRICT, WITHOUT ROWID;

-- ---- views: the current version of a plan, and the findings that are still open -------------------------------------

CREATE VIEW current_rule AS SELECT story, number FROM rule
  WHERE version = (SELECT max(number) FROM version WHERE ticket = story);
CREATE VIEW current_builds_on AS SELECT task, other FROM builds_on
  WHERE version = (SELECT max(number) FROM version WHERE ticket = task);
CREATE VIEW current_covers AS SELECT task, rule FROM covers
  WHERE version = (SELECT max(number) FROM version WHERE ticket = task);
CREATE VIEW current_fixes AS SELECT task, finding FROM fixes
  WHERE version = (SELECT max(number) FROM version WHERE ticket = task);
CREATE VIEW open_finding AS SELECT f.* FROM finding f
  WHERE f.settled IS NULL AND NOT EXISTS (
    SELECT 1 FROM current_fixes x JOIN ticket t ON t.id = x.task WHERE x.finding = f.id AND t.state <> 'cancelled'
  );
CREATE VIEW current_place AS SELECT task, repository, kind, command FROM task_place
  WHERE version = (SELECT max(number) FROM version WHERE ticket = task);
CREATE VIEW release_task AS SELECT t.id, t.epic, t.state, t.counts_as, p.repository, p.kind FROM ticket t
  JOIN current_place p ON p.task = t.id WHERE p.kind <> 'work';
-- the epics of which a part is merged. From then on they stay in Release until all of it is
CREATE VIEW half_way AS SELECT DISTINCT epic FROM release_task WHERE kind = 'merge' AND state = 'done';
-- What of an epic is in `main` as its tasks left it. A task from before there were several repositories doesn't say
-- where it works, so it isn't looked at here
CREATE VIEW in_main AS SELECT DISTINCT r.epic, r.repository FROM repository_merged r WHERE r.id > (
  SELECT coalesce(max(t.step), 0) FROM ticket t JOIN current_place p ON p.task = t.id
  WHERE t.epic = r.epic AND t.state = 'done' AND p.kind IN ('work', 'change') AND p.repository = r.repository);
-- the questions about a task that the dev lead passed on to you, and that you answered or gave to somebody else
CREATE VIEW you_decided AS SELECT q.ticket AS task, p.id AS asked FROM passed_on p JOIN result q ON q.id = p.question
  WHERE p.by_role = 'dev_lead' AND p.to_role = 'owner' AND (
    EXISTS (SELECT 1 FROM result WHERE question = q.id AND kind = 'reply' AND role = 'owner' AND id > p.id)
    OR EXISTS (SELECT 1 FROM passed_on WHERE question = q.id AND by_role = 'owner' AND id > p.id));
-- the commit that may be merged: the one that passed CI, or QA Review where CI isn't required
CREATE VIEW mergeable AS SELECT t.id AS ticket, t.level, t.visit, r.sha, r.base FROM ticket t
  JOIN passed p ON p.ticket = t.id AND p.who = iif(t.level = 'epic' OR t.requires_ci, 'ci', 'qa_lead')
  JOIN result r ON r.id = p.result AND r.late = 0;

-- ---- moving a ticket ------------------------------------------------------------------------------------------------
-- SQLite doesn't say in which order it runs several triggers, so each table has one, with its checks in order.

CREATE TRIGGER ticket_is_created BEFORE INSERT ON ticket BEGIN
  SELECT RAISE (ABORT, 'no-state-without-a-step') WHERE NEW.step <= (SELECT coalesce(max(id), 0) FROM step);
  SELECT RAISE (ABORT, 'no-state-without-history') WHERE NOT EXISTS (
    SELECT 1 FROM move WHERE step = NEW.step AND ticket = NEW.id AND from_state = '' AND to_state = NEW.state);
  SELECT RAISE (ABORT, 'move-is-defined') WHERE NOT EXISTS (
    SELECT 1 FROM move m JOIN defined_move d USING (from_state, name, to_state)
    WHERE m.step = NEW.step AND m.ticket = NEW.id AND m.from_state = '' AND d.level = NEW.level);
  SELECT RAISE (ABORT, 'a-new-state-is-a-new-visit') WHERE NEW.visit <> NEW.step;
  SELECT RAISE (ABORT, 'ticket-is-in-its-epic') WHERE NEW.level <> 'epic' AND NOT EXISTS (
    SELECT 1 FROM ticket p WHERE p.id = NEW.parent AND p.epic = NEW.epic
      AND (p.level = 'epic' OR p.level = 'story' AND NEW.level = 'task'));
END;

CREATE TRIGGER ticket_moves BEFORE UPDATE OF state, came_from, step, visit ON ticket
WHEN NEW.state <> OLD.state OR NEW.came_from IS NOT OLD.came_from OR NEW.step <> OLD.step OR NEW.visit <> OLD.visit
BEGIN
  SELECT RAISE (ABORT, 'FinalStaysFinal') WHERE OLD.state IN ('done', 'cancelled');
  SELECT RAISE (ABORT, 'no-state-without-a-step') WHERE NEW.step <= (SELECT coalesce(max(id), 0) FROM step);
  SELECT RAISE (ABORT, 'no-state-without-history') WHERE NOT EXISTS (
    SELECT 1 FROM move WHERE step = NEW.step AND ticket = NEW.id AND from_state = OLD.state AND to_state = NEW.state);
  SELECT RAISE (ABORT, 'EpicReleaseIsUndisturbed') FROM move
    WHERE step = NEW.step AND ticket = NEW.id AND from_state = OLD.state
      AND OLD.level = 'epic' AND OLD.state = 'release'
      AND name NOT IN ('merged', 'main-moved', 'needs-approval', 'interfered', 'merged-by-hand', 'ask')
      AND NOT ((name = 'cancel' OR name LIKE '%-half-way') AND NEW.id IN (SELECT epic FROM half_way));
  -- once a part of it is merged, nothing leads back
  SELECT RAISE (ABORT, 'EpicReleaseIsUndisturbed') WHERE OLD.level = 'epic' AND OLD.counts_as = 'release'
    AND coalesce(NEW.came_from, NEW.state) NOT IN ('release', 'done', 'cancelled')
    AND NEW.id IN (SELECT epic FROM half_way);
  SELECT RAISE (ABORT, 'TaskReleaseIsUndisturbed') FROM move
    WHERE step = NEW.step AND ticket = NEW.id AND from_state = OLD.state
      AND OLD.level = 'task' AND OLD.state = 'release' AND name NOT IN ('merged', 'merge-failed');
  SELECT RAISE (ABORT, 'move-is-defined') WHERE NOT EXISTS (
    SELECT 1 FROM move m JOIN defined_move d USING (from_state, name, to_state)
    WHERE m.step = NEW.step AND m.ticket = NEW.id AND m.from_state = OLD.state AND d.level = OLD.level);
  -- It comes from the state it left. After findings for the dev lead, a task is built again. After somebody else changed
  -- its merge request, it goes on where it was before it was blocked, and always with CI before the merge.
  SELECT RAISE (ABORT, 'BlockedKnowsTheWayBack') FROM move
    WHERE step = NEW.step AND ticket = NEW.id AND from_state = OLD.state
      AND (name IN ('answered', 'drop-wanted', 'reopen-wanted') AND NEW.state <> OLD.came_from
        OR NEW.state = 'blocked' AND NEW.came_from IS NOT CASE
          WHEN name = 'qa-findings-to-lead' THEN 'in_progress'
          WHEN name = 'interfered' OR name = 'ask' AND OLD.level = 'epic' THEN iif(
            OLD.counts_as = 'release' AND NEW.id NOT IN (SELECT epic FROM half_way), 'ci', OLD.counts_as)
          ELSE OLD.state
        END);
  -- Blocked belongs to the visit it interrupts, and an answer can continue that one
  SELECT RAISE (ABORT, 'a-new-state-is-a-new-visit') FROM move
    WHERE step = NEW.step AND ticket = NEW.id AND from_state = OLD.state AND NEW.visit <> NEW.step
      AND NOT (NEW.visit = OLD.visit AND (NEW.state = 'blocked' OR name = 'answered'));
END;

-- Only an epic with release tasks waits in Release without its turn.
CREATE TRIGGER turn_is_given_up BEFORE UPDATE OF turn ON ticket
WHEN NEW.turn = 0 AND OLD.turn = 1 AND NEW.state = 'release' AND OLD.state = 'release' BEGIN
  SELECT RAISE (ABORT, 'OneEpicAtATime') WHERE NOT EXISTS (
    SELECT 1 FROM release_task WHERE epic = NEW.id AND state NOT IN ('done', 'cancelled'));
END;

CREATE TRIGGER ticket_stays_in_its_epic BEFORE UPDATE OF id, level, parent, epic ON ticket BEGIN
  SELECT RAISE (ABORT, 'ticket-is-in-its-epic');
END;
CREATE TRIGGER ticket_is_kept BEFORE DELETE ON ticket BEGIN SELECT RAISE (ABORT, 'tickets-are-kept'); END;

CREATE TRIGGER move_is_allowed BEFORE INSERT ON move BEGIN
  SELECT RAISE (ABORT, 'history-only-grows') WHERE EXISTS (SELECT 1 FROM step WHERE id = NEW.step);
  SELECT RAISE (ABORT, 'history-is-what-happened')
    WHERE NEW.from_state <> coalesce((SELECT state FROM ticket WHERE id = NEW.ticket), '');
  -- a blocked ticket is blocked again when somebody else changes its merge request, and half way an epic stays in Release
  SELECT RAISE (ABORT, 'a-move-changes-the-state')
    WHERE NEW.to_state = NEW.from_state AND NOT (NEW.name = 'interfered' AND NEW.from_state = 'blocked')
      AND NOT (NEW.name LIKE '%-half-way' AND NEW.from_state = 'release');
END;

-- ---- the end of a step: everything that is true about several tickets of its epic -----------------------------------
-- When a step breaks several assumptions, the first one here is named: first those about a ticket that moved where it
-- can't be, then those about what it left behind.

CREATE TRIGGER step_is_checked AFTER INSERT ON step BEGIN
  SELECT RAISE (ABORT, 'one-epic-in-a-step') FROM ticket WHERE step = NEW.id AND epic <> NEW.epic;
  SELECT RAISE (ABORT, 'history-is-what-happened') FROM move m JOIN ticket t ON t.id = m.ticket
    WHERE m.step = NEW.id AND (t.step <> NEW.id OR t.state = m.from_state AND m.name <> 'interfered' AND m.name NOT LIKE '%-half-way');
  SELECT RAISE (ABORT, 'history-is-what-happened')
    WHERE NOT EXISTS (SELECT 1 FROM move WHERE step = NEW.id AND name = NEW.name);
  -- An epic that somebody else merged is done as it was. Only what is open below it still has to be closed.
  SELECT RAISE (ABORT, 'somebody-merged-it') FROM move m
    WHERE m.step = NEW.id AND m.name = 'merged-by-hand' AND NOT EXISTS (
      SELECT 1 FROM merged_by_hand WHERE epic = m.ticket);

  SELECT RAISE (ABORT, 'OneEpicAtATime') FROM ticket e
    WHERE e.step = NEW.id AND e.level = 'epic' AND e.state = 'release' AND e.turn = 0
      AND e.id NOT IN (SELECT epic FROM half_way);

  SELECT RAISE (ABORT, 'EpicNotStarted') FROM ticket e JOIN ticket t ON t.epic = e.id
    WHERE e.id = NEW.epic AND e.counts_as IN ('backlog', 'ready')
      AND (t.level = 'task' OR t.level = 'story' AND t.counts_as NOT IN ('backlog', 'ready', 'cancelled'));
  SELECT RAISE (ABORT, 'StoryNotStarted') FROM ticket s JOIN ticket t ON t.parent = s.id
    WHERE s.epic = NEW.epic AND s.level = 'story' AND s.counts_as IN ('backlog', 'ready');
  -- These two only look at what moved. When the ticket above moved instead, one of those below or above is broken too.
  SELECT RAISE (ABORT, 'StoryBuildsInItsEpic') FROM ticket s JOIN ticket e ON e.id = s.epic
    WHERE s.step = NEW.id AND s.level = 'story' AND s.counts_as = 'in_progress' AND e.counts_as <> 'in_progress';
  SELECT RAISE (ABORT, 'TaskBuildsInItsStory') FROM ticket t JOIN ticket p ON p.id = t.parent JOIN ticket e ON e.id = t.epic
    WHERE t.step = NEW.id AND t.level = 'task' AND t.state NOT IN ('done', 'cancelled')
      AND (p.counts_as <> 'in_progress' OR e.counts_as <> 'in_progress')
      AND t.id NOT IN (SELECT id FROM release_task);
  SELECT RAISE (ABORT, 'TaskBuildsInItsStory') FROM release_task k JOIN ticket e ON e.id = k.epic
    WHERE k.epic = NEW.epic AND k.counts_as NOT IN ('ready', 'done', 'cancelled')
      AND (e.counts_as <> 'release' OR k.kind IN ('merge', 'wait') OR e.id NOT IN (SELECT epic FROM half_way));

  SELECT RAISE (ABORT, 'CancelledIsClosed') FROM ticket p JOIN ticket t ON t.parent = p.id OR t.epic = p.id AND t.id <> p.id
    WHERE p.epic = NEW.epic AND p.state = 'cancelled' AND t.epic = NEW.epic AND t.state NOT IN ('done', 'cancelled');
  SELECT RAISE (ABORT, 'NothingOpenInReview') FROM ticket e JOIN ticket t ON t.epic = e.id
    WHERE e.id = NEW.epic AND e.counts_as IN ('product_review', 'code_review', 'qa_review', 'ci', 'release', 'done')
      AND t.level = 'task' AND t.state NOT IN ('done', 'cancelled')
      AND (e.state = 'done' OR t.id NOT IN (SELECT id FROM release_task));
  SELECT RAISE (ABORT, 'StoriesBuiltForReview') FROM ticket e JOIN ticket s ON s.epic = e.id
    WHERE e.id = NEW.epic AND e.counts_as = 'product_review'
      AND s.level = 'story' AND s.counts_as NOT IN ('product_review', 'done', 'cancelled');
  SELECT RAISE (ABORT, 'StoriesSettledAfterReview') FROM ticket e JOIN ticket s ON s.epic = e.id
    WHERE e.id = NEW.epic AND e.counts_as IN ('code_review', 'qa_review', 'ci', 'release', 'done')
      AND s.level = 'story' AND s.state NOT IN ('done', 'cancelled');
  -- what this visit's own work found is only just coming in
  SELECT RAISE (ABORT, 'StoriesSettledAfterReview') FROM ticket e JOIN ticket t ON t.epic = e.id
      JOIN open_finding f ON f.ticket = t.id LEFT JOIN result r ON r.id = f.event
    WHERE e.id = NEW.epic AND e.counts_as IN ('code_review', 'qa_review', 'ci', 'release', 'done')
      AND t.level <> 'task' AND t.state <> 'cancelled' AND r.visit IS NOT e.visit AND NEW.name <> 'merged-by-hand';
  SELECT RAISE (ABORT, 'StoryBuiltIsClosed') FROM ticket s JOIN ticket t ON t.parent = s.id
    WHERE s.epic = NEW.epic AND s.level = 'story' AND s.counts_as IN ('product_review', 'done')
      AND t.state NOT IN ('done', 'cancelled');

  SELECT RAISE (ABORT, 'DependencyIsMerged') FROM ticket t
      JOIN current_builds_on b ON b.task = t.id JOIN ticket d ON d.id = b.other
    WHERE t.epic = NEW.epic AND t.counts_as IN ('in_progress', 'code_review', 'qa_review', 'ci', 'release')
      AND d.state <> 'done';
  SELECT RAISE (ABORT, 'OldApprovalsAreGone') FROM ticket e JOIN passed p ON p.ticket = e.id
    WHERE e.id = NEW.epic AND e.counts_as = 'in_progress';
  SELECT RAISE (ABORT, 'EpicReviewedInOrder') FROM ticket e
    WHERE e.id = NEW.epic AND NEW.name <> 'merged-by-hand'
      -- half way, the whole suite may have to pass again
      AND NOT (e.counts_as IN ('release', 'done') AND e.id IN (SELECT epic FROM half_way) AND 'dev_lead product_manager qa_lead'
        = (SELECT group_concat(who, ' ' ORDER BY who) FROM passed WHERE ticket = e.id AND who <> 'approval'))
      AND (SELECT coalesce(group_concat(who, ' ' ORDER BY who), '') FROM passed WHERE ticket = e.id AND who <> 'approval')
        <> CASE e.counts_as
          WHEN 'code_review' THEN 'product_manager'
          WHEN 'qa_review' THEN 'dev_lead product_manager'
          WHEN 'ci' THEN 'dev_lead product_manager qa_lead'
          WHEN 'release' THEN 'ci dev_lead product_manager qa_lead'
          WHEN 'done' THEN 'ci dev_lead product_manager qa_lead'
        END;
  SELECT RAISE (ABORT, 'TaskReviewedInOrder') FROM ticket t
    WHERE t.epic = NEW.epic AND t.level = 'task'
      AND t.id NOT IN (SELECT id FROM release_task WHERE kind IN ('merge', 'wait'))
      AND (SELECT coalesce(group_concat(who, ' ' ORDER BY who), '') FROM passed WHERE ticket = t.id)
        <> CASE t.counts_as
          WHEN 'in_progress' THEN ''
          WHEN 'code_review' THEN ''
          WHEN 'qa_review' THEN 'dev_lead'
          WHEN 'ci' THEN 'dev_lead qa_lead'
          WHEN 'release' THEN iif(t.requires_ci, 'ci dev_lead qa_lead', 'dev_lead qa_lead')
          WHEN 'done' THEN iif(t.requires_ci, 'ci dev_lead qa_lead', 'dev_lead qa_lead')
        END;
  SELECT RAISE (ABORT, 'ManualNeedsApproval') FROM ticket e
    WHERE e.id = NEW.epic AND e.state = 'done' AND e.approval <> 'none' AND NEW.name <> 'merged-by-hand'
      AND NOT EXISTS (SELECT 1 FROM passed WHERE ticket = e.id AND who = 'approval');
  SELECT RAISE (ABORT, 'MergedIsWhatPassed') FROM ticket t
    WHERE t.step = NEW.id AND t.state = 'done' AND t.level <> 'story'
      AND NOT (t.level = 'epic' AND (NEW.name = 'merged-by-hand' OR t.id IN (SELECT epic FROM half_way)))
      AND t.id NOT IN (SELECT id FROM release_task WHERE kind IN ('merge', 'wait')) AND NOT EXISTS (
      SELECT 1 FROM result r JOIN mergeable m USING (ticket, sha) WHERE r.ticket = t.id AND r.kind = 'merge'
        AND r.ok = 1 AND r.late = 0);
  SELECT RAISE (ABORT, 'MergedIsWhatPassed') FROM release_task k JOIN ticket t ON t.id = k.id
    WHERE t.step = NEW.id AND k.kind = 'merge' AND k.state = 'done' AND NOT EXISTS (
      SELECT 1 FROM in_main WHERE epic = k.epic AND repository = k.repository);
  SELECT RAISE (ABORT, 'nothing-is-over-by-itself') FROM release_task k JOIN ticket t ON t.id = k.id
    WHERE t.step = NEW.id AND k.kind = 'wait' AND k.state = 'done' AND NOT EXISTS (
      SELECT 1 FROM result WHERE ticket = k.id AND kind = 'waited');
  -- An epic is done with every repository that it changes, as it changed them last. When somebody else merged the last one
  -- before all was ready, that one counts as it was
  SELECT RAISE (ABORT, 'MergedIsWhatPassed') FROM ticket e JOIN ticket t ON t.epic = e.id JOIN current_place p ON p.task = t.id
    WHERE e.step = NEW.id AND e.state = 'done' AND e.level = 'epic' AND t.state = 'done' AND p.kind IN ('work', 'change')
      AND NOT EXISTS (SELECT 1 FROM in_main WHERE epic = e.id AND repository = p.repository)
      AND NOT (NEW.name = 'merged-by-hand' AND p.repository = coalesce((
        SELECT r.repository FROM merged_by_hand h JOIN repository_merged r USING (id) WHERE h.epic = e.id), p.repository));
  -- a task that doesn't say where it works did so in the first repository, and only the code knows which one that is
  SELECT RAISE (ABORT, 'MergedIsWhatPassed') FROM ticket e JOIN ticket t ON t.epic = e.id
    WHERE e.step = NEW.id AND e.state = 'done' AND e.level = 'epic' AND NEW.name <> 'merged-by-hand'
      AND e.id IN (SELECT epic FROM half_way) AND t.level = 'task' AND t.state = 'done'
      AND t.id NOT IN (SELECT task FROM current_place)
      AND NOT EXISTS (SELECT 1 FROM repository_merged WHERE epic = e.id AND id > t.step);
  SELECT RAISE (ABORT, 'MergedOnLatestMain') FROM ticket e
    WHERE e.step = NEW.id AND e.state = 'done' AND e.level = 'epic' AND NEW.name <> 'merged-by-hand'
      AND e.id NOT IN (SELECT epic FROM half_way) AND NOT EXISTS (
      SELECT 1 FROM result r JOIN mergeable m USING (ticket, sha)
      WHERE r.ticket = e.id AND r.kind = 'merge' AND r.ok = 1 AND r.late = 0 AND (r.base = m.base OR r.other_main));

  -- "before the first one starts": a task that was cancelled later still counts here
  SELECT RAISE (ABORT, 'PlanCoversTheStory') FROM ticket t JOIN current_rule r ON r.story = t.parent
    WHERE t.epic = NEW.epic AND t.counts_as IN ('in_progress', 'code_review', 'qa_review', 'ci', 'release')
      AND NOT EXISTS (
        SELECT 1 FROM ticket o JOIN current_covers c ON c.task = o.id WHERE o.parent = r.story AND c.rule = r.number);
  -- In Product Review it's the version it was built in: a rule that comes in the review has no test yet. Done needs them all.
  SELECT RAISE (ABORT, 'EveryRuleHasATest') FROM ticket s JOIN rule r ON r.story = s.id
    WHERE s.epic = NEW.epic AND s.level = 'story' AND s.counts_as IN ('product_review', 'done')
      AND r.version = (
        SELECT max(v.number) FROM version v WHERE v.ticket = s.id AND (s.state = 'done' OR v.event < (
          SELECT max(step) FROM move WHERE ticket = s.id AND to_state = 'product_review' AND name <> 'answered')))
      AND NOT EXISTS (
        SELECT 1 FROM rule_test x JOIN result c ON c.id = x.result AND c.late = 0 JOIN ticket t ON t.id = c.ticket
        WHERE x.story = s.id AND x.rule = r.number AND t.state <> 'cancelled');
  SELECT RAISE (ABORT, 'YouAgreedToThisVersion') FROM ticket t
    WHERE t.epic = NEW.epic AND NEW.name <> 'merged-by-hand'
      AND (t.level = 'story' AND t.counts_as IN ('in_progress', 'done')
        OR t.level = 'epic' AND t.counts_as NOT IN ('backlog', 'ready', 'product_review', 'cancelled'))
      AND NOT EXISTS (
        SELECT 1 FROM agreement a
        WHERE a.ticket = t.id AND a.version = (SELECT max(number) FROM version WHERE ticket = t.id));
  SELECT RAISE (ABORT, 'FindingsAreComplete') FROM ticket t JOIN result r ON r.ticket = t.id
    WHERE t.epic = NEW.epic AND r.kind = 'review' AND r.ok = EXISTS (SELECT 1 FROM finding WHERE event = r.id);
  SELECT RAISE (ABORT, 'EveryWaitHasAReason') FROM ticket t
    WHERE t.epic = NEW.epic AND t.state NOT IN ('done', 'cancelled')
      AND (t.state = 'blocked' AND t.question IS NULL
        OR t.waits_for IS NULL AND NOT EXISTS (SELECT 1 FROM work WHERE ticket = t.id AND ended IS NULL));
END;

-- ---- content --------------------------------------------------------------------------------------------------------

CREATE TRIGGER version_is_allowed BEFORE INSERT ON version BEGIN
  SELECT RAISE (ABORT, 'versions-count-up')
    WHERE NEW.number <> (SELECT coalesce(max(number), 0) + 1 FROM version WHERE ticket = NEW.ticket);
  SELECT RAISE (ABORT, 'what-was-handed-in-stays') WHERE NEW.event <> (SELECT max(id) FROM event);
  -- before the epic starts, in the product manager's review, and once you've agreed to a large change on the merge request
  SELECT RAISE (ABORT, 'StoryChangesOnlyInReview') FROM ticket t JOIN ticket e ON e.id = t.epic
    WHERE t.id = NEW.ticket AND t.level <> 'task'
      AND NOT (t.counts_as IN ('backlog', 'ready') AND e.counts_as IN ('backlog', 'ready'))
      AND NOT (t.counts_as = 'product_review' AND e.counts_as = 'product_review' AND NOT EXISTS (
        SELECT 1 FROM ticket WHERE epic = e.id AND level = 'task' AND state NOT IN ('done', 'cancelled')
          AND id NOT IN (SELECT id FROM release_task)))
      AND NOT (e.counts_as = 'in_progress' AND (t.level = 'epic' OR t.state = 'done' OR NEW.number = 1) AND EXISTS (
        SELECT 1 FROM change_request
        WHERE epic = e.id AND state = 'open' AND size = 'large' AND answered IS NOT NULL));
  SELECT RAISE (ABORT, 'PlanIsFixed') FROM ticket t LEFT JOIN result q ON q.id = t.question
    WHERE t.id = NEW.ticket AND t.level = 'task' AND NEW.number > 1
      AND NOT (t.state = 'blocked' AND t.came_from = 'in_progress' AND 'dev_lead' IS coalesce(
        (SELECT to_role FROM passed_on WHERE question = q.id ORDER BY id DESC LIMIT 1), q.asked));
  -- what is done during a release was reviewed with the epic, so more than that needs your word, each time
  SELECT RAISE (ABORT, 'PlanIsFixed') FROM release_task k
    WHERE k.id = NEW.ticket AND NEW.number > 1 AND NOT EXISTS (
      SELECT 1 FROM you_decided WHERE task = k.id AND asked > (SELECT max(event) FROM version WHERE ticket = k.id));
  -- a task has its plan from the beginning
  SELECT RAISE (ABORT, 'PlanIsFixed') FROM ticket t
    WHERE t.id = NEW.ticket AND t.level = 'task' AND NEW.number = 1
      AND (NEW.event <> t.step OR EXISTS (SELECT 1 FROM step WHERE id = t.step));
END;

-- What belongs to a version is written together with it.
CREATE TRIGGER rule_is_part_of_its_version BEFORE INSERT ON rule BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays') FROM version
    WHERE ticket = NEW.story AND number = NEW.version AND event <> (SELECT max(id) FROM event);
END;
CREATE TRIGGER covers_is_part_of_its_version BEFORE INSERT ON covers BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays') FROM version
    WHERE ticket = NEW.task AND number = NEW.version AND event <> (SELECT max(id) FROM event);
END;
CREATE TRIGGER fixes_is_part_of_its_version BEFORE INSERT ON fixes BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays') FROM version
    WHERE ticket = NEW.task AND number = NEW.version AND event <> (SELECT max(id) FROM event);
END;
CREATE TRIGGER place_is_part_of_its_version BEFORE INSERT ON task_place BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays') FROM version
    WHERE ticket = NEW.task AND number = NEW.version AND event <> (SELECT max(id) FROM event);
  SELECT RAISE (ABORT, 'TaskWorksInOneRepository') FROM ticket WHERE id = NEW.task AND level <> 'task';
  SELECT RAISE (ABORT, 'ticket-is-in-its-epic') FROM ticket t JOIN ticket p ON p.id = t.parent
    WHERE t.id = NEW.task AND NEW.kind <> 'work' AND p.level <> 'epic';
  -- the merge that comes after a change is one of the same repository
  SELECT RAISE (ABORT, 'PlanIsFixed') FROM task_place
    WHERE task = NEW.task AND version < NEW.version AND (kind <> 'work' OR NEW.kind <> 'work')
      AND (kind, repository) IS NOT (NEW.kind, NEW.repository);
END;
CREATE TRIGGER builds_on_is_allowed BEFORE INSERT ON builds_on BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays') FROM version
    WHERE ticket = NEW.task AND number = NEW.version AND event <> (SELECT max(id) FROM event);
  SELECT RAISE (ABORT, 'ticket-is-in-its-epic') FROM ticket t JOIN ticket o ON o.id = NEW.other
    WHERE t.id = NEW.task AND (o.epic <> t.epic OR o.level <> 'task');
  SELECT RAISE (ABORT, 'PlanHasNoCycle') WHERE NEW.task IN (
    WITH RECURSIVE below (task) AS (
      SELECT NEW.other UNION SELECT b.other FROM below JOIN current_builds_on b ON b.task = below.task)
    SELECT task FROM below);
END;

-- A merge that comes in too late is only kept. It moves nothing.
CREATE TRIGGER merge_is_allowed BEFORE INSERT ON result WHEN NEW.kind = 'merge' AND NEW.ok = 1 AND NEW.late = 0 BEGIN
  SELECT RAISE (ABORT, 'MergedIsWhatPassed') FROM ticket t
    WHERE t.id = NEW.ticket AND t.visit = NEW.visit AND t.state = 'release'
      AND NOT EXISTS (SELECT 1 FROM mergeable WHERE ticket = t.id AND sha = NEW.sha);
  SELECT RAISE (ABORT, 'MergedOnLatestMain') FROM ticket t JOIN mergeable m ON m.ticket = t.id
    WHERE t.id = NEW.ticket AND t.visit = NEW.visit AND t.state = 'release' AND t.level = 'epic'
      AND NEW.base IS NOT m.base AND NEW.other_main = 0;
END;

-- What somebody else merged is only written down.
CREATE TRIGGER repository_is_merged BEFORE INSERT ON repository_merged WHEN NEW.by_hand = 0 BEGIN
  SELECT RAISE (ABORT, 'NothingMergedBeforeReady') WHERE NOT EXISTS (
    SELECT 1 FROM ticket e JOIN mergeable m ON m.ticket = e.id
    WHERE e.id = NEW.epic AND e.level = 'epic' AND e.state = 'release' AND e.turn = 1
      AND 3 = (SELECT count(*) FROM passed WHERE ticket = e.id AND who IN ('product_manager', 'dev_lead', 'qa_lead'))
      AND (e.approval = 'none' OR EXISTS (SELECT 1 FROM passed WHERE ticket = e.id AND who = 'approval')));
  -- since the whole suite passed, the epic hasn't changed, and nothing is planned that still changes this repository
  SELECT RAISE (ABORT, 'NothingMergedBeforeReady') FROM release_task k JOIN ticket t ON t.id = k.id
    WHERE k.epic = NEW.epic AND k.kind = 'change' AND (
      k.state = 'done' AND t.step > (SELECT result FROM passed WHERE ticket = NEW.epic AND who = 'ci')
      OR k.state NOT IN ('done', 'cancelled') AND k.repository = NEW.repository);
  -- since the whole suite passed, only the epic's own merges have changed `main`
  SELECT RAISE (ABORT, 'MergedOnLatestMain') FROM mergeable m JOIN main_version v
    WHERE m.ticket = NEW.epic AND NEW.other_main = 0
      AND v.id > (SELECT max(id) FROM main_version WHERE sha = m.base) AND v.id < NEW.id
      AND NOT EXISTS (
        SELECT 1 FROM repository_merged o WHERE o.id = v.id AND o.epic = NEW.epic AND o.other_main = 0
          AND NOT EXISTS (SELECT 1 FROM interference WHERE id = o.id));
END;

CREATE TRIGGER finding_is_part_of_its_event BEFORE INSERT ON finding BEGIN
  SELECT RAISE (ABORT, 'FindingsAreComplete') WHERE NEW.event <> (SELECT max(id) FROM event);
END;
CREATE TRIGGER finding_is_settled BEFORE UPDATE OF settled, covered_by ON finding WHEN NEW.covered_by IS NOT NULL BEGIN
  SELECT RAISE (ABORT, 'finding-is-covered-by-a-done-task') WHERE NOT EXISTS (
    SELECT 1 FROM ticket t JOIN ticket f ON f.epic = t.epic
    WHERE t.id = NEW.covered_by AND t.level = 'task' AND t.state = 'done' AND f.id = NEW.ticket);
END;
CREATE TRIGGER finding_comes_in_settled BEFORE INSERT ON finding WHEN NEW.covered_by IS NOT NULL BEGIN
  SELECT RAISE (ABORT, 'finding-is-covered-by-a-done-task') WHERE NOT EXISTS (
    SELECT 1 FROM ticket t JOIN ticket f ON f.epic = t.epic
    WHERE t.id = NEW.covered_by AND t.level = 'task' AND t.state = 'done' AND f.id = NEW.ticket);
END;
CREATE TRIGGER finding_is_solved_once BEFORE UPDATE OF solution ON finding WHEN OLD.solution IS NOT NULL BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER passed_on_is_allowed BEFORE INSERT ON passed_on BEGIN
  SELECT RAISE (ABORT, 'only-a-question-is-passed-on')
    WHERE NOT EXISTS (SELECT 1 FROM result WHERE id = NEW.question AND kind = 'question');
  SELECT RAISE (ABORT, 'a-question-never-comes-back') FROM passed_on
    WHERE question = NEW.question AND by_role = NEW.to_role AND NEW.to_role <> 'owner' AND NEW.by_role <> 'owner';
END;
CREATE TRIGGER rule_test_is_part_of_its_commit BEFORE INSERT ON rule_test BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays') WHERE NEW.result <> (SELECT max(id) FROM event);
END;

CREATE TRIGGER passed_has_a_result BEFORE INSERT ON passed BEGIN
  SELECT RAISE (ABORT, 'approval-has-a-result') WHERE NOT EXISTS (
    SELECT 1 FROM result r WHERE r.id = NEW.result AND r.ticket = NEW.ticket AND r.ok = 1 AND r.late = 0
      AND CASE NEW.who
        WHEN 'ci' THEN r.kind = 'ci'
        WHEN 'approval' THEN r.kind = 'approval'
        ELSE r.kind = 'review' AND r.role = NEW.who
      END);
END;
CREATE TRIGGER passed_stays BEFORE UPDATE ON passed BEGIN SELECT RAISE (ABORT, 'approval-has-a-result'); END;

-- No CHECK, since a database from before `comment` could have such a row, and its migration couldn't be proved.
CREATE TRIGGER llm_question_asks_something BEFORE INSERT ON llm_question BEGIN
  SELECT RAISE (ABORT, 'a-question-asks-something') WHERE NEW.transitions = '[]' AND NEW.comment IS NULL;
END;

-- ---- the chat -------------------------------------------------------------------------------------------------------

CREATE TRIGGER chat_message_is_allowed BEFORE INSERT ON chat_message BEGIN
  SELECT RAISE (ABORT, 'a-thread-stays-in-its-channel') WHERE NEW.thread <> NEW.id AND NOT EXISTS (
    SELECT 1 FROM chat_message WHERE id = NEW.thread AND thread = id AND channel = NEW.channel);
  SELECT RAISE (ABORT, 'a-correction-is-by-the-same-author') WHERE NEW.replaces IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM chat_message
    WHERE id = NEW.replaces AND author = NEW.author AND thread IS NEW.thread AND ticket IS NEW.ticket);
END;

-- A tag is written together with its message, and where an epic comes from together with the epic.
CREATE TRIGGER chat_tag_is_part_of_its_message BEFORE INSERT ON chat_tag BEGIN
  SELECT RAISE (ABORT, 'a-message-stays') WHERE NEW.message <> (SELECT max(id) FROM event);
END;
CREATE TRIGGER chat_epic_is_part_of_its_epic BEFORE INSERT ON chat_epic BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays') FROM version
    WHERE ticket = NEW.epic AND number = 1 AND event <> (SELECT max(id) FROM event);
END;

-- Who follows a thread or a ticket's comments, besides the employees of the channel. You are in it too.
CREATE VIEW chat_follows AS
  SELECT author AS employee, thread, ticket FROM chat_message
  UNION ALL
  SELECT t.employee, m.thread, m.ticket FROM chat_tag t JOIN chat_message m ON m.id = t.message
  UNION ALL
  SELECT employee, NULL, ticket FROM work WHERE ended IS NULL;

CREATE TRIGGER run_lets_go AFTER UPDATE OF ended ON run WHEN NEW.ended IS NOT NULL BEGIN
  DELETE FROM chat_holds WHERE run = NEW.id;
END;

-- ---- what never changes ---------------------------------------------------------------------------------------------

CREATE TRIGGER event_u BEFORE UPDATE ON event BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER event_d BEFORE DELETE ON event BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER step_u BEFORE UPDATE ON step BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER step_d BEFORE DELETE ON step BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER move_u BEFORE UPDATE ON move BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER move_d BEFORE DELETE ON move BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER turn_u BEFORE UPDATE ON turn BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER turn_d BEFORE DELETE ON turn BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER reorder_u BEFORE UPDATE ON reorder BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER reorder_d BEFORE DELETE ON reorder BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER refusal_u BEFORE UPDATE ON refusal BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER refusal_d BEFORE DELETE ON refusal BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER llm_question_u BEFORE UPDATE ON llm_question BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER llm_question_d BEFORE DELETE ON llm_question BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER llm_answer_u BEFORE UPDATE ON llm_answer BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER llm_answer_d BEFORE DELETE ON llm_answer BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;

-- a run only changes once, when it ends
CREATE TRIGGER run_u BEFORE UPDATE ON run
WHEN OLD.ended IS NOT NULL OR NEW.ended IS NULL
  OR (NEW.id, NEW.work, NEW.question, NEW.chat, NEW.ticket, NEW.employee, NEW.role, NEW.provider,
      NEW.model, NEW.effort, NEW.file, NEW.started)
    IS NOT (OLD.id, OLD.work, OLD.question, OLD.chat, OLD.ticket, OLD.employee, OLD.role, OLD.provider,
      OLD.model, OLD.effort, OLD.file, OLD.started)
BEGIN
  SELECT RAISE (ABORT, 'history-only-grows');
END;
CREATE TRIGGER run_d BEFORE DELETE ON run BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER gate_run_u BEFORE UPDATE ON gate_run BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER gate_run_d BEFORE DELETE ON gate_run BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER halted_u BEFORE UPDATE ON halted
WHEN OLD.ended IS NOT NULL OR (NEW.run, NEW.account, NEW.folder) IS NOT (OLD.run, OLD.account, OLD.folder) BEGIN
  SELECT RAISE (ABORT, 'history-only-grows');
END;
CREATE TRIGGER halted_d BEFORE DELETE ON halted BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;

CREATE TRIGGER version_u BEFORE UPDATE ON version BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER version_d BEFORE DELETE ON version BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER rule_u BEFORE UPDATE ON rule BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER rule_d BEFORE DELETE ON rule BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER builds_on_u BEFORE UPDATE ON builds_on BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER builds_on_d BEFORE DELETE ON builds_on BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER covers_u BEFORE UPDATE ON covers BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER covers_d BEFORE DELETE ON covers BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER fixes_u BEFORE UPDATE ON fixes BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER fixes_d BEFORE DELETE ON fixes BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER task_place_u BEFORE UPDATE ON task_place BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER task_place_d BEFORE DELETE ON task_place BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER repository_merged_u BEFORE UPDATE ON repository_merged BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER repository_merged_d BEFORE DELETE ON repository_merged BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER approved_by_import_u BEFORE UPDATE ON approved_by_import BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER approved_by_import_d BEFORE DELETE ON approved_by_import BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER commit_fact_u BEFORE UPDATE ON commit_fact BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER commit_fact_d BEFORE DELETE ON commit_fact BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER agreement_u BEFORE UPDATE ON agreement BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER agreement_d BEFORE DELETE ON agreement BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER result_u BEFORE UPDATE ON result BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER result_d BEFORE DELETE ON result BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER rule_test_u BEFORE UPDATE ON rule_test BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER rule_test_d BEFORE DELETE ON rule_test BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER main_version_u BEFORE UPDATE ON main_version BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER main_version_d BEFORE DELETE ON main_version BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER finding_u BEFORE UPDATE OF id, event, ticket, what, place, fix, needs_plan, conflicts, protected, repository ON finding BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER finding_d BEFORE DELETE ON finding BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER protected_change_u BEFORE UPDATE ON protected_change BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER protected_change_d BEFORE DELETE ON protected_change BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER passed_on_u BEFORE UPDATE ON passed_on BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER passed_on_d BEFORE DELETE ON passed_on BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER note_u BEFORE UPDATE ON note BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER note_d BEFORE DELETE ON note BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER chat_epic_u BEFORE UPDATE ON chat_epic BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER chat_epic_d BEFORE DELETE ON chat_epic BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER project_folder_u BEFORE UPDATE ON project_folder BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER project_folder_d BEFORE DELETE ON project_folder BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER interference_u BEFORE UPDATE OF id, ticket, what, who, sha, commits, repository ON interference BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER interference_d BEFORE DELETE ON interference BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER merged_by_hand_u BEFORE UPDATE ON merged_by_hand BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER merged_by_hand_d BEFORE DELETE ON merged_by_hand BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER approval_needed_u BEFORE UPDATE ON approval_needed BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER approval_needed_d BEFORE DELETE ON approval_needed BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER change_request_u BEFORE UPDATE OF id, epic, kind, author, text, news, repository ON change_request BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER change_request_d BEFORE DELETE ON change_request BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays');
END;
CREATE TRIGGER chat_message_u BEFORE UPDATE ON chat_message BEGIN SELECT RAISE (ABORT, 'a-message-stays'); END;
CREATE TRIGGER chat_message_d BEFORE DELETE ON chat_message BEGIN SELECT RAISE (ABORT, 'a-message-stays'); END;
CREATE TRIGGER chat_tag_u BEFORE UPDATE ON chat_tag BEGIN SELECT RAISE (ABORT, 'a-message-stays'); END;
CREATE TRIGGER chat_tag_d BEFORE DELETE ON chat_tag BEGIN SELECT RAISE (ABORT, 'a-message-stays'); END;
CREATE TRIGGER chat_reaction_u BEFORE UPDATE ON chat_reaction BEGIN SELECT RAISE (ABORT, 'a-message-stays'); END;
CREATE TRIGGER chat_reaction_d BEFORE DELETE ON chat_reaction BEGIN SELECT RAISE (ABORT, 'a-message-stays'); END;
CREATE TRIGGER chat_shown_u BEFORE UPDATE ON chat_shown BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER chat_shown_d BEFORE DELETE ON chat_shown BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER chat_called_u BEFORE UPDATE ON chat_called BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER chat_called_d BEFORE DELETE ON chat_called BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER chat_handled_u BEFORE UPDATE ON chat_handled BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER chat_handled_d BEFORE DELETE ON chat_handled BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
-- a wake-up only changes once, when it's dropped
CREATE TRIGGER chat_wake_u BEFORE UPDATE ON chat_wake
WHEN OLD.dropped IS NOT NULL OR NEW.dropped IS NULL
  OR (NEW.message, NEW.employee, NEW.why, NEW.call) IS NOT (OLD.message, OLD.employee, OLD.why, OLD.call)
BEGIN
  SELECT RAISE (ABORT, 'history-only-grows');
END;
CREATE TRIGGER chat_wake_d BEFORE DELETE ON chat_wake BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
