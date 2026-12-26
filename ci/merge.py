"""Brings the pushed branch into main: `just merge`.

It opens the pull request, tells GitHub to merge it once both gates have passed, and waits, also for the full run on
main afterwards. It changes nothing in the checkout: what is needed next is said, and shown by the exit code.
"""

import json
import re
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from ci.setup import REQUIRED_CHECKS, Call, call, repository

MERGED = 0
CONFLICT = 3  # main has changed the same lines: rebase
FAILED = 4  # a gate failed on the pull request
BROKEN_MAIN = 5  # merged, but the full run on main failed

PAUSE = 30.0  # seconds between two looks
LOOKS = 360  # three hours, longer than all jobs may take
PATIENCE = 10  # looks in a row that may fail, for example without a connection

PASSED = {"SUCCESS", "NEUTRAL", "SKIPPED"}  # GitHub merges with these
FIELDS = "state,mergeable,headRefOid,url,mergeCommit,statusCheckRollup,autoMergeRequest"
AUTHORS = re.compile(r"^Co-Authored-By: .*\n?", re.MULTILINE)
GENERATED = "🤖 Generated with [Claude Code](https://claude.com/claude-code)"


class Refused(Exception):
    """Nothing can be merged as it is, or somebody else has changed the pull request."""


def merge(call: Call, say: Callable[[str], None], sleep: Callable[[float], None]) -> int:
    branch = call(["git", "branch", "--show-current"], None).strip()
    if branch in ("", "main"):
        raise Refused("Start this on the branch that should be merged, not on main or a single commit.")
    if call(["git", "status", "--porcelain"], None).strip():
        raise Refused("There are changes that aren't in a commit. Only what is pushed gets merged.")
    head = call(["git", "rev-parse", "HEAD"], None).strip()
    look = _Looking(call, sleep, repository(call))
    number = _pull_request(look, branch, head)
    merged = _wait_for_the_merge(look, say, number, branch, head)
    if isinstance(merged, int):
        return merged
    return _wait_for_main(look, say, merged)


class _Looking:
    """Asks GitHub about this repository, again and again."""

    def __init__(self, call: Call, sleep: Callable[[float], None], name: str) -> None:
        self.call, self._sleep, self._name = call, sleep, name

    def gh(self, *arguments: str, given: str | None = None) -> str:
        return self.call(["gh", *arguments, "--repo", self._name], given)

    def command(self, *arguments: str) -> str:
        """The same for somebody to run."""
        return " ".join(["gh", *arguments, "--repo", self._name])

    def pushed(self, branch: str) -> str:
        """The commit GitHub has for the branch, or nothing."""
        return self.call(["git", "ls-remote", "origin", f"refs/heads/{branch}"], None).split("\t")[0]

    def until[T](self, ask: Callable[[], Any], decide: Callable[[Any], T | None]) -> T:
        failures = 0
        for _ in range(LOOKS):
            try:
                decided = decide(ask())
            except subprocess.CalledProcessError:
                failures += 1
                if failures > PATIENCE:
                    raise
            else:
                failures = 0
                if decided is not None:
                    return decided
            self._sleep(PAUSE)
        raise Refused("GitHub has taken too long. Start this again to go on waiting.")


def _pull_request(look: _Looking, branch: str, head: str) -> str:
    """The number of the open one, of the one that has brought exactly this commit into main, or of a new one."""
    ask = ["pr", "list", "--head", branch, "--base", "main", "--state", "all"]
    found = json.loads(look.gh(*ask, "--json", "number,state,headRefOid,isCrossRepository"))
    found = [one for one in found if not one["isCrossRepository"]]  # a stranger's branch can have the same name
    for one in found:
        if one["state"] == "MERGED" and one["headRefOid"] == head:
            return str(one["number"])
    if look.pushed(branch) != head:
        raise Refused(f"GitHub has another state of {branch}. Check it and push it first, with /audit.")
    for one in found:
        if one["state"] == "OPEN":
            return str(one["number"])
    title, _, body = look.call(["git", "log", "-1", "--format=%B"], None).partition("\n")
    text = AUTHORS.sub("", body).strip()
    if "Co-Authored-By: Claude" in body:
        text = f"{text}\n\n{GENERATED}".strip()
    create = ["pr", "create", "--base", "main", "--head", branch, "--title", title, "--body-file", "-"]
    return look.gh(*create, given=f"{text}\n").strip().rpartition("/")[2]


