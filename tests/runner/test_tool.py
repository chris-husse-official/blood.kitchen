"""What an agent can do with the command `swarm`, and what comes of nonsense on its socket."""

import json
import os
import socket
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.inside import swarm
from swarm_cafe.runner.tool import LIMIT, Reply, Request, Tool
from tests.runner.conftest import Opens
from tests.support.containers import Local
from tests.support.swarms import HAND_IN, ONLY_CHECK, SwarmUnderTest


def test_what_each_command_answers(running_swarm: SwarmUnderTest):
    there = running_swarm
    script = f"""\
swarm ticket
swarm check
echo > bad
swarm check
rm bad
swarm hand-in --test 1=test_it
swarm hand-in --message Built
swarm hand-in --message Built --test 1
swarm hand-in --message Built --test 1=test_it
echo one > "a b.txt"
swarm hand-in --message Built --test 2=test_it
swarm ask
swarm ask coder Why
{HAND_IN}
swarm check
"""
    (task,) = there.tasks(there.epic(script))
    there.until(lambda: there.ends(task) == ["handed_in"])
    said = there.heard(task).split("$ ")[1:]
    answers = {line.split("\n")[0]: line.split("\n", 1)[1] for line in said}
    assert "# Task 3: Task 0" in answers["swarm ticket"] and "- Rule 1: It works" in answers["swarm ticket"]
    assert [line for line in said if line.startswith("swarm check\n")] == [
        "swarm check\nCheck passed.\n\nchecking\n(exit code 0)\n",
        "swarm check\nCheck failed.\n\nchecking\nbad is there\nsh check.sh ended with exit code 1\n(exit code 1)\n",
        "swarm check\nThis run is over. Stop now.\n(exit code 1)\n",
    ]
    assert "The message is missing" in answers["swarm hand-in --test 1=test_it"]
    assert "no test is named for rule 1" in answers["swarm hand-in --message Built"]
    assert "nothing changed" in answers["swarm hand-in --message Built"]
    assert "'1' isn't a rule's number and its test" in answers["swarm hand-in --message Built --test 1"]
    assert "nothing changed" in answers["swarm hand-in --message Built --test 1=test_it"]
    assert "has no rule 2" in answers["swarm hand-in --message Built --test 2=test_it"]
    assert "swarm ask <role>" in answers["swarm ask"] and "swarm ask <role>" in answers["swarm ask coder Why"]
    assert answers[HAND_IN] == "It's handed in. You're finished, so stop now.\n(exit code 0)\n"


def test_everything_wrong_with_a_hand_in_is_named_at_once(running_swarm: SwarmUnderTest):
    there = running_swarm
    script = f"echo no > docs/design/T2.md\nswarm hand-in more --fast --test 1 --test 7=test_it --message\n{HAND_IN}"
    (task,) = there.tasks(there.epic(script))
    there.until(lambda: there.ends(task) == ["failed"])
    said = there.heard(task).split("$ swarm ")[1]
    for one in (
        "- '--fast' isn't known here",
        "- 'more' isn't known here",
        "- --message has nothing after it",
        "- '1' isn't a rule's number and its test",
        "- docs/design/T2.md is protected",
        "- the story of task 3 has no rule 7",
        "- no test is named for rule 1",
        "Use `swarm hand-in ",
    ):
        assert one in said


def test_a_question_ends_the_run(running_swarm: SwarmUnderTest):
    there = running_swarm
    (task,) = there.tasks(there.epic('swarm ask dev-lead "Which one?"'))
    there.until(lambda: there.state(task) == "blocked" and there.ends(task) == ["asked"])
    assert "The question is asked. You're finished, so stop now.\n(exit code 0)" in there.heard(task)
    assert there.all("SELECT asked, text FROM result WHERE kind = 'question'") == [("dev_lead", "Which one?")]


def test_a_coder_cannot_do_what_others_do(running_swarm: SwarmUnderTest):
    others = ("plan", "review", "merge", "epic", "verify")
    script = "\n".join(f"swarm {verb} something" for verb in (*others, "dance"))
    (task,) = running_swarm.tasks(running_swarm.epic(script))
    running_swarm.until(lambda: running_swarm.ends(task) == ["failed"])
    said = running_swarm.heard(task)
    for verb in others:
        assert f"Your role can't do that: {verb}. " in said
    assert "There is no command 'dance'" in said
    assert said.count("(exit code 1)") == 6


def test_a_run_only_acts_for_itself(opens: Opens, containers: Local):
    """No other run's socket is in its container, and nothing in a request could name another run."""
    with opens(gates=ONLY_CHECK) as there:  # an epic that is merged before the other's task is done has no branch
        epics = [there.epic(f"echo {n} > {n}.txt\nswarm ticket\n{HAND_IN} --ticket 3 --run 1\n{HAND_IN}") for n in "ab"]
        tasks = [there.tasks(epic)[0] for epic in epics]
        there.until_done(*tasks)
        names = [f"run-{run}" for run, ticket in there.all("SELECT id, ticket FROM run") if ticket in tasks]
        runs = [job for job in containers.jobs if job.name in names]
        assert len(runs) == 6  # of a coder and two reviewers for each task
        sockets = [
            mount.source for job in runs for mount in job.mounts if mount.source.is_relative_to(there.home.sockets)
        ]
        assert len(sockets) == len(set(sockets)) == 6
        assert there.home.sockets not in [mount.source for job in runs for mount in job.mounts]
        for task, epic in zip(tasks, epics, strict=True):
            assert f"# Task {task}: " in there.heard(task)
            assert "'--ticket' isn't known here" in there.heard(task)
            assert len(there.built(epic)) == 1


