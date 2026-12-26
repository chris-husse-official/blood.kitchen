import hashlib
from pathlib import Path

import pytest

from checks import tlc

COUNTER = r"""---- MODULE Counter ----
EXTENDS Naturals
VARIABLE x
Init == x = 1
Next == x < 2 /\ x' = x + 1
Spec == Init /\ [][Next]_x
Small == x < 2
Ends == <>(x = 5)
Grows == [][x' > x + 1]_x
====
"""

STUCK_IS_FINE = "CHECK_DEADLOCK FALSE\n"


@pytest.fixture
def module(tmp_path: Path) -> Path:
    path = tmp_path / "Counter.tla"
    path.write_text(COUNTER)
    return path


def nothing_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("a process was started")

    monkeypatch.setattr(tlc.subprocess, "Popen", refuse)


def test_a_violated_invariant_is_named(module: Path):
    r = tlc.run(module, "SPECIFICATION Spec\nINVARIANT Small", workers=1)
    assert (r.ok, r.violated, r.trace[-1]["x"]) == (False, "Small", "2")
    assert len(r.trace) == 2


def test_an_invariant_violated_at_the_start_has_a_trace(tmp_path: Path):
    path = tmp_path / "Pair.tla"
    path.write_text(
        "---- MODULE Pair ----\nVARIABLES a, b\nInit == a = 1 /\\ b = <<{}, {1}>>\nNext == UNCHANGED <<a, b>>\n"
        "Spec == Init /\\ [][Next]_<<a, b>>\nNever == a = 2\n====\n"
    )
    r = tlc.run(path, "SPECIFICATION Spec\nINVARIANT Never", workers=1)
    assert (r.violated, r.trace) == ("Never", [{"a": "1", "b": "<<{}, {1}>>"}])


def test_a_violated_property_is_named(module: Path):
    r = tlc.run(module, STUCK_IS_FINE + "SPECIFICATION Spec\nPROPERTY Ends", workers=1)
    assert (r.ok, r.violated, r.deadlock) == (False, "Ends", False)
    assert r.trace


def test_a_violated_property_stays_unnamed_among_several(module: Path):
    r = tlc.run(module, STUCK_IS_FINE + "SPECIFICATION Spec\nPROPERTIES Ends Spec", workers=1)
    assert (r.ok, r.violated) == (False, None)


def test_a_violated_action_property_is_named(module: Path):
    r = tlc.run(module, STUCK_IS_FINE + "SPECIFICATION Spec\nPROPERTY Spec\nPROPERTY Grows", workers=1)
    assert (r.ok, r.violated) == (False, "Grows")


def test_a_deadlock_is_reported(module: Path):
    r = tlc.run(module, "SPECIFICATION Spec", workers=1)
    assert (r.ok, r.deadlock, r.violated) == (False, True, None)


def test_a_passing_run_counts_its_states_and_passes_its_lines_on(module: Path):
    lines: list[str] = []
    r = tlc.run(module, STUCK_IS_FINE + "SPECIFICATION Spec", workers=1, on_line=lines.append)
    assert (r.ok, r.violated, r.deadlock, r.states, r.trace) == (True, None, False, 2, [])
    assert "\n".join(lines) == r.output


def test_a_good_run_leaves_no_folder(module: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(tlc, "WORK", tmp_path / "work")
    assert tlc.run(module, STUCK_IS_FINE + "SPECIFICATION Spec", workers=1).ok
    assert list((tmp_path / "work").iterdir()) == []


def test_a_failed_run_keeps_its_folder(module: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(tlc, "WORK", tmp_path / "work")
    assert not tlc.run(module, "SPECIFICATION Spec\nINVARIANT Small", workers=1).ok
    with pytest.raises(tlc.TlcError):
        tlc.run(module, "SPECIFICATION Missing", workers=1)
    kept = list((tmp_path / "work").iterdir())
    assert len(kept) == 2
    assert all((folder / "Counter.cfg").exists() and (folder / "Counter.tla").exists() for folder in kept)


def test_more_modules_and_a_dump(module: Path, tmp_path: Path):
    wrapper = tmp_path / "Wrapper.tla"
    wrapper.write_text("---- MODULE Wrapper ----\nEXTENDS Counter\n====\n")
    dump = tmp_path / "out" / "states.dot"
    cfg = STUCK_IS_FINE + "SPECIFICATION Spec"
    assert tlc.run(wrapper, cfg, workers=1, dump=dump, extra={"Counter.tla": COUNTER}).ok
    assert 'label="Next"' in dump.read_text()


def test_a_module_that_does_not_parse_raises(tmp_path: Path):
    path = tmp_path / "Broken.tla"
    path.write_text("---- MODULE Broken ----\nInit == (\n====\n")
    with pytest.raises(tlc.TlcError, match="Parse Error"):
        tlc.run(path, "INIT Init\nNEXT Init", workers=1)


def test_a_jar_with_another_checksum_is_refused(module: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    jar = tmp_path / "other.jar"
    jar.write_bytes(b"something else")
    monkeypatch.setattr(tlc, "JAR", jar)
    nothing_starts(monkeypatch)
    with pytest.raises(tlc.TlcError, match="checksum"):
        tlc.run(module, "SPECIFICATION Spec")


def test_a_download_with_another_checksum_is_not_kept(module: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    source = tmp_path / "source.jar"
    source.write_bytes(b"something else")
    monkeypatch.setattr(tlc, "URL", source.as_uri())
    monkeypatch.setattr(tlc, "JAR", tmp_path / "kept" / "tla2tools.jar")
    nothing_starts(monkeypatch)
    with pytest.raises(tlc.TlcError, match="checksum"):
        tlc.run(module, "SPECIFICATION Spec")
    assert list((tmp_path / "kept").iterdir()) == []


def test_a_download_with_the_right_checksum_is_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    source = tmp_path / "source.jar"
    source.write_bytes(b"the jar")
    jar = tmp_path / "kept" / "tla2tools.jar"
    monkeypatch.setattr(tlc, "URL", source.as_uri())
    monkeypatch.setattr(tlc, "JAR", jar)
    monkeypatch.setattr(tlc, "SHA256", hashlib.sha256(b"the jar").hexdigest())
    assert tlc.verified_jar() == jar
    assert [p.name for p in jar.parent.iterdir()] == ["tla2tools.jar"]


def test_missing_java_says_so(module: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PATH", "")
    with pytest.raises(tlc.TlcError, match="^TLC needs Java, and there is none on this machine$"):
        tlc.run(module, "SPECIFICATION Spec")
