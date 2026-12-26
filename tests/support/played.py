"""Plays a script on a database of a test, and looks at what has to be true after every one of them."""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from swarm_cafe.core.core import Core
from swarm_cafe.store.db import Store
from swarm_cafe.workflow.types import FINAL
from tests.support.team import Script, play


@dataclass(frozen=True)
class Played:
    core: Core
    script: Script

    @property
    def store(self) -> Store:
        return self.core._store

    def all(self, query: str, *values: Any) -> list[tuple[Any, ...]]:
        with self.store.transaction() as con:
            return [tuple(row) for row in con.execute(query, values)]

    def steps(self) -> list[tuple[str, str]]:
        """The level of each ticket that moved, and the transition."""
        return self.all("SELECT t.level, s.name FROM step s JOIN ticket t ON t.id = s.ticket ORDER BY s.id")


type Plays = Callable[[str, Script], Played]


def check(played: Played) -> None:
    script = played.script
    assert played.all("SELECT ticket, transition, assumption FROM refusal") == []
    ends = [state for (state,) in played.all("SELECT state FROM ticket WHERE level = 'epic' ORDER BY id")]
    assert ends == [epic.ends for epic in script.epics]
    assert {state for (state,) in played.all("SELECT state FROM ticket")} <= FINAL
    assert played.core.waiting() == []
    missing = Counter(script.shows) - Counter(f"{level} {name}" for level, name in played.steps())
    assert not missing, f"steps that were taken too seldom: {dict(missing)}"
    # every move is sent, and every question, each of them once
    sent = "SELECT event, json_extract(payload, '$.ticket') FROM outbox WHERE kind = 'moved' ORDER BY 1, 2"
    assert played.all(sent) == played.all("SELECT step, ticket FROM move ORDER BY 1, 2")
    blocked = "SELECT count(*) FROM move WHERE to_state = 'blocked'"
    ((asked,), (passed_on,)) = (*played.all(blocked), *played.all("SELECT count(*) FROM passed_on"))
    assert played.all("SELECT count(*) FROM outbox WHERE kind = 'question'") == [(asked + passed_on,)]


TIMES = {
    ("event", "at"),
    ("outbox", "sent_at"),
    ("run", "started"),
    ("run", "ended"),
    ("pause", "until"),
    ("provider_wait", "until"),
}


def saved(store: Store) -> dict[str, list[tuple[Any, ...]]]:
    """Everything that is in the database, apart from the times: the clock of a test starts again with every core."""
    with store.transaction() as con:
        tables = [row[0] for row in con.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")]
        columns = {table: [row["name"] for row in con.execute(f"PRAGMA table_info({table})")] for table in tables}
        return {
            table: [tuple(row) for row in con.execute(f"SELECT {', '.join(names)} FROM {table}")]
            for table in tables
            if (names := [name for name in columns[table] if (table, name) not in TIMES])
        }


def run(core: Core, script: Script) -> Played:
    play(core, script)
    played = Played(core, script)
    check(played)
    return played
