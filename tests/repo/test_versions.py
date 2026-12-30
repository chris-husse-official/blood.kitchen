"""Projects with several repositories: one ID for the commits of all of them, and what follows from it."""

import subprocess
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.repo import settings_repository
from swarm_cafe.repo.central import Central, Made
from swarm_cafe.repo.epics import Epics, Misfits
from swarm_cafe.repo.git import Git, GitFailed
from swarm_cafe.repo.settings_repository import Gates, SettingsRepository
from swarm_cafe.repo.worktrees import Source, Worktrees
from swarm_cafe.workflow.types import GATES
from tests.repo.conftest import EPIC, OTHER_EPIC, Manager, Project, read, write

FIRST = 3  # a task
BUILT = [("Task 3", "web"), ("Task 4", "api")]


class Killed(BaseException):
    pass


class Several(Manager):
    """A project with the repositories web and api, whose gates are in the settings."""

    def __init__(self, folder: Path, projects: dict[str, tuple[Project, str]], settings: Path | None):
        self.repo = folder / "web.git"
        self.folder = folder / "worktrees"
        self.owners = folder / "worktree-owners"
        sources = [Source(name, folder / f"{name}.git", one.address, main) for name, (one, main) in projects.items()]
        gates = None if settings is None else Gates(folder / "gates.git", settings, "shop", "swarm/")
        versions = folder / "versions.git"
        Worktrees.__init__(self, sources, self.folder, "swarm/", owners=self.owners, versions=versions, gates=gates)
        self.follow = Epics(self)

    def of(self, name: str) -> Central:
        return self.each[name].central

    def branches_of(self, epic: int = EPIC) -> dict[str, str | None]:
        """Where the epic's branch is in each repository."""
        return {name: one.central.commit(one.central.epic(epic)) for name, one in self.each.items()}

    def differ(self, one: str, other: str) -> list[str]:
        """The repositories whose commits do."""
        there, here = self.parts(one), self.parts(other)
        return [name for name in there if there[name] != here[name]]

    def build_in(self, name: str, task: int, files: dict[str, str], *, epic: int = EPIC) -> str:
        """`files`: with the repository before each name."""
        write(self.prepare(epic, task, name).folder, files)
        return self.hand_in(task, epic=epic)


@pytest.fixture
def web(tmp_path: Path) -> Project:
    return Project(tmp_path / "web")


@pytest.fixture
def api(tmp_path: Path) -> Project:
    """Its main branch is called `develop`."""
    there = Project(tmp_path / "api")
    there.git("branch", "--move", "main", "develop")
    return there


@pytest.fixture
def settings(tmp_path: Path) -> SettingsRepository:
    files = {"shared.yaml": "{}\n", "shop/project.yaml": "secret\n", "other/gates/check": "theirs\n"}
    write(tmp_path / "settings", {**files, "shop/gates/check": "just check\n", "shop/gates/support/a.py": "a\n"})
    there = SettingsRepository(tmp_path / "settings")
    there.commit("The first ones")
    return there


@pytest.fixture
def start(tmp_path: Path, web: Project, api: Project, settings: SettingsRepository) -> Callable[[], Several]:
    """Each one only knows what is on the disk."""
    projects = {"web": (web, "main"), "api": (api, "develop")}
    return lambda: Several(tmp_path / "namespace", projects, tmp_path / "settings")


@pytest.fixture
def several(start: Callable[[], Several]) -> Several:
    return start()


def change_gates(tmp_path: Path, settings: SettingsRepository, text: str) -> None:
    write(tmp_path / "settings", {"shop/gates/check": text})
    assert settings.commit("By hand") is not None


# ---- the IDs --------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R11.1-1")
def test_an_old_id_is_a_commit_of_the_first_repository(
    tmp_path: Path, web: Project, start: Callable[[], Several], api: Project
):
    """The epic began while the project had only one."""
    before = Several(tmp_path / "namespace", {"web": (web, "main")}, None)
    old = before.build(FIRST, {"b.txt": "b\n"})
    onto = before.tip(EPIC)
    assert (
        old == before.central.commit("refs/heads/swarm/task-3") and not (tmp_path / "namespace/versions.git").exists()
    )
    after = start()
    after.sync()
    assert after.versions.commits(old) == {"web": old}
    assert after.versions.content(old) == after.central.tree(old)
    assert after.committed(FIRST, 30) == old
    assert read(after.review(EPIC, old), "web/b.txt") == "b\n"
    assert after.parts(old)["api"] == api.git("rev-parse", "develop")
    assert after.versions.contains(after.newest(EPIC, FIRST), old) and not after.versions.contains(onto, old)
    after.prepare(EPIC, FIRST)
    merge = after.merge(EPIC, FIRST, "Build it")
    assert merge.commit is not None and after.advance(EPIC, onto, merge.commit)  # `onto` was saved before, too
    assert after.tip(EPIC) == merge.commit and after.branches_of() == dict(after.parts(merge.commit))


