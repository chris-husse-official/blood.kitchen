"""What a round shows, what comes of its answers, and what the next one shows."""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from reviews import rounds
from reviews.changes import Pair, ReviewFailed
from tests.reviews.conftest import APPROVED, Repository, commented, name_of

SAVED = "docs/reviews/screens/feature-look.json"


def to_judge(repository: Repository) -> list[str]:
    return [pair["story"] for pair in rounds.prepare(repository.root)["to_judge"]]


def screens(repository: Repository) -> dict[str, dict[str, Any]]:
    """What the page gets, by story."""
    return {screen["story"]: screen for screen in rounds.review(rounds.current(repository.root))["screens"]}


def closed(repository: Repository) -> list[dict[str, Any]]:
    return rounds.review(rounds.current(repository.root))["closed"]


def verdict(story: str, **others: Any) -> dict[str, Any]:
    return {"story": story, "bucket": "expected", "reason": "Asked for", "group": None} | others


# verdicts


def test_a_verdict_is_asked_for_once_for_the_same_two_pictures(repository: Repository):
    repository.draw("button--main", "ours")
    repository.draw("sidebar--empty", "ours too")
    assert to_judge(repository) == ["button--main", "sidebar--empty"]
    repository.judge()
    assert to_judge(repository) == []
    repository.draw("button--main", "ours, again")
    assert to_judge(repository) == ["button--main"]
    repository.judge()
    repository.change_on_main_and_rebase("sidebar--empty")
    assert to_judge(repository) == ["sidebar--empty"]


def test_a_verdict_is_known_from_the_branch_alone(repository: Repository):
    repository.draw("button--main", "ours")
    repository.review({"button--main": commented("Too dark")})
    rounds.current(repository.root).rename(repository.root / "gone")
    prepared = rounds.prepare(repository.root)
    assert (prepared["round"], prepared["to_judge"], prepared["expected"]) == (2, [], 1)


def test_the_pictures_to_judge_are_files(repository: Repository):
    repository.draw("frame--open", "new")
    repository.draw("button--main", "ours")
    changed, new = rounds.prepare(repository.root)["to_judge"]
    assert [changed["story"], new["story"], new["before"]] == ["button--main", "frame--open", None]
    for path, look in [(changed["before"], "button--main on main"), (changed["after"], "ours"), (new["after"], "new")]:
        assert path.endswith(f"/.cache/reviews/feature-look/1/pictures/{name_of(look)}.png")
        assert Path(path).read_bytes().endswith(f"{look}\n".encode())


@pytest.mark.parametrize(
    "entries, why",
    [
        ([verdict("button--main")], "sidebar--empty has no verdict"),
        ([verdict("button--main"), verdict("sidebar--empty", bucket="fine")], "sidebar--empty.*fine"),
        ([verdict("button--main"), verdict("sidebar--empty", reason=" ")], "sidebar--empty has no reason"),
        ([verdict("button--main"), verdict("sidebar--empty"), verdict("gone")], "gone isn't in this round"),
        ([verdict("button--main"), verdict("sidebar--empty", after="0" * 64)], "sidebar--empty.*other pictures"),
        ([verdict("button--main"), verdict("button--main"), verdict("sidebar--empty")], "button--main.*two"),
        ({"button--main": "expected"}, "list"),
        (["button--main"], "story"),
    ],
)
def test_verdicts_that_are_not_complete_are_refused(repository: Repository, entries: Any, why: str):
    repository.draw("button--main", "ours")
    repository.draw("sidebar--empty", "ours too")
    rounds.prepare(repository.root)
    with pytest.raises(ReviewFailed, match=why):
        rounds.judge(repository.root, entries)
    assert to_judge(repository) == ["button--main", "sidebar--empty"]


def test_the_counts_follow_the_verdicts(repository: Repository):
    repository.draw("button--main", "ours")
    repository.draw("sidebar--empty", "ours too")
    rounds.prepare(repository.root)
    judged = rounds.judge(
        repository.root, [verdict("button--main", group="Accent"), verdict("sidebar--empty", bucket="unexpected")]
    )
    assert (judged["expected"], judged["unexpected"]) == (1, 1)
    assert screens(repository)["button--main"]["group"] == "Accent"


