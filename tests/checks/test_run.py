import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from itertools import count
from pathlib import Path

import pytest

from checks import run, stamp
from checks.run import Part


@pytest.fixture(autouse=True)
def stamps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stamp, "FOLDER", tmp_path / "stamps")


def part(command: list[str] | Callable[[], int], cores: int = 1, inputs: list[str] | None = None) -> Part:
    return Part(command, cores, inputs, {"check"})


def python(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def test_all_parts_run_even_when_one_fails():
    def says_and_fails() -> int:
        print("the reason")
        return 3

    lines: list[str] = []
    parts = {
        "bad": part(says_and_fails),
        "worse": part(python("import sys; print('its reason', file=sys.stderr); sys.exit(1)")),
        "good": part(python("print('all is well')")),
    }
    assert run.run(parts, out=lines.append) == 1
    assert any(re.fullmatch(r"good passed in \d+ s: all is well", line) for line in lines)
    end = lines[-4:]
    assert end[0].startswith("bad failed") and end[1] == "the reason"
    assert end[2].startswith("worse failed") and end[3] == "its reason"


def test_a_part_that_raises_fails_with_its_traceback():
    def raises() -> int:
        raise ValueError("no such thing")

    lines: list[str] = []
    assert run.run({"bad": part(raises), "missing": part(["no-such-command"])}, out=lines.append) == 1
    assert "ValueError: no such thing" in "\n".join(lines)
    assert "no-such-command" in "\n".join(lines)


def test_a_fresh_part_is_skipped_and_named(tmp_path: Path):
    (tmp_path / "input").write_text("1")
    runs: list[int] = []

    def counts() -> int:
        runs.append(1)
        return 0

    parts = {"counted": part(counts, inputs=[str(tmp_path / "input")])}
    lines: list[str] = []
    assert run.run(parts, out=lines.append) == 0
    assert run.run(parts, out=lines.append) == 0
    assert len(runs) == 1
    assert "counted skipped, nothing it reads has changed" in lines
    (tmp_path / "input").write_text("2")
    assert run.run(parts, out=lines.append) == 0
    assert len(runs) == 2


@pytest.mark.parametrize("change_it, code", [(False, 1), (True, 0)])
def test_a_part_isnt_fresh_after_it_failed_or_its_inputs_changed_while_it_ran(
    tmp_path: Path, change_it: bool, code: int
):
    source = tmp_path / "input"
    source.write_text("1")

    def works() -> int:
        if change_it:
            source.write_text("2")
        return code

    assert run.run({"p": part(works, inputs=[str(source)])}, out=lambda _: None) == code
    assert not stamp.fresh("p", [str(source)])


def test_never_more_cores_than_allowed():
    lock = threading.Lock()
    used = 0
    most = 0

    def takes(cores: int) -> Callable[[], int]:
        def work() -> int:
            nonlocal used, most
            with lock:
                used += cores
                most = max(most, used)
            time.sleep(0.05)
            with lock:
                used -= cores
            return 0

        return work

    parts = {f"p{i}": part(takes(cores), cores) for i, cores in enumerate([5, 5, 5, 2, 12, 1, 6, 6])}
    assert run.run(parts, out=lambda _: None) == 0
    assert run.CORES == 12
    assert 5 < most <= 12


def test_a_part_that_needs_too_many_cores_is_refused():
    with pytest.raises(ValueError, match="big needs 13 cores"):
        run.run({"big": part(lambda: 0, cores=13)}, out=lambda _: None)


def test_a_quiet_part_still_shows_progress():
    clock = count(0, 5).__next__  # every look at the clock is 5 seconds later
    seen: list[int] = []
    enough = threading.Event()

    def out(line: str) -> None:
        shown = re.fullmatch(r"quiet … (\d+) s: still at it", line)
        if shown:
            seen.append(int(shown[1]))
            if len(seen) == 4:
                enough.set()

    def quiet() -> int:
        print("still at it")
        return 0 if enough.wait(30) else 1

    assert run.run({"quiet": part(quiet)}, out=out, clock=clock, pause=0.01) == 0
    assert all(later - earlier <= 20 for earlier, later in zip([0, *seen], seen, strict=False))


def test_a_part_waits_for_those_it_comes_after(tmp_path: Path):
    written = tmp_path / "written"

    def writes() -> int:
        time.sleep(0.05)
        written.write_text("1")
        return 1  # it waits until the other one has ended, however that went

    def reads() -> int:
        return 0 if written.exists() else 1

    second = Part(reads, 1, [str(written)], {"check"}, after={"writes", "not in this gate"})
    parts = {"reads": second, "writes": part(writes)}
    lines: list[str] = []
    assert run.run(parts, out=lines.append) == 1
    assert any(line.startswith("reads passed") for line in lines)
    assert stamp.fresh("reads", [str(written)])  # what it reads was only looked at when it started
    assert run.run({"reads": second}, out=lines.append) == 0
    assert lines[-1].startswith("reads skipped")


def test_parts_that_wait_for_each_other_are_refused():
    parts = {name: Part(lambda: 0, 1, None, {"check"}, after={other}) for name, other in ("ab", "ba")}
    with pytest.raises(ValueError, match="a, b wait for each other"):
        run.run(parts, out=lambda _: None)


def test_the_gate_and_only_choose_the_parts(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    ran: list[str] = []

    def named(name: str, *gates: str) -> Part:
        def work() -> int:
            ran.append(name)
            return 0

        return Part(work, 12, None, set(gates))

    parts = {"a": named("a", "check", "verify"), "b": named("b", "verify"), "c": named("c", "check")}
    monkeypatch.setattr(run, "PARTS", parts)
    assert run.main(["verify"]) == 0
    assert run.main(["check", "--only", "c,a"]) == 0
    assert ran == ["a", "b", "a", "c"]
    with pytest.raises(SystemExit) as stopped:
        run.main(["check", "--only", "b"])
    assert stopped.value.code == 2
    assert "check has no part b" in capsys.readouterr().err


def test_every_input_of_a_part_exists():
    for name, part in run.PARTS.items():
        for pattern in part.inputs or []:
            if part.after and pattern.startswith(".cache/"):
                continue  # written by the parts it comes after, and it fails itself when that is missing
            assert list(stamp.ROOT.glob(pattern)), f"{name} reads {pattern}, and there is no such file"


def test_the_tests_of_the_replay_run_again_when_either_model_changes():
    read = {path for pattern in run.PARTS["replay-tests"].inputs or [] for path in stamp.ROOT.glob(pattern)}
    models = stamp.ROOT / "docs/implementation"
    assert {models / "workflow.tla", models / "epics.tla"} <= read


def imported(file: Path) -> set[Path]:
    """The files of tests/ that this one imports, and those that they import."""
    found: set[Path] = set()
    there = [file]
    while there:
        for module, names in re.findall(
            r"^from (tests[\w.]*) import (\([^)]*\)|.*)", there.pop().read_text(), re.MULTILINE
        ):
            folder = stamp.ROOT / module.replace(".", "/")
            files = {folder.with_suffix(".py"), *(folder / f"{name}.py" for name in re.findall(r"\w+", names))}
            new = {one for one in files if one.exists()} - found
            found |= new
            there += new
    return found


def test_a_part_with_tests_runs_again_when_anything_they_import_from_the_tests_changes():
    for name, part in run.PARTS.items():
        if part.inputs is None or not isinstance(part.command, list) or "pytest" not in part.command:
            continue
        asked = [stamp.ROOT / word for word in part.command if word.startswith("tests/")]
        files = {file for path in asked for file in ([path] if path.is_file() else path.rglob("*.py"))}
        assert files, f"{name} doesn't say which tests it runs"
        needed = {stamp.ROOT / "tests/conftest.py", *files}.union(*(imported(file) for file in files))
        read = {path for pattern in part.inputs for path in stamp.ROOT.glob(pattern)}
        assert needed <= read, f"{name} doesn't list {sorted(str(file) for file in needed - read)}"


def collected(command: list[str], *, none: bool = False) -> list[str]:
    """The tests that a command of pytest would run. `none`: there may be none, which pytest calls a failure."""
    asked = [*command, "--collect-only", "-q", "-n", "0"]
    done = subprocess.run(asked, cwd=stamp.ROOT, capture_output=True, text=True)
    assert done.returncode == 0 or none and done.returncode == 5, done.stdout + done.stderr
    return [line for line in done.stdout.splitlines() if "::" in line]


def test_check_needs_no_docker_and_no_gate_asks_a_model():
    asks: dict[str, set[str]] = {"docker": set(), "e2e": set()}
    for marker, gates in asks.items():
        marked = set(collected([sys.executable, "-m", "pytest", "-m", marker], none=True))
        for part in run.PARTS.values():
            if isinstance(part.command, list) and "pytest" in part.command and marked & set(collected(part.command)):
                gates |= part.gates
    assert asks == {"docker": {"verify"}, "e2e": set()}


@pytest.mark.parametrize("gate, whole", [("check", "not slow and not docker and not e2e"), ("verify", "not e2e")])
def test_every_test_is_in_one_part_and_no_search_in_one_that_always_runs(gate: str, whole: str):
    always: list[str] = []
    skipped: list[str] = []
    for part in run.PARTS.values():
        if gate in part.gates and isinstance(part.command, list) and "pytest" in part.command:
            (always if part.inputs is None else skipped).extend(collected(part.command))
    assert sorted(always + skipped) == sorted(collected([sys.executable, "-m", "pytest", "-m", whole]))
    searches = (
        "test_compare.py",
        "test_there_and_back",
        "test_saved_events_are_actions",
        "test_replay.py",
        "tests/crash/",
    )
    assert not [test for test in always if any(name in test for name in searches)]
