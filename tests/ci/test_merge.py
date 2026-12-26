"""What `just merge` does with a pushed branch, with a stand-in for git and gh."""

import json
import subprocess
from typing import Any

import pytest

from ci.merge import BROKEN_MAIN, CONFLICT, FAILED, MERGED, Refused, main, merge

HEAD = "a" * 40
MERGE = "b" * 40
URL = "https://github.com/swarm-cafe/swarm.cafe/pull/7"
MESSAGE = "ci: a title\n\nWhat it does.\n\nCo-Authored-By: Claude Opus <noreply@anthropic.com>\n"


def gate(
    name: str, conclusion: str = "", started: str = "2026-01-05T10:00:00Z", workflow: str = "ci"
) -> dict[str, str]:
    status = "COMPLETED" if conclusion else "IN_PROGRESS"
    return {
        "name": name,
        "workflowName": workflow,
        "status": status,
        "conclusion": conclusion,
        "startedAt": started,
        "detailsUrl": f"https://github.com/swarm-cafe/swarm.cafe/actions/runs/1/job/{name}-job",
    }


def seen(*gates: dict[str, str], **fields: Any) -> dict[str, Any]:
    """A pull request as GitHub shows it at one moment."""
    usual = {
        "state": "OPEN",
        "mergeable": "MERGEABLE",
        "headRefOid": HEAD,
        "url": URL,
        "mergeCommit": None,
        "autoMergeRequest": {"mergeMethod": "MERGE"},
    }
    return {**usual, "statusCheckRollup": list(gates), **fields}


DONE = seen(state="MERGED", mergeCommit={"oid": MERGE})
OURS = {"number": 7, "state": "OPEN", "headRefOid": HEAD, "isCrossRepository": False}
GREEN = {"status": "completed", "conclusion": "success", "url": "https://example.org/main"}


class GitHub:
    """Stands in for git and gh. Each look at the pull request or at main's run shows the next moment."""

    def __init__(self, *moments: Any, main: list[Any] | None = None, open: bool = False) -> None:
        self.moments = list(moments)
        self.main = [[GREEN]] if main is None else main
        self.found: list[dict[str, Any]] = [OURS] if open else []
        self.branch, self.changed, self.pushed = "feature/look", "", HEAD
        self.created: list[tuple[list[str], str]] = []
        self.merges: list[list[str]] = []
        self.slept = 0
        self.refusals = 0
        self.stopped = 0

    def __call__(self, command: list[str], given: str | None) -> str:
        match command:
            case ["git", "remote", "get-url", "origin"]:
                return "https://github.com/swarm-cafe/swarm.cafe.git\n"
            case ["git", "branch", "--show-current"]:
                return f"{self.branch}\n"
            case ["git", "status", "--porcelain"]:
                return self.changed
            case ["git", "rev-parse", "HEAD"]:
                return f"{HEAD}\n"
            case ["git", "ls-remote", "origin", ref]:
                assert ref == f"refs/heads/{self.branch}"
                return f"{self.pushed}\t{ref}\n" if self.pushed else ""
            case ["git", "log", "-1", "--format=%B"]:
                return MESSAGE
        assert command[command.index("--repo") + 1] == "swarm-cafe/swarm.cafe"  # never the other remote
        match command[:3]:
            case ["gh", "pr", "list"]:
                assert command[command.index("--base") + 1] == "main"  # no other branch is protected
                return json.dumps(self.found)
            case ["gh", "pr", "create"]:
                assert given is not None
                self.created.append((command, given))
                return f"{URL}\n"
            case ["gh", "pr", "merge"] if "--disable-auto" in command:
                self.stopped += 1
                return ""
            case ["gh", "pr", "merge"]:
                if self.refusals:
                    self.refusals -= 1
                    raise subprocess.CalledProcessError(1, command)
                self.merges.append(command)
                return ""
            case ["gh", "pr", "view"]:
                return json.dumps(self.next(self.moments))
            case ["gh", "run", "list"]:
                assert command[command.index("--commit") + 1] == MERGE
                return json.dumps(self.next(self.main))
            case _:
                raise AssertionError(command)

    def next(self, moments: list[Any]) -> Any:
        """The last moment stays."""
        moment = moments.pop(0) if len(moments) > 1 else moments[0]
        if isinstance(moment, Exception):
            raise moment
        return moment

    def sleep(self, seconds: float) -> None:
        assert seconds >= 10  # GitHub limits how often it can be asked
        self.slept += 1


