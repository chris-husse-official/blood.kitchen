DROP VIEW "current_rule";
DROP VIEW "current_builds_on";
DROP VIEW "current_covers";
DROP VIEW "current_fixes";
DROP VIEW "open_finding";
DROP VIEW "mergeable";
DROP TRIGGER "ticket_is_created";
DROP TRIGGER "ticket_moves";
DROP TRIGGER "ticket_stays_in_its_epic";
DROP TRIGGER "ticket_is_kept";
DROP TRIGGER "move_is_allowed";
DROP TRIGGER "step_is_checked";
DROP TRIGGER "version_is_allowed";
DROP TRIGGER "rule_is_part_of_its_version";
DROP TRIGGER "covers_is_part_of_its_version";
DROP TRIGGER "fixes_is_part_of_its_version";
DROP TRIGGER "builds_on_is_allowed";
DROP TRIGGER "merge_is_allowed";
DROP TRIGGER "finding_is_part_of_its_event";
DROP TRIGGER "finding_is_settled";
DROP TRIGGER "finding_comes_in_settled";
DROP TRIGGER "finding_is_solved_once";
DROP TRIGGER "passed_on_is_allowed";
DROP TRIGGER "rule_test_is_part_of_its_commit";
DROP TRIGGER "passed_has_a_result";
DROP TRIGGER "passed_stays";
DROP TRIGGER "chat_message_is_allowed";
DROP TRIGGER "chat_tag_is_part_of_its_message";
DROP TRIGGER "chat_epic_is_part_of_its_epic";
DROP VIEW "chat_follows";
DROP TRIGGER "run_lets_go";
DROP TRIGGER "event_u";
DROP TRIGGER "event_d";
DROP TRIGGER "step_u";
DROP TRIGGER "step_d";
DROP TRIGGER "move_u";
DROP TRIGGER "move_d";
DROP TRIGGER "turn_u";
DROP TRIGGER "turn_d";
DROP TRIGGER "reorder_u";
DROP TRIGGER "reorder_d";
DROP TRIGGER "refusal_u";
DROP TRIGGER "refusal_d";
DROP TRIGGER "llm_question_u";
DROP TRIGGER "llm_question_d";
DROP TRIGGER "llm_answer_u";
DROP TRIGGER "llm_answer_d";
DROP TRIGGER "run_u";
DROP TRIGGER "run_d";
DROP TRIGGER "gate_run_u";
DROP TRIGGER "gate_run_d";
DROP TRIGGER "version_u";
DROP TRIGGER "version_d";
DROP TRIGGER "rule_u";
DROP TRIGGER "rule_d";
DROP TRIGGER "builds_on_u";
DROP TRIGGER "builds_on_d";
DROP TRIGGER "covers_u";
DROP TRIGGER "covers_d";
DROP TRIGGER "fixes_u";
DROP TRIGGER "fixes_d";
DROP TRIGGER "agreement_u";
DROP TRIGGER "agreement_d";
DROP TRIGGER "result_u";
DROP TRIGGER "result_d";
DROP TRIGGER "rule_test_u";
DROP TRIGGER "rule_test_d";
DROP TRIGGER "main_version_u";
DROP TRIGGER "main_version_d";
DROP TRIGGER "finding_u";
DROP TRIGGER "finding_d";
DROP TRIGGER "protected_change_u";
DROP TRIGGER "protected_change_d";
DROP TRIGGER "passed_on_u";
DROP TRIGGER "passed_on_d";
DROP TRIGGER "note_u";
DROP TRIGGER "note_d";
DROP TRIGGER "chat_epic_u";
DROP TRIGGER "chat_epic_d";
DROP TRIGGER "project_folder_u";
DROP TRIGGER "project_folder_d";
DROP TRIGGER "change_request_u";
DROP TRIGGER "change_request_d";
DROP TRIGGER "chat_message_u";
DROP TRIGGER "chat_message_d";
DROP TRIGGER "chat_tag_u";
DROP TRIGGER "chat_tag_d";
DROP TRIGGER "chat_reaction_u";
DROP TRIGGER "chat_reaction_d";
DROP TRIGGER "chat_shown_u";
DROP TRIGGER "chat_shown_d";
DROP TRIGGER "chat_called_u";
DROP TRIGGER "chat_called_d";
DROP TRIGGER "chat_handled_u";
DROP TRIGGER "chat_handled_d";
DROP TRIGGER "chat_wake_u";
DROP TRIGGER "chat_wake_d";
CREATE TABLE "new result" (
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
    'main_in'       -- main was brought into the epic's branch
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
INSERT INTO "new result" ("id", "ticket", "visit", "version", "kind", "role", "employee", "ok", "sha", "tree", "merged", "branch", "base", "tested", "text", "output", "seconds", "changed_tests", "small_fixes", "asked", "question", "place", "late", "other_main")
  SELECT "id", "ticket", "visit", "version", "kind", "role", "employee", "ok", "sha", "tree", "merged", "branch", "base", NULL, "text", "output", "seconds", "changed_tests", "small_fixes", "asked", "question", "place", "late", 0 FROM "result";
CREATE TABLE "new change_request" (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  epic INTEGER NOT NULL REFERENCES ticket (id),
  kind TEXT NOT NULL DEFAULT 'comment' CHECK (kind IN ('comment', 'review')),
  author TEXT NOT NULL,
  text TEXT NOT NULL, -- of a review: empty when it doesn't say what should change
  -- a model says that a comment asks for no change, and its author withdraws a review
  state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'no_change', 'withdrawn', 'finding')),
  finding INTEGER REFERENCES finding (id),
  news INTEGER, -- the number that the connector gave it, for an answer to it
  asks INTEGER CHECK (asks IN (0, 1)), -- whether a comment asks something; NULL: no model has said it yet
  CHECK ((state = 'finding') = (finding IS NOT NULL)),
  CHECK (state <> 'no_change' OR kind = 'comment'),
  CHECK (state <> 'withdrawn' OR kind = 'review'),
  CHECK (asks IS NULL OR kind = 'comment')
) STRICT;
INSERT INTO "new change_request" ("id", "epic", "kind", "author", "text", "state", "finding", "news", "asks")
  SELECT "id", "epic", 'comment', "author", "text", "state", "finding", NULL, NULL FROM "change_request";
