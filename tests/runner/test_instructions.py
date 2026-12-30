"""What you write in `#instructions` reaches everybody, in everything they do."""

import re
from typing import get_args

import pytest

from swarm_cafe.chat.chat import Place, Post
from swarm_cafe.core.inputs import NotAllowed
from swarm_cafe.runner.roles import Kind
from swarm_cafe.workflow.types import CODER, PRODUCT_MANAGER
from tests.repo.conftest import Project
from tests.runner.conftest import Opens
from tests.support.swarms import HAND_IN, SwarmUnderTest, plan

ENGLISH = "Use British English"
# plain code, and the short requests to a model
NOT_AGENTS = {"main", "suite", "project_ci", "draft", "release", "merge", "decision", "wake"}


def quiet(there: SwarmUnderTest) -> None:
    there.until(lambda: not there.tick())


def instruct(there: SwarmUnderTest, text: str = ENGLISH) -> None:
    there.you("#instructions", text)
    there.tick()


def has_it(told: str) -> bool:
    """As a part of its own, after everything else."""
    return told.rstrip().endswith(f"    {ENGLISH}") and "\n## What the owner wants from everybody\n" in told


@pytest.mark.rule("R3.4-1")
def test_everybody_who_works_on_an_epic_gets_them(running_swarm: SwarmUnderTest):
    """The start, the plan, a task, all reviews, a question and CI."""
    there = running_swarm
    instruct(there)
    asks = "swarm ask dev_lead 'Which colour?'\nnext run\n"
    epic = there.agreed(story=plan({CODER: f"{asks}echo x > broken\n{HAND_IN}"}))
    there.until(lambda: there.state(epic) == "done")
    kinds = {"Start": "start", "Plan": "plan", "Answer": "question", "Review": "review", "Test": "ci", "": "task"}
    done: set[str] = set()
    for (run,) in there.all("SELECT id FROM run WHERE work IS NOT NULL"):
        told = there.told_in(run)[0]
        assert has_it(told), told
        asked = re.search(r"^## Your request\n\n(\w+)", told, re.MULTILINE)
        done.add(kinds[asked[1] if asked else ""])
    assert done | {"conflict", "session", "stories"} | NOT_AGENTS == set(get_args(Kind.__value__))


@pytest.mark.rule("R3.4-1")
def test_who_solves_a_conflict_gets_them(running_swarm: SwarmUnderTest, project: Project):
    there = running_swarm
    project.save({"docs/design/rules.md": "one\n"}, "a rule")
    instruct(there)
    protects = "echo two > docs/design/rules.md\nswarm protect --message 'Two'\nswarm start"
    epic = there.agreed(text=plan({PRODUCT_MANAGER: f"{protects}\nnext run\nas usual"}))
    there.until(lambda: "started" in there.moves(epic))
    project.save({"docs/design/rules.md": "three\n"}, "another rule")
    there.until(lambda: there.state(epic) == "done")
    runs = there.all("SELECT id FROM run WHERE ticket = ? AND role = ?", epic, PRODUCT_MANAGER)
    told = [there.told_in(run)[0] for (run,) in runs]
    assert any("Solve a conflict" in one for one in told) and all(map(has_it, told))


@pytest.mark.rule("R3.4-1")
def test_every_session_gets_them_and_no_short_request(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.written()
    instruct(there)
    there.you("#general", "Hello\nwakes: ada, dev, quinn, cy, pam")
    there.you(f"#{epic}", "Yes")
    quiet(there)
    for name in ("Pam", "Dev", "Ada", "Quinn", "Cy"):
        assert has_it(there.told_in(there.sessions(name)[0])[0]), name
    short = there.all("SELECT id FROM run WHERE chat = 'call' OR question IS NOT NULL")
    assert len(short) == 2
    assert not any(ENGLISH in told for (run,) in short for told in there.told_in(run))


def test_what_was_replaced_is_left_out(running_swarm: SwarmUnderTest):
    there = running_swarm
    first = there.core.chat.hand_in(Post("1", "human", Place("instructions"), "Use tabs"))
    thread = Place("instructions", first)
    there.core.chat.hand_in(Post("2", "human", thread, "Use two spaces", replaces=first))
    there.core.chat.hand_in(Post("3", "human", thread, "Use four spaces", replaces=first))
    instruct(there)
    there.you("#general", "@ada hello")
    quiet(there)
    told = there.told_in(there.sessions("Ada")[0])[0]
    assert "tabs" not in told and "two spaces" not in told and "    Use four spaces\n" in told and has_it(told)


def test_without_any_nothing_is_said_about_them(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#general", "@ada hello")
    quiet(there)
    assert "What the owner wants from everybody" not in there.told_in(there.sessions("Ada")[0])[0]


@pytest.mark.rule("R3.4-2")
def test_only_you_write_there(opens: Opens):
    with opens() as there:
        instruct(there)
        with pytest.raises(NotAllowed, match="only the human writes in #instructions"):
            there.core.chat.hand_in(Post("1", "Ada", Place("instructions"), "Use tabs"))
        thread = there.one("SELECT id FROM chat_message")
        with pytest.raises(NotAllowed, match="only the human writes in #instructions"):
            there.core.chat.hand_in(Post("2", "Ada", Place("instructions", thread), "Use tabs"))
        assert there.core.chat.instructions() == [ENGLISH]
