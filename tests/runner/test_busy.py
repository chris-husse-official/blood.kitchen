"""An employee that is asked something while it's working: another session answers, and the work goes on with it."""

import json
from pathlib import Path

import pytest

from swarm_cafe.runner.record import Record, end
from tests.runner.conftest import Opens
from tests.support.gates import Clock
from tests.support.swarms import HAND_IN, HOLD, SwarmUnderTest, does, says, team

ANSWERED = 'touch "$SCRIPTED/asked"; while [ ! -e "$SCRIPTED/answer" ]; do sleep 0.02; done'
QUESTION = "@ada which colour is it?"
BUILDS = f"echo one > one\n{HAND_IN}"


def beside(there: SwarmUnderTest, name: str) -> Path:
    return there.home.caches / "scripted" / name


def quiet(there: SwarmUnderTest) -> None:
    there.until(lambda: not there.tick())


def answered(there: SwarmUnderTest) -> None:
    there.until(lambda: there.one("SELECT count(*) FROM run WHERE chat = 'session' AND how = 'handed_in'"))


def handled(there: SwarmUnderTest) -> list[tuple[str, int]]:
    return there.all("SELECT employee, run FROM chat_handled WHERE employee = 'Ada'")


@pytest.mark.rule("R5.1-1")
@pytest.mark.parametrize("where", ["the task", "#general"])
def test_it_answers_with_what_it_is_doing(running_swarm: SwarmUnderTest, where: str):
    """Its second session has the end of the first one's record, and the files with what isn't committed."""
    there = running_swarm
    work = f"echo dark blue > colour\necho I took the second one\n{HOLD}\n{HAND_IN}"
    (task,) = there.tasks(there.epic(work))
    there.until_held()
    where = f"#{task}" if where == "the task" else where
    there.you(where, f"{QUESTION}\n\n{does('swarm message {here} "It is $(cat colour)"; echo lost > colour')}")
    answered(there)
    assert there.said(where)[-1] == ("Ada", "It is dark blue") and there.ends(task) == [None]
    (run,) = there.sessions("Ada")
    told = there.told_in(run)[0].partition("\n## You're working at the same time\n")[2]
    assert f"working on task {task}, Task 0." in told and "I took the second one" in told
    assert "a copy of the files there" in told
    there.let_go()
    there.until_done(task)
    assert there.ends(task) == ["handed_in"]
    assert there.git("show", f"{there.commit_of(task)}:colour") == "dark blue"  # what the session changed stays there


def test_about_another_epic_it_has_the_files_of_that_one(running_swarm: SwarmUnderTest):
    there = running_swarm
    (task,) = there.tasks(there.epic(f"echo dark blue > colour\n{HOLD}\n{HAND_IN}"))
    there.until_held()
    other = there.written("Another")
    there.you(f"#{other}", f"{QUESTION}\n\n{does('swarm message {here} "$(ls colour 2>&1)"')}")
    answered(there)
    assert "No such file" in there.said(f"#{other}")[-1][1]
    told = there.told_in(there.sessions("Ada")[0])[0]
    assert f"working on task {task}" in told and "a copy of the files there" not in told
    there.let_go()
    there.until_done(task)


def test_it_answers_without_the_files_when_they_cant_be_copied(running_swarm: SwarmUnderTest):
    """Git can't read one of them. The same happens when one changes or goes while it's copied."""
    there = running_swarm
    (task,) = there.tasks(there.epic(f"echo dark blue > colour; chmod 000 colour\n{HOLD}\nrm -f colour\n{BUILDS}"))
    there.until_held()
    there.you(f"#{task}", f"{QUESTION}\n\n{does('swarm message {here} "$(ls colour 2>&1)"')}")
    answered(there)
    assert "No such file" in there.said(f"#{task}")[-1][1]
    told = there.told_in(there.sessions("Ada")[0])[0]
    assert f"working on task {task}" in told and "a copy of the files there" not in told
    there.let_go()
    there.until_done(task)


