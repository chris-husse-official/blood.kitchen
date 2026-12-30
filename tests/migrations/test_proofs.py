"""The whole proof. The marked tests run CQL, and the others need no Java, or have a stand-in for it."""

import json
import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from migrations import prove as proving
from migrations.cql import programs
from migrations.operations import (
    AddColumn,
    AddTable,
    Constant,
    Loosen,
    Operation,
    Rebuild,
    Rename,
    plan,
    write,
)
from migrations.prove import NotProved, fits, main, prove, run
from migrations.sql import script
from migrations.tools import ROOT, Tools, cql_version, e_path, ready
from swarm_cafe.store.versions import CHAIN, SHARED_CHAIN, Chain
from tests.migrations.conftest import SMALL

STEP = "CREATE TABLE step (id INTEGER PRIMARY KEY, ticket INTEGER NOT NULL REFERENCES ticket (id)) STRICT;"
LABEL = "CREATE TABLE label (id INTEGER PRIMARY KEY) STRICT;\n"
ROLE = "  role TEXT NOT NULL,\n"
UNKEYED = """CREATE TABLE seen (
  ticket INTEGER UNIQUE REFERENCES ticket (id),
  until INTEGER NOT NULL REFERENCES note (id)
) STRICT;
"""
SCHEMA = SMALL + UNKEYED


def changed(*changes: tuple[str, str]) -> str:
    new = SCHEMA
    for before, after in changes:
        assert before in new
        new = new.replace(before, after)
    return new


EACH: dict[str, tuple[str, list[Operation]]] = {
    "add_table": (SCHEMA + LABEL, [AddTable("label")]),
    "add_column": (
        changed((ROLE, f"{ROLE}  size TEXT NOT NULL,\n  about INTEGER REFERENCES note (id),\n")),
        [AddColumn("note", "size", Constant("normal")), AddColumn("note", "about", Constant(None))],
    ),
    "rename a column": (changed((ROLE, "  author TEXT NOT NULL,\n")), [Rename("note", "role", "author")]),
    "rename a table": (
        changed((STEP, STEP.replace("TABLE step", "TABLE stage")), ("REFERENCES step", "REFERENCES stage")),
        [Rename("step", None, "stage")],
    ),
    "rebuild": (
        changed(("  ticket INTEGER UNIQUE REFERENCES ticket (id),\n", ""), ("(id)\n) STRICT;\n", "(id),\n  ticket INTEGER UNIQUE REFERENCES ticket (id)\n) STRICT;\n")),  # fmt: skip # noqa: E501
        [Rebuild("seen")],
    ),
    "loosen a list": (changed(("('epic', 'task')", "('epic', 'story', 'task')")), [Loosen("ticket", "level")]),
    "loosen a required column": (changed((ROLE, "  role TEXT,\n")), [Loosen("note", "role")]),
}  # fmt: skip


