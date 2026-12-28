"""Databases that were recorded in the middle of an epic: they are migrated, and the epic goes on."""

import json
import sqlite3
from collections.abc import Callable, Generator
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from migrations.operations import plan, read
from migrations.trial import compare, expected
from swarm_cafe.chat.search import refill
from swarm_cafe.store.db import Store
from swarm_cafe.store.migrating import bring_up_to_date
from swarm_cafe.store.versions import CHAIN, Chain
from tests.migrations.conftest import CHAINS, EXAMPLE
from tests.support.played import run, saved
from tests.support.recorded import FOLDER, LARGEST, MOMENTS, moments, record, unpack
from tests.support.scripts import RECORDED
from tests.support.team import open_core

NOW = datetime(2026, 1, 5, tzinfo=UTC)
# the example only follows version 1
CASES = [(moment, name) for name in CHAINS for moment in moments() if name == "ours" or moment.startswith("0001/")]
each_case = pytest.mark.parametrize(("moment", "name"), CASES)


def migrated(moment: str, chain: Chain, path: Path) -> Path:
    """As `serve` does it."""
    unpack(moment, path)
    bring_up_to_date(path, path.parent / "copies", NOW, refill=refill, chain=chain)
    return path


def rows(path: Path) -> list[str]:
    with closing(sqlite3.connect(path)) as con:
        return list(con.iterdump())


@pytest.mark.slow
@pytest.mark.migrations
@each_case
@pytest.mark.rule("R11.1-1")
def test_everything_in_a_recorded_database_is_still_there(moment: str, name: str, tmp_path: Path):
    """Version by version, each compared with what its operations say, and then all at once with the same end."""
    chain, path = CHAINS[name], tmp_path / "steps.db"
    unpack(moment, path)
    with closing(sqlite3.connect(path, isolation_level=None)) as con:
        for number in chain.way(int(moment.split("/")[0])):
            before, operations = read((chain.folder / f"{number:04}.yaml").read_text(encoding="utf-8"))
            what = plan(chain.snapshot(before), chain.snapshot(number), operations)
            wanted = expected(con, what)
            assert sum(rows.total() for rows in wanted.values()) > 100
            con.execute("PRAGMA foreign_keys = OFF")
            con.execute("BEGIN")
            for statement in chain.script(number):
                con.execute(statement)
            con.execute("COMMIT")
            assert compare(con, what, wanted, chain.snapshot(number)) == []
    assert rows(migrated(moment, chain, tmp_path / "swarm.db")) == rows(path)


def without_new_columns(store: Store, there: dict[str, list[tuple[Any, ...]]]) -> dict[str, list[tuple[Any, ...]]]:
    """What is saved in the tables and columns that the code knows. The example has more, which stay as they started."""
    new = {"version": ("size", "normal"), "ticket": ("example", None)}
    assert there.pop("example") == []
    with store.transaction() as con:
        for table, (column, start) in new.items():
            place = [row["name"] for row in con.execute(f"PRAGMA table_info({table})")].index(column)
            assert {row[place] for row in there[table]} == {start}
            there[table] = [row[:place] + row[place + 1 :] for row in there[table]]
    return there


# the transitions that the code asks about since version 2, and that none of the recorded steps took
SINCE_2 = {"merged-by-hand", "interfered", "import-wanted", "drop-wanted", "reopen-wanted"}
SINCE_2 |= {"mr-changes-requested", "needs-explanation"}


def begun_in_version_1(
    store: Store, end: dict[str, list[tuple[Any, ...]]], last: int
) -> dict[str, list[tuple[Any, ...]]]:
    """The same end when everything up to the event `last` was saved in version 1: no result says where CI ran, and no
    step was asked about a transition that came later. Whatever is saved after that is as in a new database."""

    def before(table: str, column: str, value: Callable[[Any], Any]) -> list[tuple[Any, ...]]:
        with store.transaction() as con:
            place = [row["name"] for row in con.execute(f"PRAGMA table_info({table})")].index(column)
        return [
            (*row[:place], value(row[place]), *row[place + 1 :]) if row[0] <= last else row  # the id comes first
            for row in end[table]
        ]

    def known(asked: str) -> str:
        answers = json.loads(asked)
        assert not any(answers[name]["applies"] for name in SINCE_2 & answers.keys())
        return json.dumps({name: answer for name, answer in answers.items() if name not in SINCE_2})

    return end | {"result": before("result", "tested", lambda _: None), "step": before("step", "asked", known)}


