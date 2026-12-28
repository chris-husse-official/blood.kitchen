import json
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from itertools import count
from pathlib import Path

import pytest
import yaml

from checks import run, stamp
from checks.run import Part
from migrations import prove_all

PYTEST = [sys.executable, "-m", "pytest"]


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


def test_a_current_part_is_skipped_and_named_and_one_that_passes_is_told():
    ran: list[str] = []

    def works(name: str) -> Callable[[], int]:
        return lambda: ran.append(name) or 0

    parts = {name: part(works(name), inputs=["uv.lock"]) for name in ("old", "new")} | {"light": part(works("light"))}
    lines: list[str] = []
    told: list[str] = []
    assert run.run(parts, current={"old"}, passed=told.append, out=lines.append) == 0
    assert sorted(ran) == ["light", "new"] and told == ["new"]
    assert "old skipped, nothing it reads has changed" in lines


@pytest.mark.parametrize("change_it, code", [(False, 1), (True, 0)])
def test_a_part_isnt_recorded_after_it_failed_or_its_inputs_changed_while_it_ran(
    tmp_path: Path, change_it: bool, code: int
):
    source = tmp_path / "input"
    source.write_text("1")

    def works() -> int:
        if change_it:
            source.write_text("2")
        return code

    told: list[str] = []
    parts = {"p": part(works, inputs=[str(source)])}
    assert run.run(parts, passed=told.append, out=lambda _: None) == code
    assert told == []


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


def test_with_fewer_cores_all_parts_still_run_and_a_big_one_runs_alone():
    lock = threading.Lock()
    now: set[str] = set()
    together: list[set[str]] = []

    def works(name: str) -> Callable[[], int]:
        def work() -> int:
            with lock:
                now.add(name)
                together.append(set(now))
            time.sleep(0.05)
            with lock:
                now.remove(name)
            return 0

        return work

    wanted = {"big": 8, "bigger": 12, "small": 1, "smaller": 1}
    parts = {name: part(works(name), cores) for name, cores in wanted.items()}
    assert run.run(parts, cores=3, out=lambda _: None) == 0
    assert set.union(*together) == set(wanted)
    assert all(len(some) == 1 for some in together if some & {"big", "bigger"})
    assert {"small", "smaller"} in together


@pytest.mark.parametrize("may_use, planned", [(3, 3), (12, 12), (15, 12)])
def test_the_gates_plan_with_the_cores_they_may_use(monkeypatch: pytest.MonkeyPatch, may_use: int, planned: int):
    monkeypatch.setattr(run.os, "process_cpu_count", lambda: may_use)
    assert run.available_cores() == planned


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
    told: list[str] = []
    assert run.run(parts, passed=told.append, out=lines.append) == 1
    assert any(line.startswith("reads passed") for line in lines)
    assert told == ["reads"]  # what it reads was only looked at when it started


def test_parts_that_wait_for_each_other_are_refused():
    parts = {name: Part(lambda: 0, 1, None, {"check"}, after={other}) for name, other in ("ab", "ba")}
    with pytest.raises(ValueError, match="a, b wait for each other"):
        run.run(parts, out=lambda _: None)


