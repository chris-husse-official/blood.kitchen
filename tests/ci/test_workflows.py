"""What the workflows promise, read from their files: GitHub is never asked."""

import re
import subprocess
from pathlib import Path
from typing import Any

import yaml

from checks import stamp
from ci.setup import REQUIRED_CHECKS

GATES = {"check": (10, 20), "verify": (30, 60)}  # the minutes on a pull request, and for everything in full
FULL = {gate: f"just {gate} --full" for gate in GATES}
FOLDER = stamp.ROOT / ".github"


def workflow(name: str) -> dict[Any, Any]:
    content = yaml.safe_load((FOLDER / "workflows" / f"{name}.yml").read_text())
    content["on"] = content.pop(True)  # YAML reads the key `on` as true
    return content


def steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    return job["steps"]


def step(job: dict[str, Any], **wanted: Any) -> dict[str, Any]:
    """The only step with these values."""
    (found,) = [one for one in steps(job) if wanted.items() <= one.items()]
    return found


def checkout_of(job: dict[str, Any]) -> dict[str, Any]:
    (found,) = [one for one in steps(job) if one.get("uses", "").startswith("actions/checkout@")]
    return found


def test_ci_runs_for_pull_requests_and_main():
    assert workflow("ci")["on"] == {
        "pull_request": {"branches": ["main"]},
        "push": {"branches": ["main"]},
    }


def test_only_a_newer_push_to_a_pull_request_cancels_a_run():
    """GitHub also drops a waiting run when another joins its group, so all other runs have a group of their own."""
    assert workflow("ci")["concurrency"] == {
        "group": "ci-${{ github.event_name == 'pull_request' && github.ref || github.run_id }}",
        "cancel-in-progress": "${{ github.event_name == 'pull_request' }}",
    }


def test_the_jobs_are_the_two_gates_with_their_limits():
    jobs = workflow("ci")["jobs"]
    assert set(jobs) == set(GATES)
    for gate, (short, full) in GATES.items():
        job = jobs[gate]
        assert job["name"] == gate  # the protection of main requires it by this name
        assert job["runs-on"] == "ubuntu-24.04"
        assert "if" not in job and "needs" not in job  # a skipped job would count as passed
        # only a pull request may rely on dvc.lock: on main everything runs
        run = step(job, run=f"just {gate} ${{{{ github.event_name == 'pull_request' && '--recorded' || '--full' }}}}")
        assert run["timeout-minutes"] == f"${{{{ github.event_name == 'pull_request' && {short} || {full} }}}}"
        assert short < full < job["timeout-minutes"]
        assert "if" not in run and "continue-on-error" not in run


def test_the_commit_that_was_pushed_is_tested_not_githubs_own_merge():
    for job in workflow("ci")["jobs"].values():
        checkout = checkout_of(job)
        assert checkout["with"] == {
            "ref": "${{ github.event.pull_request.head.sha || github.sha }}",
            "fetch-depth": 0,
            "persist-credentials": False,
            "lfs": True,  # the pictures of the website
        }


def test_only_the_setup_keeps_something_between_runs():
    for name in ("ci", "release"):
        for job in workflow(name)["jobs"].values():
            assert not any("actions/cache" in one.get("uses", "") for one in steps(job))


def test_the_setup_pins_what_draws_the_pictures():
    setup = yaml.safe_load((FOLDER / "actions/setup/action.yml").read_text())["runs"]
    used = {name: one for one in steps(setup) for name, _, _ in [one["uses"].partition("@")]}
    node = used["actions/setup-node"]["with"]
    assert node["node-version-file"] == ".node-version"
    assert (stamp.ROOT / node["cache-dependency-path"]).exists()
    cache = used["nix-community/cache-nix-action"]["with"]
    read = ["website/nixpkgs.json", "website/browser.py"]  # the version, and the list of the packages
    assert f"hashFiles({', '.join(f"'{file}'" for file in read)})" in cache["primary-key"]
    assert all((stamp.ROOT / file).exists() for file in read)
    names = list(used)
    assert names.index("cachix/install-nix-action") < names.index("nix-community/cache-nix-action")
    for name in ("actions/setup-node", "cachix/install-nix-action", "nix-community/cache-nix-action"):
        assert re.fullmatch(r"[0-9a-f]{40}", used[name]["uses"].partition("@")[2])


def test_installing_nix_leaves_temporary_files_outside_the_home_folder():
    """Else the containers of the tests get mounts below it, and an empty home folder to hold them."""
    setup = yaml.safe_load((FOLDER / "actions/setup/action.yml").read_text())["runs"]
    (nix,) = [one for one in steps(setup) if one["uses"].startswith("cachix/install-nix-action@")]
    assert nix["env"] == {"TMPDIR": "/tmp"}