def test_content_ignores_commits(several: Several, web: Project):
    several.follow.begin(EPIC)
    before = several.tip(EPIC)
    web.git("commit", "--quiet", "--allow-empty", "-m", "Nothing")
    after = several.follow.main()
    assert before != after and several.differ(before, after) == ["web"]
    assert several.versions.content(before) == several.versions.content(after) == several.tree(EPIC)


def test_content_changes_with_gates(several: Several, tmp_path: Path, settings: SettingsRepository):
    before = several.follow.main()
    write(tmp_path / "settings", {"shop/project.yaml": "changed\n"})
    settings.commit("Not the gates")
    assert several.follow.main() == before
    change_gates(tmp_path, settings, "just test\n")
    after = several.follow.main()
    assert several.versions.content(before) != several.versions.content(after)
    assert several.differ(before, after) == [GATES] and several.changed(before, after) == ["gates/check"]


def test_the_same_commits_are_the_same_version(several: Several, start: Callable[[], Several]):
    assert several.follow.main() == start().follow.main() == several.main()


# ---- a task ---------------------------------------------------------------------------------------------------------


def test_a_task_changes_one_repository(several: Several):
    checkout = several.prepare(EPIC, FIRST, "api")
    assert checkout.path == checkout.folder and checkout.repositories["api"] == checkout.folder / "api"
    onto = several.tip(EPIC)
    write(checkout.folder, {"api/b.txt": "b\n"})
    commit = several.hand_in(FIRST)
    assert several.differ(onto, commit) == ["api"] == several.differ(several.base(EPIC, commit, task=True), commit)
    assert several.commit(EPIC, FIRST, 30, "Ada", "Again", several.tree(EPIC)) == commit == several.committed(FIRST, 30)
    assert several.newest(EPIC) == onto and several.parts(several.newest(EPIC, FIRST)) == several.parts(commit)
    assert several.changed_since(EPIC, onto, commit, task=True) == ["api/b.txt"]
    merge = several.merge(EPIC, FIRST, "Build it")
    assert merge.commit is not None and several.differ(onto, merge.commit) == ["api"]
    assert merge.onto == onto and merge.tree == several.versions.content(merge.commit)
    assert several.advance(EPIC, onto, merge.commit) and several.merged(EPIC, FIRST) == merge.commit
    several.drop_task(FIRST)
    assert several.branches_of() == dict(several.parts(merge.commit)) and several.tasks() == []
    several.build_in(GATES, 4, {"gates/check": "just test\n"})
    assert several.changed(merge.commit, several.finish(4)) == ["gates/check"]


def test_unfinished_work_of_a_task_is_kept(several: Several, start: Callable[[], Several]):
    write(several.prepare(EPIC, FIRST, "api").folder, {"api/half.txt": "half\n", "web/lost.txt": "x\n"})
    after = start()
    after.sync()
    saved = after.save_unfinished(EPIC, FIRST, 30, "Ada", "it crashed")
    assert saved is not None and after.differ(after.tip(EPIC), saved) == ["api"]
    assert after.committed(FIRST, 30) is None
    again = after.prepare(EPIC, FIRST)  # it stays in its repository
    assert read(again, "api/half.txt") == "half\n" and not (again.folder / "web/lost.txt").exists()


def test_a_task_that_changed_another_one(several: Several):
    checkout = several.prepare(EPIC, FIRST, "web")
    write(checkout.folder, {"api/b.txt": "b\n", "gates/check": "true\n"})
    refused = [
        "api/b.txt isn't in web, and this task only works there. Put it back as it was",
        "gates/check isn't in web, and this task only works there. Put it back as it was",
    ]
    assert several.refused(FIRST) == refused
    write(checkout.folder, {"web/docs/design/T1.md": "mine\n"})
    protected = "web/docs/design/T1.md is protected, and only the product manager changes it. Put it back as it was"
    assert several.refused(FIRST, ("web/docs/**", "api/a.txt")) == [*refused, protected]