# answers


def test_the_page_gets_everything_about_a_screen(repository: Repository):
    index = {"entries": {"button--main": {"type": "story", "id": "button--main", "title": "Button", "name": "Main"}}}
    built = repository.root / ".cache/website/storybook/index.json"
    built.parent.mkdir(parents=True)
    built.write_text(json.dumps(index))
    repository.draw("button--main", "ours")
    repository.picture("sidebar--empty").unlink()
    repository.judge()
    review = rounds.review(rounds.current(repository.root))
    assert {key: review[key] for key in ("branch", "round", "finished", "closed")} == {
        "branch": "feature/look",
        "round": 1,
        "finished": False,
        "closed": [],
    }
    assert review["screens"][0] == {
        "story": "button--main",
        "title": "Button › Main",
        "before": name_of("button--main on main"),
        "after": name_of("ours"),
        "bucket": "expected",
        "reason": "It was asked for",
        "group": None,
        "earlier": None,
        "answer": None,
    }
    assert review["screens"][1]["title"] == "Sidebar › Empty"  # no longer in the Storybook


def test_both_screens_of_a_renamed_story_can_be_approved(repository: Repository):
    repository.picture("sidebar--empty").rename(repository.picture("sidebar--nothing"))
    repository.judge()
    shown = screens(repository)
    assert shown["sidebar--empty"]["after"] is None
    assert shown["sidebar--nothing"]["before"] is None
    repository.answer(["sidebar--empty", "sidebar--nothing"], APPROVED)
    assert rounds.done(rounds.current(repository.root)) == []
    rounds.finish(repository.root)
    assert rounds.open_pairs(repository.root) == []


def test_an_answer_can_be_changed_and_taken_back_until_done(repository: Repository):
    repository.draw("button--main", "ours")
    repository.judge()
    folder = rounds.current(repository.root)
    repository.answer(["button--main"], APPROVED)
    repository.answer(["button--main"], commented("Too dark"))
    assert screens(repository)["button--main"]["answer"]["comment"] == "Too dark"
    repository.answer(["button--main"], None)
    assert rounds.done(folder) == ["button--main"]
    repository.answer(["button--main"], APPROVED)
    assert rounds.done(folder) == []
    with pytest.raises(rounds.Over):
        repository.answer(["button--main"], None)
    assert rounds.review(folder)["finished"]


@pytest.mark.parametrize("others", [None, Pair("button--plain", None, None), Pair("button--main", None, "gone")])
def test_an_answer_for_a_screen_that_is_not_shown_is_refused(repository: Repository, others: Pair | None):
    repository.draw("button--main", "ours")
    repository.judge()
    shown = [repository.pair("button--main"), others] if others else []
    with pytest.raises(ReviewFailed):
        rounds.answer(rounds.current(repository.root), shown, APPROVED)
    assert screens(repository)["button--main"]["answer"] is None


def test_preparing_again_keeps_the_answers_whose_pictures_are_the_same(repository: Repository):
    repository.draw("button--main", "ours")
    repository.draw("sidebar--empty", "ours too")
    repository.judge()
    repository.answer(["button--main", "sidebar--empty"], APPROVED)
    repository.draw("sidebar--empty", "changed since")
    assert rounds.prepare(repository.root)["round"] == 1
    repository.judge()
    assert screens(repository)["button--main"]["answer"] is not None
    assert screens(repository)["sidebar--empty"]["answer"] is None


def test_an_answer_never_counts_for_later_pictures_of_its_story(repository: Repository):
    repository.draw("button--main", "ours")
    repository.judge()
    repository.answer(["button--main"], APPROVED)
    repository.draw("button--main", "changed since")
    repository.judge()
    folder = rounds.current(repository.root)
    assert rounds.done(folder) == ["button--main"]
    repository.answer(["button--main"], commented("Too dark"))
    assert rounds.done(folder) == []
    assert rounds.finish(repository.root)["findings"] == [{"stories": ["button--main"], "comment": "Too dark"}]
    saved = rounds.read_saved(rounds.saved_file(repository.root))
    assert [(answer.after, answer.answer) for answer in saved.answers] == [(name_of("changed since"), "commented")]