@pytest.fixture(autouse=True)
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where the programs are while they run."""
    monkeypatch.setattr(proving, "WORK", tmp_path / "proofs")
    return tmp_path / "proofs"


def chain(folder: Path, new: str, operations: list[Operation], old: str = SCHEMA) -> Chain:
    """A folder with version 1 and the migration to version 2, without its proof."""
    folder.mkdir(exist_ok=True)
    (folder / "0001.sql").write_text(old)
    (folder / "0002.sql").write_text(new)
    (folder / "0002.yaml").write_text(write(1, operations))
    (folder / "0002.run.sql").write_text(script(plan(old, new, operations), old, new))
    return Chain(folder, folder / "0002.sql")


def silent(_: str) -> None:
    pass


def processes(folder: Path) -> list[str]:
    """The commands that run with something of this folder: CQL, and E with the problems that CQL gives it."""
    found: list[str] = []
    for path in Path("/proc").glob("[0-9]*"):
        try:
            command = (path / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            state = (path / "stat").read_text()
        except OSError:
            continue
        if str(folder) in command and " Z " not in state:
            found.append(command)
    return found


@pytest.mark.slow
@pytest.mark.proofs
@pytest.mark.parametrize("operation", EACH)
def test_each_operation_is_proved(operation: str, tmp_path: Path, work: Path):
    new, operations = EACH[operation]
    found = chain(tmp_path / "versions", new, operations)
    text = prove(found, 2, silent)
    (found.folder / "0002.proof.json").write_text(text)
    assert fits(found, 2) == []
    assert prove(found, 2, silent) == text
    assert not work.exists() or list(work.iterdir()) == []


# a note with another name for its role, and a size
RENAMED = changed((ROLE, "  author TEXT NOT NULL,\n  size TEXT NOT NULL,\n"))
RIGHT = "entity t_note -> {from x:t_note\n\t\tattributes c_id -> x.c_id c_ticket -> x.c_ticket c_author -> x.c_role "
RIGHT += 'c_size -> "normal" c_text -> x.c_text }'
WRONG = {
    "rows lost": ("from x:t_note\n", 'from x:t_note where x.c_role = "qa_lead"\n', "proveFacts"),
    "a value lost": ("c_text -> x.c_text", 'c_text -> ""', "proveFacts"),
    "two columns swapped": (
        "c_author -> x.c_role c_size -> \"normal\" c_text -> x.c_text",
        "c_author -> x.c_text c_size -> \"normal\" c_text -> x.c_role",
        "proveFacts",
    ),
    "a value invented": ('c_size -> "normal"', 'c_size -> "big"', "proveFacts"),
    "a reference broken": ("c_ticket -> x.c_ticket", "c_ticket -> x.c_id", "proveNewRules"),
    "uniqueness broken": ("c_id -> x.c_id", "c_id -> x.c_ticket", "proveNewRules"),
}  # fmt: skip


@pytest.mark.slow
@pytest.mark.proofs
@pytest.mark.parametrize("wrong", WRONG)
def test_a_wrong_migration_is_refuted(wrong: str):
    """The query is wrong, and what is to be proved stays right."""
    before, after, command = WRONG[wrong]
    operations: list[Operation] = [Rename("note", "role", "author"), AddColumn("note", "size", Constant("normal"))]
    program = programs(plan(SCHEMA, RENAMED, operations), str(e_path().relative_to(ROOT)))["note"]
    assert program.count(RIGHT) == 2
    assert RIGHT.count(before) == 1
    [reason] = run(ready(), {"note": program.replace(RIGHT, RIGHT.replace(before, after))}, silent)
    assert "CQL has no result for" in reason
    assert command in reason


@pytest.mark.slow
@pytest.mark.proofs
def test_a_new_reference_over_old_values_is_refuted(tmp_path: Path):
    new = changed((f"REFERENCES ticket (id),\n{ROLE}", f"REFERENCES step (id),\n{ROLE}"))
    with pytest.raises(NotProved, match="CQL has no result for proveNewRules"):
        prove(chain(tmp_path / "versions", new, [Rebuild("note")]), 2, silent)


@pytest.mark.slow
@pytest.mark.proofs
def test_nothing_is_left_running(tmp_path: Path, work: Path):
    new, operations = EACH["rename a table"]
    found = chain(tmp_path / "versions", new, operations)
    seen: list[str] = []

    def watch(until: Callable[[], bool], then: Callable[[], None]) -> threading.Thread:
        def look() -> None:
            while not until():
                seen.extend(processes(work))
                time.sleep(0.02)
            then()

        thread = threading.Thread(target=look, daemon=True)
        thread.start()
        return thread

    ended = threading.Event()
    watching = watch(ended.is_set, lambda: None)
    prove(found, 2, silent)
    assert processes(work) == []
    [program] = programs(plan(SCHEMA, RENAMED, [Rename("note", "role", "author"), AddColumn("note", "size", Constant("normal"))]), str(e_path().relative_to(ROOT))).values()  # fmt: skip # noqa: E501
    assert run(ready(), {"note": program.replace(RIGHT, RIGHT.replace("x.c_text", '""'))}, silent)
    assert processes(work) == []
    ended.set()
    watching.join()
    assert any("CqlCmdLine" in command for command in seen)
    assert any("eprover" in command for command in seen)

    watch(lambda: any("eprover" in command for command in processes(work)), lambda: os.kill(os.getpid(), signal.SIGINT))
    with pytest.raises(KeyboardInterrupt):
        prove(found, 2, silent)
    assert processes(work) == []


def no_tools() -> Tools:
    pytest.fail("CQL was started")


def test_a_stricter_rule_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(proving, "ready", no_tools)
    new = changed(("('epic', 'task')", "('epic', 'story')"))
    with pytest.raises(NotProved, match="ticket: an old row could break `level IN .*, such as one with level 'task'"):
        prove(chain(tmp_path, new, [Loosen("ticket", "level")]), 2, silent)
    new = changed(("(text <> '')", "(length(text) > 3)"))
    with pytest.raises(NotProved, match="note: a different rule has to be one that can be tried"):
        prove(chain(tmp_path, new, [Loosen("note", "a-note-says-something")]), 2, silent)
    new = changed((ROLE, "  role TEXT NOT NULL UNIQUE,\n"))
    with pytest.raises(NotProved, match="note: old rows could have the same role, which has to be unique now"):
        prove(chain(tmp_path, new, [Rebuild("note")]), 2, silent)


PART = "CREATE UNIQUE INDEX OneNote ON note (ticket) WHERE role = 'dev';\n"
STRICTER = {
    "a new one": ("", PART),
    "one for more rows": (PART, PART.replace(" WHERE role = 'dev'", "")),
    "one for other rows": (PART, PART.replace("'dev'", "'qa'")),
    "one over fewer columns": (PART.replace("(ticket)", "(ticket, text)"), PART),
}


@pytest.mark.parametrize("case", STRICTER)
def test_a_stricter_unique_index_on_an_unchanged_table_is_refused(
    case: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(proving, "ready", no_tools)
    before, after = STRICTER[case]
    found = chain(tmp_path, SCHEMA + after, [], SCHEMA + before)
    with pytest.raises(NotProved, match="note: old rows could have the same ticket, which has to be unique now"):
        prove(found, 2, silent)
    (tmp_path / "0002.proof.json").write_text("{}")
    assert any("has to be unique now" in reason for reason in fits(found, 2))


def test_a_looser_unique_index_on_an_unchanged_table_is_proved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Without CQL. What stays the same isn't in the proof."""
    monkeypatch.setattr(proving, "ready", no_tools)
    old = SCHEMA + PART.replace("role = 'dev'", "role IN ('dev', 'qa')")
    found = json.loads(prove(chain(tmp_path, SCHEMA + PART, [], old), 2, silent))
    assert found["programs"] == {}
    assert found["proved"].keys() == {"note"}
    [(what, how)] = found["proved"]["note"].items()
    assert what == "UNIQUE (ticket) WHERE role = 'dev'"
    assert how.endswith(" combinations")
    assert json.loads(prove(chain(tmp_path, SCHEMA + PART, [], SCHEMA + PART), 2, silent))["proved"] == {}


