"""Chains of versions for tests, each with the SQL that `migrations` makes for it."""

from pathlib import Path

from migrations import operations, sql
from swarm_cafe.store.versions import CHAIN, Chain


def chain_of(folder: Path, first: str, *later: tuple[str, str]) -> Chain:
    """`later`: the schema of each further version, and its operations as they are in its file."""
    folder.mkdir()
    (folder / "0001.sql").write_text(first)
    old = first
    for number, (new, listed) in enumerate(later, 2):
        text = f"from: {number - 1}\noperations:{listed or ' []'}\n"
        _, given = operations.read(text)
        (folder / f"{number:04}.yaml").write_text(text)
        (folder / f"{number:04}.sql").write_text(new)
        (folder / f"{number:04}.run.sql").write_text(sql.script(operations.plan(old, new, given), old, new))
        old = new
    (folder / "schema.sql").write_text(old)
    return Chain(folder, folder / "schema.sql")


def ours(folder: Path) -> Chain:
    """Our last version as version 1, which today's code works with."""
    return chain_of(folder, CHAIN.snapshot(CHAIN.last()))


def after_ours(folder: Path) -> Chain:
    """Version 1 is that of `ours`. The second has one more table, and the third another search index."""
    first = CHAIN.snapshot(CHAIN.last())
    second = f"{first}\nCREATE TABLE shelf (id INTEGER PRIMARY KEY, name TEXT NOT NULL) STRICT;\n"
    third = second.replace("tokenize = 'unicode61", "tokenize = 'porter unicode61")
    assert third != second
    return chain_of(folder, first, (second, "\n  - add_table: {table: shelf}"), (third, ""))