def test_a_round_is_only_finished_once_the_owner_is_done(repository: Repository):
    repository.draw("button--main", "ours")
    repository.judge()
    with pytest.raises(ReviewFailed, match="isn't done"):
        rounds.finish(repository.root)
    repository.answer(["button--main"], commented("Too dark"))
    rounds.done(rounds.current(repository.root))
    with pytest.raises(ReviewFailed, match="finish"):  # the answers would be passed over
        rounds.prepare(repository.root)
    finished = rounds.finish(repository.root)
    assert finished["findings"] == [{"stories": ["button--main"], "comment": "Too dark"}]
    assert rounds.finish(repository.root) == finished  # a session that was interrupted can ask again


def test_the_file_of_the_branch_has_one_entry_per_line(repository: Repository):
    repository.draw("sidebar--empty", "ours too")
    repository.draw("button--main", "ours")
    repository.review({"button--main": commented("Zu dunkel, „so“ nicht")})
    lines = (repository.root / SAVED).read_text().splitlines()
    saved = json.loads("\n".join(lines))
    assert [entry["story"] for entry in saved["verdicts"]] == ["button--main", "sidebar--empty"]
    assert saved["answers"][0] == {
        "round": 1,
        "story": "button--main",
        "before": name_of("button--main on main"),
        "after": name_of("ours"),
        "answer": "commented",
        "comment": "Zu dunkel, „so“ nicht",
        "group": None,
        "closed": None,
        "undone": False,
    }
    for entry in saved["verdicts"] + saved["answers"]:
        assert sum(json.dumps(entry, ensure_ascii=False) in line for line in lines) == 1


def test_a_comment_on_a_group_is_one_finding(repository: Repository):
    for story in ("button--main", "button--plain", "sidebar--empty"):
        repository.draw(story, f"{story}, ours")
    group = commented("Too green", "Accent colour changed")
    findings = repository.review(
        {"button--main": group, "sidebar--empty": group, "button--plain": commented("Too green")}
    )
    assert findings == [
        {"stories": ["button--main", "sidebar--empty"], "comment": "Too green"},
        {"stories": ["button--plain"], "comment": "Too green"},
    ]


# the next round


def test_the_next_round_shows_only_what_is_neither_approved_nor_closed(repository: Repository):
    for story in ("button--main", "button--plain", "sidebar--empty"):
        repository.draw(story, f"{story}, ours")
    repository.review({"button--main": commented("Too dark"), "button--plain": commented("Why?")})
    repository.draw("button--main", "lighter")
    rounds.close(repository.root, ["button--plain"], "It follows the theme")
    prepared = rounds.prepare(repository.root)
    assert prepared["round"] == 2
    assert [pair["story"] for pair in prepared["to_judge"]] == ["button--main"]
    assert prepared["closed"] == [{"stories": ["button--plain"], "comment": "Why?", "outcome": "It follows the theme"}]
    repository.judge()
    [screen] = screens(repository).values()
    assert screen["before"] == name_of("button--main on main")
    assert screen["earlier"] == {"comment": "Too dark", "picture": name_of("button--main, ours")}
    pictures = {file.stem for file in (rounds.current(repository.root) / "pictures").iterdir()}
    assert {screen["before"], screen["after"], screen["earlier"]["picture"]} <= pictures


def test_an_approved_screen_that_changed_again_has_no_earlier_comment(repository: Repository):
    repository.draw("button--main", "one")
    repository.review({"button--main": commented("Too dark")})
    repository.draw("button--main", "two")
    repository.review({})
    repository.draw("button--main", "three")
    repository.judge()
    assert rounds.review(rounds.current(repository.root))["round"] == 3
    assert screens(repository)["button--main"]["earlier"] is None