class Gates:
    """Gates with parts that only note that they ran, and records that are no file."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch):
        self.ran: list[str] = []
        self.saved: list[str] = []
        self.outdated: dict[str, str] = {}
        parts = {
            "light": self.part("light", None, "check", "verify"),
            "heavy": self.part("heavy", ["uv.lock"], "check", "verify"),
            "some": self.part("some", ["uv.lock"], "check"),
            "all": self.part("all", ["uv.lock"], "verify", covers="some"),
        }
        monkeypatch.setattr(run, "PARTS", parts)
        monkeypatch.setattr(run.records, "outdated", lambda _: dict(self.outdated))
        monkeypatch.setattr(run.records, "save", lambda names, _: self.saved.extend(names))

    def part(self, name: str, inputs: list[str] | None, *gates: str, covers: str | None = None) -> Part:
        return Part(lambda: self.ran.append(name) or 0, 12, inputs, set(gates), covers=covers)

    def run(self, *arguments: str) -> tuple[int, list[str]]:
        self.ran.clear()
        return run.main(arguments), self.ran


@pytest.fixture
def gates(monkeypatch: pytest.MonkeyPatch) -> Gates:
    return Gates(monkeypatch)


def test_check_runs_the_light_parts_and_only_says_what_is_outdated(gates: Gates, capsys: pytest.CaptureFixture[str]):
    gates.outdated = {"some": "a.py changed", "all": "a.py changed"}
    assert gates.run("check") == (0, ["light"])
    said = capsys.readouterr().out
    assert "some is outdated: a.py changed" in said and "just verify" in said
    assert "all is outdated" not in said  # that one is for verify


def test_a_full_gate_runs_everything_whatever_is_recorded(gates: Gates):
    assert gates.run("check", "--full") == (0, ["light", "heavy", "some"])
    assert gates.saved == ["heavy", "some"]
    gates.saved.clear()
    assert gates.run("verify", "--full") == (0, ["light", "heavy", "all"])
    assert gates.saved == ["heavy", "all", "some"]  # one that runs all cases has run the few of check too


def test_verify_runs_what_is_outdated(gates: Gates):
    gates.outdated = {"all": "a.py changed"}
    assert gates.run("verify") == (0, ["light", "all"])


@pytest.mark.parametrize("gate, missing", [("check", "some"), ("verify", "all")])
def test_a_pull_request_fails_when_a_part_of_its_gate_is_outdated(gates: Gates, gate: str, missing: str):
    assert gates.run(gate, "--recorded") == (0, ["light"])
    gates.outdated = {missing: "a.py changed"}
    assert gates.run(gate, "--recorded") == (1, ["light"])


@pytest.mark.parametrize("how", [[], ["--full"], ["--recorded"]])
def test_records_that_cannot_be_read_fail_before_anything_runs(
    gates: Gates, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], how: list[str]
):
    def fails(_: object) -> dict[str, str]:
        raise run.records.RecordsFailed("take either side")

    monkeypatch.setattr(run.records, "outdated", fails)
    assert gates.run("check", *how) == (1, [])
    assert "take either side" in capsys.readouterr().out


def test_what_a_part_runs_first_has_to_pass_too():
    lines: list[str] = []
    first = python("print('first'); import sys; sys.exit(4)")
    parts = {
        "good": Part(python("print('second')"), 1, None, {"check"}, first=python("print('first')")),
        "bad": Part(python("print('never')"), 1, None, {"check"}, first=first),
    }
    assert run.run(parts, out=lines.append) == 1
    assert any(re.fullmatch(r"good passed in \d+ s: second", line) for line in lines)
    assert "bad failed with exit code 4:" in lines and "never" not in lines


def test_only_check_looks_at_the_migrations_and_no_gate_proves_one():
    """`just prove-all-migrations` does, which nobody has to run before a push."""
    assert run.PARTS["migrations"].gates == {"check"}
    assert run.PARTS["migrations"].inputs is None
    assert not run.PARTS.keys() & prove_all.PARTS.keys()


def test_only_the_heavy_parts_have_a_record():
    recorded = yaml.safe_load((stamp.ROOT / "dvc.lock").read_text())["stages"]
    assert recorded.keys() <= {name for name, part in run.PARTS.items() if part.inputs is not None}


def test_a_part_that_covers_another_reads_the_same():
    covering = {name: part for name, part in run.PARTS.items() if part.covers}
    assert set(covering) == {"crashes-all", "compare-tests-all"}
    for part in covering.values():
        assert part.covers and part.inputs == run.PARTS[part.covers].inputs


def test_every_input_of_a_part_exists():
    for name, part in run.PARTS.items():
        for pattern in part.inputs or []:
            assert not pattern.startswith(".cache/")  # a pull request has only what is committed
            assert list(stamp.ROOT.glob(pattern)), f"{name} reads {pattern}, and there is no such file"


def test_the_tests_of_the_replay_run_again_when_either_model_changes():
    read = {path for pattern in run.PARTS["replay-tests"].inputs or [] for path in stamp.ROOT.glob(pattern)}
    models = stamp.ROOT / "docs/implementation"
    assert {models / "workflow.tla", models / "epics.tla"} <= read


def test_the_searches_run_again_when_the_download_of_tlc_changes():
    assert {"checks/tlc.py", "checks/download.py"} <= set(run.MODELS)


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


# each of these commands of pytest in one process, since starting it and reading the tests is most of the work
COLLECTS = """
import contextlib, io, json, sys
import pytest
found = []
for words in json.load(sys.stdin):
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        code = pytest.main([*words, "--collect-only", "-q", "-n", "0"])
    found.append([code, said.getvalue()])
print(json.dumps(found))
"""


def collected(*commands: list[str]) -> list[list[str]]:
    """The tests that each of these commands of pytest would run. It may be none."""
    assert all(command[:3] == PYTEST for command in commands)
    asked = json.dumps([command[3:] for command in commands])
    done = subprocess.run([sys.executable, "-c", COLLECTS], cwd=stamp.ROOT, input=asked, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    found: list[list[str]] = []
    for code, said in json.loads(done.stdout.splitlines()[-1]):
        assert code in (0, 5), said  # 5: there are none
        found.append([line for line in said.splitlines() if "::" in line])
    return found


def with_tests(*gates: str) -> list[tuple[Part, list[str]]]:
    """The parts of these gates that run pytest, and their commands."""
    parts = [part for part in (*run.PARTS.values(), *prove_all.PARTS.values()) if part.gates & set(gates)]
    return [(part, part.command) for part in parts if isinstance(part.command, list) and "pytest" in part.command]


def test_check_needs_no_docker_and_no_gate_asks_a_model():
    parts = with_tests("check", "verify", "migrations")
    docker, e2e, *each = collected(
        *([*PYTEST, "-m", marker] for marker in ("docker", "e2e")), *(command for _, command in parts)
    )
    assert docker and e2e and all(each)
    gates: dict[str, set[str]] = {"docker": set(), "e2e": set()}
    for (part, _), tests in zip(parts, each, strict=True):
        for marker, marked in (("docker", docker), ("e2e", e2e)):
            if set(marked) & set(tests):
                gates[marker] |= part.gates
    assert gates == {"docker": {"verify"}, "e2e": set()}


@pytest.mark.parametrize(
    "gates, whole",
    [
        (["check"], "not slow and not docker and not e2e"),
        (["verify"], "not e2e and not migrations and not proofs"),
        (["migrations"], "migrations or proofs"),  # these are the jobs of CI, and leave out none
    ],
)
def test_every_test_is_in_one_part_and_no_search_in_one_that_always_runs(gates: list[str], whole: str):
    parts = with_tests(*gates)
    expected, *each = collected([*PYTEST, "-m", whole], *(command for _, command in parts))
    assert all(each)
    always = [test for (part, _), tests in zip(parts, each, strict=True) if part.inputs is None for test in tests]
    skipped = [test for (part, _), tests in zip(parts, each, strict=True) if part.inputs is not None for test in tests]
    assert sorted(always + skipped) == sorted(expected)
    searches = (
        "test_compare.py",
        "test_there_and_back",
        "test_saved_events_are_actions",
        "test_replay.py",
        "tests/crash/",
        "test_a_detour_",
    )
    assert not [test for test in always if any(name in test for name in searches)]
