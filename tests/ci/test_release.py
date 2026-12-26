"""The version of a release and how it is made, with a stand-in for git and gh."""

from datetime import date

import pytest

from ci.release import AlreadyReleased, next_version, release

DAY = date(2026, 12, 26)


@pytest.mark.parametrize(
    "tags, version",
    [
        ([], "v2026.12.26"),
        (["v2026.12.25", "v2026.12.25.2", "v0.1.0", "something"], "v2026.12.26"),
        (["v2026.12.26"], "v2026.12.26.2"),
        (["v2026.12.26", "v2026.12.26.9", "v2026.12.26.2"], "v2026.12.26.10"),
        (["v2026.12.26.10", "v2026.12.26.9"], "v2026.12.26.11"),
        (["v2026.12.26-test", "v2026.12.260"], "v2026.12.26"),
    ],
)
def test_the_version_is_the_day_and_then_counts(tags: list[str], version: str):
    assert next_version(DAY, tags) == version


def test_months_and_days_have_two_digits():
    assert next_version(date(2027, 1, 5), []) == "v2027.01.05"


class Commands:
    """Stands in for git and gh: this commit, with these tags on it, in a repository with these tags."""

    def __init__(self, here: list[str], tags: list[str]) -> None:
        self.here, self.tags, self.ran = here, tags, list[list[str]]()

    def __call__(self, command: list[str]) -> str:
        self.ran.append(command)
        match command:
            case ["git", "rev-parse", "HEAD"]:
                return "abc123\n"
            case ["git", "tag", "--points-at", "HEAD"]:
                return "\n".join(self.here)
            case ["git", "tag", "--list"]:
                return "\n".join(self.tags)
            case ["gh", "release", "create", *_]:
                return ""
            case _:
                raise AssertionError(command)


def test_the_tested_commit_is_released_as_the_latest_with_notes():
    commands = Commands([], ["v2026.12.26"])
    assert release(DAY, commands) == "v2026.12.26.2"
    created = ["gh", "release", "create", "v2026.12.26.2", "--target", "abc123", "--title", "swarm.cafe v2026.12.26.2"]
    assert commands.ran[-1] == [*created, "--generate-notes", "--latest"]


def test_a_released_commit_is_refused_and_the_tag_named():
    commands = Commands(["v2026.12.24"], ["v2026.12.24"])
    with pytest.raises(AlreadyReleased, match="v2026.12.24"):
        release(DAY, commands)
    assert not any(command[0] == "gh" for command in commands.ran)


def test_a_tag_that_is_no_version_doesnt_count_as_released():
    assert release(DAY, Commands(["something"], ["something"])) == "v2026.12.26"
