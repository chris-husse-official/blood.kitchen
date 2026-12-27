"""Runs and gate runs, how they end, and what waits after that."""

import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.core.core import ProviderWait, Waiting
from swarm_cafe.core.handin import NotAllowed
from swarm_cafe.core.inputs import (
    Checked,
    CheckResult,
    Commit,
    FailedTry,
    GateEnded,
    Interrupted,
    MergeResult,
    ProviderReady,
    Reply,
    RunEnded,
    RunStarted,
    TakeWork,
)
from swarm_cafe.store.db import Refused, Store, StoreInUse
from tests.support.running import Running
from tests.support.world import DEV, SHA, World, contents

TESTS = {1: ("test_1",)}
LATER = datetime(2027, 1, 1, tzinfo=UTC)


def a_task(running: Running, state: str = "in_progress") -> int:
    world = World()
    task = world.task(world.story(world.epic()), state)
    running.save(world)
    return task


def takes(running: Running, ticket: int) -> int:
    running.hand(TakeWork, ticket, role="coder", employee="Ada")
    running.run()
    work = running.core.work(ticket)
    assert work is not None
    return work.id


def starts(running: Running, ticket: int, work: int | None = None, provider: str = "claude") -> int:
    """A run for new work, or for this one."""
    work = takes(running, ticket) if work is None else work
    how = {"provider": provider, "model": "opus", "effort": "high", "file": "runs/1.ndjson"}
    return running.hand(RunStarted, ticket, work=work, **how)


def interrupted(ticket: int, reason: Any) -> Interrupted:
    return Interrupted(id="", ticket=ticket, role="coder", reason=reason)


def failed(ticket: int, **values: Any) -> FailedTry:
    return FailedTry(**{"id": "", "ticket": ticket, "role": "coder", "text": "Lost the connection"} | values)


def refused(running: Running, why: str, kind: Callable[..., Any], ticket: int, **values: Any) -> None:
    before = contents(running.store)
    with pytest.raises(NotAllowed, match=why):
        running.hand(kind, ticket, **values)
    assert contents(running.store) == before


def waits(running: Running, ticket: int) -> Waiting:
    return next(there for there in running.core.waiting() if there.ticket == ticket)


def saved_at(running: Running, event: int) -> datetime:
    return datetime.fromisoformat(running.one("SELECT at FROM event WHERE id = ?", event))


# ---- how work ends --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("reason", ["stopped", "crashed", "usage_limit", "sign_in", "moved_on"])
def test_an_interruption_ends_the_work_and_is_no_try(running: Running, reason: str):
    task = a_task(running)
    for _ in range(4):  # more often than a task may fail
        work = takes(running, task)
        running.hand(Interrupted, task, role="coder", work=work, reason=reason)
        assert running.run() == []
        assert running.core.work(task) is None
    assert running.facts(task).counts.tries == 0
    assert running.facts(task).results == ()
    assert waits(running, task).not_before is None


def test_an_interruption_without_work_is_refused(running: Running):
    task = a_task(running)
    refused(running, "nobody works on task", Interrupted, task, role="coder", reason="stopped")


def test_the_work_on_an_answer_can_be_interrupted_too(running: Running):
    world = World()
    task = world.task(world.story(world.epic()), "blocked", came_from="in_progress")
    running.save(world)
    running.hand(TakeWork, task, role=DEV, employee="Dan")
    running.hand(Interrupted, task, role=DEV, reason="stopped")
    assert running.core.work(task) is None
    assert running.state(task) == "blocked"


def test_commit_and_check_come_together(running: Running):
    task = a_task(running)
    work = takes(running, task)
    check = Checked(tree="t1", output="ok", seconds=2.5)
    running.hand(Commit, task, work=work, sha="c1", branch="b", tests=TESTS, check=check)
    assert running.core.work(task) is None
    assert running.names() == [(task, "built")]
    assert running.state(task) == "code_review"
    row = running.all("SELECT ok, sha, tree, output, seconds, late FROM result WHERE kind = 'check'")
    assert row == [(1, "c1", "t1", "ok", 2.5, 0)]
    assert running.all("SELECT rule, test FROM rule_test") == [(1, "test_1")]