def test_the_gates_own_limit_never_ends_a_full_check_early():
    for name in ("ci", "release"):
        (ran,) = [one for one in steps(workflow(name)["jobs"]["check"]) if one.get("run", "").startswith("just check")]
        assert ran["env"] == {"CHECK_MINUTES": GATES["check"][1]}


def test_verify_checks_the_design_except_on_main():
    job = workflow("ci")["jobs"]["verify"]
    assert step(job, run="just design-integrity-check")["if"] == "github.event_name != 'push'"


def passes(one: dict[str, Any], folder: Path) -> bool:
    """Runs a step's command in the folder, with the shell GitHub gives it."""
    shell = {None: ["bash", "-e"], "bash": ["bash", "--noprofile", "--norc", "-eo", "pipefail"]}[one.get("shell")]
    return subprocess.run([*shell, "-c", one["run"]], cwd=folder, capture_output=True).returncode == 0


def test_a_gate_that_changes_a_file_fails(tmp_path: Path):
    clean, recorded, changed, broken = (tmp_path / name for name in ("clean", "recorded", "changed", "broken"))
    for folder in (clean, recorded, changed):
        subprocess.run(["git", "init", "--quiet", folder], check=True)
    (recorded / "dvc.lock").touch()
    (changed / "new.txt").touch()
    broken.mkdir()
    (broken / ".git").write_text("no repository")  # so that git status itself fails
    for job in workflow("ci")["jobs"].values():
        unchanged = step(job, name="The gate changed no file")
        assert unchanged["if"] == "success() || failure()"
        assert "git status --porcelain --untracked-files=all" in unchanged["run"]
        assert passes(unchanged, clean)
        assert passes(unchanged, recorded)  # on main it can be outdated after two merges
        assert not passes(unchanged, changed)
        assert not passes(unchanged, broken)


def test_no_workflow_reads_a_secret_or_may_write_by_itself():
    for file in FOLDER.rglob("*.yml"):
        assert "secrets" not in file.read_text(), file
    for file in (FOLDER / "workflows").glob("*.yml"):
        assert workflow(file.stem)["permissions"] == {"contents": "read"}
    for job in workflow("ci")["jobs"].values():
        assert "permissions" not in job


def test_every_action_is_pinned_to_a_commit():
    """GitHub refuses any other, since a tag can be moved to other code. The version stands beside it for Dependabot."""
    used = [
        line.split("uses:")[1].strip()
        for file in FOLDER.rglob("*.yml")
        for line in file.read_text().splitlines()
        if "uses:" in line and "uses: ./" not in line
    ]
    assert used
    for one in used:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+", one), one


def test_pull_requests_never_run_with_the_rights_of_main():
    for file in (FOLDER / "workflows").glob("*.yml"):
        assert not {"pull_request_target", "workflow_run"} & set(workflow(file.stem)["on"])


def test_a_release_is_started_by_hand_with_nothing_to_choose():
    release = workflow("release")
    assert release["on"] == {"workflow_dispatch": None}
    assert release["concurrency"] == {"group": "release", "cancel-in-progress": False}


def test_a_release_does_nothing_outside_main():
    jobs = workflow("release")["jobs"]
    assert set(jobs) == {"check", "verify", "release"}
    assert all(job["if"] == "github.ref == 'refs/heads/main'" for job in jobs.values())


def test_a_release_runs_both_gates_in_full_first():
    jobs = workflow("release")["jobs"]
    for gate, (_, full) in GATES.items():
        assert step(jobs[gate], run=FULL[gate])["timeout-minutes"] == full
    assert set(jobs["release"]["needs"]) == set(GATES)


def test_only_the_job_that_releases_may_write_and_it_takes_the_tested_commit():
    jobs = workflow("release")["jobs"]
    assert [name for name, job in jobs.items() if "permissions" in job] == ["release"]
    assert jobs["release"]["permissions"] == {"contents": "write"}
    for name, job in jobs.items():
        checkout = checkout_of(job)
        pictures = {"lfs": True} if name in GATES else {}
        assert (
            checkout["with"] == {"ref": "${{ github.sha }}", "fetch-depth": 0, "persist-credentials": False} | pictures
        )
    assert step(jobs["release"], run="uv run --no-project --python 3.14 python -m ci.release")


def test_the_protection_requires_exactly_the_jobs_of_ci():
    assert set(REQUIRED_CHECKS) == set(workflow("ci")["jobs"])
