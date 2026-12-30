import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path

import pytest

from checks import stamp
from swarm_cafe.home import Home
from swarm_cafe.runner.containers import ContainersFailed
from swarm_cafe.runner.desk import logged, output
from swarm_cafe.runner.gates import GatesThere, Turnstile, gates_in, with_just
from swarm_cafe.scheduler.plan import Group
from swarm_cafe.settings import Tools, Wrong
from tests.support.containers import Local, kill_group
from tests.support.gates import TREE, Suite, taken, until
from tests.support.settings import made

HELD = "waiting for a slot of check, held by default, shop, task 3"
# It ends when the file `go` is there
WAITS = "echo begun; while [ ! -e go ]; do sleep 0.02; done; echo done"


def begun(suite: Suite) -> None:
    until(lambda: "begun" in suite.lines)


@pytest.mark.rule("R8.3-2")
def test_a_second_run_waits_for_the_slot(tmp_path: Path):
    first, second = (Suite(Local(), tmp_path, WAITS) for _ in range(2))
    with first.running("3-1") as one:
        begun(first)
        with second.running("4-1") as two:
            until(lambda: second.lines)  # it hears who has the slot just after it begins to wait
            assert second.lines == [HELD]
            assert not two
            (first.checkout.path / "go").touch()
    assert one[0].ok and one[0].waited == 0 and first.waits == []
    assert two[0].ok and two[0].waited > 0 and second.waits == [True, False]
    assert second.lines == [HELD, "begun", "done"]


def test_two_swarms_share_the_slots(tmp_path: Path):
    one = Suite(Local(), tmp_path, WAITS)
    other = Suite(Local(), tmp_path, "echo begun", namespace="other")
    with one.running():
        begun(one)
        with other.running("7-1"):
            until(lambda: other.waits)
            assert "begun" not in other.lines
            (one.checkout.path / "go").touch()
    assert other.lines == [HELD, "begun"]


def test_waiting_says_who_has_the_slot(tmp_path: Path):
    """Both of them, when there are two."""
    one = Suite(Local(), tmp_path, WAITS, slots=2)
    other = Suite(Local(), tmp_path, WAITS, slots=2, namespace="other")
    other.level = "epic"
    third = Suite(Local(), tmp_path, "true", slots=2)
    with one.running("3-1"):
        begun(one)
        with other.running("12-4"):
            begun(other)
            with third.running("5-1") as result:
                until(lambda: third.lines)
                for suite in (one, other):
                    (suite.checkout.path / "go").touch()
    assert third.lines == [f"{HELD} and other, shop, epic 12"]
    assert third.lines[0] in result[0].file.read_text()


def test_an_agent_that_reads_the_log_doesnt_see_who_had_the_slot(tmp_path: Path):
    """The CI agent gets the end of the suite's log, and another project can have had the slot."""
    one = Suite(Local(), tmp_path, WAITS)
    other = Suite(Local(), tmp_path, "echo waiting for a slot of my own; exit 3", namespace="other")
    with one.running("3-1"):
        begun(one)
        with other.running("5-1") as result:
            until(lambda: other.lines)
            (one.checkout.path / "go").touch()
    assert HELD in result[0].file.read_text()
    assert logged(result[0].file) == output(result[0])
    assert logged(result[0].file).splitlines()[0] == "waiting for a slot of my own"


def test_a_swarm_only_takes_its_own_number(tmp_path: Path):
    """It has 1 slot in its settings, and the other one 2."""
    more = Suite(Local(), tmp_path, WAITS, slots=2, namespace="more")
    fewer = Suite(Local(), tmp_path, "true", slots=1)
    slots = tmp_path / "slots" / "check"
    with more.running("3-1"):
        begun(more)
        assert taken(slots / "1.lock") and not taken(slots / "2.lock")
        with fewer.running("4-1") as result:
            until(lambda: fewer.waits)
            assert not taken(slots / "2.lock")
            (more.checkout.path / "go").touch()
    assert result[0].ok and result[0].waited > 0


def test_a_slot_is_held_while_its_gate_lives_and_free_after(tmp_path: Path):
    command = "echo $PPID > gate; exec sleep 1000"
    code = f"""
from pathlib import Path
from tests.support.containers import Local
from tests.support.gates import Suite
Suite(Local(), Path({str(tmp_path)!r}), {command!r}).run()
"""
    lock = tmp_path / "slots" / "check" / "1.lock"
    written = tmp_path / "default" / "projects" / "shop" / "worktrees" / "1/shop" / "gate"
    with subprocess.Popen([sys.executable, "-c", code], cwd=stamp.ROOT) as swarm:
        until(lambda: written.exists() and written.read_text().strip())
        gate = int(written.read_text())
        try:
            os.kill(swarm.pid, signal.SIGKILL)
            swarm.wait()
            assert taken(lock)
            os.kill(gate, signal.SIGKILL)
            until(lambda: not taken(lock))
        finally:
            kill_group(gate)


