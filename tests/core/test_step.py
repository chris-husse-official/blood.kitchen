"""One step is one transaction: what it saves, what comes after it, and what happens when it can't be saved."""

import json
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from swarm_cafe.core.handin import NotAllowed
from swarm_cafe.core.inputs import (
    Agree,
    Approval,
    Ask,
    Cancel,
    CheckResult,
    CiResult,
    Commit,
    LlmAnswer,
    MainBroughtIn,
    MainMoved,
    MergeResult,
    MrComment,
    Problem,
    Reply,
    Review,
    TakeWork,
)
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.types import Answer, Facts, Level, Machine, State, Transition
from tests.support.running import Running, opened, without_priority
from tests.support.world import DEV, MAIN, PM, QA, SHA, World, contents


def a_task(running: Running, state: str = "ready") -> int:
    world = World()
    task = world.task(world.story(world.epic()), state)
    running.save(world)
    return task


def test_state_history_and_outbox_are_saved_together(running: Running):
    task = a_task(running)
    running.hand(TakeWork, task, role="coder", employee="Ada")
    step = running.core.step_once(task)
    assert step is not None and (step.ticket, step.name) == (task, "take")
    assert [(m.ticket, m.name, m.source, m.target) for m in step.moves] == [(task, "take", "ready", "in_progress")]
    assert running.all("SELECT state, visit, step FROM ticket WHERE id = ?", task) == [
        ("in_progress", step.id, step.id)
    ]
    moves = running.all("SELECT ticket, name, from_state, to_state FROM move WHERE step = ?", step.id)
    assert moves == [(task, "take", "ready", "in_progress")]
    asked = json.loads(running.one("SELECT asked FROM step WHERE id = ?", step.id))
    assert asked["take"]["applies"] is True and asked["cancel"]["applies"] is False and asked["cancel"]["reason"]
    sent = running.all("SELECT kind, payload, sent_at FROM outbox WHERE event = ?", step.id)
    assert [(kind, json.loads(payload)["target"], at) for kind, payload, at in sent] == [("moved", "in_progress", None)]
    # the coder goes on with the same work
    assert running.all("SELECT visit, employee FROM work WHERE ended IS NULL") == [(step.id, "Ada")]


@pytest.mark.refusals
def test_a_step_that_can_not_be_finished_leaves_nothing_behind(running: Running):
    task = a_task(running)
    running.hand(TakeWork, task, role="coder", employee="Ada")
    running.change("CREATE TRIGGER no_step BEFORE INSERT ON step BEGIN SELECT RAISE (ABORT, 'no-step'); END")
    moves, sent = (running.one(f"SELECT count(*) FROM {table}") for table in ("move", "outbox"))
    assert running.core.step_once(task) is None
    assert running.state(task) == "ready"
    assert running.one("SELECT count(*) FROM move") == moves and running.one("SELECT count(*) FROM outbox") == sent


def test_nothing_is_saved_when_nothing_applies(running: Running):
    task = a_task(running)
    before = contents(running.store)
    assert running.core.step_once(task) is None
    assert running.run() == []
    assert contents(running.store) == before


def watched(seen: list[int]) -> dict[Level, Machine]:
    """The real machines, writing down which ticket is asked."""

    def watch(t: Transition) -> Transition:
        def applies(facts: Facts) -> Answer:
            seen.append(facts.ticket.id)
            return t.applies(facts)

        return replace(t, applies=applies)

    return {
        level: replace(machine, transitions=tuple(watch(t) if t.name == "cancel" else t for t in machine.transitions))
        for level, machine in MACHINES.items()
    }


def test_the_other_tickets_are_asked_in_a_fixed_order(tmp_path: Path):
    seen: list[int] = []
    running = Running(tmp_path / "order.db", machines=watched(seen))
    world = World()
    waiting = world.epic("backlog")
    epic = world.epic()
    first, second = world.story(epic), world.story(epic)
    task = world.task(first, "release")
    sibling = world.task(first)
    dependant = world.task(second, builds_on=[task])
    in_ci = world.epic("ci")
    running.save(world)
    running.hand(MergeResult, task, role="swarm", ok=True, sha=SHA, merged="m1")
    steps = running.run()
    assert [(step.ticket, step.name) for step in steps] == [(task, "merged")]
    # it was asked itself, and is finished. Then its parent, what builds on it, the epic's other tasks, the epics in CI
    assert seen == [task, first, dependant, sibling, in_ci, waiting, epic, second]

    # children come right after the parent, and it's the same order after a restart
    running.hand(Cancel, first)
    running.restart()
    seen.clear()
    assert running.core.step_once(first)
    seen.clear()
    running.run()
    assert seen == [epic, dependant, in_ci, waiting, second]
    running.store.close()