def test_who_isnt_working_reads_nothing_about_work(running_swarm: SwarmUnderTest):
    there = running_swarm
    (task,) = there.tasks(there.epic(f"{HOLD}\n{BUILDS}"))
    there.until_held()
    there.you(f"#{task}", "@quinn which colour is it?")
    answered(there)
    assert "at the same time" not in there.told_in(there.sessions("Quinn")[0])[0]
    there.let_go()
    there.until_done(task)


def test_it_reads_your_message_with_its_next_command(running_swarm: SwarmUnderTest):
    """Once, and the message is only handled by the session that answers it."""
    there = running_swarm
    look = "swarm thread '#general'"
    (task,) = there.tasks(there.epic("true"))
    work = "\n".join([HOLD, look, "echo and then", look, BUILDS])
    there.script("coder", task, work)
    there.until_held()
    there.you(f"#{task}", f"{QUESTION}\n\n{does(f'{ANSWERED}\nswarm message {{here}} Blue')}")
    there.until(beside(there, "asked").exists)
    there.let_go()
    there.until_done(task)
    before, _, after = there.heard(task).partition("and then")
    new = f"This was written on task {task} while you're working on it."
    assert before.count(new) == before.count(QUESTION) == 1
    assert new not in after and QUESTION not in after
    assert handled(there) == [] and there.said(f"#{task}")[-1][0] == "human"
    beside(there, "answer").touch()
    answered(there)
    (run,) = there.sessions("Ada")
    assert there.said(f"#{task}")[-1] == ("Ada", "Blue") and handled(there) == [("Ada", run)]


def test_what_was_there_before_isnt_news(running_swarm: SwarmUnderTest):
    there = running_swarm
    (task,) = there.tasks(there.epic("true"))
    there.script("coder", task, f"swarm thread '#general'\n{BUILDS}")
    there.you(f"#{task}", "It isn't urgent")
    there.until_done(task)
    assert "It isn't urgent" not in there.heard(task)


@pytest.mark.rule("R5.1-1")
def test_a_question_that_you_pass_on_needs_no_free_coder(opens: Opens):
    """There is only one place for coders, and it's taken."""
    ada, bob = ({"name": name, "role": "coder", "provider": "scripted", "model": "one"} for name in ("Ada", "Bob"))
    with opens(employees=[ada, bob, *team()], limits={"coders": 1}) as there:
        asks = f"swarm ask owner 'Which colour?'\nnext run\nswarm answer Blue\nnext run\n{BUILDS}"
        (first,) = there.tasks(there.epic(asks))
        there.until(lambda: there.state(first) == "blocked")
        (second,) = there.tasks(there.epic(f"{HOLD}\necho two > two\n{HAND_IN}"))
        there.until_held()
        there.you(f"#{first}", f"@bob you decide\n\n{says({'answered': False})}")
        there.until(lambda: "Blue" in [text for _, text in there.results(first, "reply")])
        assert there.said(f"#{first}")[-1][0] == "Bob" and there.ends(second) == [None]
        there.let_go()
        there.until_done(first, second)


# ---- the end of a record --------------------------------------------------------------------------------------------


def update(**values: object) -> str:
    return json.dumps({"method": "session/update", "params": {"update": values}})


def spoken(text: str) -> str:
    return update(sessionUpdate="agent_message_chunk", content={"type": "text", "text": text})


def test_the_end_of_a_record_is_what_was_said_and_done(tmp_path: Path):
    path = tmp_path / "run.ndjson"
    assert end(path, 100) == ""  # it has just been started
    there = Record(path)
    there.say("started", Clock()())
    for line in (
        json.dumps({"id": 1, "method": "session/prompt", "params": {"prompt": [{"type": "text", "text": "Build it"}]}}),
        spoken("I look "),
        spoken("at it."),
        update(sessionUpdate="tool_call", title="git  status"),
        update(sessionUpdate="tool_call_update", title="git status"),
        update(sessionUpdate="tool_call_update", status="completed"),
        spoken("Clean."),
    ):
        there.heard(line)
    there.say("check", Clock()(), ok=False)
    there.close()
    with path.open("a") as file:
        file.write('{"method": "session/upd')  # it's still being written
    assert end(path, 100) == "I look at it.\n(git status)\nClean.\n(check failed)"
    assert end(path, 14) == "…(check failed)"
