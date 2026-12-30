"""Makes the migration for a changed schema: `just migration`.

It drafts the list of operations, generates the SQL, proves it, tries it on fuzzed databases and records databases of
the new version. Only when all of that has passed is the version saved. What it can't know it names, and the coder adds
that to the list and runs it again. A version that isn't in main yet is made anew each time. The first one of a schema
is only its snapshot, since no database has to be brought to it.

There are two schemas: that of a project, and the one of what all projects share.
"""

import argparse
import random
import re
import signal
import sys
import tempfile
from collections.abc import Callable, Sequence
from functools import partial
from pathlib import Path

from migrations.check import NO_MAIN, git, last_in_main, left_main
from migrations.operations import Operation, draft, plan, read, write
from migrations.prove import NotProved, fits, prove
from migrations.schema import Refused, tables
from migrations.sql import script
from migrations.tools import ROOT, ToolsFailed
from migrations.trial import try_out
from swarm_cafe.store.versions import CHAIN, SHARED_CHAIN, Chain, shape_of

SEEDS = 5
KINDS = ("yaml", "run.sql", "proof.json", "sql")  # in the order they are saved: the last one makes it a version


class _Stopped(Exception):
    """Why no version can be saved."""


def make(
    chain: Chain,
    *,
    prove: Callable[..., str],
    record: Callable[[int], None],
    in_main: Callable[[int], bool],
    say: Callable[[str], None],
) -> int:
    """The exit code. `record` makes the databases of a new version. `in_main`: main has this version, or once had."""
    new = chain.schema.read_text(encoding="utf-8")
    try:
        tables(new)
    except Refused as error:
        say(f"{error}\nCorrect {chain.schema}, and run this again.")
        return 1
    numbers = chain.numbers()
    if numbers == [1] and shape_of(new) != shape_of(chain.snapshot(1)) and not in_main(1):
        (chain.folder / "0001.sql").write_text(new, encoding="utf-8")
        say(f"Version 1 is saved in {chain.folder}. Commit it together with the schema.")
        return 0
    replaced = numbers[-1] if len(numbers) > 1 and not in_main(numbers[-1]) else None
    if shape_of(new) == shape_of(chain.snapshot(numbers[-1])) and (replaced is None or not fits(chain, replaced)):
        say(f"The schema hasn't changed since version {numbers[-1]}.")
        left = _lists_without_version(chain)
        for path in left:
            say(f"The list of operations in {path} isn't needed any more. Remove {path}.")
        return 1 if left else 0
    before = numbers[-1] if replaced is None else numbers[-2]
    old = chain.snapshot(before)
    if replaced is not None and shape_of(new) == shape_of(old):
        say(
            f"Version {replaced} isn't needed any more: the schema is that of version {before} again. Remove "
            f"{chain.folder}/{replaced:04}.* and its recorded databases, if it has any."
        )
        return 1
    number = replaced or before + 1
    while number != replaced and in_main(number):  # it was withdrawn, and some database may still have it
        number += 1

    listed = chain.folder / f"{number:04}.yaml"
    try:
        operations = _drafted(listed, before, old, new, say)
        with tempfile.TemporaryDirectory(prefix=".new-", dir=chain.folder) as folder:
            _complete(Chain(Path(folder), chain.schema), before, number, old, new, operations, prove, say)
            try:
                record(number)
            except Exception as error:
                why = f"{type(error).__name__}: {error}"
                raise NotProved([f"No database of version {number} could be recorded: {why}"]) from error
            for kind in KINDS:
                (Path(folder) / f"{number:04}.{kind}").replace(chain.folder / f"{number:04}.{kind}")
    except _Stopped as error:
        say(str(error))
        return 1
    except (Refused, NotProved, ToolsFailed) as error:
        say(f"{error}\nNothing but the list was saved, {listed}. Correct it or the schema, and run this again.")
        return 1
    say(f"Version {number} is saved in {chain.folder}. Commit its files together with the schema.")
    return 0