def test_a_closed_comment_can_be_reopened(repository: Repository):
    for story in ("button--main", "button--plain", "sidebar--empty"):
        repository.draw(story, f"{story}, ours")
    group = commented("Too green", "Accent")
    repository.review({"button--main": group, "button--plain": group, "sidebar--empty": commented("Wider")})
    rounds.close(repository.root, ["button--main", "button--plain"], "It follows the theme")
    repository.draw("sidebar--empty", "wider")
    repository.judge()
    folder = rounds.current(repository.root)
    both = ["button--main", "button--plain"]
    pairs = [
        {"story": story, "before": name_of(f"{story} on main"), "after": name_of(f"{story}, ours")} for story in both
    ]
    assert closed(repository) == [
        {"screens": pairs, "comment": "Too green", "outcome": "It follows the theme", "answer": None}
    ]
    with pytest.raises(ReviewFailed, match="closed"):
        repository.answer(both, APPROVED)
    repository.answer(both, commented("Still too green"))
    assert closed(repository)[0]["answer"]["comment"] == "Still too green"
    repository.answer(["sidebar--empty"], APPROVED)
    assert rounds.done(folder) == []
    assert rounds.finish(repository.root)["findings"] == [{"stories": both, "comment": "Still too green"}]
    assert [pair.story for pair in rounds.open_pairs(repository.root)] == both


def test_a_closed_comment_is_only_listed_in_the_next_round(repository: Repository):
    repository.draw("button--main", "ours")
    repository.draw("sidebar--empty", "ours too")
    repository.review({"button--main": commented("Why?"), "sidebar--empty": commented("Wider")})
    rounds.close(repository.root, ["button--main"], "It follows the theme")
    repository.draw("sidebar--empty", "wider")
    repository.review({"sidebar--empty": commented("Even wider")})
    repository.draw("sidebar--empty", "even wider")
    assert rounds.prepare(repository.root)["closed"] == []


# closing


def test_a_comment_is_not_closed_for_a_picture_that_changed_since(repository: Repository):
    repository.draw("button--main", "ours")
    repository.review({"button--main": commented("Too dark")})
    repository.draw("button--main", "lighter")
    with pytest.raises(ReviewFailed, match="button--main has changed since"):
        rounds.close(repository.root, ["button--main"], "Done")
    repository.draw("button--main", "button--main on main")
    rounds.close(repository.root, ["button--main"], "It's as before")
    prepared = rounds.prepare(repository.root)
    assert (prepared["to_judge"], len(prepared["closed"])) == ([], 1)


def test_a_picture_that_comes_back_after_its_comment_was_closed_is_shown_again(repository: Repository):
    repository.draw("button--main", "ours")
    repository.review({"button--main": commented("Too dark")})
    repository.draw("button--main", "button--main on main")
    rounds.close(repository.root, ["button--main"], "It's as before")
    assert [comment["outcome"] for comment in rounds.prepare(repository.root)["closed"]] == ["It's as before"]
    repository.draw("button--main", "ours")
    assert rounds.prepare(repository.root)["closed"] == []
    assert screens(repository)["button--main"]["earlier"] == {"comment": "Too dark", "picture": name_of("ours")}
    repository.review({})
    assert rounds.open_pairs(repository.root) == []


def test_a_comment_is_not_forgotten_when_its_picture_is_as_on_main_again(repository: Repository):
    repository.draw("button--main", "ours")
    repository.review({"button--main": commented("Too dark")})
    repository.draw("button--main", "button--main on main")
    with pytest.raises(ReviewFailed, match="close button--main"):
        rounds.prepare(repository.root)


@pytest.mark.parametrize("story", ["button--main", "button--plain", "never--drawn"])
def test_only_an_open_comment_can_be_closed(repository: Repository, story: str):
    repository.draw("button--main", "ours")
    repository.draw("sidebar--empty", "ours too")
    repository.review({"sidebar--empty": commented("Wider")})
    with pytest.raises(ReviewFailed, match=f"{story} has no open comment"):
        rounds.close(repository.root, ["sidebar--empty", story], "Done")
    with pytest.raises(ReviewFailed, match="outcome"):
        rounds.close(repository.root, ["sidebar--empty"], " ")
    assert [pair.story for pair in rounds.open_pairs(repository.root)] == ["sidebar--empty"]


def test_an_earlier_picture_that_is_lost_leaves_the_comment(repository: Repository):
    repository.draw("button--main", "never committed")
    repository.review({"button--main": commented("Too dark")})
    shutil.rmtree(repository.root / ".cache/reviews")
    repository.draw("button--main", "lighter")
    repository.judge()
    assert screens(repository)["button--main"]["earlier"] == {"comment": "Too dark", "picture": None}
