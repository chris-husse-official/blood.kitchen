"""What each role is told when it starts."""

from dataclasses import replace

import pytest

from swarm_cafe.core import inputs as i
from swarm_cafe.core.shown import Shown
from swarm_cafe.repo.worktrees import Compared
from swarm_cafe.runner import request
from swarm_cafe.settings import Employee, Model
from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD, PRODUCT_MANAGER, QA_LEAD, Level, State
from tests.repo.conftest import Project
from tests.runner.conftest import Opens
from tests.support.swarms import APPROVE, HAND_IN, ONLY_CHECK, SwarmUnderTest, finds, gives

ONE = f"echo one > one\n{HAND_IN}"


ADA = Employee("Ada", CODER, Model("scripted", "one", None))


def shown(repository: str | None = None) -> Shown:
    task = Shown(
        3, 1, Level.TASK, State.CODE_REVIEW, "Say hello", "Build it", {}, (), None, (), (), (), (), {}, (), None
    )
    return replace(task, repository=repository)


@pytest.mark.rule("R2.1-8")
def test_name_and_personality_come_first(opens: Opens):
    people = [
        ("Pam", "product_manager", "product manager"),
        ("Dev", "dev_lead", "dev lead"),
        ("Ada", "coder", "coder"),
        ("Quinn", "qa_lead", "QA lead"),
    ]
    usual = {"provider": "scripted", "model": "one"}
    employees = [
        {"name": name, "role": role, "personality": f"{name} likes tables.", **usual} for name, role, _ in people
    ]
    with opens(employees=employees) as there:
        epic = there.agreed()
        there.until(lambda: there.tasks(epic) and there.state(there.tasks(epic)[0]) == "done")
        (task,) = there.tasks(epic)
        for name, role, words in people:
            ticket = epic if role == PRODUCT_MANAGER else task
            told = there.requests(ticket, role=role)[0]
            assert told.startswith(f"You are {name}, a {words} in a team that builds software.\n\n{name} likes tables.")


@pytest.mark.rule("R6.2-3", "R7.2-2")
def test_after_a_fix_only_what_changed_is_reviewed(running_swarm: SwarmUnderTest):
    """Of a task: its first review sees everything, the second one the old commit and what came after it."""
    there = running_swarm
    coder = f"echo one > one\necho same > same\n{HAND_IN}\nnext run\necho two > one\n{HAND_IN}"
    lead = f"{finds('It is one', 'one', 'Make it two')}\nnext run\n{APPROVE}"
    (task,) = there.tasks(there.epic({"coder": coder, "dev_lead": lead}))
    there.until_done(task)
    first, second = (there.requests(task, run, DEV_LEAD)[0] for run in range(2))
    reviewed, now = [row[0] for row in there.all("SELECT sha FROM result WHERE kind = 'commit' ORDER BY id")]
    asked = first.partition("## Your request")[2].partition("# Task")[0]
    assert f"Review task {task} at commit {reviewed}" in asked and "before" not in asked
    request = second.partition("## Your request")[2].partition("# Task")[0]
    assert f"Review task {task} at commit {now}" in request and reviewed in request
    assert "- one\n" in request and "same" not in request
    assert "- It is one\n  Where: one\n  What would fix it: Make it two" in second


@pytest.mark.rule("R7.2-2")
def test_after_a_follow_up_only_that_is_reviewed_also_after_a_rebase(opens: Opens, project: Project):
    with opens(limits={"coders": 1}) as there:
        manager = f"{finds('It lacks a name', 'the cart', 'Give it one')}\nnext run\n{APPROVE}"
        epic = there.epic(ONE, text=f"What it's for\n\n```script product_manager\n{manager}\n```\n")
        there.until(lambda: len(there.tasks(epic)) == 2)
        reviewed = there.one("SELECT sha FROM result WHERE kind = 'review' AND role = 'product_manager'")
        project.save({"from-main.txt": "somebody else's\n"}, "On main")
        there.until(lambda: len(there.ends(epic, PRODUCT_MANAGER)) == 2)
        there.until(lambda: there.state(epic) == "ci")
        told = there.requests(epic, role=PRODUCT_MANAGER)[0]
        request = told.partition("## Your request")[2].partition("# Epic")[0]
        assert reviewed in request and f"- built-{there.tasks(epic)[1]}\n" in request
        assert "- one\n" not in request and "from-main.txt" not in request
        assert there.git("cat-file", "-t", reviewed) == "commit"
        # the one who reviews it for the first time looks at all of it
        assert (
            "from-main.txt" not in there.requests(epic, role=QA_LEAD)[0]
            and reviewed not in (there.requests(epic, role=QA_LEAD)[0].partition("# Epic")[0])
        )


