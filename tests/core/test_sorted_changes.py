"""How much somebody wants changed on the merge request, and who decides on it."""

from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.core.inputs import (
    Ask,
    Cancel,
    CheckResult,
    CiResult,
    Commit,
    LlmAnswer,
    MainBroughtIn,
    MergeResult,
    MrChangesRequested,
    MrComment,
    MrInterfered,
    MrMergedByHand,
    MrReviewWithdrawn,
    Plan,
    ProtectedChanged,
    Reply,
    Review,
    Sorted,
    StoryText,
    TakeWork,
    TaskPlan,
    TurnDown,
    WriteEpic,
)
from swarm_cafe.workflow.types import CODER, DEV_LEAD, OWNER, PRODUCT_MANAGER, QA_LEAD, SWARM
from tests.core.test_handin import in_ci, refused, requests
from tests.core.test_release_tasks import half_way
from tests.support.running import Running, opened
from tests.support.world import MAIN, SHA

LARGE = {"author": "Eve", "text": "Use a database", "size": "large"}
WORDS = "Yes, like that"


def wanted(running: Running, **values: Any) -> int:
    """An epic in CI, and you're asked about a review."""
    (epic,) = in_ci(running)
    running.hand(MrChangesRequested, epic, **LARGE | values)
    assert running.names() == [(epic, "interfered")]
    return epic


def decide(running: Running, epic: int, *, yes: bool, text: str = "Because") -> list[tuple[int, str]]:
    running.script.says |= {"import-wanted": yes, "import-wanted-half-way": yes, "drop-wanted": not yes}
    running.hand(Reply, epic, role=OWNER, text=text)
    return running.names()


def agreed(running: Running) -> tuple[int, int]:
    """You've agreed to a large change of an epic, and the product manager has shown you the new text."""
    epic = wanted(running)
    return epic, seen(running, epic)


def seen(running: Running, epic: int) -> int:
    """You agree to what you're asked about, and see the new text. Gives back the epic's story."""
    assert decide(running, epic, yes=True) == [(epic, "import-wanted")]
    running.hand(Ask, epic, role=PRODUCT_MANAGER, employee="Pam", asked=OWNER, text="It would have a database")
    running.run()
    running.hand(Reply, epic, role=OWNER, text=WORDS)
    running.run()
    assert running.state(epic) == "in_progress"
    return running.one("SELECT id FROM ticket WHERE level = 'story'")


def back_in_ci(running: Running, epic: int) -> None:
    """What was found is built, and the epic goes through all its reviews."""
    found = tuple(finding.id for finding in running.facts(epic).findings)
    if found:
        running.hand(Plan, epic, tasks=(TaskPlan("Follow-up", "What was found", fixes=found),))
        running.core.run_until_quiet()
        task = running.one("SELECT max(id) FROM ticket")
        running.hand(TakeWork, task, role=CODER, employee="Ada")
        running.core.run_until_quiet()
        running.hand(Commit, task, sha="c2", branch="b")
        running.hand(CheckResult, task, sha="c2", ok=True)
        running.core.run_until_quiet()
        for role in (DEV_LEAD, QA_LEAD):
            running.hand(Review, task, role=role, sha="c2")
            running.core.run_until_quiet()
        running.hand(MergeResult, task, role=SWARM, ok=True, sha="c2", merged="e2")
        running.core.run_until_quiet()
    running.hand(MainBroughtIn, epic, ok=True, base=MAIN, sha="e3")
    running.core.run_until_quiet()
    for role in (PRODUCT_MANAGER, DEV_LEAD, QA_LEAD):
        running.hand(Review, epic, role=role, sha="e3")
        assert running.core.step_once(epic) is not None
    assert running.state(epic) == "ci"


def text_of(running: Running, ticket: int) -> tuple[str, str]:
    query = "SELECT title, text FROM version WHERE ticket = ? ORDER BY number DESC LIMIT 1"
    return running.all(query, ticket)[0]  # pyright: ignore[reportReturnType]


def write(running: Running, epic: int, *stories: StoryText, **values: Any) -> dict[str, Any]:
    title, text = text_of(running, epic)
    return {"title": title, "text": text, "ticket": epic, "stories": stories, "agreed": WORDS} | values


# ---- a model says how much ------------------------------------------------------------------------------------------


