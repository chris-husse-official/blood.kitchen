"""What `just ci-setup` sets on GitHub, with a stand-in for git and gh."""

import copy
import json
import subprocess
from typing import Any

import pytest

from ci import setup as ci_setup
from ci.setup import MAIN, SETTINGS, SWITCHES, TAGS, holds, setup

REPOSITORY = "repos/swarm-cafe/swarm.cafe"


class GitHub:
    """Stands in for git and gh: one repository, with its settings and rulesets. Any other repository is an error."""

    def __init__(self, origin: str = "https://github.com/swarm-cafe/swarm.cafe.git") -> None:
        self.origin = origin
        self.settings: dict[str, Any] = {
            "id": 1,
            "name": "swarm.cafe",
            "allow_merge_commit": True,
            "allow_rebase_merge": True,
            "delete_branch_on_merge": False,
            "security_and_analysis": {"secret_scanning": {"status": "disabled"}},
        }
        self.rulesets: dict[int, dict[str, Any]] = {}
        # Dependabot's alerts are off: GitHub answers that with an error
        self.switches: dict[str, dict[str, Any]] = {f"/{one.path}": {} for one in SWITCHES[1:]}
        self.changes: list[list[str]] = []

    def __call__(self, command: list[str], given: str | None) -> str:
        match command:
            case ["git", "remote", "get-url", "origin"]:
                return f"{self.origin}\n"
            case ["gh", "api", "-X", method, path, "--input", "-"]:
                assert given is not None
                self.changes.append(command)
                return json.dumps(self.change(method, self.inside(path), json.loads(given)))
            case ["gh", "api", "-X", "PUT", path]:
                self.changes.append(command)
                (switch,) = [one for one in SWITCHES if f"/{one.path}" == self.inside(path)]
                assert not switch.sends
                self.switches[self.inside(path)] = switch.want
                return ""
            case ["gh", "api", path] if self.inside(path) == "/vulnerability-alerts":
                if self.inside(path) not in self.switches:
                    raise subprocess.CalledProcessError(1, command, stderr="gh: disabled (HTTP 404)")
                return ""
            case ["gh", "api", path]:
                return json.dumps(self.read(self.inside(path)))
            case _:
                raise AssertionError(command)

    def inside(self, path: str) -> str:
        assert path == REPOSITORY or path.startswith(f"{REPOSITORY}/"), path
        return path.removeprefix(REPOSITORY)

    def read(self, path: str) -> Any:
        if path == "":
            return self.settings
        if path == "/rulesets":  # the list has no rules in it
            return [{"id": number, "name": one["name"]} for number, one in self.rulesets.items()]
        if path in self.switches:
            return self.switches[path]
        return self.rulesets[int(path.removeprefix("/rulesets/"))]

    def change(self, method: str, path: str, given: dict[str, Any]) -> Any:
        if (method, path) == ("PATCH", ""):
            self.settings.update(given)
            return self.settings
        if path in self.switches:
            assert method == ("PATCH" if path == "/code-scanning/default-setup" else "PUT")
            self.switches[path] = given
            return given
        if method == "POST":
            assert path == "/rulesets"
            number = max(self.rulesets, default=100) + 1
        else:
            assert method == "PUT"
            number = int(path.removeprefix("/rulesets/"))
            assert number in self.rulesets
        self.rulesets[number] = self.with_its_own_fields(number, given)
        return self.rulesets[number]

    def with_its_own_fields(self, number: int, given: dict[str, Any]) -> dict[str, Any]:
        ruleset = {**copy.deepcopy(given), "id": number, "source_type": "Repository"}
        for one in ruleset["rules"]:
            if one["type"] == "pull_request":
                one["parameters"]["required_reviewers"] = []
        return ruleset


def rule(kind: str) -> dict[str, Any]:
    (found,) = [one for one in MAIN["rules"] if one["type"] == kind]
    return found.get("parameters", {})


