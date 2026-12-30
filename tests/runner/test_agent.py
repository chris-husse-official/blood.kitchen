"""One run of a coder: what it's told, how it ends, and what is kept of it."""

import fcntl
from pathlib import Path
from typing import Any

import pytest

from tests.repo.conftest import nest, write
from tests.runner.conftest import Opens
from tests.support.swarms import APPROVE, HAND_IN, SECRET, SwarmUnderTest, finds

WAITS = "touch begun; while [ ! -e go ]; do sleep 0.02; done; rm begun go"


def test_an_agent_that_forgets_is_reminded_once(running_swarm: SwarmUnderTest):
    there = running_swarm
    (task,) = there.tasks(
        there.epic("echo one > one.txt\nnext turn\ntrue\nnext turn\necho never\nnext run\n" + HAND_IN)
    )
    there.until(lambda: there.ends(task) == ["failed"])
    first, second = there.requests(task)
    assert "# Task 3" in first and second.startswith("You stopped, but nothing is handed in yet.")
    assert there.lines(task)[-1]["why"] == "it stopped without handing in or asking, also after a reminder"
    assert "never" not in there.heard(task)
    there.move_clock(1)
    there.until_done(task)


def test_after_the_reminder_it_can_still_hand_in(running_swarm: SwarmUnderTest):
    (task,) = running_swarm.tasks(running_swarm.epic(f"echo one > one.txt\nnext turn\n{HAND_IN}"))
    running_swarm.until_done(task)
    assert running_swarm.ends(task) == ["handed_in"] and len(running_swarm.requests(task)) == 2
    assert running_swarm.one("SELECT cost FROM run WHERE ticket = ?", task) == 0.5


def test_an_agent_that_stays_after_its_hand_in_is_stopped(running_swarm: SwarmUnderTest):
    there = running_swarm
    (task,) = there.tasks(there.epic(f"echo one > one.txt\n{HAND_IN}\nsleep 1000"))
    there.until(lambda: there.ends(task) and "It's handed in." in there.heard(task))
    there.move_clock(20 / 60)
    for _ in range(5):
        there.tick()
    assert there.ends(task) == [None]  # it has 30 seconds to end its turn
    there.move_clock(11 / 60)
    there.until(lambda: there.ends(task) == ["handed_in"], seconds=60)
    there.until_done(task)
    assert there.ends(task) == ["handed_in"] and there.files(there.commit_of(task)).count("one.txt") == 1


@pytest.mark.rule("R11.4-1")
@pytest.mark.parametrize("how", ["handed_in", "failed", "stopped"])
def test_everything_a_run_did_is_kept(running_swarm: SwarmUnderTest, how: str):
    there = running_swarm
    last = {"handed_in": HAND_IN, "failed": "true", "stopped": "touch begun; sleep 1000"}[how]
    (task,) = there.tasks(there.epic(f"echo one > one.txt; echo the first line\necho the last line\n{last}"))
    if how == "stopped":
        there.until(lambda: list(there.home.worktrees.glob("*/shop/begun")))
        there.swarm.stop()
    else:
        there.until(lambda: there.ends(task) == [how])
    assert "the first line" in there.heard(task) and "the last line" in there.heard(task)
    end = there.lines(task)[-1]
    assert (end["swarm"], end["how"]) == ("ended", "interrupted" if how == "stopped" else how)
    assert there.ends(task) == [end["how"]]


def test_a_sign_in_never_reaches_the_file(running_swarm: SwarmUnderTest):
    there = running_swarm
    script = 'echo "it is $SCRIPTED_SIGN_IN"\necho one > one.txt\nswarm ask owner "Is $SCRIPTED_SIGN_IN right?"'
    (task,) = there.tasks(there.epic(script))
    there.until(lambda: there.ends(task) == ["asked"])
    file = there.one("SELECT file FROM run WHERE ticket = ?", task)
    with open(file) as text:
        kept = text.read()
    assert "it is •••" in there.heard(task) and "Ada\n" not in there.heard(task)
    assert SECRET not in kept and SECRET.replace('"', '\\"') not in kept
    assert there.one("SELECT text FROM result WHERE kind = 'question'") == "Is ••• right?"
    assert SECRET not in there.git("log", "--format=%B", f"swarm/task-{task}")


@pytest.mark.rule("R11.2-3")
def test_a_run_that_takes_too_long_is_stopped(running_swarm: SwarmUnderTest):
    there = running_swarm
    (task,) = there.tasks(there.epic(f"echo half > half.txt\n{WAITS}\nnext run\n{HAND_IN}"))
    there.until(lambda: list(there.home.worktrees.glob("*/shop/begun")))
    there.move_clock(59)
    for _ in range(3):
        there.tick()
    assert there.ends(task) == [None]
    there.move_clock(2)
    there.until(lambda: there.ends(task) == ["failed"])
    assert there.results(task, "failure") == [(None, "the time was up after 60 minutes")]
    there.move_clock(1)
    there.until_done(task)
    assert "half.txt" in there.files(there.commit_of(task))


