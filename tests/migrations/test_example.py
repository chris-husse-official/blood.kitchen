"""Every migration on fuzzed databases: our own ones, and an example that follows version 1.

The example is made like a real one, with `just migration --chain tests/migrations/example`.
"""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from migrations.fuzz import fill, seeds
from migrations.operations import AddColumn, AddTable, Constant, Loosen, plan, read
from migrations.prove import fits
from migrations.trial import try_out
from swarm_cafe.store.versions import CHAIN, Chain, shape_of
from tests.migrations.conftest import CHAINS, EXAMPLE
from tests.store.test_migrating import content, killed_after

MIGRATIONS = [(name, number) for name, chain in CHAINS.items() for number in chain.numbers()[1:]]


def text(chain: Chain, number: int, kind: str) -> str:
    return (chain.folder / f"{number:04}.{kind}").read_text(encoding="utf-8")


def test_the_example_follows_version_1_and_is_proved():
    assert shape_of(EXAMPLE.snapshot(1)) == shape_of(CHAIN.snapshot(1))
    assert shape_of(EXAMPLE.schema.read_text()) == shape_of(EXAMPLE.snapshot(2))
    assert EXAMPLE.numbers() == [1, 2]
    assert fits(EXAMPLE, 2) == []


def test_the_example_has_what_a_real_migration_can_have():
    _, operations = read(text(EXAMPLE, 2, "yaml"))
    assert set(operations) == {
        AddTable("example"),
        AddColumn("version", "size", Constant("normal")),
        AddColumn("ticket", "example", Constant(None)),
        Loosen("ticket", "approval"),
    }


@pytest.mark.slow
@pytest.mark.migrations
@pytest.mark.parametrize(("name", "number"), MIGRATIONS)
@pytest.mark.parametrize("seed", seeds())
@pytest.mark.rule("R11.1-1")
def test_every_migration_keeps_fuzzed_data(seed: int, name: str, number: int, tmp_path: Path):
    chain = CHAINS[name]
    before, operations = read(text(chain, number, "yaml"))
    old, new = chain.snapshot(before), chain.snapshot(number)
    assert try_out(old, new, plan(old, new, operations), text(chain, number, "run.sql"), tmp_path, seed) == []


@pytest.mark.slow
@pytest.mark.migrations
@pytest.mark.parametrize("name", [name for name, chain in CHAINS.items() if chain.last() > 1])
@pytest.mark.rule("R11.1-1")
def test_a_killed_migration_of_fuzzed_data_changes_nothing(name: str, tmp_path: Path):
    """At the start, in the middle, at the last statement, and when only saving is left."""
    chain, path = CHAINS[name], tmp_path / "swarm.db"
    with closing(sqlite3.connect(path, isolation_level=None)) as con:
        fill(con, chain.snapshot(1), seed=1)
        con.execute("PRAGMA user_version = 1")
        con.execute("PRAGMA journal_mode = WAL")
    before = content(path)
    statements = sum(len(chain.script(number)) for number in chain.way(1))
    for statement in (1, statements // 4, statements // 2, statements, statements + 1):
        assert killed_after(statement, path, chain)
        assert content(path) == before
    assert not killed_after(statements + 2, path, chain)
    assert content(path)[0] == chain.last()