SIZED = f"{ROLE}  size TEXT,\n"
BIG = "CREATE UNIQUE INDEX OneBigNote ON note (ticket) WHERE size = 'big';\n"
UNSIZED = "CREATE UNIQUE INDEX OneUnsizedNote ON note (ticket) WHERE role IS NULL;\n"
INDEXES: dict[str, tuple[str, list[Operation], str, str, str]] = {
    "a column that starts as NULL": (
        changed((ROLE, f"{ROLE}  size TEXT UNIQUE,\n")),
        [AddColumn("note", "size", Constant(None))],
        "note",
        "UNIQUE (size)",
        "1 combination",
    ),
    "a condition that the constant doesn't meet": (
        changed((ROLE, SIZED)) + BIG,
        [AddColumn("note", "size", Constant("normal"))],
        "note",
        "UNIQUE (ticket) WHERE size = 'big'",
        "1 combination",
    ),
    "a condition that no old value meets": (
        changed((ROLE, "  role TEXT,\n")) + UNSIZED,
        [Loosen("note", "role")],
        "note",
        "UNIQUE (ticket) WHERE role IS NULL",
        "1 combination",
    ),
    "one that CQL proves": (*EACH["rebuild"], "seen", "UNIQUE (ticket)", "cql"),
}


@pytest.mark.parametrize("case", INDEXES)
def test_the_proof_says_what_showed_that_an_index_holds(case: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """`cql` only where the program has the index."""
    asked: dict[str, str] = {}
    monkeypatch.setattr(proving, "run", lambda _, programs, __: asked.update(programs))
    monkeypatch.setattr(proving, "ready", lambda: None)
    new, operations, table, index, how = INDEXES[case]
    found = json.loads(prove(chain(tmp_path, new, operations), 2, silent))
    assert found["proved"][table][index] == how
    column = index.partition("(")[2].partition(")")[0]
    rules = asked[table].partition("constraints NewC")[2].partition("}")[0]
    assert (f"where a.c_{column} = b.c_{column}" in rules) == (how == "cql")


def test_a_reference_to_a_new_table_needs_null(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(proving, "ready", no_tools)
    new = changed((ROLE, f"{ROLE}  label INTEGER REFERENCES label (id),\n")) + LABEL
    with pytest.raises(NotProved, match="Start with null"):
        prove(chain(tmp_path, new, [AddTable("label"), AddColumn("note", "label", Constant(1))]), 2, silent)


def stand_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, does: str) -> None:
    """A shell script in place of Java."""
    java = tmp_path / "java"
    java.write_text(f"#!/bin/sh\n{does}\n")
    java.chmod(0o755)
    monkeypatch.setattr(proving, "ready", lambda: Tools(java, tmp_path / "cql.jar", tmp_path / "eprover"))


ZEND = "query Zend = INSERT INTO t_note\n"
STAND_INS = {
    "it takes too long": ("sleep 60", "CQL wasn't done after 1 s"),
    "it takes too long, after a result": ("echo 'query Migrate = INSERT'; sleep 60", "CQL wasn't done after 1 s"),
    "it ends without a result": ("exit 0", "CQL stopped without a result"),
    "it fails": ("echo 'java.lang.OutOfMemoryError: Java heap space'; exit 1", "OutOfMemoryError: Java heap space"),
    "a command has no result": (
        f"echo 'command proveFacts = no result for proveFacts'; echo '{ZEND}'",
        "CQL stopped without a result",
    ),
    "E can't be started": (
        "echo 'java.lang.RuntimeException: java.io.IOException: no eprover'; "
        f"echo 'command proveNewRules = no result for proveNewRules'; echo '{ZEND}'",
        "CQL stopped with an error, .*no eprover",
    ),
    "an error, and then a result": (
        f"echo 'java.lang.RuntimeException: a thread died'; echo '{ZEND}'",
        "CQL stopped with an error, .*a thread died",
    ),
    "an error in a thread, and then a result": (
        f"""echo 'Exception in thread "E-1" java.lang.StackOverflowError'; echo '{ZEND}'""",
        "CQL stopped with an error, .*StackOverflowError",
    ),
    "the last line has no result": ("echo 'query Zend = no result for Zend'", "CQL stopped without a result"),
}


@pytest.mark.parametrize("case", STAND_INS)
def test_out_of_time_an_error_and_no_result_are_refusals(
    case: str, tmp_path: Path, work: Path, monkeypatch: pytest.MonkeyPatch
):
    does, reason = STAND_INS[case]
    stand_in(tmp_path, monkeypatch, does)
    monkeypatch.setattr(proving, "LIMIT", 1.0)
    new, operations = EACH["loosen a required column"]
    with pytest.raises(NotProved, match=f"^note: .*{reason}"):
        prove(chain(tmp_path / "versions", new, operations), 2, silent)
    assert processes(work) == []
    assert sorted(path.name for path in work.glob("*/*")) == ["output", "program.cql"]


def test_ctrl_c_while_cql_is_starting_leaves_nothing_running(
    tmp_path: Path, work: Path, monkeypatch: pytest.MonkeyPatch
):
    start = subprocess.Popen[bytes]
    started: list[subprocess.Popen[bytes]] = []

    def interrupted(*given: Any, **named: Any) -> subprocess.Popen[bytes]:
        started.append(start(*given, **named))
        os.kill(os.getpid(), signal.SIGINT)
        return started[-1]

    stand_in(tmp_path, monkeypatch, "sleep 60")
    monkeypatch.setattr(proving.subprocess, "Popen", interrupted)
    new, operations = EACH["loosen a required column"]
    with pytest.raises(KeyboardInterrupt):
        prove(chain(tmp_path / "versions", new, operations), 2, silent)
    assert len(started) == 1
    assert processes(work) == []


@pytest.fixture
def proved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Chain:
    """A migration with its proof, for which CQL was taken at its word."""
    monkeypatch.setattr(proving, "run", lambda *_: [])
    monkeypatch.setattr(proving, "ready", lambda: None)
    new, operations = EACH["add_column"]
    found = chain(tmp_path / "versions", new, operations)
    (found.folder / "0002.proof.json").write_text(prove(found, 2, silent))
    monkeypatch.setattr(proving, "ready", no_tools)
    return found


CHANGES = {
    "the old snapshot": ("0001.sql", "a-note-says-something", "a-note-says-nothing", "old schema"),
    "the new snapshot": ("0002.sql", "a-note-says-something", "a-note-says-nothing", "new schema"),
    "the list": ("0002.yaml", "normal", "normaL", "operations"),
    "the SQL": ("0002.run.sql", "'normal'", "'normaL'", "sql"),
    "the proof": ("0002.proof.json", '"same rule"', '"some rule"', "proved"),
    "the version of CQL": ("0002.proof.json", cql_version(), "20261208", "tools"),
}


@pytest.mark.parametrize("change", CHANGES)
def test_a_proof_no_longer_fits_after_any_change(change: str, proved: Chain):
    assert fits(proved, 2) == []
    name, before, after, what = CHANGES[change]
    path = proved.folder / name
    assert before in path.read_text()
    path.write_text(path.read_text().replace(before, after, 1))
    if change in ("the old snapshot", "the new snapshot"):  # else the list wouldn't lead from one to the other
        other = proved.folder / ("0002.sql" if name == "0001.sql" else "0001.sql")
        assert fits(proved, 2)
        other.write_text(other.read_text().replace(before, after, 1))
    assert any(what in reason for reason in fits(proved, 2))


def test_a_program_that_is_made_in_another_way_is_no_longer_proved(proved: Chain, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("migrations.cql.TIMEOUT", 1)
    assert fits(proved, 2) == ["0002.proof.json: programs isn't what was proved"]


def test_a_changed_comment_changes_nothing(proved: Chain):
    for name in ("0001.sql", "0002.sql", "0002.run.sql"):
        path = proved.folder / name
        assert "-- where it comes from" in path.read_text() or name == "0002.run.sql"
        path.write_text("-- new\n" + path.read_text().replace("-- where it comes from", "-- from where"))
    assert fits(proved, 2) == []


@pytest.mark.parametrize("text", [None, "", "[]", "{}"])
def test_a_missing_or_broken_proof_doesnt_fit(text: str | None, proved: Chain):
    path = proved.folder / "0002.proof.json"
    path.unlink()
    if text is not None:
        path.write_text(text)
    assert all("0002.proof.json" in reason for reason in fits(proved, 2))
    assert fits(proved, 2)


def test_the_proof_says_what_shows_each_rule(proved: Chain):
    found = json.loads((proved.folder / "0002.proof.json").read_text())
    assert found["proved"] == {
        "note": {
            "every row and value": "cql",
            "PRIMARY KEY (id)": "cql",
            "note (ticket) REFERENCES ticket (id)": "cql",
            "note (about) REFERENCES note (id)": "NULL in all old rows",
            "seen (until) REFERENCES note (id)": "cql",
            "CHECK (text <> '')": "same rule",
        }
    }


def test_the_proof_says_why_cql_isnt_asked_about_a_reference(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(proving, "run", lambda *_: [])
    monkeypatch.setattr(proving, "ready", lambda: None)
    new = changed((ROLE, f"{ROLE}  label INTEGER REFERENCES label (id),\n"))
    new += LABEL.replace("PRIMARY KEY", "PRIMARY KEY, note INTEGER REFERENCES note (id)")
    operations: list[Operation] = [AddTable("label"), AddColumn("note", "label", Constant(None))]
    found = json.loads(prove(chain(tmp_path, new, operations), 2, silent))["proved"]["note"]
    assert {what: how for what, how in found.items() if "REFERENCES" in what} == {
        "note (ticket) REFERENCES ticket (id)": "cql",
        "note (label) REFERENCES label (id)": "NULL in all old rows",
        "label (note) REFERENCES note (id)": "new, empty table",
        "seen (until) REFERENCES note (id)": "cql",
    }


def test_every_version_in_a_folder_is_proved_anew(
    proved: Chain, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setattr(proving, "ready", lambda: None)
    assert main([str(proved.folder)]) == 0
    assert "version 2" in capsys.readouterr().out
    monkeypatch.setattr(proving, "run", lambda *_: ["note: no"])
    assert main([str(proved.folder)]) == 1
    assert "note: no" in capsys.readouterr().out
    assert main([str(proved.folder / "missing")]) == 1


def test_our_own_versions_have_their_proofs():
    for chain in (CHAIN, SHARED_CHAIN):
        assert [reason for number in chain.numbers()[1:] for reason in fits(chain, number)] == []