# ---- the order within a swarm ---------------------------------------------------------------------------------------


def jobs(containers: Local, number: str) -> int:
    return len([job for job in containers.jobs if job.name == f"check-{number}"])


def test_a_later_run_steps_back_for_an_earlier_one(tmp_path: Path):
    """It gets the slot after it."""
    containers = Local()
    later = Suite(containers, tmp_path, WAITS)
    earlier = Suite(containers, tmp_path, WAITS, beside=later)
    go = later.checkout.path / "go"
    slots = tmp_path / "slots" / "check"
    slots.mkdir(parents=True)
    with (slots / "1.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with later.running("4-1") as second:
            until(lambda: later.waits)
            with earlier.running("5-1", Group.CI) as first:
                until(lambda: earlier.waits and containers.running["check-4-1"].wait(0) is not None)
                later.clock.ahead += timedelta(minutes=10)
                fcntl.flock(lock, fcntl.LOCK_UN)
                begun(earlier)
                later.clock.ahead += timedelta(minutes=10)
                assert not second and "begun" not in later.lines and jobs(containers, "4-1") == 1
                go.touch()
    assert first[0].ok and 10 * 60 <= first[0].waited < 20 * 60
    assert second[0].ok and second[0].waited >= 20 * 60 and second[0].seconds < 60
    assert later.waits == earlier.waits == [True, False]
    assert jobs(containers, "4-1") == 2 and jobs(containers, "5-1") == 1
    assert [file.name for file in slots.iterdir()] == ["1.lock"]


def test_a_run_with_a_slot_goes_on(tmp_path: Path):
    """The earlier one isn't even started meanwhile, and says who it waits for."""
    containers = Local()
    later = Suite(containers, tmp_path, WAITS)
    earlier = Suite(containers, tmp_path, WAITS, beside=later)
    with later.running("3-1") as first:
        begun(later)
        with earlier.running("5-1", Group.CI) as second:
            until(lambda: earlier.lines)
            assert earlier.lines == [HELD] and jobs(containers, "5-1") == 0 and not first
            (later.checkout.path / "go").touch()
    assert first[0].ok and later.waits == [] and jobs(containers, "3-1") == 1
    assert second[0].ok and earlier.waits == [True, False]


def test_a_run_that_may_not_compete_can_be_stopped(tmp_path: Path):
    containers = Local()
    one = Suite(containers, tmp_path, WAITS)
    other = Suite(containers, tmp_path, WAITS, beside=one)
    with one.running("3-1"):
        begun(one)
        with other.running("5-1") as result:
            until(lambda: other.waits)
            other.stop.set()
        (one.checkout.path / "go").touch()
    assert result[0].why == "stopped" and other.waits == [True, False] and jobs(containers, "5-1") == 0


def test_the_turnstile():
    there = Turnstile({"check": 2, "verify": 1})
    for number, key in enumerate(("a", "b", "c")):
        there.enter("check", key, (Group.NEW, 0, number))
    there.enter("verify", "c", (Group.NEW, 0, 9))  # each gate has slots of its own
    assert [there.may_compete("check", key) for key in "abc"] == [True, True, False]
    assert there.may_compete("verify", "c")
    there.has_slot("check", "b")
    there.enter("check", "d", (Group.CI, 0, 9))
    assert [there.may_compete("check", key) for key in "abcd"] == [False, True, False, True]
    there.leave("check", "b")
    assert [there.may_compete("check", key) for key in "acd"] == [True, False, True]


# ---- how it ends ----------------------------------------------------------------------------------------------------


def test_a_silent_gate_is_stopped(tmp_path: Path):
    suite = Suite(Local(), tmp_path, "echo begun; sleep 1000")

    def later(line: str) -> None:
        suite.clock.ahead += timedelta(minutes=11)

    suite.on_line = later
    result = suite.run()
    assert not result.ok and result.why == "silent for 10 minutes"
    assert result.tail == ("begun",) and result.file.read_text().endswith("silent for 10 minutes\n")
    assert not taken(tmp_path / "slots" / "check" / "1.lock")


def test_waiting_for_a_slot_isnt_silence(tmp_path: Path):
    suite = Suite(Local(), tmp_path, "echo begun")
    slots = tmp_path / "slots" / "check"
    slots.mkdir(parents=True)
    with (slots / "1.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with suite.running() as result:
            until(lambda: suite.waits)
            suite.clock.ahead += timedelta(minutes=30)
            fcntl.flock(lock, fcntl.LOCK_UN)
    assert result[0].ok and result[0].waited >= 30 * 60 and result[0].seconds < 60
    assert suite.lines == ["waiting for a slot of check", "begun"]


def test_a_gate_can_be_stopped(tmp_path: Path):
    suite = Suite(Local(), tmp_path, "echo begun; sleep 1000")
    suite.on_line = lambda line: suite.stop.set()
    result = suite.run()
    assert (result.ok, result.why) == (False, "stopped")
    assert not taken(tmp_path / "slots" / "check" / "1.lock")
    assert suite.run("3-2").why == "stopped" and len(suite.lines) == 1  # it doesn't even start


def test_no_process_reports_that_another_one_was_killed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Else the gate would have a result of its own: that its command failed."""

    class Backwards(Local):
        def left(self, **marks: str) -> list[int]:
            return sorted(super().left(**marks), reverse=True)  # the command before what waits for it

    real = os.kill

    def slowly(process: int, sent: int) -> None:
        real(process, sent)
        time.sleep(0.03)

    monkeypatch.setattr(os, "kill", slowly)
    suite = Suite(Backwards(), tmp_path, "echo begun; sleep 1000")
    suite.on_line = lambda line: suite.stop.set()
    result = suite.run()
    assert result.why == "stopped" and result.tail == ("begun",)


def test_a_gate_that_waits_can_be_stopped(tmp_path: Path):
    one, other = Suite(Local(), tmp_path, WAITS), Suite(Local(), tmp_path, "true")
    with one.running():
        begun(one)
        with other.running("4-1") as result:
            until(lambda: other.waits)
            other.stop.set()
        (one.checkout.path / "go").touch()
    assert result[0].why == "stopped" and other.waits == [True, False]


def test_a_red_gate_has_its_output_and_no_reason_beside_it(tmp_path: Path):
    result = Suite(Local(), tmp_path, "echo wrong >&2; exit 3").run()
    assert (result.ok, result.why) == (False, "")
    assert result.tail[0] == "wrong" and result.tail[1].endswith("ended with exit code 3")


def test_the_log_has_everything_and_the_tail_is_short(tmp_path: Path):
    result = Suite(Local(), tmp_path, "seq 1 100000").run()
    assert result.ok
    first, *lines = result.file.read_text().splitlines()
    assert first == f"check of {TREE}: seq 1 100000"
    assert lines == [str(n) for n in range(1, 100001)]
    assert result.tail == tuple(lines[-200:])


def test_what_a_gate_prints_is_never_taken_for_news_about_its_slot(tmp_path: Path):
    line = '{"swarm": "waiting"}'
    suite = Suite(Local(), tmp_path, f"echo '{line}'")
    assert suite.run().tail == (line,) and suite.waits == []


def test_a_gate_whose_container_breaks_has_failed(tmp_path: Path):
    result = Suite(Local(), tmp_path, "kill -9 $PPID; sleep 1000").run()
    assert (result.ok, result.why) == (False, "it broke off")


def test_a_gate_whose_container_doesnt_start_has_failed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def fails(*_: object) -> None:
        raise ContainersFailed("no space left")

    monkeypatch.setattr(Local, "begin", fails)
    result = Suite(Local(), tmp_path, "true", lends=False).run()
    assert (result.ok, result.why, result.tail) == (False, "it broke off", ("no space left",))


def test_a_gate_gets_no_secrets_and_no_socket(tmp_path: Path):
    containers = Local()
    suite = Suite(containers, tmp_path, "true")
    suite.home.save_sign_in("claude", "a secret")
    suite.run()
    job = containers.jobs[0]
    assert job.secrets == {} and "a secret" not in repr(job) and "SWARM_SOCKET" not in job.variables


# ---- in which container ---------------------------------------------------------------------------------------------


def test_a_check_that_no_agent_runs_has_a_coder_only_while_it_needs_one(tmp_path: Path):
    containers = Local()
    one = Suite(containers, tmp_path, WAITS, lends=False)
    other = Suite(containers, tmp_path, "true", beside=one, lends=False)
    with one.running("3-1"):
        begun(one)
        with other.running("4-1") as result:
            until(lambda: other.waits)
            assert containers.begun == ["coder-1"]  # it can't get the slot, so it takes nobody's container
            (one.checkout.path / "go").touch()
    assert result[0].ok and containers.begun == ["coder-1"]
    one.crew.stop()


def test_an_agent_cannot_lead_the_swarm_away_with_a_link(tmp_path: Path):
    """The file that makes check step back is in the folder of its container, where the agent can write too."""
    containers, yours = Local(), tmp_path / "yours"
    later = Suite(containers, tmp_path, "true")
    earlier = Suite(containers, tmp_path, "true", beside=later)
    slots = tmp_path / "slots" / "check"
    slots.mkdir(parents=True)
    with (slots / "1.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with later.running("4-1") as second:
            until(lambda: later.waits)
            (containers.there["check-4-1"].folder / "check-4-1.back").symlink_to(yours)
            with earlier.running("5-1", Group.CI) as first:
                until(lambda: containers.running["check-4-1"].wait(0) is not None)
                fcntl.flock(lock, fcntl.LOCK_UN)
    assert first[0].ok and second[0].ok and not yours.exists()


# ---- what the gates of a version are ---------------------------------------------------------------------------------


OWN = """\
check: {silence_minutes: 25}
tools: {base: debian, setup: [install jq], caches: {CARGO_HOME: cargo}}
"""


def gates(home: Path, files: Mapping[str, Mapping[str, str]]) -> GatesThere:
    """`files`: of each repository. Those of the settings are `gates`."""
    shared = made(gates={"tools": {"base": "alpine", "setup": ["install git"], "caches": {"UV_CACHE_DIR": "uv"}}})
    where = Home(home, "default").project("shop")
    return gates_in(lambda repository, name: files[repository].get(name), list(files), shared, where)


def test_an_adopted_repository_says_itself_what_its_gates_are(tmp_path: Path):
    there = gates(tmp_path, {"shop": {"swarm.yaml": OWN}})
    assert (there.check, there.verify, there.beside) == ("just check", "just verify", False)
    assert there.tools == with_just(Tools("debian", ("install jq",), {"CARGO_HOME": "cargo"}))
    assert there.silence["check"] == timedelta(minutes=25)


def test_as_long_as_nobody_says_more_check_is_the_usual_one(tmp_path: Path):
    """And the whole suite isn't known, so an epic waits for somebody to say it."""
    there = gates(tmp_path, {"web": {}, "api": {}})
    assert (there.check, there.verify) == ("(cd web && just check) && (cd api && just check)", None)
    assert there.tools == Tools("alpine", ("install git",), {"UV_CACHE_DIR": "uv"})
    assert gates(tmp_path, {"shop": {}}).check == "just check"


def test_the_script_comes_after_what_each_repository_has_itself(tmp_path: Path):
    shared = {"check": "cd web && npm test\n", "verify": "#!/usr/bin/env python3\n", "gates.yaml": ""}
    there = gates(tmp_path, {"web": {}, "api": {"swarm.yaml": OWN}, "gates": shared})
    assert there.beside and there.check == "(cd api && just check) && sh gates/check"
    assert there.verify == "(cd api && just verify) && ./gates/verify"


def test_the_image_has_what_all_of_them_install(tmp_path: Path):
    """On the base of the settings, since there can only be one."""
    shared = {"gates.yaml": "tools: {base: alpine, setup: [install git], caches: {UV_CACHE_DIR: uv}}"}
    there = gates(tmp_path, {"web": {}, "api": {"swarm.yaml": OWN}, "gates": shared})
    caches = {"UV_CACHE_DIR": "uv", "CARGO_HOME": "cargo"}
    assert there.tools == with_just(Tools("alpine", ("install git", "install jq"), caches))
    assert there.silence["check"] == timedelta(minutes=25)  # the longest of them


def test_the_image_of_an_adopted_repository_has_just(tmp_path: Path):
    """Its gates are recipes, and the default image can't run them. The line does nothing when it's there already."""
    plain = "check: {}\n"
    (line,) = gates(tmp_path, {"shop": {"swarm.yaml": plain}}).tools.setup
    assert line.startswith("command -v just")
    for own in ("cargo install just", "npm install just-extend", "true # it's just for the tests"):
        tools = json.dumps({"tools": {"setup": [own]}})
        assert gates(tmp_path, {"shop": {"swarm.yaml": tools}}).tools.setup == (own, line)
    beside = {"check": "true\n", "verify": "true\n", "gates.yaml": ""}
    assert gates(tmp_path, {"web": {}, "api": {"swarm.yaml": plain}, "gates": beside}).tools.setup == (line,)
    assert gates(tmp_path, {"web": {}, "gates": beside}).tools.setup == ()


def test_all_that_is_wrong_with_the_gates_is_told_with_its_file(tmp_path: Path):
    files = {"web": {"swarm.yaml": "chekc: {}"}, "api": {"swarm.yaml": OWN}, "gates": {"gates.yaml": "tolos: {}"}}
    with pytest.raises(Wrong) as wrong:
        gates(tmp_path, files)
    first, second = wrong.value.problems
    assert "web/swarm.yaml: chekc" in first and "gates/gates.yaml: tolos" in second