def test_protected_files_in_two_repositories(several: Several):
    several.follow.begin(EPIC)
    checkout, globs = several.review(EPIC, several.tip(EPIC)), ("web/docs/**", "api/docs/**")
    write(checkout.folder, {"web/docs/design/T1.md": "w\n", "api/docs/design/T1.md": "a\n"})
    onto, tree = several.tip(EPIC), several.tree(EPIC)
    assert several.refusals_of_protected(onto, tree, globs) == []
    assert several.protected(onto, tree, globs) == ["web/docs/design/T1.md", "api/docs/design/T1.md"]
    (wrong,) = several.refusals_of_protected(onto, tree, globs[:1])
    assert wrong.startswith("api/docs/design/T1.md isn't protected")
    commit = several.commit_protected(EPIC, 7, "Pam", "Rules", tree)
    assert several.advance(EPIC, onto, commit)
    several.move_to(EPIC, commit)
    assert several.differ(onto, commit) == ["web", "api"] and several.versions.content(commit) == tree
    assert several.refusals_of_protected(commit, several.tree(EPIC), globs) == ["nothing changed"]


# ---- main -----------------------------------------------------------------------------------------------------------


def test_main_of_all_comes_in_together(
    several: Several, web: Project, api: Project, tmp_path: Path, settings: SettingsRepository
):
    several.build_in("web", FIRST, {"web/b.txt": "b\n"})
    onto = several.finish(FIRST)
    web.save({"w.txt": "w\n"}, "In web")
    api.save({"a.txt": "theirs\n"}, "In api")
    change_gates(tmp_path, settings, "just test\n")
    main = several.follow.main()
    there = several.follow.bring_in(EPIC, main)
    assert there.commit is not None and there.replayed and there.tree == several.versions.content(there.commit)
    assert several.versions.contains(there.commit, main) and several.tip(EPIC) == onto
    assert several.advance(EPIC, onto, there.commit, replayed=True)
    checkout = several.review(EPIC, there.commit)
    assert [read(checkout, name) for name in ("web/b.txt", "web/w.txt", "api/a.txt", "gates/check")] == [
        *("b\n", "w\n", "theirs\n", "just test\n")
    ]
    assert several.follow.bring_in(EPIC, main).commit == there.commit
    api.save({"b.txt": "b\n"}, "Again")
    build = several.build_in("api", 4, {"api/b.txt": "mine\n"})
    assert several.differ(there.commit, build) == ["api"]
    several.finish(4)
    web.save({"w.txt": "better\n"}, "Again")
    before = several.tip(EPIC)
    assert several.follow.bring_in(EPIC, several.follow.main()).commit is None  # so web doesn't get it either
    assert several.tip(EPIC) == before


def test_a_conflict_names_its_repository(several: Several, api: Project, web: Project):
    several.build_in("api", FIRST, {"api/a.txt": "ours\n"})
    several.finish(FIRST)
    api.save({"a.txt": "theirs\n"}, "In api")
    web.save({"w.txt": "w\n"}, "In web")
    main = several.follow.main()
    there = several.follow.bring_in(EPIC, main)
    assert there.commit is None and there.conflicts == ("api/a.txt",)
    checkout = several.prepare(EPIC, 4, "api", main=main)  # a task there solves it
    assert checkout.conflicts == ("api/a.txt",) and "<<<<<<<" in read(checkout, "api/a.txt")
    assert several.refused(4) == ["api/a.txt still has conflict marks. Solve the conflict and remove them"]
    write(checkout.folder, {"api/a.txt": "both\n"})
    several.hand_in(4)
    tip = several.finish(4)
    assert several.of("api").contains(several.parts(tip)["api"], several.parts(main)["api"])
    after = several.follow.bring_in(EPIC, main)
    assert after.commit is not None and several.versions.contains(after.commit, main)
    api_only = f"{several.parts(main)['api']} in api"
    assert several.called(main, ["api/a.txt"]) == api_only and GATES not in several.called(main)


