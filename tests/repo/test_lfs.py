"""Projects that keep files in Git LFS, in a folder and on a service."""

import hashlib
import shutil
from collections.abc import Callable, Generator
from pathlib import Path

import pytest

from swarm_cafe.connectors.merge_requests import SignInRefused, Unreachable
from swarm_cafe.repo.central import Access
from swarm_cafe.repo.epics import Epics
from swarm_cafe.repo.folder import ProjectFolder
from swarm_cafe.repo.git import Git, GitFailed
from swarm_cafe.repo.lfs import uses_lfs
from swarm_cafe.repo.remote import Remote
from swarm_cafe.repo.worktrees import Worktrees
from tests.repo.conftest import EPIC, Manager, Project, read, write
from tests.support.git_over_http import GitOverHttp, file_of, git_over_http

BRANCH = "swarm/epic-1"
POINTER = "version https://git-lfs.github.com/spec/v1\n"
GIVEN = "# all pictures\n*.png filter=lfs diff=lfs merge=lfs -text\n"


def has(repository: Path, content: str) -> bool:
    return file_of(repository, hashlib.sha256(content.encode()).hexdigest()).exists()


@pytest.fixture
def pictures(project: Project) -> Project:
    """The project with one picture. Its owner has set up Git LFS."""
    project.git("lfs", "install", "--local", "--skip-repo")
    project.save({".gitattributes": GIVEN, "web/one.png": "a picture\n"}, "A picture")
    assert project.git("show", "main:web/one.png").startswith(POINTER.strip())
    return project


class OnService(Manager):
    def __init__(self, folder: Path, server: GitOverHttp, token: Callable[[], str] = lambda: "a-token"):
        self.repo = folder / "repo.git"
        self.folder = folder / "worktrees"
        access = Access(f"{server.url}/shop.git", server.url, token, lambda _: None, "swarmcafe login github")
        address = "git@github.com:acme/shop.git"
        self.owners = folder / "worktree-owners"
        Worktrees.__init__(self, self.repo, self.folder, address, "main", "swarm/", access, owners=self.owners)
        self.follow = Epics(self)
        self.remote = Remote(self.central)
        self.there = server.folder / "shop.git"

    def at(self) -> str:
        return Git(self.there).run("for-each-ref", "--format=%(objectname)", f"refs/heads/{BRANCH}").decode().strip()


@pytest.fixture
def server(tmp_path: Path, pictures: Project) -> Generator[GitOverHttp]:
    (tmp_path / "there").mkdir()
    there = tmp_path / "there/shop.git"
    pictures.git("clone", "--quiet", "--bare", str(pictures.path), str(there))
    shutil.copytree(pictures.path / ".git/lfs/objects", there / "lfs/objects")
    with git_over_http(tmp_path / "there", "a-token") as running:
        yield running


@pytest.fixture
def service(tmp_path: Path, server: GitOverHttp) -> OnService:
    return OnService(tmp_path / "on-service", server)


@pytest.fixture(params=["folder", "service"])
def either(request: pytest.FixtureRequest) -> Manager:
    if request.param == "service":
        return request.getfixturevalue("service")
    request.getfixturevalue("pictures")
    return request.getfixturevalue("manager")


def test_which_projects_use_it(manager: Manager, project: Project):
    def used() -> bool:
        manager.sync()
        return uses_lfs(manager.central, manager.central.main)

    assert not used()
    project.save({".gitattributes": "# *.png filter=lfs\n*.png -text\n", "a.md": "* filter=lfs\n"}, "Not yet")
    assert not used()
    project.git("lfs", "install", "--local", "--skip-repo")
    project.save({"deep/down/.gitattributes": "*.png filter=lfs\n"}, "Now")
    assert used()


def test_a_worktree_has_the_real_files(either: Manager, tmp_path: Path):
    either.sync()
    main = either.central.commit(either.central.main)
    assert main is not None
    checkouts = [either.prepare(EPIC, 3), either.reading(main), either.ci(tmp_path / "ci", main)]
    assert [read(one, "web/one.png") for one in checkouts] == ["a picture\n"] * 3
    write(checkouts[0].path, {"web/two.png": "another\n"})
    commit = either.hand_in(3)
    (checkouts[0].path / "web/two.png").unlink()
    assert read(either.with_merge(EPIC, either.central.tree(commit), commit), "web/two.png") == "another\n"