CREATE TABLE "new llm_question" (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  ticket INTEGER NOT NULL REFERENCES ticket (id),
  visit INTEGER NOT NULL REFERENCES step (id),
  about INTEGER NOT NULL REFERENCES event (id), -- the newest thing it's about; the answer is too late once there is a newer one
  transitions TEXT NOT NULL CHECK (json_type(transitions) = 'array'),
  given TEXT NOT NULL CHECK (json_valid(given)), -- what the model gets to read
  comment INTEGER REFERENCES change_request (id) -- does this one ask something?
) STRICT;
INSERT INTO "new llm_question" ("id", "ticket", "visit", "about", "transitions", "given", "comment")
  SELECT "id", "ticket", "visit", "about", "transitions", "given", NULL FROM "llm_question";
CREATE TABLE "new chat_message" (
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
INSERT INTO "new chat_message" ("id", "channel", "thread", "ticket", "author", "text", "replaces", "used_as", "told", "run", "news")
  SELECT "id", "channel", "thread", "ticket", "author", "text", "replaces", "used_as", "told", "run", NULL FROM "chat_message";
CREATE TABLE "new move" (
  step INTEGER NOT NULL REFERENCES step (id) DEFERRABLE INITIALLY DEFERRED,
  ticket INTEGER NOT NULL REFERENCES ticket (id) DEFERRABLE INITIALLY DEFERRED,
  name TEXT NOT NULL,
  from_state TEXT NOT NULL, -- '' for a new ticket
  to_state TEXT NOT NULL,
  PRIMARY KEY (ticket, step, from_state)
) STRICT, WITHOUT ROWID;
INSERT INTO "new move" ("step", "ticket", "name", "from_state", "to_state")
  SELECT "step", "ticket", "name", "from_state", "to_state" FROM "move";
DROP TABLE "result";
DROP TABLE "change_request";
DROP TABLE "llm_question";
DROP TABLE "chat_message";
DROP TABLE "move";
ALTER TABLE "new result" RENAME TO "result";
ALTER TABLE "new change_request" RENAME TO "change_request";
ALTER TABLE "new llm_question" RENAME TO "llm_question";
ALTER TABLE "new chat_message" RENAME TO "chat_message";
ALTER TABLE "new move" RENAME TO "move";
CREATE TABLE interference (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  ticket INTEGER NOT NULL REFERENCES ticket (id),
  what TEXT NOT NULL CHECK (what IN ('commits', 'closed', 'branch_deleted')),
  who TEXT NOT NULL,
  sha TEXT, -- what the branch is after the commits
  commits TEXT NOT NULL CHECK (json_type(commits) = 'array'), -- their titles
  question INTEGER REFERENCES result (id), -- the last one that asked you about it; NULL: you haven't been asked yet
  CHECK (what <> 'commits' OR sha IS NOT NULL)
) STRICT;
CREATE TABLE merged_by_hand (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  epic INTEGER NOT NULL UNIQUE REFERENCES ticket (id),
  who TEXT NOT NULL,
  sha TEXT NOT NULL, -- what it became in main
  passed_ci INTEGER NOT NULL CHECK (passed_ci IN (0, 1))
) STRICT;
CREATE TABLE approval_needed (
  id INTEGER PRIMARY KEY REFERENCES event (id),
  epic INTEGER NOT NULL REFERENCES ticket (id),
  instead_of TEXT NOT NULL CHECK (instead_of IN ('none', 'owner')) -- what `ticket.approval` was before
) STRICT;
CREATE INDEX result_ticket ON result (ticket, visit);
CREATE INDEX interference_ticket ON interference (ticket);
CREATE INDEX approval_needed_epic ON approval_needed (epic);
CREATE INDEX llm_question_ticket ON llm_question (ticket, visit);
CREATE INDEX llm_question_comment ON llm_question (comment);
CREATE INDEX chat_message_thread ON chat_message (thread);
CREATE INDEX chat_message_channel ON chat_message (channel);
CREATE INDEX chat_message_ticket ON chat_message (ticket);
CREATE INDEX chat_message_replaces ON chat_message (replaces);
CREATE INDEX chat_message_author ON chat_message (author);
CREATE INDEX chat_message_used ON chat_message (ticket) WHERE used_as IS NOT NULL;
CREATE INDEX move_step ON move (step);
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
CREATE VIEW mergeable AS SELECT t.id AS ticket, t.level, t.visit, r.sha, r.base FROM ticket t
  JOIN passed p ON p.ticket = t.id AND p.who = iif(t.level = 'epic' OR t.requires_ci, 'ci', 'qa_lead')
  JOIN result r ON r.id = p.result AND r.late = 0;
CREATE VIEW chat_follows AS
  SELECT author AS employee, thread, ticket FROM chat_message
  UNION ALL
  SELECT t.employee, m.thread, m.ticket FROM chat_tag t JOIN chat_message m ON m.id = t.message
  UNION ALL
  SELECT employee, NULL, ticket FROM work WHERE ended IS NULL;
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
      AND name NOT IN ('merged', 'main-moved', 'needs-approval', 'interfered', 'merged-by-hand');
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
          WHEN name = 'interfered' THEN iif(OLD.counts_as = 'release', 'ci', OLD.counts_as)
          ELSE OLD.state
        END);
  -- Blocked belongs to the visit it interrupts, and an answer can continue that one
  SELECT RAISE (ABORT, 'a-new-state-is-a-new-visit') FROM move
    WHERE step = NEW.step AND ticket = NEW.id AND from_state = OLD.state AND NEW.visit <> NEW.step
      AND NOT (NEW.visit = OLD.visit AND (NEW.state = 'blocked' OR name = 'answered'));