def run(github: GitHub) -> tuple[int, list[str]]:
    said: list[str] = []
    return merge(github, said.append, github.sleep), said


def test_it_opens_the_pull_request_and_merges_when_the_gates_have_passed():
    waiting = seen(gate("check"), gate("verify"))
    github = GitHub(
        waiting, waiting, DONE, main=[[], [{"status": "in_progress", "conclusion": "", "url": ""}], [GREEN]]
    )
    code, said = run(github)
    assert code == MERGED == 0
    ((command, body),) = github.created
    assert command[command.index("--title") + 1] == "ci: a title"
    assert command[command.index("--base") + 1] == "main"
    assert command[command.index("--head") + 1] == "feature/look"
    assert body.startswith("What it does.") and "Co-Authored-By" not in body and "Claude Code" in body
    (merging,) = github.merges  # once is enough: GitHub waits for the gates by itself
    assert {"--auto", "--merge"} <= set(merging)
    assert merging[merging.index("--match-head-commit") + 1] == HEAD
    assert URL in said[0]
    assert not github.stopped


def test_an_open_pull_request_is_used_again():
    github = GitHub(seen(), DONE, open=True)
    assert run(github)[0] == MERGED
    assert not github.created


def test_a_branch_that_is_merged_already_only_waits_for_main():
    github = GitHub(DONE)
    github.found = [{**OURS, "state": "MERGED"}]
    github.pushed = ""  # GitHub deletes a merged branch
    assert run(github)[0] == MERGED
    assert not github.created and not github.merges


def test_an_older_pull_request_of_a_branch_with_the_same_name_is_left_alone():
    github = GitHub(seen(), DONE)
    github.found = [{**OURS, "number": 3, "state": "MERGED", "headRefOid": "c" * 40}]
    assert run(github)[0] == MERGED
    assert github.created


def test_a_conflict_with_main_asks_for_a_rebase():
    github = GitHub(seen(mergeable="UNKNOWN"), seen(mergeable="CONFLICTING"))
    code, said = run(github)
    assert code == CONFLICT
    assert not github.merges  # GitHub would refuse it
    assert github.stopped
    assert "/audit" in said[-1]


def test_main_can_bring_a_conflict_while_the_gates_run():
    assert run(GitHub(seen(gate("check")), seen(gate("check"), mergeable="CONFLICTING")))[0] == CONFLICT


@pytest.mark.parametrize("conclusion", ["FAILURE", "TIMED_OUT", "CANCELLED"])
def test_a_failed_gate_ends_it_with_its_name_and_address(conclusion: str):
    github = GitHub(seen(gate("check", "SUCCESS"), gate("verify", conclusion)))
    code, said = run(github)
    assert code == FAILED
    show = "gh run view --log-failed --job verify-job --repo swarm-cafe/swarm.cafe"
    assert said[1:] == [f"verify ended with {conclusion.lower()}. Its log: {show}"]
    assert github.stopped  # or the next push would merge without another look


def test_a_failure_is_told_when_the_other_gate_has_ended_too():
    early = seen(gate("check", "FAILURE"), gate("verify"))
    code, said = run(GitHub(early, early, seen(gate("check", "FAILURE"), gate("verify", "FAILURE"))))
    assert code == FAILED
    assert [line.split()[0] for line in said[-2:]] == ["check", "verify"]


