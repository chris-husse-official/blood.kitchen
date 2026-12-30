"""`just prove-all-migrations`, with parts that only note that they ran."""

import subprocess

import pytest

from checks import records, stamp
from checks.run import Part
from migrations import prove_all
from migrations.check import EXAMPLE
from swarm_cafe.store.versions import CHAIN, SHARED_CHAIN


@pytest.fixture
def ran(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    found: list[str] = []
    parts = {name: Part(lambda name=name: found.append(name) or 0, "tests", 1, None, {"migrations"}) for name in "ab"}
    monkeypatch.setattr(prove_all, "PARTS", parts)
    monkeypatch.delattr(records, "outdated")  # it neither reads nor writes dvc.lock
    monkeypatch.delattr(records, "save")
    return found


@pytest.mark.parametrize("touched", [True, False])
def test_a_pull_request_only_proves_when_it_touches_a_migration(
    ran: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], touched: bool
):
    monkeypatch.setattr(prove_all, "touched", lambda _: touched)
    assert prove_all.main(["--if-touched"]) == 0
    assert ran == (["a", "b"] if touched else [])
    assert ("touches no migration" in capsys.readouterr().out) == (not touched)


def test_otherwise_it_always_proves(ran: list[str], monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(prove_all, "touched", lambda _: False)
    assert prove_all.main([]) == 0
    assert ran == ["a", "b"]


def test_it_fails_when_one_part_fails(ran: list[str], monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setitem(prove_all.PARTS, "a", Part(lambda: 1, "tests", 1, None, {"migrations"}))
    assert prove_all.main([]) == 1
    assert ran == ["b"]


def test_it_proves_our_versions_and_the_example_and_no_part_has_a_record():
    assert set(prove_all.PARTS) == {"migration-tests", "proofs"}
    assert all(part.inputs is None for part in prove_all.PARTS.values())
    proofs = prove_all.PARTS["proofs"].first
    assert proofs and proofs[1:3] == ["-m", "migrations.prove"]
    assert [stamp.ROOT / folder for folder in proofs[3:]] == [CHAIN.folder, SHARED_CHAIN.folder, EXAMPLE.folder]


def test_the_recipe_runs_it():
    command = ["just", "--dry-run", "prove-all-migrations", "--if-touched"]
    done = subprocess.run(command, cwd=stamp.ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert 'python -m migrations.prove_all "$@"' in done.stderr