def test_the_product_manager_solves_a_conflict_in_its_repository(several: Several, api: Project, web: Project):
    page = "docs/design/T1.md"
    several.follow.begin(EPIC)
    write(several.review(EPIC, several.tip(EPIC)).folder, {f"api/{page}": "ours\n"})
    onto = several.tip(EPIC)
    assert several.advance(EPIC, onto, several.commit_protected(EPIC, 7, "Pam", "Rule", several.tree(EPIC)))
    api.save({page: "theirs\n"}, "In api")
    web.save({"w.txt": "w\n"}, "In web")
    tip = several.tip(EPIC)
    assert several.follow.begin(EPIC) == tip  # it doesn't fit in one, so none moves
    main = several.main()
    assert main is not None
    commit = several.parts(main)["api"]
    shows = (f"git -C api show {commit}:<file in api>",)
    assert several.follow.misfits(EPIC) == Misfits(f"{commit} in api", (f"api/{page}",), shows)
    checkout = several.follow.solve(EPIC, main)
    assert checkout.conflicts == (f"api/{page}",) and read(checkout, "web/w.txt") == "w\n"
    write(checkout.folder, {f"api/{page}": "both\n", "web/other.txt": "x\n"})
    (wrong,) = several.follow.refusals(EPIC, main, several.tree(EPIC), checkout.conflicts)
    assert wrong.startswith("web/other.txt isn't one of the protected files")
    (checkout.folder / "web/other.txt").unlink()
    tree = several.tree(EPIC)
    assert several.follow.refusals(EPIC, main, tree, checkout.conflicts) == []
    solved = several.follow.solved(EPIC, 9, main, 8, "Pam", "Both", tree)
    assert several.advance(EPIC, tip, solved) and several.versions.contains(solved, main)
    assert several.versions.content(solved) == tree


def test_branches_with_different_names(several: Several, web: Project, api: Project):
    """`main` and `develop`."""
    api.git("branch", "main", "develop~1")  # another one that isn't its main branch
    begun = several.follow.begin(EPIC)
    assert several.parts(begun)["web"] == web.git("rev-parse", "main")
    assert several.parts(begun)["api"] == api.git("rev-parse", "develop")
    for number, name in enumerate(("web", "api"), 3):
        several.build_in(name, number, {f"{name}/{name}.txt": "x\n"})
        several.finish(number)
    base = several.follow.main()
    one = several.follow.as_one(EPIC, several.tip(EPIC), base, "An epic", BUILT)
    assert several.differ(base, one) == ["web", "api"]  # nothing is made where nothing changed
    assert several.versions.content(one) == several.versions.content(several.tip(EPIC))
    assert several.follow.as_one(EPIC, one, base, "An epic", BUILT) == one
    commits = several.parts(one)
    for name, project, branch in ("web", web, "main"), ("api", api, "develop"):
        assert several.of(name).land(commits[name], several.parts(base)[name]) is None
        assert project.git("log", "-1", "--format=%H %s", branch) == f"{commits[name]} An epic"
    for name, task in ("web", "Task 3"), ("api", "Task 4"):  # each only says what was built there
        said = several.of(name).git.run("log", "-1", "--format=%B", commits[name]).decode()
        assert [line for line in said.splitlines() if line.startswith("- ")] == [f"- {task}"]


def test_an_epic_that_ends_up_changing_nothing_is_one_commit(several: Several):
    """Something has to be merged, or it would never be over."""
    base = several.follow.begin(EPIC)
    several.build_in("api", FIRST, {"api/b.txt": "b\n"})
    several.finish(FIRST)
    folder = several.prepare(EPIC, 4, "api").folder
    (folder / "api" / "b.txt").unlink()
    several.hand_in(4)
    several.finish(4)
    one = several.follow.as_one(EPIC, several.tip(EPIC), base, "An epic", BUILT)
    assert several.differ(base, one) == ["web"]  # the first repository
    assert several.versions.content(one) == several.versions.content(base)
    assert several.follow.as_one(EPIC, one, base, "An epic", BUILT) == one


