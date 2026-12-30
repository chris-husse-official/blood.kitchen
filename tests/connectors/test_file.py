"""The file of a connector, and what happens to one from before a project could have several repositories."""

import sqlite3
from pathlib import Path

import pytest

from swarm_cafe.connectors import heard, stand_in
from swarm_cafe.connectors.heard import Heard, heard_in
from swarm_cafe.connectors.merge_requests import Blocked, Comment, MergedAs, News
from swarm_cafe.connectors.stand_in import StandIn, requests_in

# what these files were before
_GITHUB = """
-- the pull request of an epic, or of a task as a draft
CREATE TABLE IF NOT EXISTS request (
  ticket INTEGER PRIMARY KEY,
  draft INTEGER NOT NULL CHECK (draft IN (0, 1)),
  number INTEGER UNIQUE,                 -- GitHub's; null until it's known
  branch TEXT NOT NULL,
  "commit" TEXT NOT NULL,                -- what the swarm wants on the branch
  pushed TEXT,                           -- what it has put there last
  pushing TEXT,                          -- what it's putting there now, or was when it was killed
  state TEXT NOT NULL CHECK (state IN ('open', 'closed', 'merged')),
  version INTEGER NOT NULL DEFAULT 1,    -- a higher one after everything that the swarm does to it
  told TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(told)),  -- how it isn't as the swarm left it, as told last
  approvals TEXT CHECK (json_valid(approvals)),   -- as told last
  waits INTEGER NOT NULL DEFAULT 0 CHECK (waits IN (0, 1)),  -- for an approval, or to hear that none is needed
  only_after INTEGER NOT NULL DEFAULT 0, -- approvals up to this review don't count
  ask_again TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(ask_again)),  -- people who still have to be asked
  has_ended INTEGER NOT NULL DEFAULT 0 CHECK (has_ended IN (0, 1))  -- a draft that has left nothing there
) STRICT;
CREATE TABLE IF NOT EXISTS news (
  number INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket INTEGER NOT NULL REFERENCES request (ticket),
  kind TEXT NOT NULL,
  what TEXT NOT NULL CHECK (json_valid(what))
) STRICT;
-- GitHub's IDs of all that was looked at. What doesn't count is here too, without a word of it
CREATE TABLE IF NOT EXISTS dealt (
  source TEXT NOT NULL CHECK (source IN ('comment', 'line', 'review')),
  id INTEGER NOT NULL,
  ticket INTEGER NOT NULL REFERENCES request (ticket),
  news INTEGER REFERENCES news (number),
  asks_for_changes INTEGER NOT NULL DEFAULT 0 CHECK (asks_for_changes IN (0, 1)),  -- and isn't withdrawn
  PRIMARY KEY (source, id)
) STRICT;
-- what the swarm says there itself
CREATE TABLE IF NOT EXISTS written (
  id TEXT PRIMARY KEY,
  ticket INTEGER NOT NULL REFERENCES request (ticket),
  comment INTEGER                        -- null until GitHub has it
) STRICT;
CREATE TABLE IF NOT EXISTS merge (
  id TEXT PRIMARY KEY,
  ticket INTEGER NOT NULL REFERENCES request (ticket),
  "commit" TEXT,                         -- what the swarm has asked to merge; null when it has only found the merge
  landed TEXT                            -- what main became; null while nobody knows
) STRICT;
CREATE TABLE IF NOT EXISTS checks (
  "commit" TEXT PRIMARY KEY,
  state TEXT NOT NULL,
  failed TEXT NOT NULL CHECK (json_valid(failed)),
  since TEXT NOT NULL,
  seen TEXT NOT NULL CHECK (json_valid(seen)),      -- each check with its state, to notice a change
  started_again TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(started_again)),  -- failed ones that run again
  looked TEXT,                           -- when GitHub said so last
  required TEXT CHECK (json_valid(required))        -- the checks that main required then
) STRICT;
"""
_STAND_IN = """
CREATE TABLE IF NOT EXISTS request (
  number INTEGER PRIMARY KEY,
  epic INTEGER NOT NULL UNIQUE,
  title TEXT NOT NULL,
  text TEXT NOT NULL,
  "commit" TEXT NOT NULL,
  base TEXT NOT NULL,
  merged TEXT
) STRICT;
CREATE TABLE IF NOT EXISTS news (
  number INTEGER PRIMARY KEY AUTOINCREMENT,
  epic INTEGER NOT NULL REFERENCES request (epic),
  kind TEXT NOT NULL CHECK (kind IN ('comment', 'approvals', 'merged')),
  what TEXT NOT NULL CHECK (json_valid(what))
) STRICT;
CREATE TABLE IF NOT EXISTS reply (
  id TEXT PRIMARY KEY,
  epic INTEGER NOT NULL REFERENCES request (epic),
  news INTEGER NOT NULL REFERENCES news (number),
  text TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS merge (
  id TEXT PRIMARY KEY,
  epic INTEGER NOT NULL REFERENCES request (epic),
  "commit" TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS closed (
  epic INTEGER PRIMARY KEY REFERENCES request (epic)
) STRICT;
CREATE TABLE IF NOT EXISTS draft (
  number INTEGER PRIMARY KEY,
  task INTEGER NOT NULL UNIQUE,
  title TEXT NOT NULL,
  "commit" TEXT NOT NULL,
  closed INTEGER NOT NULL DEFAULT 0 CHECK (closed IN (0, 1))
) STRICT;
"""


