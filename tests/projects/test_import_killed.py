"""The swarm is killed at each point of the end of an import, and that ends as it would have without it."""

import shutil
from collections.abc import Callable, Generator
from pathlib import Path

import pytest

from tests.projects.test_importing import BOTH, POINTER, project, ready, tries
from tests.support.killed import the_same_after_each_kill
from tests.support.projects import Together, running
from tests.support.swarms import HOLD, gives

FAILS = f'{gives("failing.json", {"tests": ["test_velvet"]})}\nswarm failing "$HOME/failing.json"'
# what the first agent finds, and what another one would, which nobody may ever ask
FOUND = {"missing": ["Who approves a merge?"], "branch_prefix": "feature/"}
OTHER = tries(missing=["Who else?"], requirements="Something else, says README.md", tests=False)


def is_ready(repositories: int) -> Callable[[Together], object]:
    def over(there: Together) -> bool:
        if not there.is_open("shop") or list(there.home.imports.glob("*")):
            return False
        one = there["shop"]
        asked = any("Who approves" in text for _, text in one.said("#general"))
        return asked and len(there.shown("shop").repositories) == repositories

    return over


@pytest.fixture
def there(tmp_path: Path) -> Generator[Together]:
    there = Together(tmp_path)
    there.sign_in()
    with running(there):
        yield there


SAVED = ("file done.json", "update-ref refs/swarm/putting", "the first epic", "in the chat: requirements", "told: imp")


@pytest.mark.rule("R9.3-1", "R9.3-4")
@pytest.mark.long
def test_a_new_project_is_saved(there: Together):
    there.imports(project(there, broken="yes"), script=f"{tries(**FOUND)}\n{FAILS}\nnext run\n{OTHER}")
    the_same_after_each_kill(there, lambda point: point == "file done.json", is_ready(1), *SAVED, "file repo.git")


@pytest.mark.rule("R9.3-1", "R9.3-4", "R9.3-5")
@pytest.mark.long
def test_a_repository_that_is_added_is_saved(there: Together):
    found = tries(verify="cd api\nsh verify.sh", needs=BOTH, **FOUND)
    there.imports(project(there), script=f"{tries()}\nnext run\n{found}\n{FAILS}\nnext run\n{OTHER}")
    ready(there)
    there.extends("shop", project(there, "api", broken="yes"))
    the_same_after_each_kill(there, lambda point: point == "file done.json", is_ready(2), *SAVED, "file repo-api.git")


@pytest.mark.rule("R9.4-4")
@pytest.mark.long
def test_what_you_changed_meanwhile_is_still_there(there: Together):
    """The gates are tried again with it, and the requirements stay."""
    both = tries(check="cd shop\nsh check.sh # both", needs=BOTH, **FOUND)
    lines = [tries(), f"{HOLD}\n{tries(verify='cd api\nsh verify.sh', needs=BOTH, **FOUND)}", both]
    there.imports(project(there), script="\nnext run\n".join(lines))
    ready(there)
    there.extends("shop", project(there, "api"))
    there.until_held()
    settings = there.home.project("shop").settings
    (settings / "gates" / "check").write_text("sh shop/check.sh # by hand\n")
    with (settings / "requirements.md").open("a") as file:
        file.write("- Velvet approves (the owner)\n")
    there.let_go()
    the_same_after_each_kill(there, lambda point: point == "file last.json", is_ready(2), "file last.json", *SAVED[:2])
    assert (settings / "gates" / "check").read_text() == "cd shop\nsh check.sh # both\n"
    assert (settings / "requirements.md").read_text().count("Velvet") == 1


@pytest.mark.parametrize("later", [False, True])
def test_an_import_that_failed_waits_for_you(there: Together, later: bool):
    """You're told once, and your answer begins it again."""
    first = f"{tries()}\nnext run\n" if later else ""
    then = tries(needs=BOTH) if later else tries()
    there.imports(project(there), script=f"{first}swarm give-up 'No password'\nnext run\n{then}")
    if later:
        ready(there)
        there.extends("shop", project(there, "api"))

    def over(there: Together) -> bool:
        return any("No password" in text for text in there.told()) and (
            there.is_open("shop") if later else there.states()["shop"] == "import_failed"
        )

    the_same_after_each_kill(there, lambda point: point == "file failed", over, "told: import_failed")
    there.asks("Again", there.thread_of("import_failed shop"))
    there.until(lambda: there.is_open("shop") and len(there.shown("shop").repositories) == 1 + later)


@pytest.mark.parametrize("later", [False, True])
def test_a_repository_that_is_refused(there: Together, monkeypatch: pytest.MonkeyPatch, later: bool):
    if later:
        there.imports(project(there), script=tries())
        ready(there)
    program = shutil.which
    monkeypatch.setattr("shutil.which", lambda name: None if name == "git-lfs" else program(name))
    pictures = project(there, "pictures", **{".gitattributes": "*.png filter=lfs\n", "one.png": POINTER})
    if later:
        there.extends("shop", pictures)
    else:
        there.imports(pictures, name="pictures")

    def over(there: Together) -> bool:
        gone = "pictures" not in there.states() and not list(there.home.imports.glob("*"))
        told = any("sudo apt install git-lfs" in text for text in there.told())
        return gone and told and (not later or there.is_open("shop"))

    first = "told: not added" if later else "pictures is deleting"
    the_same_after_each_kill(there, lambda point: point.startswith(first), over, "told: not added")


def test_archived_while_it_is_saved(there: Together):
    """Unarchived, the rest is saved, and nobody looks for it again."""
    there.imports(project(there, broken="yes"), script=f"{tries(**FOUND)}\n{FAILS}\nnext run\n{OTHER}")
    there.until(there.home.project("shop").importing.done.exists)
    there.outer.archive("shop")
    there.until(lambda: not there.tick())
    assert there.states() == {"shop": "archived"}
    there.restart()
    assert there.outer.unarchive("shop") is None
    there.until(lambda: is_ready(1)(there))
    assert len(there.requests_of_import("shop")) == 1 and "first epic" in "".join(there.told())
    assert len(there["shop"].all("SELECT id FROM ticket WHERE level = 'epic'")) == 1