def test_one_repository_after_the_other_becomes_a_merge_commit(several: Several):
    several.follow.begin(EPIC)
    for number, name in enumerate(("web", "api"), 3):
        several.build_in(name, number, {f"{name}/{name}.txt": "x\n"})
        several.finish(number)
    base = several.follow.main()
    one = several.follow.as_one(EPIC, several.tip(EPIC), base, "An epic", BUILT)
    merged = several.follow.to_land(EPIC, one, base, "An epic", "commit", "api")
    assert several.differ(one, merged) == ["api"] and several.content(one) == several.content(merged)
    assert several.of("api").parents(several.commit_in(merged, "api")) == (
        several.commit_in(base, "api"),
        several.commit_in(one, "api"),
    )
    assert several.follow.to_land(EPIC, one, base, "An epic", "rebase", "web") == one


# ---- the gates in the settings --------------------------------------------------------------------------------------


def _new_gates(several: Several) -> tuple[str, str]:
    """What an epic makes of them, and what it was tested with. It also removes a file."""
    base = several.parts(several.follow.begin(EPIC))[GATES]
    folder = several.prepare(EPIC, FIRST, GATES).folder
    write(folder, {"gates/check": "just check web\n", "gates/support/b/c.sh": "c\n"})
    (folder / "gates/support/a.py").unlink()
    (folder / "gates/support/b/c.sh").chmod(0o755)
    several.hand_in(FIRST)
    commit = several.finish(FIRST)
    return several.parts(commit)[GATES], base


def _files(folder: Path) -> dict[str, str]:
    there = (file for file in folder.rglob("*") if file.is_file() and ".git" not in file.relative_to(folder).parts)
    return {str(file.relative_to(folder)): file.read_text() for file in there}


def _git(folder: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True, text=True)
    return done.stdout.strip()


_AFTER = {"shop/gates/check": "just check web\n", "shop/gates/support/b/c.sh": "c\n"}


@pytest.mark.parametrize("whose", ["other", "shop"])
def test_an_error_there_names_no_other_project(several: Several, tmp_path: Path, whose: str):
    """What fails in a release is written on the epic, where employees read it."""
    commit, tested = _new_gates(several)
    file = tmp_path / "settings" / whose / "notes.txt"
    file.write_text("mine")
    file.chmod(0)
    with pytest.raises(GitFailed) as failed:
        several.of(GATES).land(commit, tested)
    file.chmod(0o644)
    said = str(failed.value)
    assert f"{whose}/notes.txt" in said if whose == "shop" else "other/" not in said and "`git status`" in said
    assert several.of(GATES).land(commit, tested) is None


@pytest.mark.rule("R9.4-4")
def test_an_epic_changes_the_gates_in_the_settings(several: Several, tmp_path: Path):
    """Nothing else there changes, and what you had changed by hand is committed before."""
    (commit, tested), settings = _new_gates(several), tmp_path / "settings"
    write(settings, {"shared.yaml": "limits: {}\n"})
    gates = several.of(GATES)
    for _ in range(2):  # it can be done again
        assert gates.land(commit, tested) is None
        others = {"shared.yaml": "limits: {}\n", "shop/project.yaml": "secret\n", "other/gates/check": "theirs\n"}
        assert _files(settings) == others | _AFTER
        assert (settings / "shop/gates/support/b/c.sh").stat().st_mode & 0o111
        assert _git(settings, "status", "--porcelain") == "" and gates.commit(gates.main) == commit
        assert _git(settings, "log", "--format=%s").split("\n")[1:] == ["What was changed by hand", "The first ones"]
        assert _git(settings, "show", "--format=", "--name-only", "HEAD^").split() == ["shared.yaml"]
    several.sync()
    assert gates.commit(gates.main) == commit


def test_gates_that_were_changed_meanwhile_arent_overwritten(
    several: Several, tmp_path: Path, settings: SettingsRepository
):
    commit, tested = _new_gates(several)
    write(tmp_path / "settings", {"shop/gates/check": "yours\n"})
    blocked = several.of(GATES).land(commit, tested)
    assert blocked is not None and not blocked.refused and "any more" in blocked.why
    assert _files(tmp_path / "settings")["shop/gates/check"] == "yours\n"
    assert several.of(GATES).commit(several.of(GATES).main) != tested  # so it's tested again with that