def _wait_for_the_merge(look: _Looking, say: Callable[[str], None], number: str, branch: str, head: str) -> str | int:
    """The commit on main, or why there is none. Then GitHub doesn't merge by itself any more: a later push hasn't been
    checked here yet."""
    waiting = _Waiting(look, say, number, branch, head)
    try:
        ended = look.until(lambda: json.loads(look.gh("pr", "view", number, "--json", FIELDS)), waiting.decide)
    except Refused:
        waiting.give_up()
        raise
    if isinstance(ended, int):
        waiting.give_up()
    return ended


@dataclass
class _Waiting:
    look: _Looking
    say: Callable[[str], None]
    number: str
    branch: str
    head: str
    asked: bool = False  # whether GitHub was told to merge
    without: int = 0  # looks in a row at which it no longer wanted to

    def decide(self, now: dict[str, Any]) -> str | int | None:
        url = now["url"]
        if now["headRefOid"] != self.head:
            if self.look.pushed(self.branch) == self.head:
                return None  # right after a push, a pull request still shows the commit before
            raise Refused(f"Somebody has pushed something else to {url}. Ask the owner.")
        if now["state"] == "MERGED":
            self.say(f"Merged: {url}")
            return str(now["mergeCommit"]["oid"])
        if now["state"] == "CLOSED":
            raise Refused(f"Somebody has closed {url}. Ask the owner.")
        if now["mergeable"] == "CONFLICTING":
            self.say(f"{url} is in conflict with main. Run /audit, which rebases and pushes. Then start this again.")
            return CONFLICT
        failed = _failed(now["statusCheckRollup"])
        if failed:
            self.say(f"Not merged: {url}")
            for name, conclusion, job in failed:
                show = self.look.command("run", "view", "--log-failed", "--job", job)
                self.say(f"{name} ended with {conclusion}. Its log: {show}")
            return FAILED
        if self.asked:
            self.without = 0 if now["autoMergeRequest"] else self.without + 1
            if self.without >= 3:  # it's also gone for a moment while GitHub merges
                raise Refused(f"Somebody has told GitHub not to merge {url}. Ask the owner.")
        elif now["mergeable"] == "MERGEABLE":
            self.look.gh("pr", "merge", self.number, "--auto", "--merge", "--match-head-commit", self.head)
            self.say(f"{url} gets merged as soon as {' and '.join(REQUIRED_CHECKS)} have passed.")
            self.asked = True
        return None

    def give_up(self) -> None:
        with suppress(subprocess.CalledProcessError):  # it may not have been on, or the pull request is closed
            self.look.gh("pr", "merge", self.number, "--disable-auto")


def _failed(checks: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    """The required gates whose newest run failed, once none is running: name, conclusion and job.

    So all failures are known at once, and GitHub only shows logs when everything has ended.
    """
    newest: dict[str, dict[str, Any]] = {}
    for one in checks:
        if one.get("workflowName") == "ci" and one["name"] in REQUIRED_CHECKS:
            before = newest.get(one["name"])
            if before is None or one["startedAt"] >= before["startedAt"]:
                newest[one["name"]] = one
    if any(one["status"] != "COMPLETED" for one in newest.values()):
        return []
    return [
        (name, one["conclusion"].lower(), one["detailsUrl"].rpartition("/")[2])
        for name, one in sorted(newest.items())
        if one["conclusion"] not in PASSED
    ]


def _wait_for_main(look: _Looking, say: Callable[[str], None], commit: str) -> int:
    say("Now everything runs in full on main.")

    def decide(runs: list[dict[str, Any]]) -> int | None:
        if not runs or runs[0]["status"] != "completed":
            return None  # it takes a moment until the run is there
        if runs[0]["conclusion"] == "success":
            say("Everything has passed on main.")
            return MERGED
        say(
            f"The full run on main ended with {runs[0]['conclusion']}: {runs[0]['url']}. Fix it first, on a new branch."
        )
        return BROKEN_MAIN

    find = ["run", "list", "--workflow", "ci.yml", "--event", "push", "--commit", commit]
    return look.until(lambda: json.loads(look.gh(*find, "--json", "status,conclusion,url")), decide)


def main() -> int:
    try:
        return merge(call, lambda line: print(line, flush=True), time.sleep)
    except subprocess.CalledProcessError as failed:
        print(failed, failed.stdout or "", failed.stderr or "", sep="\n", file=sys.stderr)
    except (Refused, ValueError) as refused:
        print(refused, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
