"""Nothing gets into main that the owner hasn't seen."""

import json

import pytest

from reviews import approvals, rounds
from reviews.approvals import open_screens
from reviews.changes import ReviewFailed
from tests.reviews.conftest import Repository, commented


def approve(repository: Repository, story: str) -> None:
    repository.draw(story, "ours")
    repository.review({})


def test_an_approval_holds_only_for_exactly_these_two_pictures(repository: Repository):
    repository.draw("button--main", "ours")
    assert open_screens(repository.root) == ["button--main"]
    approve(repository, "button--main")
    assert open_screens(repository.root) == []
    repository.change_on_main_and_rebase("button--main")
    assert open_screens(repository.root) == ["button--main"]


def test_a_picture_that_changed_after_its_approval_is_open(repository: Repository):
    approve(repository, "button--main")
    repository.draw("button--main", "changed since")
    assert open_screens(repository.root) == ["button--main"]


def test_a_comment_counts_only_once_it_is_closed(repository: Repository):
    repository.draw("button--main", "ours")
    repository.review({"button--main": commented("Too dark")})
    assert open_screens(repository.root) == ["button--main"]
    rounds.close(repository.root, ["button--main"], "It follows the theme")
    assert open_screens(repository.root) == []


def test_a_comment_closed_because_its_picture_was_undone_does_not_count_for_that_picture(repository: Repository):
    repository.draw("button--main", "ours")
    repository.review({"button--main": commented("Too dark")})
    repository.draw("button--main", "button--main on main")
    rounds.close(repository.root, ["button--main"], "It's as before")
    assert open_screens(repository.root) == []
    repository.draw("button--main", "ours")
    assert open_screens(repository.root) == ["button--main"]


def test_a_branch_without_a_name_is_checked_too(repository: Repository):
    approve(repository, "button--main")
    repository.commit()
    repository.git("switch", "--quiet", "--detach")
    assert open_screens(repository.root) == []
    repository.draw("sidebar--empty", "ours too")
    assert open_screens(repository.root) == ["sidebar--empty"]


def test_nothing_is_open_on_main(repository: Repository):
    repository.draw("button--main", "ours")
    repository.commit()
    repository.git("switch", "--quiet", "main")
    repository.git("merge", "--quiet", "feature/look")
    assert open_screens(repository.root) == ["button--main"]  # merged, but not on origin yet
    repository.git("push", "--quiet", "origin", "main")
    assert open_screens(repository.root) == []


def test_the_pictures_of_main_are_not_needed(repository: Repository):
    approve(repository, "button--main")
    repository.draw("sidebar--empty", "ours too")
    repository.commit()
    repository.forget_lfs()
    assert open_screens(repository.root) == ["sidebar--empty"]
    assert not (repository.root / ".git/lfs/objects").exists()


def test_the_message_names_the_screens_and_what_to_do(
    repository: Repository, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setattr(approvals, "ROOT", repository.root)
    assert approvals.main() == 0
    repository.draw("button--main", "ours")
    assert approvals.main() == 1
    lines = capsys.readouterr().out.splitlines()
    assert "  button--main" in lines
    assert lines[-1] == "They need the owner's review: /review-screens"


@pytest.mark.parametrize("content", ["{", "[]", json.dumps({"verdicts": [], "answers": [{"story": "a"}]})])
def test_a_broken_file_is_named(repository: Repository, content: str):
    file = repository.root / "docs/reviews/screens/other.json"
    file.parent.mkdir(parents=True)
    file.write_text(content)
    with pytest.raises(ReviewFailed, match="docs/reviews/screens/other.json"):
        open_screens(repository.root)