@pytest.mark.parametrize("at", range(12))
def test_a_crash_while_the_gates_are_merged(
    start: Callable[[], Several], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, at: int
):
    """At any write. The next start takes no half of it for a change by hand, and it's merged once."""
    several = start()
    commit, tested = _new_gates(several)
    left = [at]

    def dies(whole: Callable[..., Any]) -> Callable[..., Any]:
        def step(*args: Any, **others: Any) -> Any:
            if whole is run and args[1] not in ("update-ref", "reset", "commit-tree"):
                return whole(*args, **others)
            left[0] -= 1
            if left[0] < 0:
                raise Killed
            return whole(*args, **others)

        return step

    run = Git.run
    with monkeypatch.context() as patched:
        patched.setattr(Git, "run", dies(run))
        patched.setattr(settings_repository, "_write", dies(settings_repository._write))
        with suppress(Killed):
            several.of(GATES).land(commit, tested)
    settings = tmp_path / "settings"
    SettingsRepository(settings).commit("By hand")
    assert "By hand" not in _git(settings, "log", "--format=%s")
    after = start()
    after.sync()
    assert after.of(GATES).commit(after.of(GATES).main) in (commit, tested)
    assert after.of(GATES).land(commit, tested) is None and after.of(GATES).commit(after.of(GATES).main) == commit
    assert _AFTER.items() <= _files(settings).items() and _git(settings, "rev-list", "--count", "HEAD") == "2"


def test_only_this_projects_gates_are_there(several: Several, tmp_path: Path):
    checkout = several.review(EPIC, several.follow.begin(EPIC))
    there = checkout.repositories[GATES]
    assert there == checkout.folder / "gates"
    files = sorted(str(file.relative_to(there)) for file in there.rglob("*") if file.is_file())
    assert files == [".git", "check", "support/a.py"]
    commits = several.of(GATES).git.run("log", "--all", "--format=", "--name-only").decode().split()
    assert sorted(commits) == ["check", "support/a.py"]


def test_a_project_without_gates_has_none_there(tmp_path: Path, web: Project, settings: SettingsRepository):
    """The settings have a folder for it only once the import has made it."""
    (tmp_path / "settings/shop/gates/check").unlink()
    (tmp_path / "settings/shop/gates/support/a.py").unlink()
    settings.commit("None yet")
    alone = Several(tmp_path / "namespace", {"web": (web, "main")}, tmp_path / "settings")
    checkout = alone.review(EPIC, alone.follow.begin(EPIC))
    assert [one.name for one in checkout.repositories[GATES].iterdir()] == [".git"]


# ---- after a crash --------------------------------------------------------------------------------------------------


@pytest.mark.rule("R11.1-1")
@pytest.mark.parametrize("point", ["nowhere", "version", "web", "api", GATES])
def test_a_crash_between_two_branches(
    several: Several, start: Callable[[], Several], web: Project, api: Project, tmp_path: Path, point: str,
    settings: SettingsRepository,
):  # fmt: skip
    """The next start finishes all of them, or none has moved."""
    onto = several.follow.begin(EPIC)
    web.save({"w.txt": "w\n"}, "In web")
    api.save({"a.txt": "theirs\n"}, "In api")
    change_gates(tmp_path, settings, "just test\n")
    there = several.follow.bring_in(EPIC, several.follow.main())
    assert there.commit is not None and several.differ(onto, there.commit) == ["web", "api", GATES]

    def dies(now: str) -> None:
        if now == point:
            raise Killed

    several.reached = dies
    if point != "nowhere":
        with pytest.raises(Killed):
            several.advance(EPIC, onto, there.commit)
    after = start()
    after.sync()
    expected = onto if point == "nowhere" else there.commit
    assert after.tip(EPIC) == expected and after.branches_of() == dict(after.parts(expected))


@pytest.mark.parametrize("point", ["version", "web", "api"])
def test_a_crash_while_an_epic_begins(several: Several, start: Callable[[], Several], point: str):
    def dies(now: str) -> None:
        if now == point:
            raise Killed

    several.reached = dies
    with pytest.raises(Killed):
        several.follow.begin(EPIC)
    after = start()
    begun = after.follow.begin(EPIC)
    assert after.branches_of() == dict(after.parts(begun)) and after.follow.known() == [EPIC]


