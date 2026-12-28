import json
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import replace
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from xdist.scheduler import WorkStealingScheduling

from checks import run, stamp
from checks.run import Lane, Part
from migrations import prove_all
from tests.conftest import long_first

PYTEST = [sys.executable, "-m", "pytest"]


def part(
    command: list[str] | Callable[[], int],
    cores: int = 1,
    inputs: list[str] | None = None,
    lane: Lane = "tests",
    seconds: int = 1,
    after: set[str] | None = None,
) -> Part:
    return Part(command, lane, seconds, inputs, {"check"}, cores=lambda _: cores, after=after or set())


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


class Together:
    """Parts that note which of them run at the same time."""

    def __init__(self) -> None:
        self.started: list[str] = []
        self.seen: list[set[str]] = []
        self._now: set[str] = set()
        self._lock = threading.Lock()

    def part(
        self, name: str, cores: int, lane: Lane = "tests", seconds: int = 1, after: set[str] | None = None
    ) -> Part:
        def work() -> int:
            with self._lock:
                self.started.append(name)
                self._now.add(name)
                self.seen.append(set(self._now))
            time.sleep(0.05)
            with self._lock:
                self._now.remove(name)
            return 0

        return part(work, cores, lane=lane, seconds=seconds, after=after)


def test_each_lane_keeps_to_the_cores_on_its_own():
    together = Together()
    wanted: dict[str, tuple[Lane, int]] = {}
    for number, cores in enumerate([5, 5, 5, 2, 12, 1, 6, 6]):
        wanted |= {f"t{number}": ("tests", cores), f"c{number}": ("computation", cores)}
    parts = {name: together.part(name, cores, lane) for name, (lane, cores) in wanted.items()}
    assert run.run(parts, cores=12, out=lambda _: None) == 0

    def used(lane: Lane) -> list[int]:
        return [sum(wanted[name][1] for name in some if wanted[name][0] == lane) for some in together.seen]

    tests, computation = used("tests"), used("computation")
    assert max(tests) == max(computation) == 12
    assert max(map(sum, zip(tests, computation, strict=True))) > 12  # one lane takes nothing away from the other


def test_with_fewer_cores_all_parts_still_run_and_a_big_one_runs_alone():
    together = Together()
    wanted = {"big": 8, "bigger": 12, "small": 1, "smaller": 1}
    parts = {name: together.part(name, cores) for name, cores in wanted.items()}
    assert run.run(parts, cores=3, out=lambda _: None) == 0
    assert set(together.started) == set(wanted)
    assert all(len(some) == 1 for some in together.seen if some & {"big", "bigger"})
    assert {"small", "smaller"} in together.seen


def test_the_longest_part_starts_first():
    together = Together()
    lengths = {"short": 1, "longest": 30, "long": 20}
    parts = {name: together.part(name, 2, seconds=seconds) for name, seconds in lengths.items()}
    assert run.run(parts, cores=2, out=lambda _: None) == 0
    assert together.started == ["longest", "long", "short"]


def test_short_parts_start_at_once_and_count_nowhere():
    all_there = threading.Barrier(5, timeout=30)

    def meets() -> int:
        all_there.wait()
        return 0

    parts = {f"short{number}": part(meets, 1, lane="short") for number in range(3)}
    parts |= {"tests": part(meets, 1), "computation": part(meets, 1, lane="computation")}
    assert run.run(parts, cores=1, out=lambda _: None) == 0


def test_computation_has_the_lowest_priority():
    lines: list[str] = []
    shows = python("import os; print(os.nice(0))")
    parts = {"computation": replace(part(shows, lane="computation"), first=shows), "tests": part(shows)}
    assert run.run(parts, out=lines.append) == 0
    said = dict(line.split(" passed in ") for line in lines)
    assert said["computation"].endswith(": 19") and said["tests"].endswith(f": {os.nice(0)}")


def test_a_part_that_waits_for_another_lane_starts_after_it():
    together = Together()
    replay = together.part("replay", 1, "computation", seconds=9, after={"pytest"})
    parts = {"replay": replay, "pytest": together.part("pytest", 1), "other": together.part("other", 1, "computation")}
    assert run.run(parts, cores=2, out=lambda _: None) == 0
    assert together.started.index("pytest") < together.started.index("replay")
    assert {"pytest", "replay"} not in [some & {"pytest", "replay"} for some in together.seen]


def test_ctrl_c_works_in_a_part_even_when_the_gate_ignores_it():
    """As it does when a shell started the gate with `&`."""
    shows = "import signal; print(signal.getsignal(signal.SIGINT) is signal.default_int_handler)"
    code = f"""
import sys
from checks.run import Part, hear_ctrl_c, run
hear_ctrl_c()
part = Part([sys.executable, "-c", {shows!r}], "tests", 1, None, set())
sys.exit(run({{"shows": part}}))
"""
    ignoring = ["sh", "-c", "trap '' INT; exec \"$@\"", "sh", *python(code)]
    done = subprocess.run(ignoring, cwd=stamp.ROOT, capture_output=True, text=True)
    assert done.returncode == 0 and done.stdout.strip().endswith(": True"), done.stdout + done.stderr


