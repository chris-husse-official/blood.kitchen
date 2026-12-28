"""Proves migrations: `python -m migrations.prove <folder>…` proves every version in these folders anew.

First come the rules that SQLite can try (rules.py), then the programs of CQL. The proof is saved with hashes of all
that it's about. It covers the operations, and not whether the SQL does what they say. The fuzzed databases show that.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from migrations.cql import programs, references, stated, trivial
from migrations.operations import Change, Old, Plan, plan, read, write
from migrations.rules import Broken, Holds, Unknown, guaranteed, still_unique
from migrations.schema import Refused, Unique
from migrations.tools import E_VERSION, FOLDER, ROOT, Tools, ToolsFailed, cql_version, e_path, ready
from swarm_cafe.store.versions import Chain, joined, shape_of, tokens

LIMIT = 120.0  # seconds for one program
AT_ONCE = 2
WORK = FOLDER / "proofs"

_MEANS = {
    "proveNewRules": "an old row could break a key, a unique index, a reference or a required column",
    "proveFacts": "a row or a value could get lost, change or appear",
}


class NotProved(Exception):
    def __init__(self, reasons: Sequence[str]):
        super().__init__("\n".join(reasons))
        self.reasons = list(reasons)


def prove(chain: Chain, number: int, say: Callable[[str], None]) -> str:
    """The text of its .proof.json. Raises `NotProved` or `ToolsFailed`."""
    record, asked = _record(chain, number)
    if asked:
        wrong = run(ready(), asked, say)
        if wrong:
            raise NotProved(wrong)
    return json.dumps(record, indent=2, ensure_ascii=False) + "\n"


def fits(chain: Chain, number: int) -> list[str]:
    """Why the saved proof isn't about these files. It makes everything anew but the runs of CQL."""
    path = _file(chain, number, "proof.json")
    try:
        saved = cast(object, json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:
        return [f"{path.name} can't be read: {error}"]
    if not isinstance(saved, dict):
        return [f"{path.name} isn't a proof"]
    found = cast(dict[str, object], saved)
    try:
        record, _ = _record(chain, number)
    except NotProved as error:
        return error.reasons
    except ToolsFailed as error:
        return [str(error)]
    return [
        f"{path.name}: {what} isn't what was proved"
        for what in [*record, *(found.keys() - record.keys())]
        if found.get(what) != record.get(what)
    ]


# ---- what it's about ------------------------------------------------------------------------------------------------


def _record(chain: Chain, number: int) -> tuple[dict[str, object], dict[str, str]]:
    """The proof, true once CQL agrees to these programs. Raises `NotProved` when a rule isn't guaranteed,
    and `ToolsFailed`."""
    try:
        before, operations = read(_file(chain, number, "yaml").read_text(encoding="utf-8"))
        old, new = chain.snapshot(before), chain.snapshot(number)
        sql = _file(chain, number, "run.sql").read_text(encoding="utf-8")
        what = plan(old, new, operations)
        indexed = _indexed(what)
        reasons = [reason for change in what.changes if change.old for reason in _broken(change)]
        reasons += [reason for change in indexed for reason in _broken(change)]
        if reasons:
            raise NotProved(reasons)
        asked = programs(what, str(e_path().relative_to(ROOT)))  # the same text on every machine
    except Refused as error:
        raise NotProved(error.reasons) from error
    except OSError as error:
        raise NotProved([str(error)]) from error
    record: dict[str, object] = {
        "from": before,
        "old schema": hashed(_schema(old)),
        "new schema": hashed(_schema(new)),
        "operations": hashed(write(before, operations)),
        "sql": hashed(joined(tokens(sql))),
        "programs": {table: hashed(program) for table, program in asked.items()},
        "tools": {"cql": cql_version(), "e": E_VERSION},
        "proved": {change.new.name: _proved(what, change) for change in what.changes if change.old}
        | {change.new.name: _proved_indexes(change) for change in indexed},
    }
    return record, asked


def _schema(sql: str) -> str:
    """Its parts without comments, whatever their order."""
    return "\n".join(shape_of(sql)[part] for part in sorted(shape_of(sql)))


def hashed(text: str) -> str:
    """As the proof has it."""
    return hashlib.sha256(text.encode()).hexdigest()


def _file(chain: Chain, number: int, kind: str) -> Path:
    return chain.folder / f"{number:04}.{kind}"


def _indexed(what: Plan) -> list[Change]:
    """The tables that stay as they are, but get another unique index. They need no operation and no program of CQL."""
    changed = {change.new.name for change in what.changes}
    return [
        Change(
            table, what.old[name], {column.name: Old(column.name) for column in table.columns if not column.generated}
        )
        for name, table in what.new.items()
        if name not in changed and _other_indexes(what.old[name].unique, table.unique)
    ]


def _other_indexes(old: Sequence[Unique], new: Sequence[Unique]) -> list[Unique]:
    known = {(one.columns, one.where) for one in old}
    return [one for one in new if (one.columns, one.where) not in known]


def _broken(change: Change) -> list[str]:
    """The rules that old rows could break, or that can't be tried."""
    name = change.new.name
    reasons: list[str] = []
    for rule in change.new.rules:
        match guaranteed(rule.text, change):
            case Broken(example):
                reasons.append(f"{name}: an old row could break `{rule.text}`, such as one with {_shown(example)}")
            case Unknown(why):
                reasons.append(f"{name}: a different rule has to be one that can be tried. {why}")
            case Holds():
                pass
    for unique in change.new.unique:
        columns = ", ".join(unique.columns)
        match still_unique(unique, change):
            case Broken(example):
                such = f", such as two with {_shown(example)}" if example else ""
                reasons.append(f"{name}: old rows could have the same {columns}, which has to be unique now{such}")
            case Unknown(why):
                reasons.append(f"{name}: whether {columns} is unique in old rows can't be tried. {why}")
            case Holds():
                pass
    return reasons


def _shown(row: dict[str, object]) -> str:
    return ", ".join(f"{name} {'NULL' if value is None else repr(value)}" for name, value in row.items())


def _proved(what: Plan, change: Change) -> dict[str, str]:
    """What holds for this table, and what shows it."""
    proved = {"every row and value": "cql"}
    if change.new.key:
        proved[f"PRIMARY KEY ({', '.join(change.new.key)})"] = "cql"
    for unique in change.new.unique:
        asked = stated(unique, change.new, change)
        proved[_said(unique)] = "cql" if asked else _how(still_unique(unique, change))
    for table, one in references(what.new, change.new.name):
        proved[f"{table.name} ({', '.join(one.columns)}) REFERENCES {one.table} ({', '.join(one.to)})"] = (
            trivial(what, table, one) or "cql"
        )
    for rule in change.new.rules:
        proved[f"CHECK ({rule.text})"] = _how(guaranteed(rule.text, change))
    return proved


def _proved_indexes(change: Change) -> dict[str, str]:
    """The same for a table that only gets another unique index."""
    assert change.old
    others = _other_indexes(change.old.unique, change.new.unique)
    return {_said(unique): _how(still_unique(unique, change)) for unique in others}


def _said(unique: Unique) -> str:
    return f"UNIQUE ({', '.join(unique.columns)}){f' WHERE {unique.where}' if unique.where else ''}"


def _how(found: Holds | Broken | Unknown) -> str:
    assert isinstance(found, Holds)
    if not found.combinations:
        return "same rule"
    return f"{found.combinations} combination{'' if found.combinations == 1 else 's'}"


# ---- running CQL ----------------------------------------------------------------------------------------------------


@dataclass
class _Running:
    process: subprocess.Popen[bytes]
    folder: Path
    started: float

    def output(self) -> str:
        return (self.folder / "output").read_text(encoding="utf-8", errors="replace")

    def stop(self) -> None:
        """Ends it with every E that it started. It never ends by itself, because CQL keeps a window's thread."""
        with suppress(ProcessLookupError):
            os.killpg(self.process.pid, signal.SIGKILL)
        self.process.wait()


def run(tools: Tools, asked: Mapping[str, str], say: Callable[[str], None]) -> list[str]:
    """Runs these programs, by table, and says why which proof failed. What belongs to a failed one stays in `WORK`."""
    WORK.mkdir(parents=True, exist_ok=True)
    waiting = list(asked.items())
    running: dict[str, _Running] = {}
    wrong: list[str] = []
    try:
        while waiting or running:
            while waiting and len(running) < AT_ONCE:
                table, program = waiting.pop(0)
                with _uninterrupted():
                    running[table] = _start(tools, program)
            time.sleep(0.1)
            for table, one in list(running.items()):
                ended = one.process.poll() is not None  # before reading, or its last lines could be missed
                output = one.output()
                seconds = time.monotonic() - one.started
                if not ended and not _ZEND.search(output) and seconds < LIMIT:
                    continue
                one.stop()
                del running[table]
                reason = _judge(output)
                if reason is None:
                    say(f"{table} proved in {seconds:.0f} s")
                    shutil.rmtree(one.folder)
                else:
                    if seconds >= LIMIT and not _ZEND.search(output):
                        reason = f"CQL wasn't done after {LIMIT:.0f} s"
                    say(f"{table} not proved after {seconds:.0f} s")
                    wrong.append(f"{table}: {reason}. See {one.folder}")
    finally:
        for one in running.values():
            one.stop()
    return wrong


@contextmanager
def _uninterrupted() -> Generator[None]:
    """Ctrl-C and SIGTERM wait until this is over, so that no process starts without being known."""
    if threading.current_thread() is not threading.main_thread():  # only that one is ever interrupted
        yield
        return
    came: list[int] = []
    before = {number: signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)}
    try:
        for number in before:
            signal.signal(number, lambda number, _: came.append(number))
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
        for number in came[:1]:
            signal.raise_signal(number)