@pytest.mark.rule("R7.4-9")
def test_nothing_is_done_about_a_review_before_a_model_has_sorted_it(running: Running):
    (epic,) = in_ci(running)
    running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts", size=None)
    assert running.core.run_until_quiet() == []
    (question,) = running.core.questions()
    assert question.review and question.transitions == () and "Handle empty carts" in question.given["merge_request"][0]
    assert text_of(running, epic)[0] in question.given["epic"] and "1. " in question.given["epic"]
    running.hand(CiResult, epic, ok=True, sha=SHA, base=MAIN)
    assert running.core.run_until_quiet() == [] and running.state(epic) == "ci"
    running.hand(LlmAnswer, epic, question=question.id, answers={}, size="small")
    assert running.names() == [(epic, "mr-changes-requested")]


def test_a_review_that_is_taken_back_meanwhile_is_forgotten(running: Running):
    (epic,) = in_ci(running)
    running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts", size=None)
    running.core.run_until_quiet()
    (question,) = running.core.questions()
    running.hand(MrReviewWithdrawn, epic, author="Eve")
    assert running.core.questions() == []
    running.hand(LlmAnswer, epic, question=question.id, answers={}, size="large")
    assert running.names() == []


def sort_comments(running: Running, epic: int, **sizes: str | None) -> dict[str, int]:
    """Each author comments, and a model sees all of it at once. Gives back the number of each one's news."""
    news = {author: number for number, author in enumerate(sizes, 1)}
    ids = {
        author: running.hand(MrComment, epic, author=author, text=f"{author} says so", news=number)
        for author, number in news.items()
    }
    running.core.run_until_quiet()
    (question,) = [one for one in running.core.questions() if one.transitions]
    assert question.transitions == ("mr-findings",) and not question.review
    assert question.given["merge_request"] == [f"{author}: {author} says so" for author in sizes]
    assert question.given["comments"] == list(ids.values())
    there = {ids[author]: size for author, size in sizes.items()}
    running.hand(LlmAnswer, epic, question=question.id, answers={"mr-findings": True}, sizes=there)
    return news


def sizes(running: Running) -> list[tuple[str, str, str | None]]:
    return running.all("SELECT author, state, size FROM change_request ORDER BY id")  # pyright: ignore[reportReturnType]


@pytest.mark.rule("R7.4-9")
def test_comments_that_contradict_each_other_are_one_question(running: Running):
    (epic,) = in_ci(running)
    sort_comments(running, epic, Eve="unclear", Ben="unclear")
    assert running.names() == [(epic, "interfered")]
    asked = running.facts(epic).question
    assert asked is not None and "> Eve says so" in (asked.text or "") and "> Ben says so" in (asked.text or "")
    assert sizes(running) == [("Eve", "open", "unclear"), ("Ben", "open", "unclear")]


@pytest.mark.rule("R7.4-9")
@pytest.mark.parametrize("yes", [True, False])
def test_each_comment_has_a_size_of_its_own(running: Running, yes: bool):
    """You're only asked about the one that isn't small. The small one is changed whatever you say about the other."""
    (epic,) = in_ci(running)
    sort_comments(running, epic, Eve="unclear", Ben="small")
    assert running.names() == [(epic, "interfered")]
    asked = running.facts(epic).question
    assert asked is not None and "Eve wants a change" in (asked.text or "") and "Ben" not in (asked.text or "")
    assert sizes(running) == [("Eve", "open", "unclear"), ("Ben", "open", "small")]
    moves = decide(running, epic, yes=yes)
    if yes:
        assert moves == [(epic, "import-wanted")] and sizes(running)[0] == ("Eve", "finding", "unclear")
        assert sizes(running)[1] == ("Ben", "open", "small")  # until the epic is in CI again
        back_in_ci(running, epic)
        running.core.run_until_quiet()
        assert sizes(running)[1] == ("Ben", "finding", "small") and running.core.questions() == []
    else:
        assert moves == [(epic, "drop-wanted"), (epic, "mr-findings")]
        assert sizes(running) == [("Eve", "declined", "unclear"), ("Ben", "finding", "small")]


@pytest.mark.rule("R7.4-7", "R7.4-9")
@pytest.mark.parametrize("size", ["small", "large"])
def test_a_comment_that_wants_no_change_is_left_out(running: Running, size: str):
    """Nobody asks you about it, and its author doesn't hear that it's being looked at."""
    (epic,) = in_ci(running)
    news = sort_comments(running, epic, Ann=None, Eve=size)
    assert running.names() == [(epic, "mr-findings" if size == "small" else "interfered")]
    then = "finding" if size == "small" else "open"
    assert sizes(running) == [("Ann", "no_change", None), ("Eve", then, size)]
    asked = running.facts(epic).question
    assert asked is None or "Ann" not in (asked.text or "")
    told = [one.payload["to"] for one in running.core.sending("reply")]
    assert told == ([] if size == "small" else [news["Eve"]])