def test_a_failed_check_without_a_commit_counts(running: Running):
    task = a_task(running)
    work = takes(running, task)
    for number in range(9):
        running.hand(CheckResult, task, work=work, ok=False, tree=f"t{number}")
        assert running.run() == []
    assert running.state(task) == "in_progress"
    there = running.core.work(task)
    assert there is not None and there.id == work
    running.hand(CheckResult, task, work=work, ok=False, tree="t9")
    assert running.names() == [(task, "ask")]
    assert running.state(task) == "blocked"
    assert running.core.work(task) is None


def test_a_failed_check_without_a_commit_after_an_old_commit(running: Running):
    task = a_task(running)
    running.hand(Commit, task, sha="c1", branch="b", tests=TESTS)
    running.hand(CheckResult, task, sha="c1", ok=False)
    work = takes(running, task)
    running.hand(CheckResult, task, work=work, ok=False, tree="t2")
    running.hand(Interrupted, task, role="coder", work=work, reason="stopped")
    assert running.applies(task, "built") is False
    assert waits(running, task).role == "coder"


def test_a_passed_check_without_a_commit_is_refused(running: Running):
    task = a_task(running)
    refused(running, "only passes on a commit", CheckResult, task, ok=True, tree="t1")
    refused(running, "what it ran on", CheckResult, task, ok=False)


def test_a_tasks_merge_says_what_it_became(running: Running):
    task = a_task(running, "release")
    refused(running, "what it became", MergeResult, task, role="swarm", ok=True, sha=SHA)
    event = running.hand(MergeResult, task, role="swarm", ok=True, sha=SHA, merged="m1")
    assert running.one("SELECT merged FROM result WHERE id = ?", event) == "m1"
    assert running.names()[0] == (task, "merged")


# ---- pauses ---------------------------------------------------------------------------------------------------------


def test_pauses_grow(running: Running):
    task = a_task(running)
    for minutes in (1, 5):
        event = running.hand(FailedTry, task, role="coder", text="Lost the connection")
        assert running.run() == []
        assert waits(running, task).not_before == saved_at(running, event) + timedelta(minutes=minutes)
    running.hand(FailedTry, task, role="coder", text="Lost the connection")
    assert running.names() == [(task, "ask")]
    assert waits(running, task).not_before is None  # now it waits for an answer
    running.hand(Reply, task, role=DEV, text="Try again")
    running.run()
    event = running.hand(FailedTry, task, role="coder", text="Lost the connection")
    assert waits(running, task).not_before == saved_at(running, event) + timedelta(minutes=1)


def test_any_other_result_ends_a_pause(running: Running):
    task = a_task(running)
    running.hand(FailedTry, task, role="coder", text="Lost the connection")
    running.hand(CheckResult, task, ok=False, tree="t1")
    assert waits(running, task).not_before is None


# ---- runs -----------------------------------------------------------------------------------------------------------


def test_a_run_is_saved_from_its_start_to_its_end(running: Running):
    task = a_task(running)
    work = takes(running, task)
    run = starts(running, task, work)
    (there,) = running.core.open_runs()
    assert (there.id, there.work, there.ticket) == (run, work, task)
    assert (there.employee, there.provider, there.file) == ("Ada", "claude", "runs/1.ndjson")
    refused(running, f"run {run} of work {work} is still going on", RunStarted, task, **RUN | {"work": work})
    running.hand(Commit, task, work=work, sha="c1", branch="b", tests=TESTS, check=Checked(tree="t1"))
    end = running.hand(RunEnded, task, run=run, how="handed_in", cost=0.25)
    assert running.core.open_runs() == []
    query = "SELECT role, model, effort, how, cost, started, ended FROM run"
    times = tuple(saved_at(running, event).isoformat() for event in (run, end))
    assert running.all(query) == [("coder", "opus", "high", "handed_in", 0.25, *times)]
    refused(running, f"run {run} has ended already", RunEnded, task, run=run, how="failed")
    refused(running, f"work {work} has ended", RunStarted, task, **RUN | {"work": work})


RUN: dict[str, Any] = {"provider": "claude", "model": "opus", "effort": None, "file": "f"}


def test_a_run_that_does_not_belong_to_the_ticket_is_refused(running: Running):
    task = a_task(running)
    refused(running, "there is no work 999", RunStarted, task, **RUN | {"work": 999})
    refused(running, "there is no run 999", RunEnded, task, run=999, how="failed")