def test_a_new_file_is_committed_through_lfs(either: Manager):
    commit = either.build(3, {"web/two.png": "another\n", "a.txt": "text\n"})
    assert either.show("show", f"{commit}:web/two.png").startswith(POINTER)
    assert either.show("show", f"{commit}:a.txt") == "text"
    assert not either.show("config", "--local", "--get-regexp", "^(lfs|filter)[.]").count("url")
    assert read(either.reading(commit), "web/two.png") == "another\n"


def test_a_file_that_isnt_there_is_no_worktree(pictures: Project, manager: Manager):
    """Nobody gets a pointer instead of the picture, and main stays where it was."""
    manager.sync()
    before = manager.central.commit(manager.central.main)
    pictures.save({"web/one.png": "a newer one\n"}, "Newer")
    shutil.rmtree(pictures.path / ".git/lfs/objects")
    with pytest.raises(GitFailed, match="git lfs failed"):
        manager.sync()
    assert manager.central.commit(manager.central.main) == before


def test_two_versions_of_a_picture_are_a_conflict(either: Manager):
    either.prepare(EPIC, 3)
    either.build(4, {"web/one.png": "theirs\n"})
    either.prepare(EPIC, 3)
    write(either.folder / "1", {"web/one.png": "ours\n"})
    either.hand_in(3)
    either.finish(4)
    checkout = either.prepare(EPIC, 3)
    assert checkout.conflicts == ("web/one.png",) and read(checkout, "web/one.png") == "ours\n"
    write(checkout.path, {"web/one.png": "both\n"})
    assert either.show("show", f"{either.hand_in(3)}:web/one.png").startswith(POINTER)


# ---- a project's folder ---------------------------------------------------------------------------------------------


def test_the_folder_gets_the_files_too(pictures: Project, manager: Manager, tmp_path: Path):
    old = pictures.git("rev-parse", "main")
    manager.build(3, {"web/two.png": "another\n"})
    new = manager.finish(3)
    folder = ProjectFolder(pictures.path, "main", manager.central.git, tmp_path / "note")
    assert folder.take(new, old)
    assert (pictures.path / "web/two.png").read_text() == "another\n" and has(pictures.path / ".git", "another\n")
    assert pictures.git("status", "--porcelain") == ""


# ---- a service ------------------------------------------------------------------------------------------------------


def test_the_objects_are_there_before_the_branch(service: OnService, server: GitOverHttp):
    commit = service.build(3, {"web/two.png": "another\n"})
    server.files_fail = 422
    with pytest.raises(GitFailed, match="git lfs failed"):
        service.remote.push(commit, BRANCH, None)
    assert service.at() == "" and not has(service.there, "another\n")
    server.files_fail = None
    for _ in range(2):
        assert service.remote.push(commit, BRANCH, None)
    assert service.at() == commit and has(service.there, "another\n")
    assert set(server.given) == {"a-token"}


def test_what_a_colleague_pushed_comes_with_its_files(service: OnService, server: GitOverHttp, pictures: Project):
    service.sync()
    pictures.git("switch", "--quiet", "--create", BRANCH)
    pictures.save({"web/two.png": "by hand\n"}, "By hand")
    pictures.git("push", "--quiet", "--no-verify", str(service.there), BRANCH)
    shutil.copytree(pictures.path / ".git/lfs/objects", service.there / "lfs/objects", dirs_exist_ok=True)
    theirs = pictures.git("rev-parse", "HEAD")
    service.remote.fetch(theirs)
    assert read(service.reading(theirs), "web/two.png") == "by hand\n"


LIMITED = '{"message": "API rate limit exceeded for installation ID 1."}'


@pytest.mark.parametrize(("fails", "says"), [(0, ""), (429, ""), (500, ""), (502, ""), (403, LIMITED)])
def test_an_outage_of_its_server_is_no_answer(service: OnService, server: GitOverHttp, fails: int, says: str):
    commit = service.build(3, {"web/two.png": "another\n"})
    server.files_fail, server.says = fails, says
    with pytest.raises(Unreachable):
        service.remote.push(commit, BRANCH, None)
    shutil.rmtree(service.repo / "lfs/objects")
    with pytest.raises(Unreachable):
        service.sync()


