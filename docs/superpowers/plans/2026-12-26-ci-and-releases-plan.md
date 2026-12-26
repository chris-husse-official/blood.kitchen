# CI, a protected main, and releases: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Nothing gets into `main` without passing `check` and `verify`, and an official release is one click.

**Architecture:** Two GitHub workflows share one setup action. What needs logic is a small Python package `ci/` beside
`checks/`: the version, the release, and the protection of `main`. Its functions take the command runner as an argument,
so the tests need neither GitHub nor a network. The gates' runner learns to use fewer cores where there are fewer.

**Tech Stack:** GitHub Actions, `gh`, Python 3.14 with the standard library, pytest, PyYAML (tests only).

**Spec:** `docs/superpowers/specs/2026-12-26-ci-and-releases-design.md`

## Global Constraints

- Limits: 5 minutes for the step `just check`, 30 for `just verify`, in CI and in the release.
- Runner `ubuntu-24.04`. The required jobs are named exactly `check` and `verify`.
- No job asks a model or reads a secret. Only the job that creates the release may write (`contents: write`), with GitHub's
  own `github.token`.
- Action versions: `actions/checkout@v7.0.1`, `actions/cache/restore@v6.1.0`, `actions/cache/save@v6.1.0`,
  `actions/upload-artifact@v7.0.2`, `actions/setup-java@v6.3.0`, `astral-sh/setup-uv@v10.4.2`,
  `extractions/setup-just@v4`, `dart-lang/setup-dart@v1.9.0`.
- Versions: `v2026.12.26`, then `v2026.12.26.2`, `.3`. The date is in UTC. `pyproject.toml` stays at `0.0.0`.
- `docs/design/**`, `docs/architecture/repository.md` and `tasks/step-6-github.md` don't change.
- `ci/` stays outside `src` and `checks/`: the comparisons and crashes read all of both, and would run again.
- Nothing in this plan changes GitHub: no push, no `just ci-setup`, no release. That is "Going live" in the spec, on the
  owner's word.
- Commit messages end with the attribution trailer the harness gives. Paths are staged by name.

## Review Focus

- **The checkout has a second remote** (`prototype`, another repository): `just ci-setup` must change the repository of
  `origin`, never the one `gh` would guess. Task 4.
- **Several merges in a row:** GitHub drops a waiting run when a newer one joins its concurrency group, even without
  `cancel-in-progress`. Runs on `main` and in the queue need groups of their own. Task 2.
- **The tenth release of a day:** `.10` comes after `.9`, so the numbers are compared as numbers. Task 3.
- **`main` moves while a release runs:** the tag goes to the commit that was tested. Task 3.
- **GitHub adds fields to a ruleset it returns:** a second `just ci-setup` must still say that nothing changed, but
  someone added to the bypass list must be noticed. Task 4.

---

### Task 1: The gates use only the cores there are

Complexity: medium

`run` plans for 12 cores, and a gate gets 3 on GitHub. Without a change it would start everything for 12 side by side,
with a Java process of up to 4 GB for each search. From now on it plans with the cores its process may use, and a part that
wants more than that runs alone. On a machine with 12 or more free cores nothing changes.

**Files:**
- Modify: `checks/run.py` (`run`, `main`)
- Test: `tests/checks/test_run.py`

**Interfaces:**
- Produces: `run(parts, *, cores: int = CORES, out=…, clock=…, pause=…) -> int`, and
  `available_cores() -> int` in `checks/run.py`. `CORES` stays 12.

- [x] **Step 1: Write the failing tests** in `tests/checks/test_run.py`

