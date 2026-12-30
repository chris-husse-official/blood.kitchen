"""`just migration`, with stand-ins for CQL and for the recorded epic."""

import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from migrations import check as checking
from migrations import make as making
from migrations.make import SEEDS, make
from migrations.prove import NotProved
from migrations.tools import ROOT
from swarm_cafe.store.versions import CHAIN, SHARED_CHAIN, Chain, shape_of
from tests.migrations.conftest import SMALL

ROLE = "  role TEXT NOT NULL,\n"
SIZED = SMALL.replace(ROLE, f"{ROLE}  size TEXT NOT NULL,\n")
LABEL = "CREATE TABLE label (id INTEGER PRIMARY KEY, name TEXT) STRICT;\n"
SAVED = {"0002.yaml", "0002.sql", "0002.run.sql", "0002.proof.json"}


@dataclass
class Coder:
    """Somebody who changes the schema and runs the command."""

    chain: Chain
    in_main: set[int] = field(default_factory=lambda: {1})
    wrong: dict[str, Exception] = field(default_factory=dict[str, Exception])
    recorded: list[int] = field(default_factory=list[int])
    said: str = ""

    def runs(self) -> int:
        said: list[str] = []
        code = make(
            self.chain, prove=self._prove, record=self._record, in_main=self.in_main.__contains__, say=said.append
        )
        self.said = "\n".join(said)
        return code

    def _prove(self, chain: Chain, number: int, say: Callable[[str], None]) -> str:
        """It sees everything that the proof is about."""
        if "proof" in self.wrong:
            raise self.wrong["proof"]
        for kind in ("yaml", "sql", "run.sql"):
            assert (chain.folder / f"{number:04}.{kind}").exists()
        return f'{{"from": {chain.before(number)}, "tables": {len(shape_of(chain.snapshot(number)))}}}\n'

    def _record(self, number: int) -> None:
        if "record" in self.wrong:
            raise self.wrong["record"]
        self.recorded.append(number)

    def changes(self, schema: str) -> None:
        self.chain.schema.write_text(schema)

    def sets_start(self, number: int = 2) -> None:
        path = self.chain.folder / f"{number:04}.yaml"
        before = path.read_text()
        path.write_text(before.replace("column: size}", "column: size, start: normal}"))
        assert path.read_text() != before

    def files(self) -> set[str]:
        return {path.name for path in self.chain.folder.iterdir()} - {"0001.sql", "schema.sql"}

    def text(self, name: str) -> str:
        return (self.chain.folder / name).read_text()


@pytest.fixture
def coder(tmp_path: Path) -> Coder:
    (tmp_path / "0001.sql").write_text(SMALL)
    (tmp_path / "schema.sql").write_text(SMALL)
    return Coder(Chain(tmp_path, tmp_path / "schema.sql"))


def test_without_a_change_it_says_so_and_ends_with_0(coder: Coder):
    coder.changes(SMALL.replace("-- where it comes from", "-- from where"))
    assert coder.runs() == 0
    assert "hasn't changed" in coder.said
    assert coder.files() == set()


def test_a_schema_that_sqlite_cant_read_is_refused(coder: Coder):
    coder.changes(SMALL.replace(ROLE, "  role TEXT NOT NULL\n"))
    assert coder.runs() == 1
    assert "SQLite can't read the schema: near" in coder.said
    assert f"Correct {coder.chain.schema}, and run this again." in coder.said
    assert coder.files() == set()


def test_what_is_missing_is_named_and_the_draft_stays_to_be_completed(coder: Coder):
    coder.changes(SIZED)
    assert coder.runs() == 1
    assert "note.size: which value do old rows get? Set `start`" in coder.said
    assert str(coder.chain.folder / "0002.yaml") in coder.said
    assert coder.files() == {"0002.yaml"}
    assert "add_column: {table: note, column: size}" in coder.text("0002.yaml")