def test_a_run_and_what_ended_it_are_saved_together(running: Running):
    task = a_task(running)
    work = takes(running, task)
    run = starts(running, task, work)
    for then, reason in (
        (failed(task, role=DEV), "but for the coder"),
        (failed(task + 1), "another ticket"),
        (failed(task, work=work + 1), "another work"),
        (interrupted(task, "stopped"), "doesn't fit"),
    ):
        refused(running, reason, RunEnded, task, run=run, how="failed", then=then)
        assert [there.id for there in running.core.open_runs()] == [run]
    event = running.hand(RunEnded, task, run=run, how="failed", then=failed(task))
    assert running.core.open_runs() == []
    assert running.core.work(task) is None
    assert running.all("SELECT id, kind FROM result WHERE id = ?", event) == [(event, "failure")]
    assert running.facts(task).counts.tries == 1


def test_a_run_whose_ticket_has_moved_on_ends_without_a_try(running: Running):
    task = a_task(running)
    run = starts(running, task)
    for number in range(10):
        running.hand(CheckResult, task, ok=False, tree=f"t{number}")
    running.run()
    assert running.state(task) == "blocked"
    running.hand(RunEnded, task, run=run, how="interrupted", then=interrupted(task, "moved_on"))
    assert running.core.open_runs() == []
    assert running.facts(task).counts.tries == 0


# ---- providers ------------------------------------------------------------------------------------------------------


def test_a_usage_limit_holds_up_the_provider(running: Running):
    task = a_task(running)
    run = starts(running, task)
    given: dict[str, Any] = {"how": "interrupted", "then": interrupted(task, "usage_limit")}
    event = running.hand(RunEnded, task, run=run, **given)
    until = saved_at(running, event) + timedelta(minutes=15)
    assert running.core.providers_waiting() == {"claude": ProviderWait("usage_limit", until)}
    assert running.facts(task).counts.tries == 0
    running.restart()
    assert "claude" in running.core.providers_waiting()
    running._now = until  # pyright: ignore[reportPrivateUsage]
    assert running.core.providers_waiting() == {}
    known = running._now + timedelta(hours=3)  # pyright: ignore[reportPrivateUsage]
    running.hand(RunEnded, task, run=starts(running, task), provider_until=known, **given)
    assert running.core.providers_waiting() == {"claude": ProviderWait("usage_limit", known)}
    running.hand(RunEnded, task, run=starts(running, task), **given)  # another run that couldn't say when
    assert running.core.providers_waiting() == {"claude": ProviderWait("usage_limit", known)}


def test_a_refused_sign_in_waits_until_the_provider_is_ready(running: Running):
    task = a_task(running)
    for reason in ("sign_in", "usage_limit"):  # a limit doesn't make a sign-in work again
        run = starts(running, task)
        then = interrupted(task, reason)
        running.hand(RunEnded, task, run=run, how="interrupted", then=then, provider_until=None)
    running._now = LATER  # pyright: ignore[reportPrivateUsage]
    assert running.core.providers_waiting() == {"claude": ProviderWait("sign_in", None)}
    running.hand(ProviderReady, provider="other")
    assert "claude" in running.core.providers_waiting()
    running.hand(ProviderReady, provider="claude")
    assert running.core.providers_waiting() == {}


@pytest.mark.parametrize("reason", ["usage_limit", "sign_in"])
def test_a_problem_of_a_provider_is_the_same_until_a_new_run_succeeds(running: Running, reason: str):
    """One that was going on already when it began says nothing about it."""
    world = World()
    tasks = [world.task(world.story(world.epic()), "in_progress") for _ in range(2)]
    running.save(world)
    first, other = (starts(running, task) for task in tasks)

    def breaks(run: int) -> str:
        then = interrupted(tasks[0], reason)
        running.hand(RunEnded, tasks[0], run=run, how="interrupted", then=then)
        return name()

    def name() -> str:
        return running.core.trouble("claude", running.core.providers_waiting()["claude"])

    began = breaks(first)
    running.hand(RunEnded, tasks[1], run=other, how="handed_in")
    assert name() == began
    running.restart()
    assert name() == began
    running.hand(ProviderReady, provider="claude")  # as each start does for a sign-in
    assert breaks(starts(running, tasks[0])) == began
    work = running.core.work(tasks[1])
    assert work is not None
    running.hand(RunEnded, tasks[1], run=starts(running, tasks[1], work.id), how="handed_in")
    assert breaks(starts(running, tasks[0])) != began


