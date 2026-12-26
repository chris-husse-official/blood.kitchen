"""What `just ci-setup` sets on GitHub, with a stand-in for git and gh."""

import copy
import json
import subprocess
from typing import Any

import pytest

from ci import setup as ci_setup
from ci.setup import RULESET, SETTINGS, holds, setup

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
        self.changes: list[list[str]] = []

    def __call__(self, command: list[str], given: str | None) -> str:
        match command:
            case ["git", "remote", "get-url", "origin"]:
                return f"{self.origin}\n"
            case ["gh", "api", "-X", method, path, "--input", "-"]:
                assert given is not None
                self.changes.append(command)
                return json.dumps(self.change(method, self.inside(path), json.loads(given)))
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
        return self.rulesets[int(path.removeprefix("/rulesets/"))]

    def change(self, method: str, path: str, given: dict[str, Any]) -> Any:
        if (method, path) == ("PATCH", ""):
            self.settings.update(given)
            return self.settings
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
                one["parameters"]["allowed_merge_methods"] = ["merge", "squash", "rebase"]
        return ruleset


def rule(kind: str) -> dict[str, Any]:
    (found,) = [one for one in RULESET["rules"] if one["type"] == kind]
    return found.get("parameters", {})


def test_the_ruleset_is_what_the_design_says():
    assert RULESET["enforcement"] == "active" and RULESET["target"] == "branch"
    assert RULESET["bypass_actors"] == []
    assert RULESET["conditions"] == {"ref_name": {"include": ["refs/heads/main"], "exclude": []}}
    kinds = {"deletion", "non_fast_forward", "required_linear_history"}
    kinds |= {"pull_request", "required_status_checks", "merge_queue"}
    assert {one["type"] for one in RULESET["rules"]} == kinds
    assert rule("pull_request")["required_approving_review_count"] == 0
    checks = rule("required_status_checks")
    assert checks["strict_required_status_checks_policy"] is False  # the queue tests on the latest main
    assert checks["required_status_checks"] == [
        {"context": "check", "integration_id": 15368},  # GitHub Actions, so nobody else can report them
        {"context": "verify", "integration_id": 15368},
    ]
    assert rule("merge_queue") == {
        "merge_method": "REBASE",
        "grouping_strategy": "ALLGREEN",
        "max_entries_to_build": 1,
        "max_entries_to_merge": 1,
        "min_entries_to_merge": 1,
        "min_entries_to_merge_wait_minutes": 0,
        "check_response_timeout_minutes": 90,
    }


def test_the_settings_are_what_the_design_says():
    assert SETTINGS == {
        "allow_merge_commit": False,
        "allow_rebase_merge": True,
        "delete_branch_on_merge": True,
        "security_and_analysis": {
            "secret_scanning": {"status": "enabled"},
            "secret_scanning_push_protection": {"status": "enabled"},
        },
    }


def test_the_first_setup_creates_and_the_second_changes_nothing():
    github, said = GitHub(), list[str]()
    setup(github, said.append)
    assert said == ["changed the settings of swarm-cafe/swarm.cafe", "created the ruleset main"]
    github.changes.clear()
    said.clear()
    setup(github, said.append)
    assert said == ["the settings of swarm-cafe/swarm.cafe are right", "the ruleset main is right"]
    assert github.changes == []


@pytest.mark.parametrize(
    "wrong",
    [
        {"enforcement": "disabled"},
        {"bypass_actors": [{"actor_type": "OrganizationAdmin", "bypass_mode": "always"}]},
        {"rules": RULESET["rules"][1:]},
    ],
)
def test_a_changed_ruleset_is_put_right_in_place(wrong: dict[str, Any]):
    github, said = GitHub(), list[str]()
    setup(github, said.append)
    (ruleset,) = github.rulesets.values()
    ruleset.update(wrong)
    setup(github, said.append)
    assert said[-1] == "changed the ruleset main"
    assert len(github.rulesets) == 1
    assert holds(next(iter(github.rulesets.values())), RULESET)


def test_other_rulesets_are_left_alone():
    github = GitHub()
    github.rulesets[7] = {"id": 7, "name": "tags"}
    setup(github, lambda _: None)
    assert github.rulesets[7] == {"id": 7, "name": "tags"}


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