def test_waiting_for_a_slot_doesnt_count(running_swarm: SwarmUnderTest):
    there = running_swarm
    (task,) = there.tasks(there.epic(f"echo one > one.txt\n{HAND_IN}"))
    slots = there.home.slots / "check"
    slots.mkdir(parents=True)
    with (slots / "1.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        there.until(lambda: there.ends(task) and any(line.get("swarm") == "waiting" for line in there.lines(task)))
        there.move_clock(90)
        for _ in range(3):
            there.tick()
        assert there.ends(task) == [None]
        fcntl.flock(lock, fcntl.LOCK_UN)
    there.until_done(task)
    assert there.ends(task) == ["handed_in"]
    assert there.one("SELECT waited FROM gate_run WHERE ticket = ?", task) >= 90 * 60


@pytest.mark.parametrize("command", ["swarm check", HAND_IN])
@pytest.mark.parametrize(
    ("holder", "seen"),
    [
        ("default, shop, task 9", "default, shop, task 9"),
        ("default, web, task 9", "another project"),
        ("other, shop, task 9", "another project"),
        ("default, shop-2, task 9", "another project"),
        ("other, task 9", "another project"),  # as a version before wrote it
    ],
)
def test_the_agent_sees_who_held_the_slot(running_swarm: SwarmUnderTest, command: str, holder: str, seen: str):
    """But for the name of another project and its ticket."""
    there = running_swarm
    (task,) = there.tasks(there.epic(f"echo one > one.txt\n{command}\n{HAND_IN}"))
    slots = there.home.slots / "check"
    slots.mkdir(parents=True)
    (there.home.holders / "check").mkdir(parents=True)
    (there.home.holders / "check" / "1.holder").write_text(holder)
    with (slots / "1.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        there.until(lambda: there.ends(task) and any(line.get("swarm") == "waiting" for line in there.lines(task)))
        fcntl.flock(lock, fcntl.LOCK_UN)
    there.until_done(task)
    passed = "Check passed." if command == "swarm check" else "It's handed in."
    assert f"$ {command}\nwaiting for a slot of check, held by {seen}\n\n{passed}" in there.heard(task)
    assert there.heard(task).count("waiting for a slot") == 1  # the next command didn't wait


@pytest.mark.parametrize("what", ["protected", "marks", "nested"])
def test_only_what_was_looked_at_is_handed_in(
    running_swarm: SwarmUnderTest, monkeypatch: pytest.MonkeyPatch, what: str
):
    """Something the agent left running writes a file right after the swarm looked for such files."""
    there = running_swarm
    epic = there.epic(f"echo one > one.txt\n{HAND_IN}\n{HAND_IN}\nrm -rf late docs/design/late.md\n{HAND_IN}")
    (task,) = there.tasks(epic)
    looks = there.worktrees.refusals
    looked: list[list[str]] = []

    def looks_too_early(*given: Any, **options: Any) -> list[str]:
        looked.append(looks(*given, **options))
        if len(looked) == 1:
            (path,) = there.home.worktrees.glob("*/shop")
            _write_late(path, what, epic)
        return looked[-1]

    monkeypatch.setattr(there.worktrees, "refusals", looks_too_early)
    there.until_done(task)
    name, refused = {
        "protected": ("docs/design/late.md", "docs/design/late.md is protected"),
        "marks": ("late/a.txt", "late/a.txt still has conflict marks"),
        "nested": ("late", "late/.git is a Git repository inside the project"),
    }[what]
    first, second = there.heard(task).split(f"$ {HAND_IN}\n")[1:3]
    assert "These files changed while check ran" in first and f"- {name}" in first
    assert "Nothing is handed in yet" in second and refused in second
    assert [len(one) for one in looked] == [0, 1, 0]
    assert not [file for file in there.files(there.commit_of(task)) if "late" in file]


def _write_late(path: Path, what: str, epic: int) -> None:
    match what:
        case "protected":
            write(path, {"docs/design/late.md": "late\n"})
        case "marks":
            write(path, {"late/a.txt": f">>>>>>> swarm/epic-{epic}\n"})
        case _:
            nest(path / "late")


def test_what_the_coder_is_told(opens: Opens):
    with opens() as there:
        epic = there.epic(
            {
                "coder": f"echo one > a.txt\n{HAND_IN}\nnext run\n"  # its review finds something
                f"echo > bad\n{HAND_IN}\nrm bad\nswarm ask owner 'Which colour?'\nnext run\n"  # it asks
                "echo two > a.txt\nnext run\n"  # it forgets
                f"swarm check\necho solved > a.txt\n{HAND_IN}",
                "dev_lead": f"{finds('It has no colour', 'a.txt', 'Give it one')}\nnext run\n{APPROVE}",
            }
        )
        (task,) = there.tasks(epic)
        there.until(lambda: there.state(task) == "blocked" and there.ends(task) == ["handed_in", "asked"])
        # meanwhile, somebody else's work comes into the epic
        story, work = there.one("SELECT parent FROM ticket WHERE id = ?", task), there.one("SELECT min(id) FROM work")
        there.worktrees.prepare(epic, story)
        path = there.home.worktrees / "1/shop"
        (path / "a.txt").write_text("another\n")
        other = there.worktrees.commit(epic, story, work, "Bob", "Another", there.worktrees.tree(epic))
        assert there.worktrees.advance(epic, there.worktrees.tip(epic), other)
        there.worktrees.drop_task(story)
        there.answer(task, "Blue")
        there.until(lambda: there.ends(task)[2:] == ["failed"])
        there.move_clock(1)
        there.until_done(task)

        first, second, third, last = (there.requests(task, run)[0] for run in range(4))
        assert "You are Ada, a coder" in first and "`swarm hand-in --message" in first
        for told in (first, second, third, last):
            assert f"# Task {task}: Task 0" in told and "What to build" in told
            assert "## It's part of story 2: A story\n\nWhat it does" in told and "- Rule 1: It works" in told
        assert "came back" not in first and "Somebody has worked" not in first and "failed last" not in first
        assert "- It has no colour\n  Where: a.txt\n  What would fix it: Give it one" in second
        assert "Somebody has worked" not in second  # what was handed in needs no note
        assert "The coder asked the owner: Which colour?\n\nThe owner answered: Blue" in third
        assert "## What failed last\n\n    checking\n    bad is there" in third
        assert "- It has no colour" in third  # nothing was handed in since
        assert "before anything was handed in: it asked the owner: Which colour?" in third
        assert "before anything was handed in: it stopped without handing in" in last
        conflicts = third.partition("## Conflicts")[2].partition("## ")[0]
        assert "- a.txt" in conflicts
        assert "Where a file has conflict marks, both sides are between them." in conflicts
        assert "A file without marks" in conflicts and "binary, or changed on one side and deleted on the" in conflicts


def test_a_conflict_that_isnt_solved_is_refused(opens: Opens):
    with opens() as there:
        epic = there.epic(f"echo one > a.txt\nswarm ask owner Well\nnext run\n{HAND_IN}\necho both > a.txt\n{HAND_IN}")
        (task,) = there.tasks(epic)
        there.until(lambda: there.ends(task) == ["asked"])
        story, work = there.one("SELECT parent FROM ticket WHERE id = ?", task), there.one("SELECT min(id) FROM work")
        there.worktrees.prepare(epic, story)
        (there.home.worktrees / "1/shop" / "a.txt").write_text("another\n")
        other = there.worktrees.commit(epic, story, work, "Bob", "Another", there.worktrees.tree(epic))
        assert there.worktrees.advance(epic, there.worktrees.tip(epic), other)
        there.worktrees.drop_task(story)
        there.answer(task)
        there.until_done(task)
        assert "a.txt still has conflict marks" in there.heard(task)
        assert there.git("show", f"swarm/epic-{epic}:a.txt") == "both"


def test_check_prints_a_lot(opens: Opens):
    """The log has everything, and the agent the end of it."""
    command = {"check": {"command": "seq 1 100000; test ! -e bad"}}
    with opens(gates=command) as there:
        (task,) = there.tasks(there.epic(f"echo > bad\nswarm check\nrm bad\necho one > one.txt\n{HAND_IN}"))
        there.until_done(task)
        said = there.heard(task)
        assert "(the last 200 of 100001 lines, 99801 came before)\n99802\n" in said and "\n99801\n" not in said
        log = there.home.gates / f"{task}-1.log"
        assert len(log.read_text().splitlines()) == 100002


def test_an_error_that_nobody_knows_is_a_failed_try(opens: Opens):
    failing = 'fail {"code": -32603, "message": "Something new"}'
    with opens() as there:
        (task,) = there.tasks(there.epic(failing))
        there.until(lambda: there.ends(task) == ["failed"])
        assert there.results(task, "failure") == [
            (None, "the agent broke, with exit code 1. The end of its file says more")
        ]
        assert len(there.requests(task)) == 1  # it isn't reminded
        assert any("Something new" in str(line) for line in there.lines(task))