def test_children_are_asked_after_their_parent(running: Running):
    world = World()
    epic = world.epic("backlog")
    stories = [world.story(epic, "backlog") for _ in range(3)]
    running.save(world)
    running.hand(Agree, epic, text="Yes")
    assert running.names() == [(epic, "agreed"), *((story, "agreed") for story in stories)]


def wrong_machines(level: Level, name: str, target: State) -> dict[Level, Machine]:
    machine = MACHINES[level]
    changed = tuple(replace(t, target=target) if t.name == name else t for t in machine.transitions)
    return {**MACHINES, level: replace(machine, transitions=changed)}


def test_a_refused_step_is_recorded_and_the_ticket_waits(tmp_path: Path):
    running = Running(tmp_path / "wrong.db", machines=wrong_machines(Level.TASK, "take", State.QA_REVIEW))
    task = a_task(running)
    running.hand(TakeWork, task, role="coder", employee="Ada")
    assert running.run() == []
    ((ticket, assumption, transition, facts),) = running.all(
        "SELECT ticket, assumption, transition, facts FROM refusal"
    )
    assert (ticket, assumption, transition) == (task, "TaskReviewedInOrder", "take")
    assert json.loads(facts)["ticket"]["id"] == task and json.loads(facts)["worker"] == "coder"
    assert running.state(task) == "ready"
    assert "TaskReviewedInOrder" in running.one("SELECT waits_for FROM ticket WHERE id = ?", task)
    assert running.run() == [] and running.core.step_once(task) is None
    assert running.one("SELECT count(*) FROM refusal") == 1
    running.restart()
    assert running.run() == []
    assert running.one("SELECT count(*) FROM refusal") == 2  # it was tried once more
    running.machines = MACHINES
    running.restart()
    assert running.names() == [(task, "take")]  # and with the right code it goes on
    running.store.close()


def test_a_refusal_fails_a_test_that_is_not_about_it(tmp_path: Path):
    def refuses(running: Running) -> None:
        task = a_task(running)
        running.hand(TakeWork, task, role="coder", employee="Ada")
        running.change("CREATE TRIGGER no_step BEFORE INSERT ON step BEGIN SELECT RAISE (ABORT, 'no-step'); END")
        assert running.core.step_once(task) is None

    with pytest.raises(AssertionError, match="refused something: .*'take', 'no-step'"):
        with opened(tmp_path / "hidden.db") as running:
            refuses(running)
    with opened(tmp_path / "about-it.db", refusals=True) as running:
        refuses(running)


def test_a_refused_ticket_holds_up_no_other(tmp_path: Path):
    running = Running(tmp_path / "wrong.db", machines=wrong_machines(Level.TASK, "take", State.QA_REVIEW))
    world = World()
    task = world.task(world.story(world.epic()))
    other = world.epic("backlog")
    world.story(other, "backlog")
    running.save(world)
    running.hand(TakeWork, task, role="coder", employee="Ada")
    running.hand(Agree, other, text="Yes")
    assert (other, "agreed") in running.names()
    running.store.close()


def test_a_full_disk_saves_nothing_and_is_no_refusal(running: Running):
    task = a_task(running)
    running.hand(TakeWork, task, role="coder", employee="Ada")
    before = contents(running.store)
    con = running.store._con  # pyright: ignore[reportPrivateUsage]
    pages = con.execute("PRAGMA page_count").fetchone()[0]
    con.execute(f"PRAGMA max_page_count = {pages}")
    # the reasons in this step's history don't fit into the pages that are there
    wide = replace(
        MACHINES[Level.TASK],
        transitions=tuple(
            replace(t, applies=lambda facts, t=t: Answer(t.applies(facts).applies, "x" * 100_000))
            for t in MACHINES[Level.TASK].transitions
        ),
    )
    running.machines = {**MACHINES, Level.TASK: wide}
    running.restart()
    with pytest.raises(sqlite3.OperationalError, match="full"):
        running.core.step_once(task)
    assert contents(running.store) == before
    con.execute("PRAGMA max_page_count = 1000000")
    assert running.one("SELECT count(*) FROM refusal") == 0
    assert running.names() == [(task, "take")]  # it's simply tried again


