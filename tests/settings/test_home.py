"""The folder of a namespace, and its sign-ins."""

from pathlib import Path

import pytest

from swarm_cafe.home import BadName, Damaged, Home, write_whole
from swarm_cafe.settings import SHARED


@pytest.mark.parametrize("name", ["", ".", "..", "a/b", ".x", "slots", "a b", "a\n", "é"])
def test_a_namespace_has_a_name_that_is_a_folder(tmp_path: Path, name: str):
    with pytest.raises(BadName, match="letters, digits|belongs to all namespaces"):
        Home(tmp_path, name)
    assert list(tmp_path.iterdir()) == []


def test_what_all_projects_share_is_in_the_namespaces_folder(tmp_path: Path):
    home = Home(tmp_path, "My-shop_2.0")
    folder = tmp_path / "My-shop_2.0"
    assert home.folder == folder
    assert (home.settings, home.shared) == (folder / "settings", folder / "settings" / "shared.yaml")
    assert (home.shared_database, home.copies) == (folder / "shared.db", folder / "copies")
    assert home.slots == tmp_path / "slots"
    assert home.holders == tmp_path / ".holders"  # which is no name of a namespace either


def test_everything_of_a_project_is_in_its_folder(tmp_path: Path):
    of = Home(tmp_path, "default")
    home, folder = of.project("shop"), tmp_path / "default" / "projects" / "shop"
    assert (home.folder, home.database, home.copies) == (folder, folder / "swarm.db", folder / "copies")
    assert (home.runs, home.gates, home.repo) == (folder / "runs", folder / "gates", folder / "repo.git")
    assert (home.worktrees, home.caches) == (folder / "worktrees", folder / "cache")
    assert home.agents == folder / "agents"
    assert home.owners == folder / "worktree-owners"  # not among the worktrees, where agents can write
    assert (home.ci_worktree, home.ci_caches) == (folder / "ci-worktree", folder / "ci-cache")  # never a coder's
    assert (home.merge_requests, home.github) == (folder / "merge-requests.db", folder / "github.db")
    assert home.settings == tmp_path / "default" / "settings" / "shop"  # with nothing of it where agents look
    assert (home.slots, home.holders, home.namespace) == (of.slots, of.holders, "default")


def test_the_projects_are_those_with_settings(tmp_path: Path):
    home = Home(tmp_path, "default")
    assert home.projects() == []
    home.create()
    for name in ("web", "api"):
        write_whole(home.project(name).settings / "project.yaml", "", 0o644)
    (home.settings / ".git").mkdir()
    assert [project.name for project in home.projects()] == ["api", "web"]


def test_a_new_namespace_gets_the_default_settings_once(tmp_path: Path):
    home = Home(tmp_path / "new", "default")
    assert home.create() is True
    assert home.shared.read_text() == SHARED
    home.shared.write_text("limits: {coders: 1}\n")
    assert home.create() is False
    assert home.shared.read_text() == "limits: {coders: 1}\n"


def test_sign_ins_are_only_readable_by_you(tmp_path: Path):
    home = Home(tmp_path, "default")
    file = home.folder / "sign-ins.json"
    assert home.sign_in("claude") is None
    home.save_sign_in("claude", "one")  # also without create()
    assert file.stat().st_mode & 0o777 == 0o600
    file.chmod(0o644)
    home.save_sign_in("other", "two")
    assert file.stat().st_mode & 0o777 == 0o600
    assert (home.sign_in("claude"), home.sign_in("other")) == ("one", "two")
    home.save_sign_in("claude", "three")
    assert (home.sign_in("claude"), home.sign_in("other")) == ("three", "two")
    assert [path.name for path in home.folder.iterdir()] == ["sign-ins.json"]


@pytest.mark.parametrize("content", [b'{"claude": "secret', b'["secret"]', b'{"claude": ["secret"]}', b"secret\xff"])
def test_damaged_sign_ins_are_refused_without_their_content(tmp_path: Path, content: bytes):
    home = Home(tmp_path, "shop")
    home.save_sign_in("claude", "one")
    file = home.folder / "sign-ins.json"
    file.write_bytes(content)
    for use in (lambda: home.sign_in("claude"), lambda: home.save_sign_in("claude", "two")):
        with pytest.raises(Damaged) as damaged:
            use()
        said = str(damaged.value)
        assert str(file) in said and "Remove it" in said and "--namespace shop" in said
        assert "secret" not in said
    assert file.read_bytes() == content


def test_namespaces_share_no_sign_in(tmp_path: Path):
    Home(tmp_path, "one").save_sign_in("claude", "secret")
    assert Home(tmp_path, "two").sign_in("claude") is None
