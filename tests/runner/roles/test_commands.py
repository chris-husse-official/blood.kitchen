"""What each role can do with `swarm`, and what comes of it."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest

from swarm_cafe.core.runs import Work
from swarm_cafe.core.shown import Shown
from swarm_cafe.home import Home
from swarm_cafe.runner.agent import AgentRun, MessagesRun, Session
from swarm_cafe.runner.desk import Shop
from swarm_cafe.runner.roles import part, with_messages
from swarm_cafe.runner.tool import Request
from swarm_cafe.settings import Employee, Model, read
from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD, PRODUCT_MANAGER, QA_LEAD, Level, State
from tests.repo.conftest import Project
from tests.runner.conftest import Opens
from tests.support.swarms import APPROVE, HAND_IN, SwarmUnderTest, finds, gives, scripted, settings_for, team

ONE = f"echo one > one\n{HAND_IN}"
EVERYONE = {"ticket", "note", "ask", "answer", "pass"}
CAN = {
    PRODUCT_MANAGER: EVERYONE | {"epic", "order", "cancel", "protect", "start", "review", "agreed", "say"},
    DEV_LEAD: EVERYONE | {"plan", "review", "replace"},
    CODER: EVERYONE | {"check", "hand-in"},
    QA_LEAD: EVERYONE | {"review", "check"},
    CI_AGENT: EVERYONE | {"verify", "run", "hand-in", "problems"},
}
ROLES = tuple(CAN)
VERBS = sorted(set().union(*CAN.values()) | {"verify", "run", "problems", "merge", "approve"})
KINDS = {
    PRODUCT_MANAGER: (("start", Level.EPIC), ("review", Level.EPIC), ("conflict", Level.EPIC)),
    DEV_LEAD: (("plan", Level.STORY), ("review", Level.TASK)),
    CODER: (("task", Level.TASK),),
    QA_LEAD: (("review", Level.TASK),),
    CI_AGENT: (("ci", Level.EPIC),),
}


class Nobody:
    """Whatever a command wants from the swarm, it fails: here it's only asked whether the role has it."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"it got as far as {name}")


def answers(tmp_path: Path, role: str, verb: str) -> list[str]:
    """What this role is told in each kind of request."""
    runs: list[Session] = []
    nobody = cast(Any, Nobody())
    employee = Employee("Ada", role, Model("scripted", "one", None))
    settings = read(settings_for(None), scripted(Home(tmp_path, "default")))
    shop = Shop(
        nobody, settings, Home(tmp_path, "default"), nobody, nobody, nobody, nobody, nobody, nobody,
        lambda: datetime.now(UTC), print, lambda point: None,
    )  # fmt: skip
    for number, (kind, level) in enumerate([*KINDS[role], ("question", Level.TASK)]):
        shown = Shown(
            id=3, epic=1, level=level, state=State.READY, title="", text="", rules={}, below=(), story=None, fixes=(),
            reviews=(), questions=(), notes=(), reviewed={}, failed=(), last_run=None,
        )  # fmt: skip
        run = AgentRun(
            shop, shown, Work(5, 3, role, "Ada"), 6, employee, nobody, "secret", tmp_path / str(number), None,
            (1, 1, 1), lambda run, kind=kind: part(kind, run, shop),
        )  # fmt: skip
        runs.append(run)
    if role == PRODUCT_MANAGER:
        given = ((), 7, employee, nobody, "secret", tmp_path / "messages")
        runs.append(MessagesRun(shop, *given, lambda run: with_messages(run, shop)))
    return [run._handle(Request(verb, {"words": []})).text for run in runs]  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize(("role", "verb"), [(role, verb) for role in ROLES for verb in VERBS])
def test_a_role_has_its_commands_and_no_others(tmp_path: Path, role: str, verb: str):
    said = answers(tmp_path, role, verb)
    never = [text.startswith(f"Your role can't do that: {verb}. ") for text in said]
    now = [text for text in said if not text.startswith((f"That isn't for this request: {verb}. ", "Your role"))]
    if verb in CAN[role]:
        assert not any(never) and now
    else:
        assert all(never)


def script(role: str, lines: str) -> str:
    return f"What it's for\n\n```script {role}\n{lines}\n```\n"


def told(there: SwarmUnderTest, query: str) -> list[tuple[Any, ...]]:
    return there.all(query)


# ---- the product manager --------------------------------------------------------------------------------------------