def test_main_is_protected_from_everyone():
    assert MAIN["enforcement"] == "active" and MAIN["target"] == "branch"
    assert MAIN["bypass_actors"] == []
    assert MAIN["conditions"] == {"ref_name": {"include": ["refs/heads/main"], "exclude": []}}
    # non_fast_forward is what refuses a force push
    kinds = {"deletion", "non_fast_forward", "pull_request", "required_status_checks"}
    assert {one["type"] for one in MAIN["rules"]} == kinds
    assert rule("pull_request")["required_approving_review_count"] == 0
    assert rule("pull_request")["allowed_merge_methods"] == ["merge", "rebase"]
    checks = rule("required_status_checks")
    assert checks["strict_required_status_checks_policy"] is False  # the full run on main comes after the merge
    assert checks["required_status_checks"] == [
        {"context": "check", "integration_id": 15368},  # GitHub Actions, so nobody else can report them
        {"context": "verify", "integration_id": 15368},
        {"context": "migrations", "integration_id": 15368},
    ]


def test_the_tag_of_a_release_can_be_created_but_never_moved_or_removed():
    assert TAGS["enforcement"] == "active" and TAGS["target"] == "tag"
    assert TAGS["bypass_actors"] == []
    assert TAGS["conditions"] == {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}}
    assert {one["type"] for one in TAGS["rules"]} == {"deletion", "non_fast_forward", "update"}


def test_the_ways_to_merge_are_those_that_main_allows():
    fields = {"merge": "allow_merge_commit", "squash": "allow_squash_merge", "rebase": "allow_rebase_merge"}
    ways = {way for way, field in fields.items() if SETTINGS[field]}
    assert ways == set(rule("pull_request")["allowed_merge_methods"]) == {"merge", "rebase"}


def test_the_first_setup_turns_everything_on_and_the_second_changes_nothing():
    github, said = GitHub(), list[str]()
    setup(github, said.append)
    assert said[0] == "changed the settings of swarm-cafe/swarm.cafe"
    assert said[1:-2] == [f"{one.name}: turned on" for one in SWITCHES]
    assert said[-2:] == ["created the ruleset main", "created the ruleset releases"]
    github.changes.clear()
    said.clear()
    setup(github, said.append)
    assert said[0] == "the settings of swarm-cafe/swarm.cafe are right"
    assert said[1:-2] == [f"{one.name}: on" for one in SWITCHES]
    assert said[-2:] == ["the ruleset main is right", "the ruleset releases is right"]
    assert github.changes == []


@pytest.mark.parametrize(
    "wrong",
    [
        {"enforcement": "disabled"},
        {"bypass_actors": [{"actor_type": "OrganizationAdmin", "bypass_mode": "always"}]},
        {"rules": MAIN["rules"][1:]},
    ],
)
def test_a_changed_ruleset_is_put_right_in_place(wrong: dict[str, Any]):
    github, said = GitHub(), list[str]()
    setup(github, said.append)
    ruleset = next(one for one in github.rulesets.values() if one["name"] == "main")
    ruleset.update(wrong)
    setup(github, said.append)
    assert said[-2:] == ["changed the ruleset main", "the ruleset releases is right"]
    assert len(github.rulesets) == 2
    assert holds(next(one for one in github.rulesets.values() if one["name"] == "main"), MAIN)


def test_other_rulesets_are_left_alone():
    github = GitHub()
    github.rulesets[7] = {"id": 7, "name": "another"}
    setup(github, lambda _: None)
    assert github.rulesets[7] == {"id": 7, "name": "another"}


@pytest.mark.parametrize(
    "origin", ["git@github.com:swarm-cafe/swarm.cafe.git", "https://github.com/swarm-cafe/swarm.cafe"]
)
def test_the_repository_is_origins_however_its_address_is_written(origin: str):
    setup(GitHub(origin=origin), lambda _: None)  # it fails for any other repository


def test_an_origin_elsewhere_is_refused():
    with pytest.raises(ValueError, match="gitlab.com"):
        setup(GitHub(origin="https://gitlab.com/a/b.git"), lambda _: None)


def test_what_gh_said_is_shown_when_a_call_fails(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    def refuses(command: list[str], given: str | None) -> str:
        raise subprocess.CalledProcessError(1, command, stderr="gh: Must have admin rights to Repository. (HTTP 403)")

    monkeypatch.setattr(ci_setup, "call", refuses)
    assert ci_setup.main() == 1
    assert "Must have admin rights" in capsys.readouterr().err
