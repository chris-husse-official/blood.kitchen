"""Protects main on GitHub: `just ci-setup`. It creates what is missing, corrects what differs, and can be repeated."""

import json
import re
import subprocess
import sys
from collections.abc import Callable
from typing import Any, cast

REQUIRED_CHECKS = ("check", "verify")  # the jobs of .github/workflows/ci.yml
GITHUB_ACTIONS = 15368  # the id of its app: only a result that it reports counts

RULESET: dict[str, Any] = {
    "name": "main",
    "target": "branch",
    "enforcement": "active",
    "bypass_actors": [],
    "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
    "rules": [
        {"type": "deletion"},
        {"type": "non_fast_forward"},
        {"type": "required_linear_history"},
        {
            "type": "pull_request",
            "parameters": {
                "required_approving_review_count": 0,
                "dismiss_stale_reviews_on_push": False,
                "require_code_owner_review": False,
                "require_last_push_approval": False,
                "required_review_thread_resolution": False,
            },
        },
        {
            "type": "required_status_checks",
            "parameters": {
                "strict_required_status_checks_policy": False,  # the queue tests on the latest main anyway
                "do_not_enforce_on_create": False,
                "required_status_checks": [
                    {"context": name, "integration_id": GITHUB_ACTIONS} for name in REQUIRED_CHECKS
                ],
            },
        },
        {
            "type": "merge_queue",
            "parameters": {
                "merge_method": "REBASE",
                "grouping_strategy": "ALLGREEN",
                "max_entries_to_build": 1,
                "max_entries_to_merge": 1,
                "min_entries_to_merge": 1,
                "min_entries_to_merge_wait_minutes": 0,
                "check_response_timeout_minutes": 90,  # more than the longest job may take
            },
        },
    ],
}

SETTINGS: dict[str, Any] = {
    "allow_merge_commit": False,
    "allow_rebase_merge": True,
    "delete_branch_on_merge": True,
    "security_and_analysis": {
        "secret_scanning": {"status": "enabled"},
        "secret_scanning_push_protection": {"status": "enabled"},
    },
}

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
    # the settings first, because the queue can only rebase where rebase merges are allowed
    setup_settings(call, say, name)
    setup_ruleset(call, say, name)


def setup_settings(call: Call, say: Callable[[str], None], name: str) -> None:
    path = f"repos/{name}"
    if holds(json.loads(call(["gh", "api", path], None)), SETTINGS):
        say(f"the settings of {name} are right")
        return
    call(["gh", "api", "-X", "PATCH", path, "--input", "-"], json.dumps(SETTINGS))
    say(f"changed the settings of {name}")


def setup_ruleset(call: Call, say: Callable[[str], None], name: str) -> None:
    path = f"repos/{name}/rulesets"
    title = RULESET["name"]
    rulesets = json.loads(call(["gh", "api", path], None))
    found = next((f"{path}/{one['id']}" for one in rulesets if one["name"] == title), None)
    if found is None:
        call(["gh", "api", "-X", "POST", path, "--input", "-"], json.dumps(RULESET))
        say(f"created the ruleset {title}")
    elif holds(json.loads(call(["gh", "api", found], None)), RULESET):
        say(f"the ruleset {title} is right")
    else:
        call(["gh", "api", "-X", "PUT", found, "--input", "-"], json.dumps(RULESET))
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