END;
CREATE TRIGGER ticket_stays_in_its_epic BEFORE UPDATE OF id, level, parent, epic ON ticket BEGIN
  SELECT RAISE (ABORT, 'ticket-is-in-its-epic');
END;
CREATE TRIGGER ticket_is_kept BEFORE DELETE ON ticket BEGIN SELECT RAISE (ABORT, 'tickets-are-kept'); END;
CREATE TRIGGER move_is_allowed BEFORE INSERT ON move BEGIN
  SELECT RAISE (ABORT, 'history-only-grows') WHERE EXISTS (SELECT 1 FROM step WHERE id = NEW.step);
  SELECT RAISE (ABORT, 'history-is-what-happened')
    WHERE NEW.from_state <> coalesce((SELECT state FROM ticket WHERE id = NEW.ticket), '');
  -- a blocked ticket is blocked again when somebody else changes its merge request
  SELECT RAISE (ABORT, 'a-move-changes-the-state')
    WHERE NEW.to_state = NEW.from_state AND NOT (NEW.name = 'interfered' AND NEW.from_state = 'blocked');
END;
CREATE TRIGGER step_is_checked AFTER INSERT ON step BEGIN
  SELECT RAISE (ABORT, 'one-epic-in-a-step') FROM ticket WHERE step = NEW.id AND epic <> NEW.epic;
  SELECT RAISE (ABORT, 'history-is-what-happened') FROM move m JOIN ticket t ON t.id = m.ticket
    WHERE m.step = NEW.id AND (t.step <> NEW.id OR t.state = m.from_state AND m.name <> 'interfered');
  SELECT RAISE (ABORT, 'history-is-what-happened')
    WHERE NOT EXISTS (SELECT 1 FROM move WHERE step = NEW.id AND name = NEW.name);
  -- An epic that somebody else merged is done as it was. Only what is open below it still has to be closed.
  SELECT RAISE (ABORT, 'somebody-merged-it') FROM move m
    WHERE m.step = NEW.id AND m.name = 'merged-by-hand' AND NOT EXISTS (
      SELECT 1 FROM merged_by_hand WHERE epic = m.ticket);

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
      AND (p.counts_as <> 'in_progress' OR e.counts_as <> 'in_progress');

  SELECT RAISE (ABORT, 'CancelledIsClosed') FROM ticket p JOIN ticket t ON t.parent = p.id OR t.epic = p.id AND t.id <> p.id
    WHERE p.epic = NEW.epic AND p.state = 'cancelled' AND t.epic = NEW.epic AND t.state NOT IN ('done', 'cancelled');
  SELECT RAISE (ABORT, 'NothingOpenInReview') FROM ticket e JOIN ticket t ON t.epic = e.id
    WHERE e.id = NEW.epic AND e.counts_as IN ('product_review', 'code_review', 'qa_review', 'ci', 'release', 'done')
      AND t.level = 'task' AND t.state NOT IN ('done', 'cancelled');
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
      AND NOT (t.level = 'epic' AND NEW.name = 'merged-by-hand') AND NOT EXISTS (
      SELECT 1 FROM result r JOIN mergeable m USING (ticket, sha) WHERE r.ticket = t.id AND r.kind = 'merge'
        AND r.ok = 1 AND r.late = 0);
  SELECT RAISE (ABORT, 'MergedOnLatestMain') FROM ticket e
    WHERE e.step = NEW.id AND e.state = 'done' AND e.level = 'epic' AND NEW.name <> 'merged-by-hand' AND NOT EXISTS (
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
CREATE TRIGGER version_is_allowed BEFORE INSERT ON version BEGIN
  SELECT RAISE (ABORT, 'versions-count-up')
    WHERE NEW.number <> (SELECT coalesce(max(number), 0) + 1 FROM version WHERE ticket = NEW.ticket);
  SELECT RAISE (ABORT, 'what-was-handed-in-stays') WHERE NEW.event <> (SELECT max(id) FROM event);
  -- before the epic starts, and in the product manager's review
  SELECT RAISE (ABORT, 'StoryChangesOnlyInReview') FROM ticket t JOIN ticket e ON e.id = t.epic
    WHERE t.id = NEW.ticket AND t.level <> 'task'
      AND NOT (t.counts_as IN ('backlog', 'ready') AND e.counts_as IN ('backlog', 'ready'))
      AND NOT (t.counts_as = 'product_review' AND e.counts_as = 'product_review' AND NOT EXISTS (
        SELECT 1 FROM ticket WHERE epic = e.id AND level = 'task' AND state NOT IN ('done', 'cancelled')));
  SELECT RAISE (ABORT, 'PlanIsFixed') FROM ticket t LEFT JOIN result q ON q.id = t.question
    WHERE t.id = NEW.ticket AND t.level = 'task' AND NEW.number > 1
      AND NOT (t.state = 'blocked' AND t.came_from = 'in_progress' AND 'dev_lead' IS coalesce(
        (SELECT to_role FROM passed_on WHERE question = q.id ORDER BY id DESC LIMIT 1), q.asked));
  -- a task has its plan from the beginning
  SELECT RAISE (ABORT, 'PlanIsFixed') FROM ticket t
    WHERE t.id = NEW.ticket AND t.level = 'task' AND NEW.number = 1
      AND (NEW.event <> t.step OR EXISTS (SELECT 1 FROM step WHERE id = t.step));
END;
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
CREATE TRIGGER merge_is_allowed BEFORE INSERT ON result WHEN NEW.kind = 'merge' AND NEW.ok = 1 AND NEW.late = 0 BEGIN
  SELECT RAISE (ABORT, 'MergedIsWhatPassed') FROM ticket t
    WHERE t.id = NEW.ticket AND t.visit = NEW.visit AND t.state = 'release'
      AND NOT EXISTS (SELECT 1 FROM mergeable WHERE ticket = t.id AND sha = NEW.sha);
  SELECT RAISE (ABORT, 'MergedOnLatestMain') FROM ticket t JOIN mergeable m ON m.ticket = t.id
    WHERE t.id = NEW.ticket AND t.visit = NEW.visit AND t.state = 'release' AND t.level = 'epic'
      AND NEW.base IS NOT m.base AND NEW.other_main = 0;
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
CREATE TRIGGER llm_question_asks_something BEFORE INSERT ON llm_question BEGIN
  SELECT RAISE (ABORT, 'a-question-asks-something') WHERE NEW.transitions = '[]' AND NEW.comment IS NULL;
END;
CREATE TRIGGER chat_message_is_allowed BEFORE INSERT ON chat_message BEGIN
  SELECT RAISE (ABORT, 'a-thread-stays-in-its-channel') WHERE NEW.thread <> NEW.id AND NOT EXISTS (
    SELECT 1 FROM chat_message WHERE id = NEW.thread AND thread = id AND channel = NEW.channel);
  SELECT RAISE (ABORT, 'a-correction-is-by-the-same-author') WHERE NEW.replaces IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM chat_message
    WHERE id = NEW.replaces AND author = NEW.author AND thread IS NEW.thread AND ticket IS NEW.ticket);