def workers(part: Part, cores: int) -> int:
    given = run.command(replace(part, command=[run.WORKERS]), cores)
    assert isinstance(given, list)
    return int(given[-1])


@pytest.mark.parametrize(
    ("cores", "wanted"),
    [
        (16, {"pytest": 16, "pytest-all": 12, "docker": 8, "crashes-all": 7, "detours": 8, "compare": 16}),
        (15, {"pytest": 15, "pytest-all": 11, "docker": 8, "crashes-all": 7, "detours": 8, "compare": 15}),
        (8, {"pytest": 8, "pytest-all": 4, "docker": 8, "crashes-all": 3, "detours": 4, "compare": 8}),
        (4, {"pytest": 4, "pytest-all": 4, "docker": 4, "crashes-all": 4, "detours": 4, "compare": 4}),
        (1, {"pytest": 1, "pytest-all": 1, "docker": 1, "crashes-all": 1, "detours": 1, "compare": 1}),
    ],
)
def test_the_workers_follow_the_machine(cores: int, wanted: dict[str, int]):
    assert {name: workers(run.PARTS[name], cores) for name in wanted} == wanted


@pytest.mark.parametrize("cores", [1, 2, 4, 8, 15, 16, 64])
def test_every_part_has_a_worker_and_fits_into_its_lane(cores: int):
    parts = {**run.PARTS, **prove_all.PARTS}
    assert all(workers(part, cores) >= 1 for part in parts.values())
    assert all(part.lane == "short" or 1 <= run.takes(part, cores) <= cores for part in parts.values())
    beside = [("pytest-all", "docker"), ("crashes-all", "detours"), ("migration-tests", "proofs")]
    for pair in beside if cores >= run.FEW else []:
        assert sum(run.takes(parts[name], cores) for name in pair) <= cores


def test_only_what_the_command_says_is_the_number_of_workers():
    ready = [run.command(part, 15) for part in (*run.PARTS.values(), *prove_all.PARTS.values())]
    assert not [words for words in ready if not isinstance(words, list) or run.WORKERS in " ".join(words)]
    assert run.command(run.PARTS["compare"], 15) == [
        *("nice", "-n", "19", sys.executable, "-m", "checks.compare", "--processes", "15", "small")
    ]


@pytest.mark.parametrize(
    ("machine", "allowed", "ci", "planned"),
    [
        (16, set(range(16)), "", 15),
        (16, set(range(16)), "true", 16),
        (16, set(range(1, 16)), "true", 16),  # `just omc gate run` leaves it free in CI too
        (16, {3, 4}, "", 2),
        (1, {0}, "", 1),
    ],
)
def test_core_0_stays_free_but_not_in_ci(
    monkeypatch: pytest.MonkeyPatch, machine: int, allowed: set[int], ci: str, planned: int
):
    now = set(allowed)

    def keep_to(_: int, cores: Iterable[int]) -> None:
        now.clear()
        now.update(cores)

    monkeypatch.setenv("CI", ci)
    monkeypatch.setattr(os, "cpu_count", lambda: machine)
    monkeypatch.setattr(os, "sched_getaffinity", lambda _: set(now))
    monkeypatch.setattr(os, "sched_setaffinity", keep_to)
    run.leave_core_0()
    assert run.available_cores() == planned


def test_each_worker_begins_with_a_long_test():
    """As xdist hands them out (`--dist worksteal`)."""
    tests = [f"test{number}" for number in range(23)]
    long = {"test5", "test6", "test20"}
    order = long_first(tests, long.__contains__, 4)
    assert sorted(order) == sorted(tests)
    begun = begins(order, 4)
    assert len(begun) == 4 and long < set(begun)
    assert [test for test in order if test not in long] == [test for test in tests if test not in long]


@pytest.mark.parametrize("workers", [1, 2, 4, 30])
def test_no_test_is_lost_however_many_are_long(workers: int):
    tests = list(range(23))
    for most in (0, 1, 5, 22, 23):
        assert sorted(long_first(tests, lambda test, most=most: test < most, workers)) == tests
    assert long_first(tests, lambda _: False, workers) == tests