@pytest.mark.rule("R9.2-2", "R9.2-3")
def test_protect_takes_only_protected_files(opens: Opens):
    """And commits them when check fails, with its output."""
    lines = (
        "echo no > a.txt; echo 'a new rule' > docs/design/T2.md; echo > bad\n"
        "swarm protect --message 'A new rule'\n"
        "swarm start\n"
        "git show HEAD:a.txt > a.txt\n"
        "swarm protect\n"
        "swarm protect --message 'A new rule'\n"
        "swarm protect --message Again\n"
        "git status --porcelain\n"
        "swarm start"
    )
    with opens(protected=["docs/design/**", "bad"]) as there:
        epic = there.agreed(text=script(PRODUCT_MANAGER, lines))
        there.until(lambda: there.ends(epic, PRODUCT_MANAGER) == ["handed_in"])
        said = there.heard(epic, role=PRODUCT_MANAGER).split("$ swarm ")[1:]
        assert "- a.txt isn't protected" in said[0] and "docs/design" not in said[0].partition("\n")[2]
        assert "Nothing is handed in yet" in said[1] and "docs/design/T2.md" in said[1]
        assert "The message is missing" in said[2]
        assert "It's committed" in said[3] and "check fails" in said[3] and "bad is there" in said[3]
        assert "nothing changed" in said[4]
        assert "$ git status --porcelain\n(exit code 0)" in said[4]
        assert "It's started" in said[5]
        (commit,) = there.built(epic)
        assert there.git("log", "-1", "--format=%an %s", commit) == "Pam A new rule"
        assert there.git("show", "--name-only", "--format=", commit).split() == ["bad", "docs/design/T2.md"]
        ((sha, failed),) = told(there, "SELECT sha, check_failed FROM protected_change")
        assert sha == commit and "bad is there" in failed


@pytest.mark.rule("R9.2-3")
def test_protect_commits_also_when_the_failed_check_left_a_file(opens: Opens):
    lines = "echo > bad\nswarm protect --message 'A new rule'\nswarm start"
    check = {"check": {"command": "sh check.sh || { echo > left-over; exit 1; }"}}
    with opens(protected=["bad"], gates=check) as there:
        epic = there.agreed(text=script(PRODUCT_MANAGER, lines))
        there.until(lambda: there.ends(epic, PRODUCT_MANAGER) == ["handed_in"])
        said = there.heard(epic, role=PRODUCT_MANAGER)
        assert "It's committed" in said and "bad is there" in said
        assert "These files changed while check ran:\n- left-over" in said
        ((sha, failed),) = told(there, "SELECT sha, check_failed FROM protected_change")
        assert "bad is there" in failed and "left-over" not in there.files(sha)


@pytest.mark.parametrize("reviews", [False, True])
def test_a_question_does_not_lose_changed_protected_files(running_swarm: SwarmUnderTest, reviews: bool):
    there = running_swarm
    page = "docs/design/T2.md"
    lines = script(PRODUCT_MANAGER, f"echo new > {page}\nswarm ask owner Well\nrm {page}\nswarm ask owner Well")
    if reviews:
        epic = there.epic(ONE, text=lines)
        there.until(lambda: there.state(there.tasks(epic)[0]) == "done" and not there.tick())
    else:
        epic = there.agreed(text=lines)
    there.until(lambda: there.ends(epic, PRODUCT_MANAGER) == ["asked"])
    first, second = there.heard(epic, role=PRODUCT_MANAGER).split("$ swarm ask owner Well\n")[1:]
    assert f"you changed {page}. Commit that with `swarm protect` first" in first
    assert "The question is asked" in second


def test_a_plan_of_a_changed_protected_file_gets_checks_output(opens: Opens):
    lines = "echo > bad\nswarm protect --message 'A new rule'\nswarm start"
    with opens(protected=["bad"], limits={"coders": 1}) as there:
        epic = there.agreed(text=script(PRODUCT_MANAGER, lines))
        there.until(lambda: there.ends(epic + 1, DEV_LEAD) == ["handed_in"])
        request = there.requests(epic + 1, role=DEV_LEAD)[0]
        assert "bad is there" in request and "The first task has to make check pass again" in request


def messages(lines: str) -> str:
    return f"Hello\n\n```script product_manager\n{lines}\n```"