def test_what_is_gone_has_to_be_put_back_or_renamed(coder: Coder):
    coder.changes(SMALL.replace(ROLE, "  author TEXT NOT NULL,\n"))
    assert coder.runs() == 1
    assert "nothing may be removed" in coder.said
    assert "- rename: {table: note, from: role, to: <its new name>}" in coder.said
    assert coder.files() == {"0002.yaml"}
    (coder.chain.folder / "0002.yaml").write_text(
        "from: 1\noperations:\n  - rename: {table: note, from: role, to: author}\n"
    )
    assert coder.runs() == 0
    assert coder.files() == SAVED


def test_a_list_that_cant_be_read_stays_as_it_is(coder: Coder):
    coder.changes(SIZED)
    (coder.chain.folder / "0002.yaml").write_text("from: 1\noperations:\n  - drop: {table: note}\n")
    assert coder.runs() == 1
    assert "there is no `drop`" in coder.said
    assert "drop" in coder.text("0002.yaml")
    assert coder.files() == {"0002.yaml"}


def test_run_again_with_the_start_it_saves_the_version(coder: Coder):
    coder.changes(SIZED)
    assert coder.runs() == 1
    coder.sets_start()
    assert coder.runs() == 0
    assert coder.files() == SAVED
    assert coder.text("0002.sql") == SIZED
    assert "start: normal" in coder.text("0002.yaml")
    assert "'normal'" in coder.text("0002.run.sql")
    assert coder.text("0002.proof.json").startswith('{"from": 1')
    assert coder.recorded == [2]
    seeds = re.findall(r"seed (\d+)", coder.said)
    assert len(set(seeds)) == SEEDS
    assert coder.chain.way(1) == [2]
    coder.in_main.add(2)
    assert coder.runs() == 0
    assert "hasn't changed" in coder.said
    assert coder.recorded == [2]


def test_run_again_after_another_change_it_replaces_the_version(coder: Coder):
    coder.changes(SMALL + LABEL)
    assert coder.runs() == 0
    before = {name: coder.text(name) for name in SAVED}
    coder.changes(SMALL + LABEL + LABEL.replace("label", "color"))
    assert coder.runs() == 0
    assert coder.files() == SAVED
    assert all(coder.text(name) != before[name] for name in SAVED)
    assert coder.chain.before(2) == 1
    assert coder.recorded == [2, 2]


def test_a_version_that_isnt_needed_any_more_has_to_go(coder: Coder):
    coder.changes(SMALL + LABEL)
    assert coder.runs() == 0
    coder.changes(SMALL)
    assert coder.runs() == 1
    assert "the schema is that of version 1 again" in coder.said
    assert "0002.*" in coder.said


def test_a_list_that_isnt_needed_any_more_has_to_go(coder: Coder):
    """The first run left only the list, and then the schema was put back."""
    coder.changes(SIZED)
    assert coder.runs() == 1
    coder.changes(SMALL)
    assert coder.runs() == 1
    assert "hasn't changed since version 1" in coder.said
    assert f"Remove {coder.chain.folder / '0002.yaml'}" in coder.said
    assert coder.files() == {"0002.yaml"}
    (coder.chain.folder / "0002.yaml").unlink()
    assert coder.runs() == 0


def test_a_version_in_main_is_never_replaced(coder: Coder):
    coder.changes(SMALL + LABEL)
    assert coder.runs() == 0
    coder.in_main.add(2)
    before = {name: coder.text(name) for name in SAVED}
    coder.changes(SMALL + LABEL + LABEL.replace("label", "color"))
    assert coder.runs() == 0
    assert {name: coder.text(name) for name in SAVED} == before
    assert coder.chain.numbers() == [1, 2, 3]
    assert coder.chain.before(3) == 2


def test_the_number_of_a_withdrawn_version_is_never_used_again(coder: Coder):
    """It was in main, and its files are gone now."""
    coder.in_main.add(2)
    coder.changes(SMALL + LABEL)
    assert coder.runs() == 0
    assert coder.chain.numbers() == [1, 3]
    assert coder.chain.before(3) == 1
    coder.changes(SMALL + LABEL + LABEL.replace("label", "color"))
    assert coder.runs() == 0
    assert coder.chain.numbers() == [1, 3]
    assert coder.chain.before(3) == 1