def begins(order: list[str], workers: int) -> list[str]:
    """The first test of each worker, from the scheduler of xdist itself."""

    class Worker:
        gateway = SimpleNamespace(id="worker")
        shutting_down = False

        def __init__(self) -> None:
            self.given: list[int] = []

        def send_runtest_some(self, tests: list[int]) -> None:
            self.given += tests

    there: list[Any] = [Worker() for _ in range(workers)]
    config: Any = SimpleNamespace(getvalue=lambda _: ["popen"] * workers)
    scheduling = WorkStealingScheduling(config)
    for worker in there:
        scheduling.add_node(worker)
        scheduling.add_node_collection(worker, order)
    scheduling.schedule()
    return [order[worker.given[0]] for worker in there]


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

    second = part(reads, inputs=[str(written)], after={"writes", "not in this gate"})
    parts = {"reads": second, "writes": part(writes)}
    lines: list[str] = []
    told: list[str] = []
    assert run.run(parts, passed=told.append, out=lines.append) == 1
    assert any(line.startswith("reads passed") for line in lines)
    assert told == ["reads"]  # what it reads was only looked at when it started


def test_parts_that_wait_for_each_other_are_refused():
    parts = {name: part(lambda: 0, after={other}) for name, other in ("ab", "ba")}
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
        return Part(lambda: self.ran.append(name) or 0, "tests", 1, inputs, set(gates), covers=covers)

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
        "good": replace(part(python("print('second')")), first=python("print('first')")),
        "bad": replace(part(python("print('never')")), first=first),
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
    """The files of tests/ and checks/ that this one imports, and those that they import."""
    found: set[Path] = set()
    there = [file]
    while there:
        for module, names in re.findall(
            r"^from ((?:tests|checks)[\w.]*) import (\([^)]*\)|.*)", there.pop().read_text(), re.MULTILINE
        ):
            folder = stamp.ROOT / module.replace(".", "/")
            files = {folder.with_suffix(".py"), *(folder / f"{name}.py" for name in re.findall(r"\w+", names))}
            files.add(stamp.ROOT / module.split(".")[0] / "__init__.py")
            new = {one for one in files if one.exists()} - found
            found |= new
            there += new
    return found


def runs(part: Part) -> set[Path]:
    """The files that its command names: tests, with the plugin of all tests, or a module of checks/."""
    assert isinstance(part.command, list)
    if "pytest" in part.command:
        asked = [stamp.ROOT / word for word in part.command if word.startswith("tests/")]
        files = {file for path in asked for file in ([path] if path.is_file() else path.rglob("*.py"))}
        assert files, f"{part.command} doesn't say which tests it runs"
        return {stamp.ROOT / "tests/conftest.py", *files}
    module = part.command[part.command.index("-m") + 1]
    assert module.startswith("checks.")
    return {stamp.ROOT / f"{module.replace('.', '/')}.py"}


HEAVY = {name: part for name, part in run.PARTS.items() if part.inputs is not None}


@pytest.mark.parametrize("name", HEAVY)
def test_a_heavy_part_reads_every_file_of_checks_that_it_imports(name: str):
    """And every one of tests/, so that it runs again when any of them changes."""
    files = runs(HEAVY[name])
    needed = files.union(*(imported(file) for file in files))
    read = {stamp.ROOT / file for file in stamp.files(HEAVY[name].inputs or [])}
    assert needed <= read, f"{name} doesn't list {sorted(str(file) for file in needed - read)}"


@pytest.mark.parametrize("name", ["crashes", "crashes-all", "detours"])
def test_a_part_that_plays_the_swarm_reads_what_it_tells_its_agents(name: str):
    """No import leads to these files."""
    told = {file for kind in ("*.md", "*.toml") for file in (stamp.ROOT / "src").rglob(kind)}
    assert told and told <= {stamp.ROOT / file for file in stamp.files(run.PARTS[name].inputs or [])}


def test_the_scheduler_is_no_input_of_a_heavy_part():
    """How many workers there are changes no result."""
    assert all("checks/run.py" not in stamp.files(part.inputs) for part in run.PARTS.values() if part.inputs)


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
    commands = [(part, run.command(replace(part, lane="tests"), 4)) for part in parts]  # without its priority
    return [(part, command) for part, command in commands if isinstance(command, list) and "pytest" in command]


def test_check_needs_no_docker_and_no_gate_asks_a_model_or_the_real_github():
    parts = with_tests("check", "verify", "migrations")
    docker, e2e, github, *each = collected(
        *([*PYTEST, "-m", marker] for marker in ("docker", "e2e", "github")), *(command for _, command in parts)
    )
    assert docker and e2e and github and all(each)
    gates: dict[str, set[str]] = {"docker": set(), "e2e": set(), "github": set()}
    for (part, _), tests in zip(parts, each, strict=True):
        for marker, marked in (("docker", docker), ("e2e", e2e), ("github", github)):
            if set(marked) & set(tests):
                gates[marker] |= part.gates
    assert gates == {"docker": {"verify"}, "e2e": set(), "github": set()}


@pytest.mark.parametrize(
    "gates, whole",
    [
        (["check"], "not slow and not docker and not e2e and not github"),
        (["verify"], "not e2e and not github and not migrations and not proofs"),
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
