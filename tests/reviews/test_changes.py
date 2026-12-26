"""Which pictures a branch changes."""

import pytest

from reviews import changes
from reviews.changes import Pair
from tests.reviews.conftest import Repository, drawn, name_of

MAIN = {story: name_of(f"{story} on main") for story in ("button--main", "button--plain", "sidebar--empty")}


def test_changed_new_and_removed_pictures_are_listed_by_story(repository: Repository):
    assert changes.changed(repository.root) == []
    repository.draw("sidebar--empty", "wider")
    repository.draw("frame--open", "new")
    repository.picture("button--main").unlink()
    expected = [
        Pair("button--main", MAIN["button--main"], None),
        Pair("frame--open", None, name_of("new")),
        Pair("sidebar--empty", MAIN["sidebar--empty"], name_of("wider")),
    ]
    assert changes.changed(repository.root) == expected  # before the commit
    repository.commit()
    assert changes.changed(repository.root) == expected  # and after it


def test_a_renamed_story_is_one_removed_and_one_new(repository: Repository):
    repository.picture("button--main").rename(repository.picture("button--primary"))
    same = MAIN["button--main"]
    assert changes.changed(repository.root) == [Pair("button--main", same, None), Pair("button--primary", None, same)]


def test_what_others_changed_on_main_since_is_not_listed(repository: Repository):
    repository.draw("button--main", "ours")
    repository.commit()
    repository.git("switch", "--quiet", "main")
    repository.draw("sidebar--empty", "theirs")
    repository.commit()
    repository.git("push", "--quiet", "origin", "main")
    repository.git("switch", "--quiet", "feature/look")
    assert [pair.story for pair in changes.changed(repository.root)] == ["button--main"]


def test_a_pointer_has_the_same_name_as_its_picture(repository: Repository):
    repository.draw("button--main", "ours")
    repository.commit()
    before = changes.changed(repository.root)
    repository.forget_lfs()
    assert repository.picture("button--main").read_bytes().startswith(b"version https://git-lfs")
    assert changes.changed(repository.root) == before == [Pair("button--main", MAIN["button--main"], name_of("ours"))]


def test_pictures_come_from_the_working_tree_or_from_git_lfs(repository: Repository):
    repository.draw("button--main", "not committed")
    assert changes.picture(repository.root, name_of("not committed")) == drawn("not committed")
    assert changes.picture(repository.root, MAIN["button--main"]) == drawn("button--main on main")
    with pytest.raises(changes.ReviewFailed, match="no picture"):
        changes.picture(repository.root, name_of("never drawn"))


def test_a_picture_that_is_not_here_yet_is_fetched(repository: Repository):
    repository.draw("button--main", "ours")
    repository.commit()
    repository.forget_lfs()
    assert changes.picture(repository.root, MAIN["button--main"]) == drawn("button--main on main")


def test_without_main_it_says_so(repository: Repository):
    repository.git("update-ref", "-d", "refs/remotes/origin/main")
    with pytest.raises(changes.ReviewFailed, match="origin/main"):
        changes.changed(repository.root)
