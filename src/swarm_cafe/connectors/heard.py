"""What the GitHub connector has heard and done, in a small file of its own.

The thread that asks GitHub writes here, and the swarm's loop reads it without ever waiting for the network. What is
about to be written on GitHub is saved here before, so after a crash it's known what to look for.
"""

import json
import sqlite3
import threading
from collections.abc import Collection, Generator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from swarm_cafe.connectors.merge_requests import (
    Approvals,
    ChangesRequested,
    Checks,
    Comment,
    Interfered,
    Merged,
    News,
    Withdrawn,
)

_TABLES = """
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
type What = Comment | ChangesRequested | Withdrawn | Approvals | Merged | Interfered
type Source = Literal["comment", "line", "review"]
_KINDS: dict[str, type[What]] = {
    "comment": Comment,
    "changes_requested": ChangesRequested,
    "withdrawn": Withdrawn,
    "approvals": Approvals,
    "merged": Merged,
    "interfered": Interfered,
}
_NAMES = {kind: name for name, kind in _KINDS.items()}


@dataclass(frozen=True)
class Request:
    ticket: int
    draft: bool
    number: int | None
    branch: str
    commit: str
    pushed: str | None
    pushing: str | None
    state: Literal["open", "closed", "merged"]
    version: int
    told: tuple[str, ...]
    only_after: int
    ask_again: tuple[str, ...]

    @property
    def ours(self) -> set[str]:
        """What can be on the branch without anybody else having done something: during a push, the old commit too."""
        return {one for one in (self.pushed, self.pushing) if one is not None}


@dataclass(frozen=True)
class Found:
    """Where a piece of news comes from."""

    source: Source
    id: int
    what: What


class Heard:
    def __init__(self, path: Path | None):
        """None keeps it in memory."""
        self._lock = threading.RLock()
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(path or ":memory:", isolation_level=None, check_same_thread=False)
        self._con.execute("PRAGMA foreign_keys = ON")
        self._con.executescript(_TABLES)

    def close(self) -> None:
        with self._lock:
            self._con.close()

    # ---- requests ---------------------------------------------------------------------------------------------------

    def request(self, ticket: int) -> Request | None:
        found = self._requests("ticket = ?", ticket)
        return found[0] if found else None

    def watched(self) -> list[Request]:
        """Those with something to ask about. Without a number, there is only a branch so far."""
        return self._requests("state = 'open'")

    def will_push(self, ticket: int, draft: bool, branch: str, commit: str, now: datetime) -> None:
        """What is on the branch then counts as ours, whether the push ends well or not."""
        with self._transaction() as con:
            query = """INSERT INTO request (ticket, draft, branch, "commit", pushing, state)
                VALUES (?, ?, ?, ?, ?4, 'open') ON CONFLICT (ticket) DO UPDATE SET "commit" = excluded."commit",
                  pushing = excluded.pushing, state = 'open', has_ended = 0, version = version + 1"""
            con.execute(query, (ticket, int(draft), branch, commit))
            con.execute(
                "INSERT INTO checks VALUES (?, 'none', '[]', ?, '[]', '[]', NULL, NULL) ON CONFLICT DO NOTHING",
                (commit, now.isoformat()),
            )

    def is_there(self, ticket: int, commit: str | None) -> None:
        """What GitHub has on the branch, and it's ours."""
        self._change(ticket, "pushed = ?", commit)

    def pushed(self, ticket: int) -> None:
        self._change(ticket, "pushed = pushing, pushing = NULL, told = '[]'")

    def refused(self, ticket: int) -> None:
        """Somebody else's commits are there, so nothing was pushed."""
        self._change(ticket, 'pushing = NULL, "commit" = coalesce(pushed, "commit")')

    def numbered(self, ticket: int, number: int) -> None:
        """It's looked at from now on, unless it's merged."""
        self._change(ticket, "number = ?, state = iif(state = 'merged', state, 'open')", number)

    def ended(self, ticket: int) -> None:
        """It's closed, which is no news then. One that is merged stays so.

        A push whose answer was lost stays known, since its commit can be on the branch when it's opened again. So does
        what was told about somebody else's commits."""
        told = """(SELECT json_group_array(value) FROM (
            SELECT value FROM json_each(told) WHERE value != 'closed' UNION ALL SELECT 'closed'))"""
        self._change(ticket, f"state = iif(state = 'merged', state, 'closed'), told = {told}")

    def has_ended(self, task: int) -> None:
        self._change(task, "has_ended = 1")

    def drafts(self) -> list[int]:
        """The tasks whose draft hasn't ended."""
        return [request.ticket for request in self._requests("draft AND NOT has_ended")]

    def only_later_approvals(self, ticket: int, after: int) -> None:
        self._change(ticket, "only_after = ?", after)

    def waits_for_approval(self, ticket: int) -> None:
        """So it's also told when none is needed, once more after each time that this is called."""
        self._change(ticket, "waits = 1")

    def ask_again(self, ticket: int, people: Collection[str]) -> None:
        self._change(ticket, "ask_again = ?", json.dumps(sorted(people)))

    # ---- news -------------------------------------------------------------------------------------------------------

    def listen(self, after: int) -> list[News]:
        with self._transaction() as con:
            query = "SELECT number, ticket, kind, what FROM news WHERE number > ? ORDER BY number"
            return [
                News(number, ticket, _what(kind, what)) for number, ticket, kind, what in con.execute(query, (after,))
            ]

    def dealt(self, ticket: int) -> set[tuple[Source, int]]:
        with self._transaction() as con:
            return set(con.execute("SELECT source, id FROM dealt WHERE ticket = ?", (ticket,)).fetchall())

    def deal(
        self, ticket: int, source: Source, id: int, what: What | None, *, with_lines: Collection[int] = ()
    ) -> None:
        """Nothing comes twice, whatever becomes of it there. None: it's no news.

        `with_lines`: comments on lines that this review consists of."""
        with self._transaction() as con:
            if con.execute("SELECT 1 FROM dealt WHERE source = ? AND id = ?", (source, id)).fetchone():
                return
            news = None if what is None else self._add(con, ticket, what)
            changes = int(isinstance(what, ChangesRequested))
            con.execute("INSERT INTO dealt VALUES (?, ?, ?, ?, ?)", (source, id, ticket, news, changes))
            for line in with_lines:
                query = "INSERT INTO dealt VALUES ('line', ?, ?, ?, 0) ON CONFLICT DO NOTHING"
                con.execute(query, (line, ticket, news))

    def asking_for_changes(self, ticket: int) -> set[int]:
        """The reviews that do, as far as it was told."""
        with self._transaction() as con:
            query = "SELECT id FROM dealt WHERE ticket = ? AND source = 'review' AND asks_for_changes"
            return {id for (id,) in con.execute(query, (ticket,))}

    def withdrawn(self, ticket: int, author: str, reviews: Collection[int]) -> None:
        with self._transaction() as con:
            for id in reviews:
                con.execute("UPDATE dealt SET asks_for_changes = 0 WHERE source = 'review' AND id = ?", (id,))
            self._add(con, ticket, Withdrawn(author))

    def origin(self, news: int) -> Found | None:
        with self._transaction() as con:
            query = """SELECT source, id, kind, what FROM dealt JOIN news ON news.number = dealt.news
                WHERE dealt.news = ? ORDER BY source = 'review' DESC"""
            found = con.execute(query, (news,)).fetchone()
        return None if found is None else Found(found[0], found[1], _what(found[2], found[3]))

    def approvals(self, seen: Request, what: Approvals) -> bool:
        """Only told when it's something new. When none are needed, that's only new after some were, or when the epic
        waits for one.

        False: the swarm has done something to the request since it was `seen`, so the answer is outdated."""
        with self._unchanged(seen) as con:
            if con is None:
                return False
            query = "SELECT approvals, waits FROM request WHERE ticket = ?"
            ((before, waits),) = con.execute(query, (seen.ticket,)).fetchall()
            told = None if before is None else Approvals(**json.loads(before))
            known = told == what if what.needed else not waits and (told is None or not told.needed)
            if known:
                return True
            query = "UPDATE request SET approvals = ?, waits = waits AND ? WHERE ticket = ?"
            con.execute(query, (_json(what), what.needed, seen.ticket))
            self._add(con, seen.ticket, what)
            return True

    def interfered(self, seen: Request, there: Sequence[Interfered]) -> None:
        """`seen`: as it was before GitHub was asked. When the swarm has done something to it since, the answer is
        outdated. `there`: all in which it isn't as the swarm left it. Only what is new of that is told."""
        now = {f"{what.what} {what.commit or ''}".strip(): what for what in there}
        with self._unchanged(seen) as con:
            if con is None or tuple(now) == seen.told:
                return
            con.execute("UPDATE request SET told = ? WHERE ticket = ?", (json.dumps(list(now)), seen.ticket))
            for name, what in now.items():
                if name not in seen.told:
                    self._add(con, seen.ticket, what)

    # ---- what the swarm writes there --------------------------------------------------------------------------------

    def will_write(self, id: str, ticket: int) -> bool:
        """False: GitHub has it already."""
        with self._transaction() as con:
            con.execute("INSERT INTO written VALUES (?, ?, NULL) ON CONFLICT DO NOTHING", (id, ticket))
            return con.execute("SELECT comment FROM written WHERE id = ?", (id,)).fetchone()[0] is None

    def wrote(self, id: str, source: Source, comment: int) -> None:
        with self._transaction() as con:
            con.execute("UPDATE written SET comment = ? WHERE id = ?", (comment, id))
            query = "INSERT INTO dealt SELECT ?, ?, ticket, NULL, 0 FROM written WHERE id = ? ON CONFLICT DO NOTHING"
            con.execute(query, (source, comment, id))

    def is_written(self, id: str, comment: int) -> bool:
        """Whether this comment is what the swarm has written with the ID, or is writing just now."""
        with self._transaction() as con:
            found = con.execute("SELECT comment FROM written WHERE id = ?", (id,)).fetchone()
        return found is not None and found[0] in (None, comment)

    # ---- merges -----------------------------------------------------------------------------------------------------

    def will_merge(self, id: str, ticket: int, commit: str) -> None:
        with self._transaction() as con:
            query = """INSERT INTO merge VALUES (?, ?, ?, NULL)
                ON CONFLICT (id) DO UPDATE SET "commit" = excluded."commit" WHERE landed IS NULL"""
            con.execute(query, (id, ticket, commit))

    def not_merged(self, id: str) -> None:
        with self._transaction() as con:
            con.execute("DELETE FROM merge WHERE id = ? AND landed IS NULL", (id,))

    def landed(self, id: str) -> str | None:
        with self._transaction() as con:
            found = con.execute("SELECT landed FROM merge WHERE id = ?", (id,)).fetchone()
        return found[0] if found else None

    def merged(
        self,
        ticket: int,
        commit: str,
        by: str | None,
        id: str | None = None,
        *,
        head: str | None = None,
        can_be_ours: bool = False,
    ) -> None:
        """Told once. `id`: that of our merge. `head`: the commit that was merged.

        `can_be_ours`: the swarm may have done it. It has when it had begun to merge that commit."""
        with self._transaction() as con:
            if id is not None:
                query = (
                    "INSERT INTO merge VALUES (?, ?, NULL, ?) ON CONFLICT (id) DO UPDATE SET landed = excluded.landed"
                )
                con.execute(query, (id, ticket, commit))
            began = 'SELECT 1 FROM merge WHERE ticket = ? AND "commit" = ?'
            if can_be_ours and con.execute(began, (ticket, head)).fetchone():
                by = None
            query = "UPDATE request SET state = 'merged', version = version + 1 WHERE ticket = ? AND state != 'merged'"
            # it can have been told just before the swarm noted that it opens the request again
            told = "SELECT 1 FROM news WHERE ticket = ? AND kind = 'merged' AND what ->> 'commit' = ?"
            if con.execute(query, (ticket,)).rowcount and not con.execute(told, (ticket, commit)).fetchone():
                self._add(con, ticket, Merged(commit, by, head))

    # ---- checks -----------------------------------------------------------------------------------------------------

    def checks(self, commit: str) -> Checks | None:
        with self._transaction() as con:
            query = 'SELECT state, failed, since, looked, required FROM checks WHERE "commit" = ?'
            found = con.execute(query, (commit,)).fetchone()
        if found is None:
            return None
        state, failed, since, looked, required = found
        there = commit, state, tuple[str, ...](json.loads(failed)), datetime.fromisoformat(since)
        return Checks(
            *there,
            looked=None if looked is None else datetime.fromisoformat(looked),
            required=None if required is None else tuple(json.loads(required)),
        )

    def started_again(self, commit: str) -> set[str]:
        with self._transaction() as con:
            return _started_again(con, commit)

    def checked(self, now: Checks, seen: Collection[tuple[str, str]], again: set[str]) -> None:
        """`since` only counts when something about the checks is new. `again`: what `started_again` said before. When
        the swarm has started some since, this is outdated."""
        there = json.dumps(sorted(seen))
        with self._transaction() as con:
            if _started_again(con, now.commit) != again:
                return
            query = """INSERT INTO checks ("commit", state, failed, since, seen, looked, required)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT ("commit") DO UPDATE SET state = excluded.state, failed = excluded.failed,
                  since = iif(seen = excluded.seen, since, excluded.since), seen = excluded.seen,
                  looked = excluded.looked, required = excluded.required"""
            looked = None if now.looked is None else now.looked.isoformat()
            required = None if now.required is None else json.dumps(now.required)
            given = (now.commit, now.state, json.dumps(now.failed), now.since.isoformat(), there, looked)
            con.execute(query, (*given, required))

    def waits_for_checks(self, commit: str, now: datetime) -> None:
        """From now on, as long as none has appeared."""
        with self._transaction() as con:
            con.execute(
                """UPDATE checks SET since = ? WHERE "commit" = ? AND state = 'none'""", (now.isoformat(), commit)
            )

    def will_run_again(self, commit: str, checks: Collection[str], now: datetime) -> None:
        """Until GitHub shows the new ones, these don't count as failed."""
        with self._transaction() as con:
            query = """UPDATE checks SET state = 'running', failed = '[]', since = ?, started_again = ?
                WHERE "commit" = ?"""
            con.execute(query, (now.isoformat(), json.dumps(sorted(checks)), commit))

    def has_run_again(self, commit: str, now: datetime) -> None:
        """The same for all that had failed when GitHub was asked last. A look that began before is outdated."""
        with self._lock:
            query = """SELECT seen FROM checks WHERE "commit" = ? AND state = 'failed'"""
            found = self._con.execute(query, (commit,)).fetchone()
            if found is not None:
                self.will_run_again(commit, [id for id, state in json.loads(found[0]) if state == "failed"], now)

    # ---- its file ---------------------------------------------------------------------------------------------------

    def _requests(self, which: str, *values: object) -> list[Request]:
        query = f"""SELECT ticket, draft, number, branch, "commit", pushed, pushing, state, version, told, only_after,
            ask_again FROM request WHERE {which} ORDER BY ticket"""
        with self._transaction() as con:
            return [_request(*row) for row in con.execute(query, values)]

    def _change(self, ticket: int, how: str, *values: object) -> None:
        with self._transaction() as con:
            con.execute(f"UPDATE request SET {how}, version = version + 1 WHERE ticket = ?", (*values, ticket))

    def _add(self, con: sqlite3.Connection, ticket: int, what: What) -> int:
        query = "INSERT INTO news (ticket, kind, what) VALUES (?, ?, ?) RETURNING number"
        ((number,),) = con.execute(query, (ticket, _NAMES[type(what)], _json(what))).fetchall()
        return number

    @contextmanager
    def _unchanged(self, seen: Request) -> Generator[sqlite3.Connection | None]:
        """None when the swarm has done something to the request since."""
        with self._transaction() as con:
            ((version,),) = con.execute("SELECT version FROM request WHERE ticket = ?", (seen.ticket,)).fetchall()
            yield con if version == seen.version else None

    @contextmanager
    def _transaction(self) -> Generator[sqlite3.Connection]:
        with self._lock:
            self._con.execute("BEGIN IMMEDIATE")
            try:
                yield self._con
            except BaseException:
                self._con.execute("ROLLBACK")
                raise
            self._con.execute("COMMIT")


def _started_again(con: sqlite3.Connection, commit: str) -> set[str]:
    found = con.execute('SELECT started_again FROM checks WHERE "commit" = ?', (commit,)).fetchone()
    return set(json.loads(found[0])) if found else set()


def _json(what: What) -> str:
    return json.dumps(asdict(what))


def _what(kind: str, there: str) -> What:
    values = json.loads(there)
    if kind == "interfered":
        values["commits"] = tuple(values["commits"])
    return _KINDS[kind](**values)


def _request(ticket: int, draft: int, *others: Any) -> Request:
    told, only_after, ask_again = others[-3:]
    lists = {"told": tuple(json.loads(told)), "ask_again": tuple(json.loads(ask_again))}
    return Request(ticket, bool(draft), *others[:-3], only_after=only_after, **lists)