END;
CREATE TRIGGER chat_tag_is_part_of_its_message BEFORE INSERT ON chat_tag BEGIN
  SELECT RAISE (ABORT, 'a-message-stays') WHERE NEW.message <> (SELECT max(id) FROM event);
END;
CREATE TRIGGER chat_epic_is_part_of_its_epic BEFORE INSERT ON chat_epic BEGIN
  SELECT RAISE (ABORT, 'what-was-handed-in-stays') FROM version
    WHERE ticket = NEW.epic AND number = 1 AND event <> (SELECT max(id) FROM event);
END;
CREATE TRIGGER run_lets_go AFTER UPDATE OF ended ON run WHEN NEW.ended IS NOT NULL BEGIN
  DELETE FROM chat_holds WHERE run = NEW.id;
END;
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
CREATE TRIGGER agreement_u BEFORE UPDATE ON agreement BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER agreement_d BEFORE DELETE ON agreement BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER result_u BEFORE UPDATE ON result BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER result_d BEFORE DELETE ON result BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER rule_test_u BEFORE UPDATE ON rule_test BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER rule_test_d BEFORE DELETE ON rule_test BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER main_version_u BEFORE UPDATE ON main_version BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER main_version_d BEFORE DELETE ON main_version BEGIN SELECT RAISE (ABORT, 'what-was-handed-in-stays'); END;
CREATE TRIGGER finding_u BEFORE UPDATE OF id, event, ticket, what, place, fix, needs_plan, conflicts, protected ON finding BEGIN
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
CREATE TRIGGER interference_u BEFORE UPDATE OF id, ticket, what, who, sha, commits ON interference BEGIN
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
CREATE TRIGGER change_request_u BEFORE UPDATE OF id, epic, kind, author, text, news ON change_request BEGIN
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
CREATE TRIGGER chat_wake_u BEFORE UPDATE ON chat_wake
WHEN OLD.dropped IS NOT NULL OR NEW.dropped IS NULL
  OR (NEW.message, NEW.employee, NEW.why, NEW.call) IS NOT (OLD.message, OLD.employee, OLD.why, OLD.call)
BEGIN
  SELECT RAISE (ABORT, 'history-only-grows');
END;
CREATE TRIGGER chat_wake_d BEFORE DELETE ON chat_wake BEGIN SELECT RAISE (ABORT, 'history-only-grows'); END;
