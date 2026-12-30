-- The database that all projects of a swarm share: docs/architecture/data.md, section 11. Each project has one of its
-- own beside it, with the tables of store/schema.sql.
--
-- `#help` is a chat like that of a project. So its tables have the names and columns that they have there, but nothing in
-- it is about a ticket: those columns stay empty, and what the chat reads about tickets is a view with nothing in it.

-- ---- the projects ---------------------------------------------------------------------------------------------------

CREATE TABLE project (
  name TEXT PRIMARY KEY CHECK (name <> ''),
  state TEXT NOT NULL CHECK (state IN (
    'importing',
    'import_failed',
    'ready',
    'needs_remote', -- it was in a folder, and nobody has named its remote yet
    'wrong',        -- it can't start as it is
    'archived',
    'deleting'      -- saved before anything is removed, so that the next start finishes it
  )),
  why TEXT CHECK (why <> ''),
  since TEXT NOT NULL, -- when it came to this state, or to another reason for it
  CHECK (why IS NOT NULL OR state NOT IN ('import_failed', 'needs_remote', 'wrong'))
) STRICT, WITHOUT ROWID;

-- ---- the accounts ---------------------------------------------------------------------------------------------------

-- A provider that can't be used now.
CREATE TABLE account (
  provider TEXT PRIMARY KEY,
  reason TEXT NOT NULL CHECK (reason IN ('usage_limit', 'sign_in')),
  until TEXT, -- NULL: until somebody signs in again, or nobody knows it
  since TEXT NOT NULL,
  sign_in TEXT NOT NULL CHECK (length(sign_in) = 64), -- the SHA-256 of the refused one, to notice another
  model TEXT, -- that was refused, and is asked now and then whether it can be used again; NULL: nobody knows it
  effort TEXT,
  told INTEGER NOT NULL DEFAULT 0 CHECK (told IN (0, 1)), -- you know it
  CHECK (reason = 'usage_limit' OR until IS NULL),
  CHECK (model IS NOT NULL OR effort IS NULL)
) STRICT, WITHOUT ROWID;

-- ---- #help ----------------------------------------------------------------------------------------------------------

-- One growing number for everything that is saved in it.
CREATE TABLE event (
  id INTEGER PRIMARY KEY,
  at TEXT NOT NULL,
  input TEXT UNIQUE -- the id its caller gave it, so the same input is recognised when it comes twice
) STRICT;

CREATE TABLE run (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  work INTEGER CHECK (work IS NULL),
  question INTEGER CHECK (question IS NULL),
  chat TEXT NOT NULL CHECK (chat IN ('call', 'session')),
  ticket INTEGER CHECK (ticket IS NULL),
  employee TEXT NOT NULL,
  role TEXT NOT NULL,
  provider TEXT NOT NULL,
  model TEXT NOT NULL,
  effort TEXT, -- NULL: the provider's own default
  file TEXT NOT NULL,
  started TEXT NOT NULL,
  ended TEXT,
  how TEXT CHECK (how IN ('handed_in', 'asked', 'failed', 'interrupted')),
  why TEXT, -- it failed or was interrupted
  cost REAL,
  CHECK ((ended IS NULL) = (how IS NULL)),
  CHECK (ended IS NOT NULL OR why IS NULL)
) STRICT;

CREATE UNIQUE INDEX "one-call-at-a-time" ON run (chat) WHERE chat = 'call' AND ended IS NULL;

CREATE TABLE chat_message (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  channel TEXT NOT NULL,
  thread INTEGER NOT NULL REFERENCES chat_message (id),
  ticket INTEGER CHECK (ticket IS NULL),
  author TEXT NOT NULL, -- 'human' or the name of an employee
  text TEXT NOT NULL CHECK (text <> ''),
  replaces INTEGER REFERENCES chat_message (id),
  used_as TEXT CHECK (used_as IS NULL),
  told TEXT, -- the key of what you're told with it, once
  run INTEGER REFERENCES run (id), -- the one that wrote it
  news INTEGER CHECK (news IS NULL)
) STRICT;

CREATE INDEX chat_message_thread ON chat_message (thread);
CREATE INDEX chat_message_channel ON chat_message (channel);
CREATE INDEX chat_message_replaces ON chat_message (replaces);
CREATE INDEX chat_message_author ON chat_message (author);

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

-- The messages for which it's settled who has to wake up without a tag, and in which call a model said so.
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