```python
def test_with_fewer_cores_all_parts_still_run_and_a_big_one_runs_alone():
    lock = threading.Lock()
    now: set[str] = set()
    together: list[set[str]] = []

    def works(name: str) -> Callable[[], int]:
        def work() -> int:
            with lock:
                now.add(name)
                together.append(set(now))
            time.sleep(0.05)
            with lock:
                now.remove(name)
            return 0

        return work

    wanted = {"big": 8, "bigger": 12, "small": 1, "smaller": 1}
    parts = {name: part(works(name), cores) for name, cores in wanted.items()}
    assert run.run(parts, cores=3, out=lambda _: None) == 0
    assert set.union(*together) == set(wanted)
    assert all(len(some) == 1 for some in together if some & {"big", "bigger"})
    assert {"small", "smaller"} in together


@pytest.mark.parametrize("may_use, planned", [(3, 3), (12, 12), (15, 12)])
def test_the_gates_plan_with_the_cores_they_may_use(monkeypatch: pytest.MonkeyPatch, may_use: int, planned: int):
    monkeypatch.setattr(run.os, "process_cpu_count", lambda: may_use)
    assert run.available_cores() == planned
```

- [x] **Step 2: Run them and see them fail**

Run: `uv run --frozen pytest tests/checks/test_run.py -k "fewer_cores or may_use" -v`
Expected: FAIL, `run()` has no argument `cores`, and `checks.run` has no `os`.

- [x] **Step 3: Implement**

- `available_cores()` returns `min(CORES, os.process_cpu_count() or 1)`. `process_cpu_count` respects the cores that
  `just omc gate run` leaves to the gate.
- In `run`, a part counts as `min(part.cores, cores)`, both when it starts and in the sum of those running. The error for a
  part that needs more than `CORES` stays as it is.
- `main` calls `run(parts, cores=available_cores())`.
- Update the comment at `CORES`: it is the most all parts together may use, and less where there are fewer.

- [x] **Step 4: Run all tests of the runner**

Run: `uv run --frozen pytest tests/checks/test_run.py -v`
Expected: PASS, also `test_never_more_cores_than_allowed` and `test_a_part_that_needs_too_many_cores_is_refused` unchanged.

- [x] **Step 5: Commit** `checks/run.py` and `tests/checks/test_run.py`: `checks: the gates use only the cores there are`

---

### Task 2: The CI workflow

Complexity: high