def test_only_tickets_of_its_epic(running_swarm: SwarmUnderTest):
    there = running_swarm
    other = there.epic("true")
    there.cancel(other)
    epic = there.epic(
        "swarm ticket 4\nswarm ticket 5\nswarm ticket 1\nswarm ticket 3\nswarm ticket 99\nswarm ticket x\n"
        f"swarm ticket {2**63}\nswarm note {2**63} Hello"
    )
    assert epic == 4
    (task,) = there.tasks(epic)
    there.until(lambda: there.ends(task) == ["failed"])
    said = there.heard(task)
    assert "# Epic 4: An epic" in said and "- 5: A story (in progress)" in said and "# Story 5: A story" in said
    for number in (1, 3, 99):
        assert f"There is no ticket {number} in your epic." in said
    assert said.count("Use `swarm ticket`") == 2
    assert f"there is no ticket {2**63} in your epic" in said and there.all("SELECT * FROM note") == []


# ---- the socket -----------------------------------------------------------------------------------------------------


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / ("a long name " * 12) / "socket"


@pytest.fixture
def tool(path: Path) -> Generator[Tool]:
    def handle(given: Request) -> Reply:
        if given.verb == "break":
            raise OSError("no space left")
        return Reply(True, f"{given.verb} {dict(given.arguments)}")

    there = Tool(path, handle)
    yield there
    there.close()


def connected(path: Path) -> socket.socket:
    there = socket.socket(socket.AF_UNIX)
    there.settimeout(20)
    folder = os.open(path.parent, os.O_DIRECTORY)
    there.connect(f"/proc/self/fd/{folder}/{path.name}")
    os.close(folder)
    return there


def sent(path: Path, line: bytes) -> dict[str, object]:
    with connected(path) as there:
        try:
            there.sendall(line)
        except BrokenPipeError, ConnectionResetError:
            pass  # it was refused before all of it was read
        with there.makefile("rb") as answer:
            return json.loads(answer.readline())


GOOD = b'{"verb": "ticket", "arguments": {"words": ["1"]}}\n'


@pytest.mark.usefixtures("tool")
@pytest.mark.parametrize(
    "line",
    [
        b"hello\n",
        b"\xff\xfe\n",
        b"[]\n",
        b"{}\n",
        b'{"verb": 1, "arguments": {}}\n',
        b'{"verb": "ticket", "arguments": []}\n',
        b"[" * 100_000 + b"\n",
    ],
)
def test_nonsense_on_the_socket_is_refused(path: Path, line: bytes):
    assert sent(path, line) == {"ok": False, "text": "That isn't a request. Use the command `swarm`", "ends": False}
    assert sent(path, GOOD) == {"ok": True, "text": "ticket {'words': ['1']}", "ends": False}


@pytest.mark.usefixtures("tool")
def test_too_much_on_the_socket_is_refused(path: Path):
    refused = {"ok": False, "text": "That's too long, 8 MB are allowed", "ends": False}
    assert sent(path, b"x" * (LIMIT + (2 << 20))) == refused
    assert sent(path, GOOD)["ok"]


@pytest.mark.usefixtures("tool")
@pytest.mark.parametrize("error", [BrokenPipeError, ConnectionResetError])
def test_the_agent_sees_why_too_much_is_refused(path: Path, monkeypatch: pytest.MonkeyPatch, error: type[OSError]):
    """How the connection breaks depends on who is faster, so here it's chosen."""

    class Breaking(socket.socket):
        def sendall(self, *given: Any) -> None:
            try:
                super().sendall(*given)
            except (BrokenPipeError, ConnectionResetError) as there:
                raise error from there

    monkeypatch.setattr(socket, "socket", Breaking)
    monkeypatch.chdir(path.parent)  # a socket's own path can only be short
    monkeypatch.setenv("SWARM_SOCKET", path.name)
    assert swarm.ask("ask", words=["x" * (LIMIT + (2 << 20))])["text"] == "That's too long, 8 MB are allowed"


@pytest.mark.usefixtures("tool")
def test_a_connection_that_is_closed_or_says_nothing_stops_nobody(path: Path):
    connected(path).close()
    with connected(path) as silent, connected(path) as half:
        half.sendall(GOOD[:10])
        assert sent(path, GOOD)["ok"]
        with connected(path) as gone:
            gone.sendall(GOOD)
        assert sent(path, GOOD)["ok"]
        assert silent.fileno() > 0


@pytest.mark.usefixtures("tool")
def test_what_breaks_is_answered(path: Path):
    assert sent(path, b'{"verb": "break", "arguments": {}}\n')["text"] == "The swarm couldn't do that: no space left"


def test_closing_ends_what_waits(path: Path, tool: Tool):
    with connected(path) as silent:
        tool.close()
        assert silent.recv(1) == b""
    with pytest.raises(ConnectionRefusedError):
        connected(path)


def test_the_swarm_goes_on_after_nonsense(running_swarm: SwarmUnderTest):
    """From inside a run, with what is there in every container."""
    code = (
        "import os, socket; s = socket.socket(socket.AF_UNIX); s.connect(os.environ['SWARM_SOCKET']); s.sendall(b'x')"
    )
    (task,) = running_swarm.tasks(running_swarm.epic(f'python3 -c "{code}"\necho one > one.txt\n{HAND_IN}'))
    running_swarm.until_done(task)
    assert running_swarm.ends(task) == ["handed_in"]