def _lists_without_version(chain: Chain) -> list[Path]:
    """What a run leaves when it couldn't save the version."""
    lists = [path for path in chain.folder.glob("*.yaml") if re.fullmatch(r"\d{4}", path.stem)]
    return sorted(path for path in lists if int(path.stem) not in chain.numbers())


def _drafted(listed: Path, before: int, old: str, new: str, say: Callable[[str], None]) -> list[Operation]:
    """The operations, once nothing is missing in them. The list is saved in any case, for the coder to complete."""
    start, given = read(listed.read_text(encoding="utf-8")) if listed.exists() else (0, [])
    operations, missing = draft(old, new, given)
    if (start, given) != (before, operations):  # else it stays as it was written, with its comments
        listed.write_text(write(before, operations), encoding="utf-8")
        say(f"The operations are in {listed}")
    if missing:
        raise _Stopped("\n".join([*missing, f"Complete {listed} or correct the schema, and run this again."]))
    return operations


def _complete(
    made: Chain,
    before: int,
    number: int,
    old: str,
    new: str,
    operations: list[Operation],
    prove: Callable[..., str],
    say: Callable[[str], None],
) -> None:
    """Writes all files of the version into a folder of their own, with the version it starts from."""

    def file(kind: str, of: int = number) -> Path:
        return made.folder / f"{of:04}.{kind}"

    what = plan(old, new, operations)
    sql = script(what, old, new)
    file("sql", before).write_text(old, encoding="utf-8")
    file("yaml").write_text(write(before, operations), encoding="utf-8")
    file("sql").write_text(new, encoding="utf-8")
    file("run.sql").write_text(sql, encoding="utf-8")
    say(f"Proving version {number}")
    file("proof.json").write_text(prove(made, number, say), encoding="utf-8")
    problems: list[str] = []
    for seed in random.sample(range(1_000, 1_000_000_000), SEEDS):
        say(f"Trying it on fuzzed data with seed {seed}")
        problems += try_out(old, new, what, sql, made.folder, seed)
    if problems:
        raise NotProved(problems)


# ---- the command ----------------------------------------------------------------------------------------------------


def _main_has(chain: Chain) -> Callable[[int], bool] | None:
    """Looks at main as it was where this branch left it, and at everything before that. None: Git can't tell. Of a
    chain that isn't ours, only the first version is taken for one that a database has."""
    if not chain.folder.resolve().is_relative_to(ROOT):
        return lambda number: number == 1
    start = left_main(git)
    return None if start is None else lambda number: bool(last_in_main(chain, number, git, start))


def _records(chain: Chain) -> Callable[[int], None]:
    """Only our own versions have recorded databases. The code can't work with those of an example."""

    def record(number: int) -> None:
        from tests.support import recorded  # only here, since it loads the whole core

        print(f"Recording databases of version {number}", flush=True)
        with tempfile.TemporaryDirectory() as folder:  # a chain with nothing but this version
            text = chain.schema.read_text(encoding="utf-8")
            (Path(folder) / f"{number:04}.sql").write_text(text, encoding="utf-8")
            recorded.record(recorded.FOLDER / f"{number:04}", Chain(Path(folder), chain.schema))

    return record if chain.folder.resolve() == CHAIN.folder else lambda _: None


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="just migration", description="Makes the migration for a changed schema.")
    parser.add_argument("--chain", type=Path, help="a folder with other versions, and their schema.sql")
    folder: Path | None = parser.parse_args(arguments).chain
    code = 0
    for chain in (CHAIN, SHARED_CHAIN) if folder is None else (Chain(folder, folder / "schema.sql"),):
        in_main = _main_has(chain)
        if in_main is None:
            print(NO_MAIN)
            return 1
        say = partial(print, flush=True)
        code = max(code, make(chain, prove=prove, record=_records(chain), in_main=in_main, say=say))
    return code


def _stopped(*_: object) -> None:
    raise SystemExit(1)  # so that CQL is stopped too


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _stopped)
    sys.exit(main())