@pytest.mark.rule("R7.4-7", "R7.4-9")
@pytest.mark.parametrize("size", [None, "small", "unclear"])
def test_what_was_found_small_stays_so(running: Running, size: str | None):
    """Only the comment that came since is asked about, and whatever is said about it, the small one is changed."""
    (epic,) = in_ci(running)
    sort_comments(running, epic, Eve="unclear", Ben="small")
    running.run()
    new = running.hand(MrComment, epic, author="Ann", text="And that?")
    running.script.says |= {"import-wanted": False, "drop-wanted": True}
    running.hand(Reply, epic, role=OWNER, text="No")
    running.core.run_until_quiet()
    (decides,) = [one for one in running.core.questions() if one.transitions]
    running.answer(decides)
    running.core.run_until_quiet()
    (question,) = [one for one in running.core.questions() if one.transitions]
    assert question.given["comments"] == [new] and question.given["merge_request"] == ["Ann: And that?"]
    assert question.given["small"] == ["Ben: Ben says so"]
    said = {"answers": {"mr-findings": size is not None}, "sizes": {new: size}}
    running.hand(LlmAnswer, epic, question=question.id, **said)
    running.core.run_until_quiet()
    if size == "unclear":
        assert running.state(epic) == "blocked" and sizes(running)[1] == ("Ben", "open", "small")
        assert decide(running, epic, yes=False) == [(epic, "drop-wanted"), (epic, "mr-findings")]
    then = {None: "no_change", "small": "finding", "unclear": "declined"}[size]
    assert sizes(running)[1:] == [("Ben", "finding", "small"), ("Ann", then, size)]


def test_a_comment_or_a_review_is_sorted_once(running: Running):
    (epic,) = in_ci(running)
    review = running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts", size=None)
    running.hand(Sorted, epic, comment=review, size="unclear")
    refused(running, "is sorted already", Sorted, epic, comment=review, size="small")


# ---- you decide -----------------------------------------------------------------------------------------------------


@pytest.mark.rule("R7.4-9")
def test_another_one_that_comes_meanwhile_is_part_of_the_question(running: Running):
    epic = wanted(running)
    running.hand(MrChangesRequested, epic, author="Ben", text="Use two", size="unclear")
    assert running.names() == [(epic, "interfered")]
    asked = running.facts(epic).question
    assert asked is not None and "> Use two" in (asked.text or "") and "> Use a database" in (asked.text or "")
    assert decide(running, epic, yes=False)[0] == (epic, "drop-wanted")
    assert requests(running) == [("Eve", "declined"), ("Ben", "declined")]


def test_a_small_one_waits_until_you_have_decided(running: Running):
    epic = wanted(running)
    running.hand(MrChangesRequested, epic, author="Ben", text="Rename it", size="small")
    assert running.names() == []
    assert decide(running, epic, yes=False) == [(epic, "drop-wanted"), (epic, "mr-changes-requested")]
    assert requests(running) == [("Eve", "declined"), ("Ben", "finding")]


def test_what_you_arent_asked_about_any_more_can_be_taken_back(running: Running):
    """Somebody has pushed meanwhile, and that comes first. You aren't asked again about what nobody wants any more."""
    epic = wanted(running)
    running.hand(MrInterfered, epic, what="commits", by="Ben", commit="b1", commits=("Fix",))
    assert running.names() == [(epic, "interfered")]
    running.hand(MrReviewWithdrawn, epic, author="Eve")
    assert requests(running) == [("Eve", "withdrawn")]
    assert decide(running, epic, yes=False) == [(epic, "drop-wanted")] and running.state(epic) == "ci"


@pytest.mark.parametrize("agrees", [True, False])
@pytest.mark.parametrize("how", ["cancelled", "merged"])
def test_whoever_waits_for_your_answer_hears_that_the_epic_is_over(running: Running, how: str, agrees: bool):
    """Only who was told that they'd hear it."""
    epic = wanted(running, news=7)
    if agrees:
        decide(running, epic, yes=True)
    running.hand(MrChangesRequested, epic, author="Ben", text="Rename it", size="small", news=8)
    if how == "cancelled":
        running.hand(Cancel, epic)
    else:
        running.hand(MrMergedByHand, epic, by="Ben", commit="b1", passed_ci=True)
    running.run()
    assert running.state(epic) == ("cancelled" if how == "cancelled" else "done")
    said = [one.payload for one in running.core.sending("reply")]
    assert [one["to"] for one in said] == [7] * (3 if agrees else 2)
    assert f"@Eve, the epic was {how}" in said[-1]["text"]