def heard(there: SwarmUnderTest) -> str:
    """What the commands of the last run about messages printed."""
    file = there.one("SELECT file FROM run WHERE messages IS NOT NULL ORDER BY id DESC LIMIT 1")
    lines = [json.loads(line) for line in Path(file).read_text().splitlines() if line]
    updates = [line["params"]["update"] for line in lines if line.get("method") == "session/update"]
    return "".join(one["content"]["text"] for one in updates if "content" in one)


def test_what_a_message_can_lead_to(running_swarm: SwarmUnderTest):
    """All of it in one run, which ends when nothing is left to do."""
    there = running_swarm
    first, second = there.written(), there.written()
    lines = [
        f"swarm order {second} {first}",
        "swarm note Late",
        f"swarm note {first} 'The shop closes at 8'",
        "swarm say",
        "swarm say 999 Hello",
        f"swarm say {first} 'Not before May'",
        "swarm say 'Both are written'",
        f"swarm agreed {second} 'Build the second one'",
        "swarm agreed 'Yes'",
        f"swarm cancel {first} 'Nobody needs it'",
        "swarm start",
        "swarm ticket 1 | head -1",
    ]
    there.tell(messages("\n".join(lines)))
    there.until(lambda: not there.tick() and there.state(first) == "cancelled")
    said = heard(there)
    for refused in ("swarm note <number>", "swarm say <number>", "there is no ticket 999", "swarm agreed <epic>"):
        assert refused in said
    assert "That isn't for this request: start" in said and "# Epic 1: An epic" in said
    assert there.all("SELECT ticket, text FROM message WHERE sender = 'product_manager' ORDER BY id") == [
        (first, "Not before May"),
        (None, "Both are written"),
    ]
    assert there.all("SELECT ticket, text FROM note") == [(first, "The shop closes at 8")]
    assert there.all("SELECT how FROM run WHERE messages IS NOT NULL") == [("handed_in",)]
    assert f"product manager, about {first}: Not before May" in there.says
    there.until(lambda: there.state(second) != "backlog")  # a model said that it was a yes


def test_messages_that_nobody_can_answer_wait_and_you_are_told(running_swarm: SwarmUnderTest):
    there = running_swarm
    fails = 'fail {"code": -32603, "message": "Broken"}'
    there.tell(messages(f"{fails}\nnext run\n{fails}\nnext run\n{fails}\nnext run\nswarm say Hello"))
    ends = "SELECT how FROM run WHERE messages IS NOT NULL"
    for number in (1, 2, 3):
        there.until(lambda number=number: not there.tick() and there.all(ends) == [("failed",)] * number)
        there.move_clock(6)
    there.until(lambda: not there.tick())
    assert len(there.all(ends)) == 3 and len(there.core.new_messages()) == 1
    assert len([line for line in there.says if line.startswith("for you: The product manager couldn't answer")]) == 1
    there.close()  # the next start tries it again
    there.restart()
    there.until(lambda: there.core.new_messages() == [])