@pytest.mark.rule("R6.3-1", "R6.3-2")
def test_findings_reach_the_coder_with_place_and_fix(running_swarm: SwarmUnderTest):
    there = running_swarm
    lead = f"{APPROVE}\nnext run\n{APPROVE}"
    tester = f"{finds('No test for an empty cart', 'tests/cart.py', 'Add one')}\nnext run\n{APPROVE}"
    script = {"coder": f"{ONE}\nnext run\necho two > two\n{HAND_IN}", "dev_lead": lead, "qa_lead": tester}
    (task,) = there.tasks(there.epic(script))
    there.until_done(task)
    told = there.requests(task)[0]
    assert "## It came back from its review\n\nFix all of this:\n\nThe qa_lead found something.\n\nNot yet" in told
    finding = "- No test for an empty cart\n  Where: tests/cart.py\n  What would fix it: Add one"
    assert finding in told
    assert finding in there.requests(task, role=DEV_LEAD)[0]  # and everybody who looks at the ticket later


def test_a_finding_from_ci_says_to_run_its_tests(opens: Opens):
    with opens(gates=ONLY_CHECK) as there:
        epic = there.epic(ONE)
        there.until(lambda: there.state(there.tasks(epic)[0]) == "done" and not there.tick())
        there.until(lambda: there.state(epic) == "ci" and not there.tick())
        assert "Run the tests it names" not in there.requests(there.tasks(epic)[0])[0]
        problem = i.Problem("tests/e2e/test_pay.py::test_card fails", "src/pay.py", "Round the price")
        base = there.git("rev-parse", "origin/main")
        given = {"ok": False, "sha": there.worktrees.tip(epic), "base": base, "findings": (problem,)}
        there.core.hand_in(i.CiResult(id="ci", ticket=epic, role=CI_AGENT, **given))
        there.until(lambda: len(there.tasks(epic)) == 2 and there.ends(there.tasks(epic)[1]) == ["handed_in"])
        told = there.requests(there.tasks(epic)[1])[0]
        assert "- tests/e2e/test_pay.py::test_card fails\n  Where: src/pay.py" in told
        assert "CI found this. Run the tests it names" in told


def test_notes_and_who_passed_a_question_on_are_shown(running_swarm: SwarmUnderTest):
    there = running_swarm
    coder = f"swarm note 'The price is in cents'\nswarm ask dev_lead 'Which colour?'\nnext run\n{ONE}"
    lead = f"swarm pass owner 'Only you know the brand'\nnext run\n{APPROVE}"
    (task,) = there.tasks(there.epic({"coder": coder, "dev_lead": lead}))
    there.until(lambda: there.state(task) == "blocked" and there.ends(task, DEV_LEAD) == ["handed_in"])
    question = there.requests(task, role=DEV_LEAD)[0]
    assert "Answer the coder's question about task 3: Which colour?" in question
    assert "The coder found out: The price is in cents" in question
    there.answer(task, "Blue")
    there.until_done(task)
    passed_on = "The dev_lead passed it on to the owner: Only you know the brand"
    for told in (
        there.requests(task)[0],
        there.requests(task, role=DEV_LEAD)[0],
        there.requests(task, role=QA_LEAD)[0],
    ):
        assert "The coder found out: The price is in cents" in told
        assert f"The coder asked the dev_lead: Which colour?\n\n{passed_on}\n\nThe owner answered: Blue" in told