def test_a_reset_without_a_time_zone_is_refused(running: Running):
    task = a_task(running)
    run = starts(running, task)
    then, naive = interrupted(task, "usage_limit"), datetime(2026, 1, 2)
    refused(running, "time zone", RunEnded, task, run=run, how="interrupted", then=then, provider_until=naive)


@pytest.mark.refusals
def test_what_the_database_refuses_of_a_run_is_recorded_with_its_times(running: Running):
    task = a_task(running)
    run = starts(running, task)
    running.change("CREATE TRIGGER no_end BEFORE UPDATE ON run BEGIN SELECT RAISE (ABORT, 'no-end'); END")
    with pytest.raises(Refused):
        running.hand(RunEnded, task, run=run, how="interrupted", provider_until=LATER)
    assert LATER.isoformat() in running.one("SELECT facts FROM refusal")


# ---- gates ----------------------------------------------------------------------------------------------------------


def test_a_pass_counts_for_the_same_gate_command_and_tree_only(running: Running):
    task = a_task(running)
    run = starts(running, task)
    ran: dict[str, Any] = {"gate": "check", "command": "just check", "waited": 1.5, "seconds": 20.0, "file": "g.log"}
    running.hand(GateEnded, task, tree="t1", ok=True, run=run, **ran)
    running.hand(GateEnded, task, tree="t2", ok=False, **ran)
    assert running.core.passed("check", "just check", "t1")
    assert not running.core.passed("check", "just check", "t2")
    assert not running.core.passed("build", "just check", "t1")
    assert not running.core.passed("check", "make check", "t1")
    query = "SELECT ticket, run, tree, ok, waited, seconds, file FROM gate_run ORDER BY id"
    assert running.all(query) == [(task, run, "t1", 1, 1.5, 20.0, "g.log"), (task, None, "t2", 0, 1.5, 20.0, "g.log")]
    refused(running, "there is no run 999", GateEnded, task, tree="t1", ok=True, run=999, **ran)


@pytest.mark.refusals
def test_a_run_only_ends_and_a_gate_run_never_changes(running: Running):
    task = a_task(running)
    run = starts(running, task)
    ran: dict[str, Any] = {"gate": "check", "command": "just check", "waited": 0.0, "seconds": 1.0, "file": "g.log"}
    running.hand(GateEnded, task, tree="t1", ok=False, **ran)
    ends = "UPDATE run SET ended = 'now', how = 'failed'"
    for change in (f"{ends}, model = 'x'", "UPDATE run SET file = 'x'", "DELETE FROM run"):
        with pytest.raises(Refused, match="history-only-grows"):
            running.change(change)
    for change in ("UPDATE gate_run SET ok = 1", "DELETE FROM gate_run"):
        with pytest.raises(Refused, match="history-only-grows"):
            running.change(change)
    with pytest.raises(Refused, match="one-open-run"):
        running.change(
            """INSERT INTO run (id, work, ticket, employee, role, provider, model, file, started)
              SELECT (SELECT max(id) FROM event), work, ticket, employee, role, provider, model, file, started
              FROM run WHERE id = ?""",
            run,
        )
    running.change(ends)
    with pytest.raises(Refused, match="history-only-grows"):
        running.change(ends)


# ---- the lock -------------------------------------------------------------------------------------------------------

HOLDS = """
import sys
from pathlib import Path
from swarm_cafe.store.db import Store
with Store.open(Path(sys.argv[1]), holder=sys.argv[2]):
    print("open", flush=True)
    sys.stdin.read()
"""


def test_the_lock_says_who_has_it(tmp_path: Path):
    path, holder = tmp_path / "swarm.db", "process 12 on box in /work"
    Store.open(path, holder="a process with a much longer description, long gone").close()
    command = [sys.executable, "-c", HOLDS, str(path), holder]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as other:
        assert other.stdout is not None and other.stdout.readline() == "open\n"
        with pytest.raises(StoreInUse, match=holder) as error:
            Store.open(path)
        assert error.value.holder == holder
        other.communicate("")
    with Store.open(path), pytest.raises(StoreInUse) as error:  # one that doesn't say who it is
        Store.open(path)
    assert error.value.holder == ""
