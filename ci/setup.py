"""Sets up the repository on GitHub: `just ci-setup`. It corrects what is missing or differs, and can be repeated."""

import json
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

REQUIRED_CHECKS = ("check", "verify", "migrations")  # the jobs of .github/workflows/ci.yml
GITHUB_ACTIONS = 15368  # the id of its app: only a result that it reports counts

MAIN: dict[str, Any] = {
    "name": "main",
    "target": "branch",
    "enforcement": "active",
    "bypass_actors": [],
    "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
    "rules": [
        {"type": "deletion"},
        {"type": "non_fast_forward"},
        {
            "type": "pull_request",
            "parameters": {
                "required_approving_review_count": 0,
                "dismiss_stale_reviews_on_push": False,
                "require_code_owner_review": False,
                "require_last_push_approval": False,
                "required_review_thread_resolution": False,
                "allowed_merge_methods": ["merge", "rebase"],
            },
        },
        {
            "type": "required_status_checks",
            "parameters": {
                "strict_required_status_checks_policy": False,  # the full run after the merge tests the latest main
                "do_not_enforce_on_create": False,
                "required_status_checks": [
                    {"context": name, "integration_id": GITHUB_ACTIONS} for name in REQUIRED_CHECKS
                ],
            },
        },
    ],
}

# the tag of a release stays what it is. The release workflow may still create new ones
TAGS: dict[str, Any] = {
    "name": "releases",
    "target": "tag",
    "enforcement": "active",
    "bypass_actors": [],
    "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
    "rules": [{"type": "deletion"}, {"type": "non_fast_forward"}, {"type": "update"}],
}

SETTINGS: dict[str, Any] = {
    # `just merge` makes a merge commit, which keeps the commits of a pull request together. An epic of the swarm is one
    # commit, and is rebased
    "allow_merge_commit": True,
    "allow_squash_merge": False,
    "allow_rebase_merge": True,
    "allow_auto_merge": True,
    "allow_update_branch": True,
    "delete_branch_on_merge": True,
    "security_and_analysis": {
        "secret_scanning": {"status": "enabled"},
        "secret_scanning_push_protection": {"status": "enabled"},
    },
}


@dataclass(frozen=True)
class Switch:
    """A setting with an address of its own."""

    name: str
    path: str
    want: dict[str, Any]
    method: str = "PUT"
    sends: bool = True  # else the request alone turns it on


SWITCHES = [
    Switch("Dependabot's alerts", "vulnerability-alerts", {}, sends=False),
    Switch("Dependabot's updates", "automated-security-fixes", {"enabled": True, "paused": False}, sends=False),
    Switch("private reports of vulnerabilities", "private-vulnerability-reporting", {"enabled": True}, sends=False),
    Switch("releases that nobody can change", "immutable-releases", {"enabled": True}, sends=False),
    Switch("code scanning", "code-scanning/default-setup", {"state": "configured"}, method="PATCH"),
    Switch(
        "actions only by commit",
        "actions/permissions",
        {"enabled": True, "allowed_actions": "all", "sha_pinning_required": True},
    ),
    Switch(
        "workflows that may only read",
        "actions/permissions/workflow",
        {"default_workflow_permissions": "read", "can_approve_pull_request_reviews": False},
    ),
    Switch(
        "approval before a stranger's pull request runs",
        "actions/permissions/fork-pr-contributor-approval",
        {"approval_policy": "all_external_contributors"},
    ),
]

ORIGIN = re.compile(r"(?:https://(?:[^@/]+@)?|ssh://git@|git@)github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?")

# runs a command with this input and returns what it prints, and raises when it fails
Call = Callable[[list[str], str | None], str]


def call(command: list[str], given: str | None) -> str:
    return subprocess.run(command, check=True, input=given, capture_output=True, text=True).stdout


def holds(have: object, want: object) -> bool:
    """Whether everything wanted is there. GitHub adds fields of its own, but an item more in a list is a difference."""
    if isinstance(want, dict):
        if not isinstance(have, dict):
            return False
        fields = cast(dict[str, object], have)
        return all(key in fields and holds(fields[key], value) for key, value in cast(dict[str, object], want).items())
    if isinstance(want, list):
        if not isinstance(have, list):
            return False
        items, wanted = cast(list[object], have), cast(list[object], want)
        return len(items) == len(wanted) and all(any(holds(item, one) for item in items) for one in wanted)
    return have == want


def repository(call: Call) -> str:
    """The one of `origin`, asked for by name: the checkout may have other remotes, and gh would guess."""
    origin = call(["git", "remote", "get-url", "origin"], None).strip()
    found = ORIGIN.fullmatch(origin)
    if not found:
        raise ValueError(f"origin is not a repository on GitHub: {origin}")
    return found[1]


def setup(call: Call, say: Callable[[str], None]) -> None:
    name = repository(call)
    # the settings first: the ruleset may only name a way to merge that they allow
    setup_settings(call, say, name)
    for switch in SWITCHES:
        setup_switch(call, say, name, switch)
    for ruleset in (MAIN, TAGS):
        setup_ruleset(call, say, name, ruleset)


def setup_settings(call: Call, say: Callable[[str], None], name: str) -> None:
    path = f"repos/{name}"
    if holds(json.loads(call(["gh", "api", path], None)), SETTINGS):
        say(f"the settings of {name} are right")
        return
    call(["gh", "api", "-X", "PATCH", path, "--input", "-"], json.dumps(SETTINGS))
    say(f"changed the settings of {name}")


def setup_switch(call: Call, say: Callable[[str], None], name: str, switch: Switch) -> None:
    path = f"repos/{name}/{switch.path}"
    try:
        have = json.loads(call(["gh", "api", path], None) or "{}")
    except subprocess.CalledProcessError:  # how GitHub says that some of them are off
        have = None
    if have is not None and holds(have, switch.want):
        say(f"{switch.name}: on")
        return
    change = ["gh", "api", "-X", switch.method, path]
    if switch.sends:
        call([*change, "--input", "-"], json.dumps(switch.want))
    else:
        call(change, None)
    say(f"{switch.name}: turned on")


def setup_ruleset(call: Call, say: Callable[[str], None], name: str, ruleset: dict[str, Any]) -> None:
    path = f"repos/{name}/rulesets"
    title = ruleset["name"]
    rulesets = json.loads(call(["gh", "api", path], None))
    found = next((f"{path}/{one['id']}" for one in rulesets if one["name"] == title), None)
    if found is None:
        call(["gh", "api", "-X", "POST", path, "--input", "-"], json.dumps(ruleset))
        say(f"created the ruleset {title}")
    elif holds(json.loads(call(["gh", "api", found], None)), ruleset):
        say(f"the ruleset {title} is right")
    else:
        call(["gh", "api", "-X", "PUT", found, "--input", "-"], json.dumps(ruleset))
        say(f"changed the ruleset {title}")


def main() -> int:
    try:
        setup(call, print)
    except subprocess.CalledProcessError as failed:
        print(failed, failed.stdout or "", failed.stderr or "", sep="\n", file=sys.stderr)
        return 1
    except ValueError as refused:
        print(refused, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