def test_a_plan_names_rules_and_findings_with_their_numbers(running_swarm: SwarmUnderTest):
    there = running_swarm
    wrong = {"tasks": [{"title": "Build", "text": "", "covers": []}]}
    epic = there.agreed(
        story=f"What it does\n\n```script dev_lead\n{gives('p.json', wrong)}\nswarm plan $HOME/p.json\n```"
    )
    story = epic + 1
    there.until(lambda: there.ends(story, DEV_LEAD) == ["failed"])
    told = there.requests(story, role=DEV_LEAD)
    assert f"Plan story {story}" in told[0] and "- Rule 1: It works" in told[0]
    assert "Nothing is handed in yet:\n- no task covers rule 1" in there.heard(story, role=DEV_LEAD)
    assert told[1].startswith("You stopped, but nothing is handed in yet.") and "`swarm plan`" in told[1]


@pytest.mark.parametrize(
    ("repository", "alone", "said"),
    [
        ("shop", True, None),  # there is nothing else
        (None, True, None),
        ("web", False, "It's for the repository `web`, which is the folder with that name. Only change files there."),
        ("gates", False, "in the folder `gates`. Only change files there."),
        ("gates", True, "in the folder `../gates`. Only change files there."),
    ],
)
def test_a_coder_is_told_where_the_task_works(repository: str | None, alone: bool, said: str | None):
    told = request.coder(ADA, shown(repository), (), None, alone=alone)
    assert ("## Where it works" in told) == (said is not None)
    if said is not None:
        assert f"{said} Everything beside it is only for reading.\n" in told


def test_a_plan_names_the_repositories_when_there_are_several():
    dev, task = Employee("Dev", DEV_LEAD, Model("scripted", "one", None)), shown()
    told = request.plan(dev, task, ["web", "api", "gates"])
    assert "Each task names one of these as its `repository`:\n\n- `web`\n- `api`\n- `gates`, which has what" in told
    assert "## The repositories" not in request.plan(dev, task, ["shop"])


def test_what_the_repositories_need_is_in_the_dev_leads_requests():
    dev, task = Employee("Dev", DEV_LEAD, Model("scripted", "one", None)), shown()
    needs = {"web": ["api"], "api": []}
    said = "each other:\n\n- `web`: needs `api`\n- `api`: needs no other one\n"
    assert said.replace(":", "", 1) in request.plan(dev, task, ["web", "api", "gates"], needs)
    review = request.review(dev, task, "2b", Compared(("git diff 1a 2b",), ""), None)
    told = request.with_order(review, ["api", "gates", "web"], needs)
    assert told.startswith(review.rstrip()) and "this order holds: `api`, `gates`, `web`. It follows from" in told
    assert "- `api`: needs no other one\n- `web`: needs `api`\n" in told
    assert "nobody has said there what they need" in request.with_order(review, ["web", "api"], {})


def test_a_fix_of_several_repositories():
    """The CI agent sees the epic in each of them."""
    cy, two = (
        Employee("Cy", CI_AGENT, Model("scripted", "one", None)),
        ("git -C web diff 1a 2b", "git -C api diff 3c 4d"),
    )
    told = request.fix(cy, shown(), "2b in web, 4d in api", Compared(two, ""), "verify", "it broke", here=True)
    assert "the whole suite failed on it, at commit 2b in web, 4d in api. Find" in told
    assert "These show all that the epic changes:\n\n- `git -C web diff 1a 2b`\n- `git -C api diff 3c 4d`\n" in told


def test_a_review_of_several_repositories():
    """There is a command for each. Nobody has the copy that Git would need for the gates, so their change is there."""
    dev = Employee("Dev", DEV_LEAD, Model("scripted", "one", None))
    task = shown()
    two = ("git -C web diff 1a 2b", "git -C api diff 3c 4d")
    told = request.review(dev, task, "2b in web, 4d in api", Compared(two, "+just test\n"), None)
    assert "Review task 3 at commit 2b in web, 4d in api. These show all that it changes:\n\n" in told
    assert "- `git -C web diff 1a 2b`\n- `git -C api diff 3c 4d`\n" in told
    assert "The change of the gates:\n\n    +just test" in told
    before = request.Before("1a in web, 4d in api", ["web/a.txt"], Compared(two[:1], ""))
    told = request.review(dev, task, "2b in web, 4d in api", Compared(two, ""), before)
    assert "at commit 1a in web, 4d in api. Only" in told and "- web/a.txt\n" in told
    assert "`git -C web diff 1a 2b -- <file>` shows what. Look whether" in told
    assert "These show all of it, where you need that to understand the changes:\n\n- `git -C web diff 1a 2b`" in told