@pytest.mark.parametrize("which", ["proof", "trial", "record"])
def test_nothing_is_saved_when_the_proof_or_the_trial_fails(which: str, coder: Coder, monkeypatch: pytest.MonkeyPatch):
    coder.changes(SMALL + LABEL)
    coder.wrong = {"proof": NotProved(["note: a row could get lost"]), "record": ValueError("the epic doesn't go on")}
    coder.wrong = {name: error for name, error in coder.wrong.items() if name == which}
    if which == "trial":
        monkeypatch.setattr(making, "try_out", lambda *given: [f"seed {given[-1]}: note: 1 rows are gone"])
    assert coder.runs() == 1
    reasons = {"proof": "a row could get lost", "trial": "note: 1 rows are gone", "record": "the epic doesn't go on"}
    assert reasons[which] in coder.said
    assert "Nothing but the list was saved" in coder.said
    assert coder.files() == {"0002.yaml"}
    assert coder.recorded == []


def test_it_needs_no_terminal(coder: Coder):
    """Really, as an agent runs it. Only a view is new, so CQL has nothing to prove."""
    coder.changes(f"{SMALL}CREATE VIEW noted AS SELECT ticket FROM note;\n")
    command = [sys.executable, "-m", "migrations.make", "--chain", str(coder.chain.folder)]
    done = subprocess.run(
        ["sh", "-c", 'exec "$@" <&-', "sh", *command], cwd=ROOT, capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert coder.files() == SAVED


def test_main_is_looked_at_where_the_branch_left_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A version that was there once counts too, and one that came to main later doesn't."""

    def git(*arguments: str) -> None:
        who = ["-c", "user.name=Ada", "-c", "user.email=ada@example.com"]
        subprocess.run(["git", *who, *arguments], cwd=tmp_path, check=True, capture_output=True)

    def commit(number: int, *, gone: bool = False) -> None:
        file = tmp_path / "versions" / f"{number:04}.sql"
        file.parent.mkdir(exist_ok=True)
        if gone:
            file.unlink()
        else:
            file.write_text(SMALL)
        git("add", "--all")
        git("commit", "-m", f"version {number}")

    git("init", "-b", "main")
    commit(1)
    commit(2)
    commit(2, gone=True)
    git("checkout", "-b", "feature")
    commit(3)
    git("checkout", "main")
    commit(4)
    git("update-ref", "refs/remotes/origin/main", "main")
    git("checkout", "feature")
    monkeypatch.setattr(making, "ROOT", tmp_path)
    monkeypatch.setattr(checking, "ROOT", tmp_path)
    in_main = making._main_has(Chain(tmp_path / "versions", tmp_path / "schema.sql"))
    assert in_main is not None
    assert [number for number in range(1, 6) if in_main(number)] == [1, 2]


def test_a_first_version_that_isnt_in_main_is_only_a_snapshot(coder: Coder):
    """No swarm has a database with it."""
    coder.in_main = set()
    coder.changes(SIZED)
    assert coder.runs() == 0 and coder.text("0001.sql") == SIZED and coder.files() == set()
    assert "Version 1 is saved" in coder.said and coder.recorded == []
    assert coder.runs() == 0 and "hasn't changed" in coder.said


def test_the_command_makes_versions_of_both_schemas(monkeypatch: pytest.MonkeyPatch):
    made: list[Chain] = []

    def makes(chain: Chain, **_: object) -> int:
        made.append(chain)
        return int(chain == CHAIN)

    monkeypatch.setattr(making, "make", makes)
    assert making.main([]) == 1
    assert made == [CHAIN, SHARED_CHAIN]


def test_without_main_it_says_what_to_do(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    monkeypatch.setattr(making, "ROOT", tmp_path)
    monkeypatch.setattr(checking, "ROOT", tmp_path)
    assert making.main(["--chain", str(tmp_path)]) == 1
    assert "git fetch origin" in capsys.readouterr().out