def _older(path: Path, tables: str, *rows: str) -> dict[str, list[tuple[object, ...]]]:
    with sqlite3.connect(path) as con:
        con.executescript(tables)
        for row in rows:
            con.execute(row)
    con.close()
    return _what_is_in(path)


def _what_is_in(path: Path) -> dict[str, list[tuple[object, ...]]]:
    """Without the repository, which has to be "shop" everywhere."""
    found: dict[str, list[tuple[object, ...]]] = {}
    con = sqlite3.connect(path)
    for (table,) in con.execute("SELECT name FROM sqlite_schema WHERE type = 'table'").fetchall():
        columns = [name for (name,) in con.execute("SELECT name FROM pragma_table_info(?)", (table,))]
        if "repository" in columns:
            assert con.execute(f"SELECT DISTINCT repository FROM {table}").fetchall() == [("shop",)], table
            columns.remove("repository")
        listed = ", ".join(f'"{column}"' for column in columns)
        found[table] = sorted(con.execute(f"SELECT {listed} FROM {table}").fetchall(), key=repr)
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    con.close()
    return found


_HEARD = (
    """INSERT INTO request (ticket, draft, number, branch, "commit", pushed, state)
        VALUES (1, 0, 7, 'swarm/epic-1', 'c1', 'c1', 'open'), (2, 1, NULL, 'swarm/task-2', 'c2', NULL, 'closed')""",
    """INSERT INTO news VALUES (3, 1, 'comment', '{"author": "bob", "text": "Why?"}')""",
    "INSERT INTO dealt VALUES ('comment', 11, 1, 3, 0), ('review', 12, 1, NULL, 1)",
    "INSERT INTO written VALUES ('reply-1', 1, 13)",
    "INSERT INTO merge VALUES ('epic-1-merge', 1, 'c1', 'm1')",
    """INSERT INTO checks ("commit", state, failed, since, seen)
        VALUES ('c1', 'none', '[]', '2026-12-27T12:00:00+00:00', '[]')""",
)
_REQUESTS = (
    "INSERT INTO request VALUES (4, 1, 'An epic', 'Its text', 'c1', 'b1', NULL), (5, 2, 'Two', '', 'c2', 'b1', 'c2')",
    """INSERT INTO news VALUES (3, 1, 'comment', '{"author": "bob", "text": "Why?"}')""",
    "INSERT INTO reply VALUES ('reply-1', 1, 3, 'Because.')",
    "INSERT INTO merge VALUES ('epic-2-merge', 2, 'c2')",
    "INSERT INTO closed VALUES (1)",
    "INSERT INTO draft VALUES (1, 9, 'A task', 'c3', 0)",
)


def test_an_older_file_of_github_keeps_everything(tmp_path: Path):
    path = tmp_path / "github.db"
    before = _older(path, _GITHUB, *_HEARD)
    assert all(before.values())
    for _ in range(2):  # opening it again changes nothing
        file = heard_in(path, "shop")
        there = Heard(file, "shop")
        assert there.listen(0) == [News(3, 1, Comment("bob", "Why?"), "shop")]
        assert Heard(file, "api").listen(0) == [] and there.landed("epic-1-merge") == "m1"
        file.close()
        now = _what_is_in(path)
        assert [row[-1] for row in now["checks"]] == ["[]"]  # which is new: no check is from before another push
        assert now | {"checks": [row[:-1] for row in now["checks"]]} == before


def test_an_older_file_of_the_stand_in_keeps_everything(tmp_path: Path):
    path = tmp_path / "merge-requests.db"
    before = _older(path, _STAND_IN, *_REQUESTS)
    assert all(before.values())
    for _ in range(2):
        file = requests_in(path, "shop")
        there = StandIn(file, "shop", lambda new, old: Blocked("no"))
        assert there.listen(0) == [News(3, 1, Comment("bob", "Why?"), "shop")] and there.drafts() == [9]
        assert there.landed(2) == MergedAs("c2") and [one.closed for one in there.opened()] == [True, False]
        file.close()
        assert _what_is_in(path) == before
    file = requests_in(path, "shop")
    StandIn(file, "shop", lambda new, old: None).comment(1, "bob", "And now?")
    assert [one.number for one in stand_in.news_of_all(file, 0)] == [3, 4]  # no number is used twice
    file.close()


def test_a_file_that_cannot_be_brought_up_to_date_stays_as_it_is(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    path = tmp_path / "github.db"
    before = _older(path, _GITHUB, *_HEARD)
    monkeypatch.setattr(heard, "_TABLES", heard._TABLES.replace("'comment', 'line', 'review'", "'line'"))
    with pytest.raises(sqlite3.IntegrityError):
        heard_in(path, "shop")
    assert _what_is_in(path) == before
