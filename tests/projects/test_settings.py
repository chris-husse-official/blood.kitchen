"""How the files with the settings belong together, and what is refused when they are read."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from swarm_cafe.home import Home
from swarm_cafe.projects.settings import (
    project_text,
    read_project,
    read_shared,
    repositories_of,
    repository_from,
    settings_of,
    usual_tools,
    with_value,
    write_project,
)
from swarm_cafe.providers import REAL
from swarm_cafe.settings import GATES_YAML, PROJECT, SHARED, Model, Person, Repository, Settings, Wrong
from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD, PRODUCT_MANAGER, QA_LEAD
from tests.support.settings import ONE, made

WEB = {"name": "web", "address": "https://github.com/acme/web"}
API = {"name": "api", "address": "ssh://git@example.com/acme/api"}


def wrong(project: str, gates: str | None = None, name: str = "shop", adopted: tuple[str, ...] = ()) -> tuple[str, ...]:
    with pytest.raises(Wrong) as found:
        read_project(name, project, gates, read_shared("", REAL), REAL, adopted=adopted)
    return found.value.problems


def project(*repositories: dict[str, Any], **others: object) -> str:
    return yaml.safe_dump({"repositories": list(repositories) or [ONE], **others})


def test_one_setting_is_changed_and_nothing_else():
    """Whatever you wrote beside it stays."""
    text = "# Mine\nrepositories:\n- name: api\n  # the old one\n\n- name: web\n# Only these\nprotected: [a]\n"
    changed = with_value(text, "repositories", [{"name": "shop"}])
    assert changed == "# Mine\nrepositories:\n- name: shop\n# Only these\nprotected: [a]\n"
    assert with_value(changed, "protected", ["b"]) == changed.replace(" [a]", "\n- b")
    assert yaml.safe_load(with_value(changed, "approval", "owner")) == yaml.safe_load(changed) | {"approval": "owner"}


@pytest.mark.rule("R8.1-2")
def test_defaults():
    shared = read_shared("", REAL)
    settings = read_project("shop", project(), None, shared, REAL)
    assert settings.name == "shop"
    assert settings.repositories == (Repository("shop", ONE["address"], "main", "rebase"),)
    assert [one.role for one in settings.employees] == [PRODUCT_MANAGER, DEV_LEAD, CODER, QA_LEAD, CI_AGENT]
    assert list(settings.team.channels) == ["general", "product", "dev", "instructions"]
    assert settings.limits == shared.limits and settings.limits.coders == 2
    assert (settings.branch_prefix, settings.author, settings.approval) == ("swarm/", None, "none")
    assert settings.tools == usual_tools()
    assert (shared.assistant, shared.importer) == (Model("claude", "sonnet", "medium"), Model("claude", "opus", "high"))
    assert (shared.slots, shared.backup) == ({"check": 1, "verify": 1}, None)


def test_the_default_files_say_the_same_as_none():
    shared = read_shared(SHARED, REAL)
    assert shared == read_shared("", REAL)
    text = PROJECT.replace("repositories: []", f"repositories: [{ONE}]")
    assert read_project("shop", text, GATES_YAML, shared, REAL) == read_project("shop", project(), None, shared, REAL)


@pytest.mark.rule("R8.5-1", "R8.5-3")
def test_the_rest_of_the_suite_needs_one_repository():
    (several,) = wrong(project(WEB, API, where="project"))
    assert "where: 'project' is for a project with one repository, since no repository's own CI has all" in several
    (elsewhere,) = wrong(project(API, where="project"))
    assert "where: 'project' is for a project on GitHub" in elsewhere
    assert made(where="project").gates["verify"].where == "project"


@pytest.mark.rule("R8.5-2")
def test_gates_yaml_says_no_where():
    (said,) = wrong(project(), "verify: {where: project}")
    assert said == "shop/gates/gates.yaml: verify.where: isn't allowed here, only you change that, in project.yaml"


@pytest.mark.rule("R9.2-1")
def test_protected_files_of_an_imported_repository():
    (said,) = wrong(project(protected=["docs/**"]))
    assert said == "shop/project.yaml: protected[0]: shop is only imported, so adopt it first"
    there = made(adopted=("shop",), protected=["docs/**"])
    assert there.protected == ("docs/**",)


def test_protected_files_of_several_repositories():
    """Each says in which one it is, and only an adopted one can have any."""
    (said,) = wrong(project(WEB, API, protected=["web/docs/**", "api/docs/**"]), adopted=("web",))
    assert "protected[1]: api is only imported, so adopt it first" in said
    (said,) = wrong(project(WEB, API, protected=["docs/**"]), adopted=("web", "api"))
    assert "protected[0]: 'docs/**' has to begin with the name of a repository, only web, api" in said


def test_name_servers_is_ignored():
    servers = "\nname_servers: ['192.168.1.1']\n"
    assert read_shared(servers, REAL) == read_shared("", REAL)
    assert read_project("shop", project() + servers, servers, read_shared("", REAL), REAL) == made(adopted=())


@pytest.mark.parametrize(
    "address", ["https://me:secret@example.com/x", "https://secret@example.com/x", "ssh://a:secret@b/x"]
)
def test_a_password_in_an_address_is_hidden(address: str):
    (said,) = wrong(project({"name": "shop", "address": address}))
    assert "repositories[0].address: there is a password in it" in said and "secret" not in said
    with pytest.raises(Wrong) as found:
        read_shared(yaml.safe_dump({"backup": address}), REAL)
    assert "backup: there is a password in it" in str(found.value) and "secret" not in str(found.value)


@pytest.mark.parametrize("address", ["/srv/shop", "file:///srv/shop", "./shop", "../shop.git"])
def test_a_folder_is_no_project(address: str):
    (said,) = wrong(project({"name": "shop", "address": address}))
    assert "repositories[0].address: a local folder can't be a project. Push it to a remote" in said


@pytest.mark.parametrize("name", ["Shop", "a_b", "-a", "a-", "a--b", "", "gates", "é", "a\n"])
def test_names(name: str):
    (of_project,) = wrong(project(), name=name)
    assert f"{name!r} can't be the name of a project" in of_project
    assert "repositories[0].name: " in wrong(project(ONE | {"name": name}))[0]


def test_two_repositories_have_two_names():
    both = made(repositories=[WEB, API | {"branch": "develop", "merge": "commit"}]).repositories
    assert both == (
        Repository("web", WEB["address"], "main", "rebase"),
        Repository("api", API["address"], "develop", "commit"),
    )
    (said,) = wrong(project(WEB, API | {"name": "web"}))
    assert "repositories[1].name: 'web' is there twice" in said
    (said,) = wrong(project(WEB, WEB | {"name": "api"}))
    assert "repositories[1]: is the same repository and branch as one before it" in said
    made(repositories=[WEB, WEB | {"name": "old", "branch": "old"}])  # two branches of one are fine


def test_what_repositories_need_of_each_other():
    settings = made(
        repositories=[WEB | {"needs": ["api"]}, API | {"needs": []}, API | {"name": "old", "branch": "old"}]
    )
    assert settings.needs == {"web": ("api",), "api": ()}
    written = repositories_of(settings.repositories)
    assert "needs" not in written[2] and tuple(map(repository_from, written)) == settings.repositories
    assert made(repositories=written).repositories == settings.repositories
    (unknown,) = wrong(project(WEB, API | {"needs": ["wbe"]}))
    assert "repositories[1].needs: there is no other repository 'wbe', only web" in unknown
    (circle,) = wrong(project(WEB | {"needs": ["api"]}, API | {"needs": ["web"]}))
    assert "repositories[0].needs: web needs api, api needs web. That is a circle" in circle
    assert "repositories[0].needs: 'api' isn't a list" in wrong(project(WEB | {"needs": "api"}, API))[0]


def test_everything_wrong_is_told_together():
    found = wrong(project(colour="red", approval="boss"), "check: {silence_minutes: 0}")
    assert [re.split(": ", one)[:2] for one in found] == [
        ["shop/gates/gates.yaml", "check.silence_minutes"],
        ["shop/project.yaml", "colour"],
        ["shop/project.yaml", "approval"],
    ]
    broken = wrong("a: [", "check: {silence_minutes: 0}")
    assert len(broken) == 2 and "shop/project.yaml: the file isn't valid YAML" in broken[1]


# ---- the files ------------------------------------------------------------------------------------------------------


def test_what_is_written_is_read(tmp_path: Path):
    home = Home(tmp_path, "default").project("shop")
    repository, ada = Repository("shop", ONE["address"], "trunk", "commit"), Person("Jörg", "joerg@example.com")
    write_project(home, project_text([repository], ada), "check: {silence_minutes: 3}", verify="just verify")
    there: Settings = settings_of(home, REAL)
    assert (there.repositories, there.author) == ((repository,), ada)
    assert (there.gates["check"].command, there.gates["verify"].command) == ("just check", "just verify")
    assert there.gates["check"].silence.total_seconds() == 180
    assert (home.settings / "gates" / "verify").stat().st_mode & 0o777 == 0o755
    assert "# any text" in (home.settings / "project.yaml").read_text()


def test_a_file_that_is_no_text(tmp_path: Path):
    home = Home(tmp_path, "default").project("shop")
    write_project(home, project())
    (home.settings / "gates" / "check").write_bytes(b"\xff")
    with pytest.raises(Wrong, match="^shop/gates/check: the file isn't text in UTF-8$"):
        settings_of(home, REAL)