@pytest.fixture(scope="module")
def expected_end(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[tuple[Any, ...]]]:
    """Of the same epic, played from its beginning on a new database."""
    with open_core(tmp_path_factory.mktemp("expected") / "swarm.db", RECORDED) as core:
        return saved(run(core, RECORDED).store)


@pytest.mark.slow
@pytest.mark.migrations
@each_case
@pytest.mark.rule("R11.1-2")
def test_the_epic_goes_on_after_the_migration(
    moment: str, name: str, tmp_path: Path, expected_end: dict[str, list[tuple[Any, ...]]]
):
    chain = CHAINS[name]
    if chain is EXAMPLE and CHAIN.last() > 1:
        pytest.skip("today's code may need columns that our own versions have by now, and the example doesn't")
    path = migrated(moment, chain, tmp_path / "swarm.db")
    with closing(sqlite3.connect(path)) as con:
        [last] = con.execute("SELECT max(id) FROM event").fetchone()
    with open_core(path, RECORDED, chain=chain) as core:
        there = saved(run(core, RECORDED).store)
        if chain is EXAMPLE:
            there = without_new_columns(core._store, there)
        elif moment.startswith("0001/"):
            expected_end = begun_in_version_1(core._store, expected_end, last)
        assert there == expected_end


@pytest.fixture(params=CHAINS)
def con(request: pytest.FixtureRequest, tmp_path: Path) -> Generator[sqlite3.Connection]:
    """A migrated database in which a task was just built."""
    path = migrated("0001/task-built", CHAINS[request.param], tmp_path / "swarm.db")
    with closing(sqlite3.connect(path, isolation_level=None)) as con:
        con.execute("PRAGMA foreign_keys = ON")
        yield con


EVENT = "INSERT INTO event (at) VALUES ('2026')"
RUN = """INSERT INTO run (id, work, ticket, employee, role, provider, model, file, started)
  SELECT (SELECT max(id) FROM event), id, ticket, employee, role, 'claude', 'opus', 'run.ndjson', '2026'
  FROM work WHERE ticket = :task LIMIT 1"""
MOVE = """INSERT INTO move SELECT (SELECT max(id) FROM event), id, 'jumped', state, 'done' FROM ticket
  WHERE id = :task"""
JUMP = "UPDATE ticket SET state = 'done', step = (SELECT max(id) FROM event) WHERE id = :task"
REFUSED = {  # the last statement is the one that's refused
    "a changed message": (["UPDATE chat_message SET text = 'I never said that'"], "a-message-stays"),
    "a deleted ticket": (["DELETE FROM ticket WHERE id = :task"], "tickets-are-kept"),
    "a move that isn't defined": ([EVENT, MOVE, JUMP], "move-is-defined"),
    "a second open run": ([EVENT, RUN, EVENT, RUN], "UNIQUE constraint failed: run.work"),
}


@pytest.mark.slow
@pytest.mark.migrations
@pytest.mark.parametrize("what", REFUSED)
def test_the_triggers_still_refuse_what_they_should(what: str, con: sqlite3.Connection):
    statements, reason = REFUSED[what]
    [task] = con.execute("SELECT ticket FROM move WHERE name = 'built' AND to_state = 'code_review'").fetchone()
    con.execute("BEGIN")
    for statement in statements[:-1]:
        con.execute(statement, {"task": task})
    with pytest.raises(sqlite3.IntegrityError) as refused:
        con.execute(statements[-1], {"task": task})
    assert str(refused.value) == reason


@pytest.mark.slow
@pytest.mark.migrations
def test_every_snapshot_has_recorded_databases():
    assert moments() == sorted(f"{number:04}/{moment}" for number in CHAIN.numbers() for moment in MOMENTS)
    assert all(file.stat().st_size < LARGEST for file in FOLDER.glob("*/*"))


@pytest.mark.slow
@pytest.mark.migrations
def test_a_new_version_can_be_recorded(tmp_path: Path):
    """With the number of the version, although it isn't one of ours yet."""
    versions = tmp_path / "versions"
    versions.mkdir()
    (versions / "0007.sql").write_text(CHAIN.schema.read_text())
    record(tmp_path / "0007", Chain(versions, CHAIN.schema))
    assert sorted(file.name for file in (tmp_path / "0007").iterdir()) == sorted(f"{one}.db.gz" for one in MOMENTS)