def test_a_branch_that_ci_moved_is_put_back(several: Several, tmp_path: Path):
    several.build_in("api", FIRST, {"api/b.txt": "b\n"})
    tip, folder = several.finish(FIRST), tmp_path / "ci-worktree"
    api = several.of("api")
    api.git.run("update-ref", api.epic(EPIC), several.parts(several.base(EPIC, tip, task=False))["api"])
    several.put_branch_back(EPIC, tip)
    assert several.branches_of() == dict(several.parts(tip))
    write(several.ci(folder, tip).folder, {"api/c.txt": "c\n", "gates/check": "just test\n"})
    fixed = several.fix(EPIC, folder, tip, 70, "Cy", ("One",), several.tree_of(folder))
    assert fixed is not None and several.differ(tip, fixed) == ["api", GATES]
    several.put_branch_back(EPIC, tip, 70)
    assert several.tip(EPIC) == fixed
    several.put_branch_back(EPIC, tip)
    assert several.tip(EPIC) == tip and several.branches_of() == dict(several.parts(tip))


def test_nothing_of_an_epic_is_left(several: Several, start: Callable[[], Several]):
    several.build_in("api", FIRST, {"api/b.txt": "b\n"})
    kept = several.finish(FIRST)
    several.keep_reviewed(EPIC, "dev_lead", kept)
    several.build_in("web", 4, {"web/b.txt": "b\n"})
    several.follow.begin(OTHER_EPIC)
    folder = several.review(EPIC, kept).folder
    several.versions.remove(several.central.epic(EPIC))  # as after a crash in the middle of it
    after = start()
    after.sync()
    assert after.follow.known() == [EPIC, OTHER_EPIC] and after.tasks() == [4]
    after.follow.end(EPIC, [4])
    after.follow.end(OTHER_EPIC)
    gits = [after.versions.git, *(one.central.git for one in after.each.values())]
    assert [one.run("for-each-ref", "refs/heads", "refs/swarm") for one in gits] == [b""] * 4
    assert after.follow.known() == [] and after.prepare(5, 6, "web").folder == folder


# ---- what is shown --------------------------------------------------------------------------------------------------


def test_diff_has_the_repository_before_each_file(several: Several):
    for number, name in enumerate(("web", "api", GATES), 3):
        several.build_in(name, number, {f"{name}/check": f"{name}\n"})
        several.finish(number)
    tip = several.tip(EPIC)
    base = several.base(EPIC, tip, task=False)
    shown = several.diff(base, tip)
    for name in ("web", "api", GATES):
        assert f"diff --git a/{name}/check b/{name}/check\n" in shown and f"+++ b/{name}/check\n" in shown
    compared = several.compare(base, tip)
    old, new = several.parts(base), several.parts(tip)
    assert compared.commands == tuple(f"git -C {name} diff {old[name]} {new[name]}" for name in ("web", "api"))
    assert compared.text.startswith("diff --git a/gates/check")  # nobody has the copy that Git would need there
    folder = several.review(EPIC, tip).folder
    for command in compared.commands:
        done = subprocess.run(command.split(), cwd=folder, check=True, capture_output=True, text=True)
        assert "+++ b/check\n" in done.stdout


def test_one_repository_is_shown_without_its_name(tmp_path: Path, web: Project, settings: SettingsRepository):
    """A folder `gates` of its own is another one than that of the settings."""
    alone = Several(tmp_path / "namespace", {"web": (web, "main")}, tmp_path / "settings")
    web.save({"gates/check": "its own\n"}, "Gates of its own")
    checkout = alone.prepare(EPIC, FIRST)
    assert checkout.path == checkout.folder / "web"
    write(checkout.path, {"b.txt": "b\n", "gates/check": "changed\n"})
    write(checkout.folder, {"gates/check": "changed too\n"})
    assert alone.changed(alone.tip(EPIC), alone.tree(EPIC)) == ["b.txt", "gates/check", "../gates/check"]
    globs = ("gates/**",)
    assert alone.protected(alone.tip(EPIC), alone.tree(EPIC), globs) == ["gates/check"]
    main = alone.main()
    assert main is not None and alone.called(main) == web.git("rev-parse", "main")


def test_a_reader_has_all_repositories(several: Several):
    commit = several.build_in("api", FIRST, {"api/b.txt": "b\n"})
    working = several.prepare(EPIC, FIRST)
    write(working.folder, {"api/b.txt": "half\n", "web/c.txt": "c\n"})
    copy, reading = several.copy(working.folder), several.reading(commit)
    assert (read(copy, "api/b.txt"), read(copy, "web/c.txt"), read(reading, "api/b.txt")) == ("half\n", "c\n", "b\n")
    several.give_back(copy)
    assert several.reading(commit).folder == copy.folder