def test_what_you_were_asked_about_stays_when_its_author_takes_it_back(running: Running):
    """Else you'd be asked about nothing."""
    epic = wanted(running)
    running.hand(MrReviewWithdrawn, epic, author="Eve")
    assert requests(running) == [("Eve", "open")]
    assert decide(running, epic, yes=False)[0] == (epic, "drop-wanted")


@pytest.mark.parametrize("built", [True, False])
def test_a_silent_review_goes_with_a_large_one_that_the_stories_say(running: Running, built: bool):
    """Else its author would be asked again what should change."""
    (epic,) = in_ci(running)
    running.hand(MrChangesRequested, epic, author="Eve", text="")
    running.hand(MrChangesRequested, epic, author="Ben", text="")
    running.hand(MrChangesRequested, epic, **LARGE)
    assert running.names() == [(epic, "interfered")]
    story = seen(running, epic)
    new = StoryText("Files", "In a database", {1: "It is kept"})
    if built:
        title, text = text_of(running, story)
        new = StoryText(title, text, {1: "It is kept in a database"}, story)
    running.hand(WriteEpic, **write(running, epic, new))
    then = "finding" if built else "stories"
    assert requests(running) == [("Eve", then), ("Ben", "open"), ("Eve", then)]
    assert [review.author for review in running.facts(epic).unexplained] == ["Ben"]


def test_a_silent_review_goes_with_what_its_author_said(running: Running):
    (epic,) = in_ci(running)
    running.hand(MrChangesRequested, epic, author="Eve", text="")
    assert running.names() == [(epic, "needs-explanation")]
    running.hand(MrChangesRequested, epic, **LARGE)
    assert running.names() == [(epic, "interfered")]
    decide(running, epic, yes=False)
    assert requests(running) == [("Eve", "declined"), ("Eve", "declined")]


@pytest.mark.rule("R4.2-7", "R7.4-14")
@pytest.mark.parametrize("yes", [True, False])
def test_half_way_it_becomes_a_task_of_the_release(tmp_path: Path, yes: bool):
    """The stories of what is merged already don't change any more."""
    with opened(tmp_path / "swarm.db", repositories=("api", "web")) as running:
        epic = half_way(running)
        running.hand(MrChangesRequested, epic, **LARGE, repository="web")
        assert running.names() == [(epic, "interfered")]
        decide(running, epic, yes=yes, text="In one file")
        assert running.state(epic) == "release"
        assert requests(running) == [("Eve", "finding" if yes else "declined")]
        fixes = running.all("SELECT fix, repository FROM finding WHERE place = 'the merge request'")
        assert fixes == ([("The owner decided on it:\n\nIn one file", "web")] if yes else [])


# ---- the stories change first ---------------------------------------------------------------------------------------


@pytest.mark.rule("R7.4-9", "R4.2-7")
def test_only_the_product_manager_goes_on_and_only_after_your_yes_to_the_text(running: Running):
    epic = wanted(running)
    decide(running, epic, yes=True)
    refused(running, "for the product_manager", TakeWork, epic, role=DEV_LEAD, employee="Dev")
    new = StoryText("Files", "In a database", {1: "It is kept"})
    refused(running, "the owner hasn't seen it yet", WriteEpic, **write(running, epic, new))
    refused(running, "ask the owner first", WriteEpic, **write(running, epic, new, agreed=None))
    assert list(running.core.agreed_changes(epic).values()) == ["Eve: Use a database"]


@pytest.mark.rule("R4.2-7")
def test_a_new_story_is_planned_like_all_others(running: Running):
    epic, _ = agreed(running)
    work = running.hand(TakeWork, epic, role=PRODUCT_MANAGER, employee="Pam")
    running.hand(ProtectedChanged, epic, work=work, sha="e1", files=("docs/design/files.md",))
    running.hand(WriteEpic, **write(running, epic, StoryText("Files", "In a database", {1: "It is kept"})))
    assert requests(running) == [("Eve", "stories")] and running.facts(epic).findings == ()
    assert running.one("SELECT ended IS NOT NULL FROM work WHERE id = ?", work) == 1
    running.run()
    assert running.one("SELECT state FROM ticket WHERE level = 'story' ORDER BY id DESC") == "in_progress"
    unagreed = """SELECT count(*) FROM ticket t WHERE level <> 'task' AND NOT EXISTS (SELECT 1 FROM agreement a
      WHERE a.ticket = t.id AND a.version = (SELECT max(number) FROM version WHERE ticket = t.id))"""
    assert running.one(unagreed) == 0