def _start(tools: Tools, program: str) -> _Running:
    folder = Path(tempfile.mkdtemp(dir=WORK))
    (folder / "program.cql").write_text(program, encoding="utf-8")
    options = ["-Xmx4g", "-Djava.awt.headless=true", "-Dpolyglot.engine.WarnInterpreterOnly=false"]
    options.append(f"-Djava.io.tmpdir={folder}")
    command = [str(tools.java), *options, "-cp", str(tools.cql), "catdata.cql.CqlCmdLine", str(folder / "program.cql")]
    with (folder / "output").open("wb") as output:
        process = subprocess.Popen(
            command,
            cwd=ROOT,  # the program names E from here
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    return _Running(process, folder, time.monotonic())


_ZEND = re.compile(r"^query Zend =(.*)\n", re.MULTILINE)  # the last thing in each program
_ERROR = re.compile(r"^[\w.$]*(?:Exception|Error)\b.*", re.MULTILINE)  # also "Exception in thread …" and "Error: …"


def _judge(output: str) -> str | None:
    """Why it isn't a proof. CQL prints nothing about a command that passed, so only the result of the last line shows
    that it came to its end. An error is never a proof, even with that result."""
    failed = [name for name in _MEANS if re.search(rf"^command {name} = no result", output, re.MULTILINE)]
    error = _ERROR.search(output)
    if failed and error and re.search(r"RuntimeException: (?:Failed|Contradictions): *", error[0]):
        return f"{' and '.join(_MEANS[name] for name in failed)}. CQL has no result for {' and '.join(failed)}"
    last = _ZEND.search(output)
    if error or failed or last is None or "no result" in last[1]:
        return f"CQL stopped with an error, {error[0]}" if error else "CQL stopped without a result"
    return None


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m migrations.prove", description="Proves every migration anew.")
    parser.add_argument("folder", nargs="+", type=Path, help="a folder with versions")
    failed = False
    for folder in parser.parse_args(arguments).folder:
        chain = Chain(folder, folder / "schema.sql")
        numbers = chain.numbers()
        if not numbers:
            print(f"{folder} has no versions")
            failed = True
        for number in numbers[1:]:
            print(f"{folder}: version {number}", flush=True)
            try:
                prove(chain, number, lambda line: print(f"  {line}", flush=True))
            except (NotProved, ToolsFailed) as error:
                print(f"{folder}: version {number} isn't proved\n{error}", flush=True)
                failed = True
    return 1 if failed else 0


def _stopped(*_: object) -> None:
    raise SystemExit(1)  # so that CQL is stopped too


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _stopped)
    sys.exit(main())