def test_a_commit_that_lacks_something_isnt_where_an_epic_goes(several: Several):
    begun = several.follow.begin(EPIC)
    several.build_in("api", FIRST, {"api/b.txt": "b\n"})
    tip = several.finish(FIRST)
    with pytest.raises(GitFailed, match="doesn't have everything"):
        several.advance(EPIC, tip, begun)
    assert not several.advance(EPIC, begun, begun) and several.tip(EPIC) == tip  # it has left `begun`


# ---- a repository that is behind -------------------------------------------------------------------------------------


def test_a_branch_that_could_not_follow_does_so_at_the_next_try(several: Several):
    """Git can fail without a crash, for example on a full disk. The version has moved by then."""
    several.follow.begin(EPIC)
    several.build_in("api", FIRST, {"api/b.txt": "b\n"})
    merge = several.merge(EPIC, FIRST, "Task 3")
    assert merge.commit is not None

    def fail(name: str) -> None:
        if name == "version":
            raise GitFailed("the disk is full")

    several.reached = fail
    with pytest.raises(GitFailed, match="full"):
        several.advance(EPIC, merge.onto, merge.commit)
    assert several.branches_of()["api"] == several.parts(merge.onto)["api"]
    several.reached = lambda name: None
    assert several.advance(EPIC, merge.onto, merge.commit)
    assert several.branches_of() == several.parts(merge.commit)


def test_the_newest_is_the_epics_also_when_the_first_repository_is_behind(several: Several):
    several.build_in("api", FIRST, {"api/b.txt": "b\n"})
    several.finish(FIRST)
    several.central.git.run("update-ref", "-d", several.central.epic(EPIC))
    assert several.newest(EPIC) == several.tip(EPIC)


def test_a_missing_main_is_named_with_its_repository(several: Several):
    several.sync()
    api = several.of("api")
    api.git.run("update-ref", "-d", api.main)
    with pytest.raises(GitFailed, match="no branch develop of api yet"):
        several.newest(EPIC)


# ---- what is known about a commit ------------------------------------------------------------------------------------


class Remembered:
    """The facts, in memory."""

    def __init__(self) -> None:
        self.known: dict[tuple[str, str], Made] = {}

    def add(self, repository: str, commit: str, made: Made) -> bool:
        return self.known.setdefault((repository, commit), made) == made

    def of(self, repository: str, commits: Sequence[str]) -> Mapping[str, Made]:
        return {one: self.known[repository, one] for one in commits if (repository, one) in self.known}


def test_what_is_known_is_in_no_message(several: Several):
    """Two tickets can make the same commit in the same second, and each still has its own."""
    several.know(facts := Remembered())
    several.build_in("api", FIRST, {"api/b.txt": "b\n"})
    several.build_in("api", 4, {"api/b.txt": "b\n"}, epic=OTHER_EPIC)
    central = several.of("api")
    for task, work in (FIRST, 30), (4, 40):
        (commit,) = central.commits(central.main, central.task(task))
        assert commit.made == Made(task, work, "Ada") and "Swarm" not in central.message(commit.id)
        assert several.each["api"].committed(task, work) == commit.id
    assert len(facts.known) == 2


def test_an_adopted_repository_has_lines_for_people(several: Several, web: Project):
    web.save({"swarm.yaml": "{}\n"}, "adopted")
    several.know(Remembered())
    several.build_in("web", FIRST, {"web/b.txt": "b\n"})
    assert "Swarm-Ticket: 3\nSwarm-Work: 30" in several.of("web").message(several.of("web").task(FIRST))


def test_the_facts_go_with_a_commit_onto_a_newer_main(several: Several, api: Project):
    several.know(Remembered())
    several.build_in("api", FIRST, {"api/b.txt": "b\n"})
    several.finish(FIRST)
    api.save({"c.txt": "c\n"}, "newer")
    brought = several.follow.bring_in(EPIC, several.follow.main())
    assert brought.commit is not None and brought.replayed
    assert several.advance(EPIC, brought.onto, brought.commit, replayed=True)
    assert several.merged(EPIC, FIRST) is not None
    central = several.of("api")
    (commit,) = central.commits(central.main, central.epic(EPIC))
    assert commit.made == Made(FIRST, employee="Ada")