@pytest.mark.rule("R4.2-7")
def test_what_changes_in_a_built_story_is_a_finding(running: Running):
    epic, story = agreed(running)
    title, text = text_of(running, story)
    more = StoryText(title, text, {1: "It is kept in a database", 2: "And so are carts"}, story)
    refused(running, "rule 2 belongs into a new story", WriteEpic, **write(running, epic, more))
    same = StoryText(title, text, dict(running.all("SELECT number, text FROM rule WHERE story = ?", story)), story)
    refused(running, "nothing in it is different", WriteEpic, **write(running, epic, same))
    running.hand(WriteEpic, **write(running, epic, StoryText(title, text, {1: "It is kept in a database"}, story)))
    (finding,) = running.facts(epic).findings
    assert "Eve: Use a database" in finding.text and requests(running) == [("Eve", "finding")]
    running.hand(TakeWork, epic, role=DEV_LEAD, employee="Dev")


@pytest.mark.rule("R4.2-7")
def test_stories_dont_change_while_they_are_built_without_that(running: Running):
    epic = wanted(running, size="unclear")
    decide(running, epic, yes=True)
    assert running.state(epic) == "in_progress"
    refused(
        running,
        "only change before it starts",
        WriteEpic,
        **write(running, epic, StoryText("Files", "In a database", {1: "It is kept"})),
    )


@pytest.mark.rule("R7.4-9")
def test_a_no_to_the_new_text_is_a_no_to_the_change(running: Running):
    """Its author hears your words, a review of theirs without text goes with it, and the epic goes on as it was."""
    (epic,) = in_ci(running)
    running.hand(MrChangesRequested, epic, author="Eve", text="")
    change = running.hand(MrChangesRequested, epic, **LARGE, news=7)
    running.run()
    seen(running, epic)
    work = running.hand(TakeWork, epic, role=PRODUCT_MANAGER, employee="Pam")
    refused(running, "isn't for the dev_lead", TurnDown, epic, change=change, text="No", role=DEV_LEAD)
    refused(running, "there is no change 99", TurnDown, epic, change=99, text="No")
    refused(running, "say why", TurnDown, epic, change=change, text=" ")
    running.hand(TurnDown, epic, change=change, text="Files are enough")
    assert requests(running) == [("Eve", "declined"), ("Eve", "declined")]
    assert running.one("SELECT ended IS NOT NULL FROM work WHERE id = ?", work) == 1
    said = running.core.sending("reply")[-1].payload
    assert (said["to"], said["words"]) == (7, "Files are enough") and "turned down" in said["text"]
    refused(running, "there is no change", TurnDown, epic, change=change, text="No")
    back_in_ci(running, epic)
    assert running.names() == []  # it has the turn, and nobody is asked anything
    running.hand(CiResult, epic, ok=True, sha="e3", base=MAIN)
    assert running.names() == [(epic, "ci-passed")]
    assert running.one("SELECT count(*) FROM ticket WHERE epic = ?", epic) == 3


@pytest.mark.rule("R7.4-9")
def test_a_change_is_only_turned_down_once_you_have_seen_the_text(running: Running):
    epic = wanted(running)
    change = running.one("SELECT id FROM change_request")
    refused(running, "there is no change", TurnDown, epic, change=change, text="No")
    decide(running, epic, yes=True)
    refused(running, "the owner hasn't seen it yet", TurnDown, epic, change=change, text="No")


@pytest.mark.rule("R7.4-9", "R4.2-7")
def test_of_two_large_changes_one_is_turned_down(running: Running):
    epic = wanted(running, news=7)
    running.hand(MrChangesRequested, epic, author="Ben", text="Use a queue", size="large", news=8)
    assert running.names() == [(epic, "interfered")]
    seen(running, epic)
    work = running.hand(TakeWork, epic, role=PRODUCT_MANAGER, employee="Pam")
    (first, _) = running.core.agreed_changes(epic)
    running.hand(TurnDown, epic, change=first, text="Files are enough")
    assert requests(running) == [("Eve", "declined"), ("Ben", "open")]
    assert list(running.core.agreed_changes(epic).values()) == ["Ben: Use a queue"]
    assert running.one("SELECT ended FROM work WHERE id = ?", work) is None  # it goes on with the other one
    running.hand(WriteEpic, **write(running, epic, StoryText("A queue", "In a queue", {1: "It waits"})))
    assert requests(running) == [("Eve", "declined"), ("Ben", "stories")]
    assert [one.payload["to"] for one in running.core.sending("reply") if "words" in one.payload] == [7]