def test_only_the_newest_run_of_a_gate_counts():
    old, new = gate("verify", "FAILURE"), gate("verify", "SUCCESS", started="2026-01-05T11:00:00Z")
    assert run(GitHub(seen(old, new), DONE))[0] == MERGED
    assert run(GitHub(seen(new, old), DONE))[0] == MERGED


def test_other_checks_dont_count():
    assert run(GitHub(seen(gate("verify", "FAILURE", workflow="other"), gate("CodeQL", "FAILURE")), DONE))[0] == MERGED


def test_a_failure_on_main_after_the_merge_is_told():
    red = {"status": "completed", "conclusion": "failure", "url": "https://example.org/main"}
    code, said = run(GitHub(DONE, main=[[red]]))
    assert code == BROKEN_MAIN
    assert "https://example.org/main" in said[-1]


def test_each_end_has_a_code_of_its_own():
    assert len({MERGED, CONFLICT, FAILED, BROKEN_MAIN, 1, 2}) == 6  # 1 is a refusal, and 2 a wrong call


def test_a_short_failure_of_the_network_is_waited_out_and_a_long_one_isnt():
    broken = subprocess.CalledProcessError(1, ["gh"], stderr="no connection")
    assert run(GitHub(broken, seen(), broken, DONE))[0] == MERGED
    with pytest.raises(subprocess.CalledProcessError):
        run(GitHub(broken))


def test_it_asks_for_the_merge_again_when_github_didnt_take_it():
    github = GitHub(seen(), seen(), seen(), DONE)
    github.refusals = 2
    assert run(github)[0] == MERGED
    assert len(github.merges) == 1


@pytest.mark.parametrize(
    ("field", "value", "why"),
    [
        ("branch", "main", "main"),
        ("branch", "", "branch"),
        ("changed", " M a.py\n", "commit"),
        ("pushed", "c" * 40, "push"),
    ],
)
def test_it_refuses_what_isnt_a_finished_and_pushed_branch(field: str, value: str, why: str):
    github = GitHub(DONE)
    setattr(github, field, value)
    with pytest.raises(Refused, match=why):
        run(github)
    assert not github.created and not github.merges


def test_it_stops_when_somebody_closes_the_pull_request():
    github = GitHub(seen(), seen(state="CLOSED"))
    with pytest.raises(Refused, match="closed"):
        run(github)
    assert github.stopped


def test_it_stops_when_somebody_pushes():
    github = GitHub(seen(), seen(headRefOid="c" * 40))
    found = github.next

    def pushing(moments: list[Any]) -> Any:
        moment = found(moments)
        if moments is github.moments and moment["headRefOid"] != HEAD:
            github.pushed = "c" * 40
        return moment

    github.next = pushing
    with pytest.raises(Refused, match="pushed"):
        run(github)
    assert github.stopped


def test_a_pull_request_may_show_the_commit_before_for_a_moment_after_a_push():
    assert run(GitHub(seen(headRefOid="c" * 40), seen(), DONE, open=True))[0] == MERGED


def test_it_stops_when_somebody_tells_github_not_to_merge():
    off = seen(autoMergeRequest=None)
    with pytest.raises(Refused, match="not to merge"):
        run(GitHub(off))
    assert run(GitHub(off, off, DONE))[0] == MERGED  # it's also gone just before the merge shows


def test_a_strangers_branch_with_the_same_name_is_left_alone():
    github = GitHub(seen(), DONE)
    github.found = [{**OURS, "number": 9, "isCrossRepository": True}]
    assert run(github)[0] == MERGED
    assert github.created


def test_a_refusal_ends_with_1_and_says_why(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    github = GitHub(DONE)
    github.branch = "main"
    monkeypatch.setattr("ci.merge.call", github)
    assert main() == 1
    assert "not on main" in capsys.readouterr().err


def test_it_doesnt_wait_forever():
    github = GitHub(seen(gate("check")))
    with pytest.raises(Refused, match="again"):
        run(github)
    assert github.slept > 100
    assert github.stopped