def test_a_letter_that_cant_be_taken_is_said_and_gone(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.tell("Is it done?", 999)
    there.until(lambda: not there.tick())
    assert [line for line in there.says if "isn't taken" in line and "999" in line and "Is it done?" in line]
    assert list(there.home.inbox.iterdir()) == [] and there.core.new_messages() == []


@pytest.mark.rule("R4.6-2", "R4.6-4")
def test_only_the_product_manager_starts_an_epic(running_swarm: SwarmUnderTest):
    """When there is something that only you can settle, you're asked, and the epic waits for it."""
    there = running_swarm
    lines = "swarm ask owner 'Main has a cart already. Still?'\nnext run\nswarm start"
    epic = there.agreed(text=script(PRODUCT_MANAGER, lines))
    there.until(lambda: there.state(epic) == "blocked" and not there.tick())
    assert there.ends(epic, PRODUCT_MANAGER) == ["asked"] and there.state(epic + 1) == "ready"
    there.answer(epic, "Yes, still")
    there.until(lambda: there.state(epic) == "in_progress")
    assert "The owner answered: Yes, still" in there.requests(epic, role=PRODUCT_MANAGER)[0]
    there.until(lambda: there.state(epic + 1) == "in_progress")
    who = told(there, "SELECT role, employee FROM result WHERE kind = 'main_checked'")
    assert who == [(PRODUCT_MANAGER, "Pam")]


def test_an_epic_that_changed_starts_only_after_your_yes(running_swarm: SwarmUnderTest):
    there = running_swarm
    new = {"ticket": 1, "title": "An epic", "text": "Another purpose"}
    lines = f"{gives('e.json', new)}\nswarm epic $HOME/e.json\nswarm start\nswarm agreed 'Yes, like that'\nswarm start"
    epic = there.agreed(text=script(PRODUCT_MANAGER, lines))
    there.until(lambda: there.state(epic) == "in_progress")
    said = there.heard(epic, role=PRODUCT_MANAGER)
    assert "Nothing is handed in yet:\n- you haven't agreed to the current version of epic 1" in said
    assert there.one("SELECT text FROM version WHERE ticket = 1 ORDER BY number DESC LIMIT 1") == "Another purpose"


@pytest.mark.rule("R4.2-7", "R9.2-2", "R9.2-3")
def test_a_story_changes_in_the_review_after_agreed(running_swarm: SwarmUnderTest):
    """Without your yes its review is refused. With it, what changed is a finding, and it's built."""
    there = running_swarm
    story = {"ticket": 2, "title": "A story", "text": "What it does", "rules": {"1": "It works", "2": "It's blue"}}
    new = {"ticket": 1, "title": "An epic", "text": "What it's for", "stories": [story]}
    protect = "echo blue > docs/design/T2.md\nswarm protect --message 'It is blue'"
    lines = (
        f"{gives('e.json', new)}\nswarm epic $HOME/e.json\n{APPROVE}\nswarm agreed 'Make it blue'\n{protect}\n{APPROVE}"
    )
    epic = there.epic(ONE, text=script(PRODUCT_MANAGER, lines))
    # its own text has the script, so it changes too
    there.until(lambda: there.state(there.tasks(epic)[0]) == "done" and not there.tick())
    there.until(lambda: len(there.tasks(epic)) > 1)
    said = there.heard(epic, 0, PRODUCT_MANAGER)
    assert "you haven't agreed to the current version of" in said and "It's reviewed" in said
    found = told(there, "SELECT DISTINCT ticket, what, place FROM finding ORDER BY ticket")
    assert (2, "It was changed in the review", "its text") in found
    plan = there.requests(2, role=DEV_LEAD)[0]
    assert "- Rule 2: It's blue" in plan and "It was changed in the review" in plan
    assert there.one("SELECT count(*) FROM covers WHERE rule = 2") > 0
    assert "It's committed.\n" in said
    protected = there.one("SELECT sha FROM protected_change")
    assert there.git("show", f"{protected}:docs/design/T2.md") == "blue"
    query = "SELECT sha FROM result WHERE kind = 'review' AND role = 'product_manager' ORDER BY id"
    assert told(there, query)[0] == (protected,)


def built_with(there: SwarmUnderTest, lines: str) -> int:
    """An epic in its product review, where the product manager does this."""
    epic = there.epic(ONE, text=script(PRODUCT_MANAGER, lines))
    there.until(lambda: there.state(there.tasks(epic)[0]) == "done" and not there.tick())
    return epic


@pytest.mark.rule("R9.2-3")
def test_a_failed_check_in_the_review_needs_a_finding(opens: Opens):
    lines = f"echo > bad\nswarm protect --message 'A new rule'\n{finds('Check fails', 'bad', 'Make it pass')}"
    with opens(protected=["bad"]) as there:
        epic = built_with(there, lines)
        there.until(lambda: there.ends(epic, PRODUCT_MANAGER) == ["handed_in"])
        said = there.heard(epic, role=PRODUCT_MANAGER)
        assert "It's committed. But check fails with it" in said and "bad is there" in said
        assert "A coder puts that right only when your review has a finding for it, so hand one in" in said


def test_everything_wrong_with_a_start_is_named_at_once(running_swarm: SwarmUnderTest):
    there = running_swarm
    new = {"ticket": 1, "title": "An epic", "text": "Another purpose"}
    lines = f"{gives('e.json', new)}\nswarm epic $HOME/e.json\necho > docs/design/T2.md\nswarm start now\nswarm ask me"
    epic = there.agreed(text=script(PRODUCT_MANAGER, lines))
    there.until(lambda: there.ends(epic, PRODUCT_MANAGER) == ["failed"])
    start, ask = there.heard(epic, role=PRODUCT_MANAGER).split("$ swarm ")[2:]
    assert "- 'now' isn't known here\n- you changed docs/design/T2.md. " in start
    assert "\n- you haven't agreed to the current version of epic 1\n" in start
    assert "- you changed docs/design/T2.md. " in ask and "Use `swarm ask <role>" in ask


def test_everything_wrong_with_the_product_managers_review_is_named_at_once(running_swarm: SwarmUnderTest):
    there = running_swarm
    new = {"ticket": 1, "title": "An epic", "text": "Another purpose"}
    found = {"findings": [{"what": "w", "place": "p", "fix": "f", "ticket": 3, "needs_plan": True}]}
    lines = (
        f"{gives('e.json', new)}\nswarm epic $HOME/e.json\necho > docs/design/T2.md\n"
        f"{gives('f.json', found)}\nswarm review --findings $HOME/f.json\n"
        f"{gives('f.json', {'findings': [{}]})}\nswarm review more --findings $HOME/f.json --text No"
    )
    epic = built_with(there, lines)
    there.until(lambda: there.ends(epic, PRODUCT_MANAGER) == ["failed"])
    first, second = there.heard(epic, role=PRODUCT_MANAGER).split("$ swarm ")[2:]
    for one in (
        "- the text is missing",
        "- you changed docs/design/T2.md. ",
        "- findings[0].needs_plan: only the QA lead",
        "- findings[0].ticket: a finding can't be on ticket 3",
        "- you haven't agreed to the current version of epic 1\n",
        "Use `swarm review ",
    ):
        assert one in first
    for one in ("'more' isn't known", "findings[0].what: is missing", "you changed docs/", "you haven't agreed"):
        assert f"- {one}" in second


def test_everything_wrong_with_an_epic_file_is_named_at_once(running_swarm: SwarmUnderTest):
    there = running_swarm
    story = {"title": "S", "text": "", "rules": {"1": "R"}, "ticket": 2}
    new = {"title": "Next", "text": "", "stories": [story, story]}
    lines = (
        f"{gives('e.json', new)}\nswarm epic $HOME/e.json\nswarm order 1 98 99 x\nswarm cancel 99\nswarm note 99 ' '"
    )
    epic = there.agreed(text=script(PRODUCT_MANAGER, lines))
    there.until(lambda: there.ends(epic, PRODUCT_MANAGER) == ["failed"])
    written, order, cancel, note = there.heard(epic, role=PRODUCT_MANAGER).split("$ swarm ")[1:]
    assert "\n- stories[0].ticket: " in written and "\n- stories[1].ticket: " in written
    for one in ("'x' isn't the number of an epic", "ticket 98 isn't an epic", "ticket 99 isn't an epic"):
        assert f"- {one}" in order
    assert "- the reason is missing" in cancel and "- there is no ticket 99" in cancel
    assert "- the text is missing" in note and "- there is no ticket 99 in your epic" in note


def test_everything_wrong_with_a_protect_is_named_at_once(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.agreed(text=script(PRODUCT_MANAGER, "echo no > a.txt\nswarm protect more --quick"))
    there.until(lambda: there.ends(epic, PRODUCT_MANAGER) == ["failed"])
    said = there.heard(epic, role=PRODUCT_MANAGER)
    for one in ("'--quick' isn't known", "'more' isn't known", "The message is missing", "a.txt isn't protected"):
        assert f"- {one}" in said


def test_the_approval_is_the_one_from_when_the_epic_was_created(opens: Opens):
    story = {"title": "S", "text": "", "rules": {"1": "R"}}
    new = {"title": "Next", "text": "Later", "stories": [story, story]}
    lines = f"{gives('e.json', new)}\nswarm epic $HOME/e.json\nswarm start"
    with opens(approval="owner") as there:
        first = there.agreed(text=script(PRODUCT_MANAGER, lines))
        there.until(lambda: there.ends(first, PRODUCT_MANAGER) == ["handed_in"])
        assert "It's epic 3, with the stories 4 and 5." in there.heard(first, role=PRODUCT_MANAGER)
        there.close()
        config = there.home.config
        config.write_text(config.read_text().replace("approval: owner", "approval: none"))
        there.restart()
        assert there.settings.approval == "none"
        for _ in range(3):
            there.tick()
        assert told(there, "SELECT approval, state FROM ticket WHERE id = 3") == [("owner", "backlog")]


def test_epics_are_ordered_and_cancelled(running_swarm: SwarmUnderTest):
    there = running_swarm
    lines = (
        "swarm order 3 1\nswarm order 3 nine\n"
        "swarm cancel 3\nswarm cancel 3 'It is not needed'\nswarm cancel 1 'Nor this'"
    )
    epic = there.agreed(text=script(PRODUCT_MANAGER, lines))
    other = there.agreed()
    there.reorder(epic, other)
    there.until(lambda: there.ends(epic, PRODUCT_MANAGER) == ["handed_in"])
    said = there.heard(epic, role=PRODUCT_MANAGER)
    assert "swarm order <epic> <epic>" in said and "swarm cancel <number>" in said
    assert there.one("SELECT new_order FROM reorder ORDER BY id DESC LIMIT 1") == f"[{other}, {epic}]"
    assert there.state(other) == there.state(epic) == "cancelled"
    assert there.results(epic, "cancel") == [(None, "Nor this")]


@pytest.mark.parametrize("others", [(), ("one",)])
def test_the_product_manager_solves_a_conflict_in_protected_files(
    opens: Opens, project: Project, others: tuple[str, ...]
):
    start = "echo mine > docs/design/T1.md\nswarm protect --message Mine\nswarm start"
    solve = (
        "cat docs/design/T1.md\nswarm protect --message Both\necho both > docs/design/T1.md; echo > new\n"
        "swarm protect --message Both\nrm new\nswarm protect --message Both"
    )
    with opens(limits={"coders": 1}) as there:
        epic = there.agreed(text=script(PRODUCT_MANAGER, f"{start}\nnext run\n{solve}"), story=script(CODER, ONE))
        there.until(lambda: there.state(epic) == "in_progress")
        project.save({name: "from main\n" for name in ("docs/design/T1.md", *others)}, "On main")
        there.until(lambda: there.ends(epic, PRODUCT_MANAGER) == ["handed_in", "handed_in"])
        request = there.requests(epic, role=PRODUCT_MANAGER)[0]
        assert "- docs/design/T1.md (yours)" in request
        assert (
            "A file without marks is, for example, binary, or changed on one side and deleted on the other" in request
        )
        said = there.heard(epic, role=PRODUCT_MANAGER).split("$ swarm protect --message Both\n")
        assert "<<<<<<< " in said[0] and "docs/design/T1.md still has conflict marks" in said[1]
        assert "new isn't one of the protected files" in said[2]
        assert "It's solved" in said[3]
        ((solution, settled),) = told(there, "SELECT solution, settled FROM finding WHERE protected <> '[]'")
        assert there.git("show", f"{solution}:docs/design/T1.md") == "both"
        main = there.git("rev-parse", "origin/main")
        if others:
            assert settled is None and there.worktrees.tip(epic) != solution
            assert there.git("for-each-ref", "--format=%(objectname)", "refs/swarm/solved").split() == [solution]
        else:
            assert settled == "solved" and there.worktrees.tip(epic) == solution
            assert main in there.git("log", "-1", "--format=%P", solution).split()


# ---- the reviewers --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("role", [DEV_LEAD, QA_LEAD])
def test_what_a_reviewer_changed_is_gone(running_swarm: SwarmUnderTest, role: str):
    there = running_swarm
    changes = f"echo changed > one; echo > new; rm a.txt\ngit status --porcelain\n{finds('No', 'one', 'Yes')}"
    coder = f"{ONE}\nnext run\ngit status --porcelain\ncat one\necho two > two\n{HAND_IN}"
    (task,) = there.tasks(there.epic({"coder": coder, role: f"{changes}\nnext run\n{APPROVE}"}))
    there.until_done(task)
    assert "?? new" in there.heard(task, 0, role)
    assert "$ git status --porcelain\n(exit code 0)\n$ cat one\none\n" in there.heard(task)
    assert "new" not in there.files(there.commit_of(task))


def test_what_a_review_is_refused_for(running_swarm: SwarmUnderTest):
    there = running_swarm
    replan = gives("f.json", {"findings": [{"what": "w", "place": "p", "fix": "f", "needs_plan": True}, {}]})
    good = gives("f.json", {"findings": [{"what": "w", "place": "p", "fix": "f", "needs_plan": True}]})
    lead = (
        f"swarm review\nswarm review --findings nothing.json --text No\n{replan}\n"
        f"swarm review --findings $HOME/f.json --text No\n"
        f"{good}\nswarm review --findings $HOME/f.json --text No\n{APPROVE}"
    )
    tester = "swarm check\nswarm review --changed-test a_test --changed-test b_test --text Fine"
    (task,) = there.tasks(there.epic({"coder": ONE, "dev_lead": lead, "qa_lead": tester}))
    there.until_done(task)
    said = there.heard(task, role=DEV_LEAD).split("$ swarm review")[1:]
    assert "swarm review [--findings <file>]" in said[0]
    assert "there is no file nothing.json" in said[1]
    assert "- findings[1].what: is missing\n- findings[1].place: is missing" in said[2]
    assert "only the QA lead sends a task's finding back to the dev lead" in said[3]
    assert "It's reviewed" in said[4]
    assert "Check has passed on exactly these files before" in there.heard(task, role=QA_LEAD)
    query = "SELECT changed_tests FROM result WHERE kind = 'review' ORDER BY id"
    assert told(there, query) == [("[]",), ('["a_test", "b_test"]',)]


def test_a_file_can_follow_an_equals_sign(running_swarm: SwarmUnderTest):
    there = running_swarm
    found = gives("f.json", {"findings": [{"what": "It is one", "place": "one", "fix": "Make it two"}]})
    tester = f"swarm review --findings=no.json --text=No\n{found}\nswarm review --findings=$HOME/f.json --text=No"
    better = script(CODER, ONE) + script(QA_LEAD, tester)
    new = {"tasks": [{"title": "A better plan", "text": better, "covers": [1]}]}
    lead = f"{gives('p.json', new)}\nswarm answer 'Do this' --plan=$HOME/p.json"
    (task,) = there.tasks(there.epic({"coder": "swarm ask dev_lead 'What now?'", "dev_lead": lead}))
    there.until(lambda: there.ends(task, QA_LEAD) == ["handed_in"])
    assert "It's answered" in there.heard(task, 0, DEV_LEAD)
    said = there.heard(task, role=QA_LEAD)
    assert "there is no file no.json" in said and "It's reviewed" in said
    assert told(there, "SELECT what FROM finding") == [("It is one",)]


def test_a_refused_review_does_not_count_as_the_last_one(running_swarm: SwarmUnderTest):
    """The next request still compares with the one before it, so that commit is kept."""
    there = running_swarm
    coder = f"{ONE}\nnext run\necho two > one\n{HAND_IN}"
    lead = f"{finds('It is one', 'one', 'Make it two')}\nnext run\n{finds('No', 'one', 'Plan it', needs_plan=True)}"
    (task,) = there.tasks(there.epic({"coder": coder, "dev_lead": lead}))
    there.until(lambda: there.ends(task, DEV_LEAD) == ["handed_in", "failed"])
    first = there.one("SELECT sha FROM result WHERE kind = 'commit' ORDER BY id LIMIT 1")
    assert first != there.commit_of(task)
    assert there.git("rev-parse", f"refs/swarm/reviewed/{task}/dev_lead") == first


# ---- questions ------------------------------------------------------------------------------------------------------


def test_the_dev_lead_changes_the_plan_with_its_answer(running_swarm: SwarmUnderTest):
    there = running_swarm
    coder = f"swarm ask dev_lead 'What now?'\nnext run\n{ONE}"
    new = {"title": "A better plan", "text": f"```script coder\n{ONE}\n```\n", "covers": [1]}
    two = {"tasks": [new, new]}
    lead = (
        f"swarm plan x\nswarm answer\n{gives('p.json', two)}\nswarm answer 'Do this' --plan $HOME/p.json\n"
        f"{gives('p.json', {'tasks': [new]})}\nswarm answer 'Do this' --plan $HOME/p.json"
    )
    (task,) = there.tasks(there.epic({"coder": coder, "dev_lead": lead}))
    there.until_done(task)
    said = there.heard(task, 0, DEV_LEAD)
    assert "That isn't for this request: plan. " in said and "swarm answer " in said
    assert "the plan of a task that goes on has exactly one task" in said and "It's answered" in said
    assert f"# Task {task}: A better plan" in there.requests(task)[0]
    assert "The dev_lead answered: Do this" in there.requests(task)[0]


def test_everything_wrong_with_an_answer_is_named_at_once(running_swarm: SwarmUnderTest):
    there = running_swarm
    new = {"title": "Better", "text": "", "covers": [8, 9]}
    lead = (
        f"{gives('p.json', {'tasks': [new]})}\nswarm answer --plan $HOME/p.json\n"
        f"{gives('p.json', {'tasks': [new, new]})}\nswarm answer --plan $HOME/p.json --quick"
    )
    (task,) = there.tasks(there.epic({"coder": "swarm ask dev_lead 'What now?'", "dev_lead": lead}))
    there.until(lambda: there.ends(task, DEV_LEAD) == ["failed"])
    first, second = there.heard(task, role=DEV_LEAD).split("$ swarm ")[1:]
    for one in ("the answer is missing", "Better: story 2 has no rules 8, 9", "no task covers rule 1 any more"):
        assert f"- {one}" in first
    for one in ("the answer is missing", "'--quick' isn't known here", "the plan of a task that goes on has exactly"):
        assert f"- {one}" in second


def test_the_dev_lead_replaces_a_task(running_swarm: SwarmUnderTest):
    there = running_swarm
    new = [{"title": f"Part {n}", "text": "", "covers": [1]} for n in range(2)]
    wrong, right = {"text": "Too big", "tasks": []}, {"text": "Too big", "tasks": new}
    lead = f"{gives('r.json', wrong)}\nswarm replace $HOME/r.json\n{gives('r.json', right)}\nswarm replace $HOME/r.json"
    coder, found = f"{ONE}\nnext run\nswarm ask dev_lead 'It is too big'", finds("Too much", "one", "Less of it")
    epic = there.epic({"coder": coder, "dev_lead": f"{found}\nnext run\n{lead}"})
    (task,) = there.tasks(epic)
    there.until(lambda: there.state(task) == "cancelled")
    assert "another task has to take over" in there.heard(task, role=DEV_LEAD)
    _, first, second = there.tasks(epic)
    there.until_done(first, second)
    assert len(there.results(task, "review")) == 1  # so its commit was kept, until the task was cancelled
    there.until(lambda: not there.tick())
    left = there.git("for-each-ref", "--format=%(refname)", "refs/heads", "refs/swarm").split()
    assert not [ref for ref in left if f"task-{task}" in ref or f"/reviewed/{task}/" in ref]


def test_a_question_is_passed_on_but_not_back(running_swarm: SwarmUnderTest):
    there = running_swarm
    coder = f"swarm ask coder Why\nswarm ask qa_lead 'How is it tested?'\nnext run\n{ONE}"
    tester = "swarm pass qa_lead Well\nswarm pass dev-lead 'It is about the code'"
    lead = f"swarm pass qa_lead 'No, yours'\nswarm answer 'With a test'\nnext run\n{APPROVE}"
    scripts = {"coder": coder, "qa_lead": f"{tester}\nnext run\n{APPROVE}", "dev_lead": lead}
    (task,) = there.tasks(there.epic(scripts))
    there.until_done(task)
    assert "swarm ask <role>" in there.heard(task, 0)
    assert "swarm pass <role>" in there.heard(task, 0, QA_LEAD)
    assert "the qa_lead has passed this question on" in there.heard(task, 0, DEV_LEAD)
    assert there.results(task, "reply") == [(None, "With a test")]


def test_a_stuck_task_is_the_dev_leads_to_decide(running_swarm: SwarmUnderTest):
    there = running_swarm
    broken = 'fail {"code": -32603, "message": "Something new"}'
    coder = f"{broken}\nnext run\n{broken}\nnext run\n{broken}\nnext run\n{ONE}"
    (task,) = there.tasks(there.epic(coder))
    for minutes in (1, 5):
        there.until(lambda: not there.tick())
        there.move_clock(minutes)
    there.until_done(task)
    assert "3 tries failed" in there.requests(task, 0, DEV_LEAD)[0]


def test_a_coder_can_ask_for_ci(running_swarm: SwarmUnderTest):
    there = running_swarm
    (task,) = there.tasks(there.epic(f"echo one > one\n{HAND_IN} --require-ci"))
    there.until(lambda: there.state(task) == "ci")
    assert there.one("SELECT requires_ci FROM ticket WHERE id = ?", task) == 1


def test_what_waits_for_a_provider_is_named(opens: Opens):
    """Not everything that waits is a task."""
    people = [{"name": "Ada", "role": "coder", "provider": "scripted", "model": "one"}, *team("other")]
    refused = 'fail {"code": -32000, "message": "Authentication required"}'
    with opens(employees=people) as there:
        first = there.epic({"coder": ONE, "dev_lead": refused})
        there.until(lambda: there.ends(there.tasks(first)[0], DEV_LEAD) == ["interrupted"])
        (second,) = there.tasks(there.epic(ONE))
        there.until(lambda: there.state(second) == "code_review" and not there.tick())
        assert any("other: there is no sign-in that works, 2 reviews wait. " in line for line in there.says)