def test_a_locked_database_saves_nothing_and_is_no_refusal(running: Running, tmp_path: Path):
    task = a_task(running)
    running.hand(TakeWork, task, role="coder", employee="Ada")
    before = contents(running.store)
    running.store._con.execute("PRAGMA busy_timeout = 10")  # pyright: ignore[reportPrivateUsage]
    other = sqlite3.connect(tmp_path / "swarm.db", isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        running.core.step_once(task)
    other.execute("ROLLBACK")
    other.close()
    assert contents(running.store) == before
    assert running.names() == [(task, "take")]


# ---- what a model decides -------------------------------------------------------------------------------------------


def an_epic_to_agree_on(running: Running) -> int:
    world = World()
    epic = world.epic("backlog", agreed=False)
    world.story(epic, "backlog", agreed=False)
    running.save(world)
    running.hand(Agree, epic, text="Yes, build it like that")
    return epic


def test_the_question_is_saved_before_the_answer_is_used(running: Running):
    epic = an_epic_to_agree_on(running)
    assert running.core.step_once(epic) is None  # the core only asks, and never waits for the answer
    (question,) = running.core.questions()
    assert running.all("SELECT id, ticket, transitions FROM llm_question") == [(question.id, epic, '["agreed"]')]
    assert question.given["said"] == ["Yes, build it like that"]
    assert running.state(epic) == "backlog"

    running.restart()
    assert running.core.step_once(epic) is None
    assert running.core.questions() == [question]  # the same one is still open
    answered = running.hand(LlmAnswer, epic, question=question.id, answers={"agreed": True})
    assert running.core.questions() == []
    assert running.state(epic) == "backlog"  # an answer moves nothing by itself
    step = running.core.step_once(epic)
    assert step is not None and step.name == "agreed"
    assert running.all("SELECT id FROM llm_answer") == [(answered,)]
    assert question.id < answered < step.id
    assert running.all("SELECT ticket, version FROM agreement ORDER BY ticket") == [(epic, 1), (epic + 1, 1)]


def test_a_saved_answer_is_not_asked_for_again(running: Running):
    epic = an_epic_to_agree_on(running)
    running.script.says["agreed"] = False
    assert running.run() == []
    running.restart()
    assert running.run() == []
    assert len(running.script.asked) == 1
    running.hand(Agree, epic, text="Now it's right")
    running.script.says["agreed"] = True
    assert running.names()[0] == (epic, "agreed")
    assert len(running.script.asked) == 2


def test_an_answer_for_an_old_visit_moves_nothing(running: Running):
    epic = an_epic_to_agree_on(running)
    running.core.run_until_quiet()
    (question,) = running.core.questions()
    running.hand(Cancel, epic)
    assert running.core.step_once(epic)
    assert running.core.questions() == []  # nobody needs the answer any more
    running.answer(question)
    assert running.core.run_until_quiet() == []
    assert running.state(epic) == "cancelled"
    assert running.one("SELECT answers FROM llm_answer") == '{"agreed": true}'  # it's kept


def test_an_answer_about_something_older_moves_nothing(running: Running):
    epic = an_epic_to_agree_on(running)
    running.core.run_until_quiet()
    (old,) = running.core.questions()
    running.hand(Agree, epic, text="Wait, drop the second story")
    assert running.core.questions() == []
    running.answer(old)
    assert running.core.run_until_quiet() == []
    (new,) = running.core.questions()
    assert new.given["said"][-1] == "Wait, drop the second story"
    running.script.says["agreed"] = False
    assert running.run() == [] and running.state(epic) == "backlog"


def test_an_open_question_holds_up_no_other_ticket(running: Running):
    world = World()
    story = world.story(world.epic())
    task = world.task(story, "release")
    other = world.epic("backlog", agreed=False)
    world.story(other, "backlog", agreed=False)
    running.save(world)
    running.hand(Agree, other, text="Hm")
    assert running.core.run_until_quiet() == []
    assert [question.ticket for question in running.core.questions()] == [other]
    running.hand(MergeResult, task, role="swarm", ok=True, sha=SHA, merged="m1")
    assert [(step.ticket, step.name) for step in running.core.run_until_quiet()] == [
        (task, "merged"),
        (story, "built"),
    ]
    assert [question.ticket for question in running.core.questions()] == [other]


def test_open_questions_come_in_the_order_of_the_epics(running: Running):
    world = World()
    epics = [world.epic("backlog", agreed=False) for _ in range(2)]
    for epic in epics:
        world.story(epic, "backlog", agreed=False)
    running.save(world)
    running.change("UPDATE ticket SET priority = 9 WHERE id = ?", epics[0])
    for epic in epics:
        running.hand(Agree, epic, text="Yes")
    running.core.run_until_quiet()
    assert [question.ticket for question in running.core.questions()] == [epics[1], epics[0]]


def test_a_ticket_with_an_open_question_waits_for_a_model(running: Running):
    world = World()
    task = world.task(world.story(world.epic()), "blocked", came_from="in_progress")
    running.save(world)
    assert [there.role for there in running.core.waiting() if there.ticket == task] == [DEV]
    running.hand(Reply, task, role=DEV, text="Use the existing table")
    running.core.run_until_quiet()
    (question,) = running.core.questions()
    (waiting,) = [there for there in running.core.waiting() if there.ticket == task]
    assert (waiting.role, waiting.reason) == (None, "a model to decide answered")
    assert waiting.since == question.since
    running.script.says["answered"] = False
    running.run()
    assert [there.role for there in running.core.waiting() if there.ticket == task] == [DEV]


def test_an_answer_that_does_not_fit_its_question_is_refused(running: Running):
    epic = an_epic_to_agree_on(running)
    running.core.run_until_quiet()
    (question,) = running.core.questions()

    def refused(match: str, ticket: int = epic, number: int = question.id, **answers: bool) -> None:
        with pytest.raises(NotAllowed, match=match):
            running.hand(LlmAnswer, ticket, question=number, answers=answers)

    refused("asked about agreed")
    refused("asked about agreed", agreed=True, approved=True)
    refused("no question", number=question.id + 100, agreed=True)
    refused("no question", ticket=epic + 1, agreed=True)
    assert running.one("SELECT count(*) FROM llm_answer") == 0
    running.answer(question)
    refused("answered already", agreed=False)
    assert running.names()[0] == (epic, "agreed")


# ---- what a step changes besides the state --------------------------------------------------------------------------


def passed(running: Running, ticket: int) -> list[str]:
    return [who for (who,) in running.all("SELECT who FROM passed WHERE ticket = ? ORDER BY who", ticket)]


def open_findings(running: Running, epic: int) -> list[tuple[int, str]]:
    return [(finding.ticket, finding.text.split(" (")[0]) for finding in running.facts(epic).findings]


def an_epic(running: Running, state: str, **values: object) -> int:
    world = World()
    epic = world.epic(state, **values)  # pyright: ignore[reportArgumentType]
    world.task(world.story(epic, "product_review" if state == "product_review" else "done"), "done")
    running.save(world)
    return epic


def test_an_approval_is_lost_when_the_epic_goes_back(running: Running):
    epic = an_epic(running, "qa_review")
    running.hand(Review, epic, role=QA, sha=SHA, findings=(Problem("no test", "here", "add one"),))
    running.run()
    assert passed(running, epic) == [] and open_findings(running, epic) == [(epic, "no test")]


def test_an_approval_is_lost_when_ci_had_to_fix_something(running: Running):
    epic = an_epic(running, "ci", turn=True, approval="owner", approved=True)
    running.hand(CiResult, epic, ok=True, sha="c2", base=MAIN, small_fixes=("a typo",))
    assert running.names() == [(epic, "ci-passed"), (epic, "needs-approval")]


def test_an_approval_is_lost_when_an_earlier_run_had_to_fix_something(running: Running):
    epic = an_epic(running, "ci", turn=True, approval="owner", approved=True)
    running.hand(MainMoved, sha="m2")
    running.hand(CiResult, epic, ok=True, sha="c2", base=MAIN, small_fixes=("a typo",))
    assert running.names() == []  # it has to run again on the new main
    running.hand(CiResult, epic, ok=True, sha="c3", base="m2")
    assert running.names() == [(epic, "ci-passed"), (epic, "needs-approval")]


def test_an_approval_is_lost_when_ci_fixed_something_before_a_clash(tmp_path: Path):
    running = Running(tmp_path / "clash.db", machines=without_priority(Level.EPIC, "mr-findings", "ci-passed"))
    epic = an_epic(running, "ci", turn=True, approval="owner", approved=True)
    running.hand(CiResult, epic, ok=True, sha="c2", base=MAIN, small_fixes=("a typo",))
    running.hand(MrComment, epic, author="Eve", text="Nice")
    assert running.names() == [(epic, "clash")]
    running.script.says["mr-findings"] = False
    running.hand(Reply, epic, role=DEV, text="Run it again")
    assert running.names() == [(epic, "answered")]  # a new visit
    running.hand(CiResult, epic, ok=True, sha="c2", base=MAIN)
    assert running.names() == [(epic, "ci-passed"), (epic, "needs-approval")]
    running.store.close()


def test_an_approval_stays_when_the_fix_was_there_before_it(running: Running):
    epic = an_epic(running, "ci", turn=True, approval="owner")
    running.hand(CiResult, epic, ok=True, sha="c2", base=MAIN, small_fixes=("a typo",))
    assert running.names() == [(epic, "ci-passed"), (epic, "needs-approval")]
    running.script.says["changes-wanted"] = False
    running.hand(Approval, epic, text="Ok, merge it")
    assert running.names() == [(epic, "approved")]
    running.hand(CiResult, epic, ok=True, sha="c2", base=MAIN)
    assert running.names() == [(epic, "ci-passed")]


def test_an_approval_stays_when_ci_only_ran_again(running: Running):
    epic = an_epic(running, "release", approval="owner")
    assert running.names() == [(epic, "needs-approval")]
    assert running.one("SELECT turn FROM ticket WHERE id = ?", epic) == 0
    running.script.says["changes-wanted"] = False
    running.hand(Approval, epic, text="Ok, merge it")
    assert running.names() == [(epic, "approved")]
    assert passed(running, epic) == ["approval", DEV, PM, QA]
    running.hand(CiResult, epic, ok=True, sha=SHA, base=MAIN)
    assert running.names() == [(epic, "ci-passed")]
    running.hand(MergeResult, epic, ok=True, sha=SHA, base=MAIN)
    assert running.names() == [(epic, "merged")]


def test_both_changes_are_kept_when_both_are_asked_for(running: Running):
    epic = an_epic(running, "release", approval="owner")
    running.run()
    running.hand(Approval, epic, text="The button has to go")
    running.hand(MrComment, epic, author="Eve", text="Handle empty carts")
    assert running.names() == [(epic, "changes-wanted")]
    assert open_findings(running, epic) == [(epic, "The button has to go"), (epic, "Eve: Handle empty carts")]


def test_questions_and_approvals_of_a_step_name_the_version(running: Running):
    epic = an_epic(running, "release", approval="owner")
    running.run()
    running.script.says["changes-wanted"] = False
    running.hand(Approval, epic, text="Ok, merge it")
    running.run()
    query = """SELECT kind, version FROM result
      WHERE ticket = ? AND visit > 1 AND kind IN ('question', 'approval') ORDER BY id"""
    assert running.all(query, epic) == [("question", 1), ("approval", 1)]


def test_a_clash_drops_the_review_and_asks_the_dev_lead(tmp_path: Path):
    running = Running(tmp_path / "clash.db", machines=without_priority(Level.EPIC, "mr-findings", "ci-failed"))
    epic = an_epic(running, "ci", turn=True)
    problem = Problem("slow", "here", "faster")
    running.hand(CiResult, epic, ok=False, sha=SHA, base=MAIN, findings=(problem,))
    running.hand(MrComment, epic, author="Eve", text="Handle empty carts")
    assert running.names() == [(epic, "clash")]
    question = running.facts(epic).question
    assert question is not None and question.asked == DEV and "ci-failed and mr-findings" in str(question.text)
    assert open_findings(running, epic) == []
    old = running.facts(epic).ticket.visit
    running.hand(Reply, epic, role=DEV, text="Run it again")
    assert running.names() == [(epic, "answered"), (epic, "mr-findings")]  # the change is still asked for
    assert running.facts(epic).ticket.visit > old
    running.store.close()


@pytest.mark.rule("R4.4-4")
def test_an_answer_after_a_question_continues_the_visit(running: Running):
    task = a_task(running, "in_progress")
    running.hand(Commit, task, sha=SHA, branch="b", tests={1: ("test_1",)})
    visit = running.facts(task).ticket.visit
    running.hand(Ask, task, role="coder", asked=DEV, text="Which table?")
    running.run()
    running.hand(Reply, task, role=DEV, text="The existing one")
    assert running.names() == [(task, "answered")]
    assert running.facts(task).ticket.visit == visit
    running.hand(CheckResult, task, sha=SHA, ok=True)
    assert running.names() == [(task, "built")]  # the commit from before still counts


@pytest.mark.rule("R4.3-1", "R7.4-6")
def test_the_first_epic_in_ci_gets_the_turn(running: Running):
    world = World()
    second, first = world.epic("ci"), world.epic("ci")
    running.save(world)
    running.change("UPDATE ticket SET priority = 9 WHERE id = ?", second)

    def turns() -> list[int]:
        return [epic for (epic,) in running.all("SELECT id FROM ticket WHERE turn = 1")]

    running.run()
    assert turns() == [first]
    assert running.all("SELECT epic FROM turn ORDER BY id") == [(first,)]
    failed = (Problem("slow", "here", "faster"),)
    running.hand(CiResult, first, ok=False, sha=SHA, base=MAIN, findings=failed)
    assert running.names() == [(first, "ci-failed")]
    assert turns() == [second]
    ((given, epic),) = running.all("SELECT id, epic FROM turn ORDER BY id DESC LIMIT 1")
    assert epic == second and given > running.one("SELECT max(id) FROM step")  # after the first one gave it up


def test_a_review_that_only_the_stories_wait_for(running: Running):
    epic = an_epic(running, "product_review")
    story = epic + 1
    running.hand(Review, epic, role=PM, sha=SHA, findings=(Problem("unclear", "the page", "say it"),))
    assert running.names() == [(epic, "product-findings"), (story, "product-approved")]


@pytest.mark.rule("R4.4-6")
def test_waiting_says_who_has_to_act(running: Running):
    world = World()
    epic = world.epic()
    story = world.story(epic)
    first = world.task(story, "code_review")
    second = world.task(story, builds_on=[first])
    blocked = world.task(story, "blocked", came_from="in_progress")
    running.save(world)
    running.run()
    waiting = {there.ticket: there for there in running.core.waiting()}
    assert {ticket: there.role for ticket, there in waiting.items()} == {
        epic: None,
        story: None,
        first: DEV,
        second: None,
        blocked: DEV,
    }
    assert f"story {story}" in waiting[epic].reason and "isn't merged yet" in waiting[second].reason
    assert waiting[first].since.year == 2026
    running.hand(TakeWork, first, role=DEV, employee="Lea")
    assert first not in {there.ticket for there in running.core.waiting()}


def test_an_answered_task_waits_for_the_worktree_and_for_nobody(running: Running):
    world = World()
    story = world.story(world.epic())
    busy = world.task(story, "in_progress")
    blocked = world.task(story, "blocked", came_from="in_progress")
    running.save(world)
    running.script.says["answered"] = False
    running.hand(Reply, blocked, role=DEV, text="Let me check")
    running.run()
    waiting = {there.ticket: there for there in running.core.waiting()}
    assert waiting[blocked].role == DEV
    running.script.says["answered"] = True
    running.hand(Reply, blocked, role=DEV, text="Use the existing table")
    assert running.run() == []
    waiting = {there.ticket: there for there in running.core.waiting()}
    assert waiting[blocked].role is None
    assert waiting[blocked].reason == f"the question is settled, but task {busy} has the epic's worktree"


def test_main_comes_in_again_after_a_conflict(running: Running):
    world = World()
    epic = world.epic()
    world.task(world.story(epic, "product_review"), "done")
    running.save(world)
    running.hand(MainBroughtIn, epic, ok=False, base="m2", text="A conflict in cart.py")
    assert running.run() == []
    assert open_findings(running, epic) == [(epic, "A conflict in cart.py")]