def test_a_refusal_of_its_server_is_an_answer(service: OnService, server: GitOverHttp):
    server.files_fail = 403
    with pytest.raises(GitFailed, match="Authorization error"):
        service.sync()


def test_a_sign_in_that_its_server_refuses(service: OnService, server: GitOverHttp):
    server.files_fail = 401
    with pytest.raises(SignInRefused):
        service.sync()


def test_a_token_that_ended_before_its_files_came(tmp_path: Path, server: GitOverHttp):
    tokens = iter(["a-token", "one-that-ended", "a-token"])
    service = OnService(tmp_path / "on-service", server, lambda: next(tokens))
    service.sync()
    assert "one-that-ended" in server.given and has(service.repo, "a picture\n")


def test_no_other_server_is_asked_for_files(tmp_path: Path, service: OnService, server: GitOverHttp, pictures: Project):
    """A project can name one, and so can an agent."""
    (tmp_path / "elsewhere").mkdir()
    with git_over_http(tmp_path / "elsewhere", "a-token") as other:
        there = f"{other.url}/shop.git/info/lfs"
        config = f'[lfs]\n\turl = {there}\n\tpushurl = {there}\n[remote "origin"]\n\tlfsurl = {there}\n'
        pictures.save({".lfsconfig": config}, "Another server")
        pictures.git("push", "--quiet", "--no-verify", str(service.there), "main")
        service.sync()
        commit = service.build(
            3, {"web/two.png": "another\n", ".lfsconfig": f"{config}[http]\n\tproxy = {other.url}\n"}
        )
        assert service.remote.push(commit, BRANCH, None) and has(service.there, "another\n")
        shutil.rmtree(service.repo / "lfs/objects")
        with pytest.raises(GitFailed):  # Git LFS would get what is missing during a checkout, but it has no token then
            service.reading(commit)
        assert other.asked == []


def test_an_address_that_lets_anybody_in_isnt_repeated(service: OnService, server: GitOverHttp):
    """The service signs the address of each file."""
    commit = service.build(3, {"web/two.png": "another\n"})
    server.stores_fail = 500
    with pytest.raises(Unreachable) as failed:
        service.remote.push(commit, BRANCH, None)
    assert "/info/lfs/objects/" in str(failed.value) and "a-secret" not in str(failed.value)


# ---- without it on the machine --------------------------------------------------------------------------------------


@pytest.fixture
def without(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only Git is there."""
    (tmp_path / "programs").mkdir()
    git = shutil.which("git")
    assert git is not None
    (tmp_path / "programs/git").symlink_to(git)
    monkeypatch.setenv("PATH", str(tmp_path / "programs"))


@pytest.mark.usefixtures("without")
def test_a_project_without_lfs_doesnt_need_it(manager: Manager, project: Project, tmp_path: Path):
    assert manager.lfs_problems() == []
    manager.build(3, {"one.png": "a picture\n"})
    old, new = project.git("rev-parse", "main"), manager.finish(3)
    assert ProjectFolder(project.path, "main", manager.central.git, tmp_path / "note").take(new, old)
    assert manager.lfs_problems() == []


def test_a_project_with_lfs_says_how_to_install_it(either: Manager, request: pytest.FixtureRequest):
    assert either.lfs_problems() == []
    request.getfixturevalue("without")
    (before,) = either.lfs_problems()
    assert "keeps files in Git LFS" in before and "apt install git-lfs" in before and not either.repo.exists()
    with pytest.raises(GitFailed, match="apt install git-lfs"):
        either.sync()


def test_a_task_that_begins_with_lfs_says_how_to_install_it(manager: Manager, request: pytest.FixtureRequest):
    checkout = manager.prepare(EPIC, 3)
    request.getfixturevalue("without")
    write(checkout.path, {".gitattributes": GIVEN, "one.png": "a picture\n"})
    with pytest.raises(GitFailed, match="keeps files in Git LFS.*apt install git-lfs"):
        manager.tree(EPIC)