**Files:**
- Create: `.github/actions/setup/action.yml`, `.github/workflows/ci.yml`
- Create: `tests/ci/test_workflows.py`
- Modify: `pyproject.toml` and `uv.lock` (dev dependency `pyyaml==6.0.3`; after the rebase, `main`'s own 6.0.5),
  `tasks/step-2-one-task.md` (after the rebase, `tasks/step-3-whole-epic.md`)

**Interfaces:**
- Produces: the jobs `check` and `verify`, and in `tests/ci/test_workflows.py` the helpers
  `workflow(name: str) -> dict[Any, Any]`, `steps(job) -> list[dict[str, Any]]` and
  `step(job, **wanted) -> dict[str, Any]` (the only step with these values), which task 3 uses too.

- [x] **Step 1: Add PyYAML**

Run: `uv add --dev pyyaml==6.0.3`
Expected: `pyproject.toml` and `uv.lock` change, nothing else.

- [x] **Step 2: Write the failing tests** in `tests/ci/test_workflows.py`

YAML reads the key `on` as `True`, so `workflow` returns it under `"on"`.

```python
GATES = {"check": 5, "verify": 30}
FOLDER = Path(__file__).parents[2] / ".github"


def test_ci_runs_for_pull_requests_the_queue_and_main():
    assert workflow("ci")["on"] == {
        "pull_request": {"branches": ["main"]},
        "merge_group": {"types": ["checks_requested"], "branches": ["main"]},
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
    for gate, minutes in GATES.items():
        job = jobs[gate]
        assert job["name"] == gate  # the protection of main requires it by this name
        assert job["runs-on"] == "ubuntu-24.04"
        assert "if" not in job and "needs" not in job  # a skipped job would count as passed
        run = step(job, run=f"just {gate}")
        assert run["timeout-minutes"] == minutes < job["timeout-minutes"]
        assert "if" not in run and "continue-on-error" not in run


def test_the_commit_that_was_pushed_is_tested_not_githubs_own_merge():
    for job in workflow("ci")["jobs"].values():
        checkout = step(job, uses="actions/checkout@v7.0.1")
        assert checkout["with"] == {
            "ref": "${{ github.event.pull_request.head.sha || github.sha }}",
            "fetch-depth": 0,
            "persist-credentials": False,
        }


def test_records_are_restored_before_the_gate_and_saved_after_it_whatever_happened():
    for gate in GATES:
        job = workflow("ci")["jobs"][gate]
        restore = step(job, uses="actions/cache/restore@v6.1.0")
        save = step(job, uses="actions/cache/save@v6.1.0")
        ran = step(job, run=f"just {gate}")
        assert steps(job).index(restore) < steps(job).index(ran) < steps(job).index(save)
        assert save["if"] == "always()"
        tools = "${{ hashFiles('.github/actions/setup/action.yml', '.python-version') }}"
        prefix = f"stamps-{gate}-{tools}-"
        key = prefix + "${{ github.run_id }}-${{ github.run_attempt }}"
        assert restore["with"] == {"path": ".cache/checks/stamps", "key": key, "restore-keys": prefix}
        assert save["with"] == {"path": ".cache/checks/stamps", "key": key}


def test_verify_checks_the_design_except_on_main():
    job = workflow("ci")["jobs"]["verify"]
    assert step(job, run="just design-integrity-check")["if"] == "github.event_name != 'push'"


def test_a_gate_that_changes_a_file_fails():
    for job in workflow("ci")["jobs"].values():
        changed = step(job, name="The gate changed no file")
        assert changed["if"] == "success() || failure()"
        assert "git status --porcelain --untracked-files=all" in changed["run"]


def test_no_workflow_reads_a_secret_or_may_write_by_itself():
    for file in FOLDER.rglob("*.yml"):
        assert "secrets" not in file.read_text(), file
    for file in (FOLDER / "workflows").glob("*.yml"):
        assert workflow(file.stem)["permissions"] == {"contents": "read"}
    for job in workflow("ci")["jobs"].values():
        assert "permissions" not in job


def test_pull_requests_never_run_with_the_rights_of_main():
    for file in (FOLDER / "workflows").glob("*.yml"):
        assert not {"pull_request_target", "workflow_run"} & set(workflow(file.stem)["on"])
```

- [x] **Step 3: Run them and see them fail**

Run: `uv run --frozen pytest tests/ci/test_workflows.py -v`
Expected: FAIL, there is no `.github/workflows/ci.yml`.

- [x] **Step 4: Write the setup action and the workflow**

- Start from pull request #1: `git show origin/feature/ci:.github/actions/setup/action.yml` as it is, and
  `git show origin/feature/ci:.github/workflows/ci.yml` changed to what the tests ask for.
- Job limits: `check` 15 minutes, `verify` 45.
- Order of the steps: checkout, setup, restore, gate, save, integrity check (only `verify`), changed files, logs. The logs
  are uploaded as `<gate>-logs` from `.cache/omc/` with `if: always()`, as in pull request #1.
- The comment at the top says in two or three lines what runs when, and that the queue can use only the records saved on
  `main`, which is why the gates run there too.

- [x] **Step 5: Run them and see them pass**

Run: `uv run --frozen pytest tests/ci/test_workflows.py -v`
Expected: PASS.

- [x] **Step 6: Tell step 2 about its workflow.** In `tasks/step-2-one-task.md`, the item `just e2e-tests` ends with:
  "In CI, they only run on demand, in a workflow of their own that this step adds. Its model sign-in is a secret that
  `check` and `verify` can't read."

- [x] **Step 7: Commit** the files of this task: `ci: check and verify on every pull request, in the queue and on main`

---

### Task 3: The release

Complexity: medium

**Files:**
- Create: `ci/__init__.py`, `ci/release.py`, `.github/workflows/release.yml`
- Create: `tests/ci/test_release.py`
- Modify: `tests/ci/test_workflows.py`, `pyproject.toml` (`ci` in pyright's `include` and `strict`)

**Interfaces:**
- Consumes: `workflow`, `steps`, `step` from task 2.
- Produces, in `ci/release.py`:
  - `Call = Callable[[list[str]], str]`: runs a command and returns what it prints, and raises when it fails
  - `call(command: list[str]) -> str`, the real one, with `subprocess.run(check=True)`, its errors shown
  - `next_version(day: date, tags: Iterable[str]) -> str`
  - `release(day: date, call: Call) -> str`, the new version; raises `AlreadyReleased` with the tag in its message
  - `main() -> int`

- [x] **Step 1: Write the failing tests** in `tests/ci/test_release.py`

```python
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
```

- [x] **Step 2: Write the failing tests of the workflow** in `tests/ci/test_workflows.py`

```python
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
    for gate, minutes in GATES.items():
        assert step(jobs[gate], run=f"just {gate}")["timeout-minutes"] == minutes
        assert not any("actions/cache" in one.get("uses", "") for one in steps(jobs[gate]))
    assert set(jobs["release"]["needs"]) == set(GATES)


def test_only_the_job_that_releases_may_write_and_it_takes_the_tested_commit():
    jobs = workflow("release")["jobs"]
    assert [name for name, job in jobs.items() if "permissions" in job] == ["release"]
    assert jobs["release"]["permissions"] == {"contents": "write"}
    for job in jobs.values():
        checkout = step(job, uses="actions/checkout@v7.0.1")
        assert checkout["with"] == {"ref": "${{ github.sha }}", "fetch-depth": 0, "persist-credentials": False}
    assert step(jobs["release"], run="uv run --no-project --python 3.14 python -m ci.release")
```

- [x] **Step 3: Run them and see them fail**

Run: `uv run --frozen pytest tests/ci -v`
Expected: FAIL, there is no `ci.release` and no `release.yml`.

- [x] **Step 4: Implement `ci/release.py`**

- Standard library only, because the job runs it without the project's packages.
- A version is what matches `v\d{4}\.\d{2}\.\d{2}(\.\d+)?` completely. The bare date counts as 1, and the next is one more
  than the highest of the day.
- `main` uses `datetime.now(UTC).date()`, prints the version, and prints the message and returns 1 for `AlreadyReleased`.

- [x] **Step 5: Write `.github/workflows/release.yml`**

- The jobs `check` and `verify`: checkout, setup, the gate, and the logs, with the job limits of `ci.yml`.
- The job `release`: 10 minutes, checkout, `astral-sh/setup-uv@v10.4.2`, and the command from the test, with the
  environment `GH_TOKEN: ${{ github.token }}` on that step only.
- The comment at the top says how to start it and what it does.

- [x] **Step 6: Run them and see them pass**

Run: `uv run --frozen pytest tests/ci -v && uv run --frozen pyright ci tests/ci`
Expected: PASS, and no errors.

- [x] **Step 7: Commit** the files of this task: `ci: an official release from main, with the date as its version`

---

### Task 4: The protection of main

Complexity: medium

**Files:**
- Create: `ci/setup.py`, `tests/ci/test_setup.py`
- Modify: `justfile`, `tests/ci/test_workflows.py`

**Interfaces:**
- Consumes: the job names of `ci.yml` (task 2).
- Produces, in `ci/setup.py`: `REQUIRED_CHECKS = ("check", "verify")`, `RULESET: dict[str, Any]`,
  `SETTINGS: dict[str, Any]`, `holds(have: object, want: object) -> bool`,
  `setup(call: Call, say: Callable[[str], None]) -> None` with `Call = Callable[[list[str], str | None], str]` (command,
  input), `main() -> int`. The recipe `just ci-setup`.

- [x] **Step 1: Write the failing tests** in `tests/ci/test_setup.py`

`GitHub` stands in for `git` and `gh`: it answers `git remote get-url origin` with
`https://github.com/swarm-cafe/swarm.cafe.git`, keeps the settings and rulesets in dictionaries, applies `PATCH`, `POST` and
`PUT` from the input, notes every changing call in `changes`, and fails for any path that doesn't start with
`repos/swarm-cafe/swarm.cafe`. Like GitHub, it adds an `id` and fields of its own to what it returns.

```python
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
        "check_response_timeout_minutes": 60,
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


@pytest.mark.parametrize("origin", ["git@github.com:swarm-cafe/swarm.cafe.git", "https://github.com/swarm-cafe/swarm.cafe"])
def test_the_repository_is_origins_however_its_address_is_written(origin: str):
    setup(GitHub(origin=origin), lambda _: None)  # it fails for any other repository


def test_an_origin_elsewhere_is_refused():
    with pytest.raises(ValueError, match="gitlab.com"):
        setup(GitHub(origin="https://gitlab.com/a/b.git"), lambda _: None)
```

- [x] **Step 2: Write the failing test that ties both together** in `tests/ci/test_workflows.py`

```python
def test_the_protection_requires_exactly_the_jobs_of_ci():
    assert set(REQUIRED_CHECKS) == set(workflow("ci")["jobs"])
```

- [x] **Step 3: Run them and see them fail**

Run: `uv run --frozen pytest tests/ci -v`
Expected: FAIL, there is no `ci.setup`.

- [x] **Step 4: Implement `ci/setup.py`**

- The ruleset is named `main`. The parameters of `pull_request` that GitHub requires beside the count are all `False`:
  `dismiss_stale_reviews_on_push`, `require_code_owner_review`, `require_last_push_approval`,
  `required_review_thread_resolution`. `required_status_checks` has `do_not_enforce_on_create: False`.
- `holds` as in apuntalo's `src/tools/ci/ci.py`: every field of `want` is in `have`, lists have the same length and each
  item is held by one of the other, anything else is equal.
- The calls: `gh api repos/<repo>` and `gh api -X PATCH repos/<repo> --input -` for the settings; `gh api
  repos/<repo>/rulesets`, `gh api repos/<repo>/rulesets/<id>`, and `-X POST` or `-X PUT` with `--input -` for the ruleset.
- Settings first, then the ruleset, because the queue's rebase needs rebase merges to be allowed.
- `main` shows what `gh` said when a call fails, and returns 1.

- [x] **Step 5: Add the recipe** to `justfile`, after `verify`:

```just
# Protects main on GitHub: pull requests, both gates, the merge queue. Needs an administrator, and can be repeated.
ci-setup:
    @uv run --frozen python -m ci.setup
```

- [x] **Step 6: Run them and see them pass**

Run: `uv run --frozen pytest tests/ci -v && uv run --frozen pyright ci tests/ci && just --show ci-setup`
Expected: PASS, no errors, and the recipe is shown. Don't run the recipe.

- [x] **Step 7: Commit** the files of this task: `ci: just ci-setup protects main with the merge queue`

---

### Task 5: Pull requests rely on dvc.lock

Complexity: high

Added after the first run on GitHub, see "Heavy parts and dvc.lock" in the spec. It replaces the limits and the skip records of
the tasks above.

**Files:**
- Create: `checks/records.py`, `tests/checks/test_records.py`, `.dvc/config`, `.dvc/.gitignore`, `.dvcignore`, `dvc.lock`
- Modify: `checks/run.py`, `checks/stamp.py`, `omc/bin/check`, `omc/bin/verify`, `omc/config.yaml`, both workflows,
  `ci/setup.py`, `pyproject.toml` and `uv.lock` (`dvc==3.68.0`, for development), `docs/architecture/testing.md`, their tests

- [x] **Step 1:** `checks/records.py` with `outdated(inputs, root) -> dict[str, str]` and `save(names, inputs, root)`
- [x] **Step 2:** the modes `--full` and `--recorded` in `checks/run.py`
- [x] **Step 3:** the workflows, their limits, and the queue's 90 minutes
- [x] **Step 4:** the documentation
- [x] **Step 5:** run everything once, and commit `dvc.lock`