-- The threads of the open sessions.
CREATE TABLE chat_holds (
  employee TEXT NOT NULL,
  place INTEGER NOT NULL, -- the number of a thread
  run INTEGER NOT NULL REFERENCES run (id)
) STRICT;

CREATE UNIQUE INDEX "one-session-in-a-thread" ON chat_holds (employee, place);

CREATE TABLE chat_reaction (
  message INTEGER NOT NULL REFERENCES chat_message (id),
  author TEXT NOT NULL,
  emoji TEXT NOT NULL CHECK (emoji <> ''),
  PRIMARY KEY (message, author, emoji)
) STRICT, WITHOUT ROWID;

-- Up to where you have read a thread.
CREATE TABLE chat_seen (
  thread INTEGER NOT NULL UNIQUE REFERENCES chat_message (id),
  ticket INTEGER CHECK (ticket IS NULL),
  until INTEGER NOT NULL REFERENCES chat_message (id)
) STRICT;

-- The words of each message, by its number.
CREATE VIRTUAL TABLE chat_search USING fts5 (title, text, tokenize = 'unicode61 remove_diacritics 2');

-- Who follows a thread, besides the employees of the channel. You are in it too.
CREATE VIEW chat_follows AS
  SELECT author AS employee, thread, ticket FROM chat_message
  UNION ALL
  SELECT t.employee, m.thread, m.ticket FROM chat_tag t JOIN chat_message m ON m.id = t.message;

-- What the chat looks up about tickets, of which there are none here.
CREATE VIEW ticket AS SELECT 0 AS id, '' AS level, '' AS state WHERE 0;
CREATE VIEW work AS SELECT 0 AS id, 0 AS ticket, '' AS role, '' AS employee, '' AS ended WHERE 0;
CREATE VIEW result AS SELECT 0 AS id, 0 AS ticket, 0 AS visit, '' AS kind, '' AS text WHERE 0;
CREATE VIEW version AS SELECT 0 AS ticket, 0 AS number, 0 AS event, '' AS title, '' AS text WHERE 0;
CREATE VIEW note AS SELECT 0 AS id, 0 AS ticket, '' AS text WHERE 0;
CREATE VIEW reorder AS SELECT 0 AS id, '' AS new_order WHERE 0;
CREATE VIEW outbox AS SELECT '' AS id WHERE 0;
CREATE VIEW chat_epic AS SELECT 0 AS epic, 0 AS message WHERE 0;
-- A halted session of the assistant counts as interrupted here, and the next one goes on with its files.
CREATE VIEW halted AS SELECT 0 AS run, 0 AS ended WHERE 0;

CREATE TRIGGER chat_message_is_allowed BEFORE INSERT ON chat_message BEGIN
  SELECT RAISE (ABORT, 'a-thread-stays-in-its-channel') WHERE NEW.thread <> NEW.id AND NOT EXISTS (
    SELECT 1 FROM chat_message WHERE id = NEW.thread AND thread = id AND channel = NEW.channel);
  SELECT RAISE (ABORT, 'a-correction-is-by-the-same-author') WHERE NEW.replaces IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM chat_message WHERE id = NEW.replaces AND author = NEW.author AND thread IS NEW.thread);
END;

CREATE TRIGGER chat_tag_is_part_of_its_message BEFORE INSERT ON chat_tag BEGIN
  SELECT RAISE (ABORT, 'a-message-stays') WHERE NEW.message <> (SELECT max(id) FROM event);
END;

CREATE TRIGGER run_lets_go AFTER UPDATE OF ended ON run WHEN NEW.ended IS NOT NULL BEGIN
  DELETE FROM chat_holds WHERE run = NEW.id;
END;

-- ---- what never changes ---------------------------------------------------------------------------------------------

CREATE TRIGGER event_u BEFORE UPDATE ON event BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
CREATE TRIGGER event_d BEFORE DELETE ON event BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
-- a run only changes once, when it ends
CREATE TRIGGER run_u BEFORE UPDATE ON run
WHEN OLD.ended IS NOT NULL OR NEW.ended IS NULL
  OR (NEW.id, NEW.chat, NEW.employee, NEW.role, NEW.provider, NEW.model, NEW.effort, NEW.file, NEW.started)
    IS NOT (OLD.id, OLD.chat, OLD.employee, OLD.role, OLD.provider, OLD.model, OLD.effort, OLD.file, OLD.started)
BEGIN
  SELECT RAISE (ABORT, 'history-only-grows');
END;
CREATE TRIGGER run_d BEFORE DELETE ON run BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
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
