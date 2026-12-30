"""Adopting a repository: an epic moves its gates into it, and from its merge on it has files for the swarm."""

import os
import shlex
import signal
import subprocess
import sys
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

from checks import stamp
from swarm_cafe.core import handin
from swarm_cafe.core.inputs import Input, ReadyFromImport
from swarm_cafe.projects.store import Refusal
from tests.projects.test_importing import BOTH, project, ready, tries
from tests.repo.conftest import Project
from tests.support.projects import OneOfThem, Together, running
from tests.support.swarms import HAND_IN, HOLD, does, gives, own_gates

ALL_THREE = f"{HAND_IN} --test 2=test_it --test 3=test_it"
NOTHING_LEFT = f"rm ../gates/check ../gates/verify\n{ALL_THREE}"


@pytest.fixture
def there(tmp_path: Path) -> Generator[Together]:
    """Without a project, but with an account."""
    there = Together(tmp_path)
    there.sign_in()
    with running(there):
        yield there


@pytest.fixture
def shop(there: Together) -> Project:
    """Imported, and ready."""
    made = project(there)
    there.imports(made, script=tries())
    ready(there)
    return made


def moved() -> str:
    """What a coder does to give it gates of its own."""
    texts = {name: text.replace("%", "%%").replace("\n", "\\n") for name, text in own_gates().items()}
    lines = [f"printf {shlex.quote(text)} > {name}" for name, text in texts.items()]
    return "\n".join([*lines, ALL_THREE])


def plans(there: Together, epic: int, *tasks: tuple[str, str]) -> None:
    """The dev lead makes these of its story: where each works, and what its coder does."""
    ((story,),) = there["shop"].all("SELECT id FROM ticket WHERE epic = ? AND level = 'story'", epic)
    made = [
        {
            "title": f"Task {number}",
            "text": f"```script coder\n{lines}\n```",
            "covers": [1, 2, 3],
            "repository": repository,
            "after": list(range(number)),
        }
        for number, (repository, lines) in enumerate(tasks)
    ]
    there.does("dev_lead", story, f'{gives("plan.json", {"tasks": made})}\nswarm plan "$HOME/plan.json"')


def adopted(there: Together) -> int:
    """You ask for it, and it goes through every step."""
    one = there["shop"]
    epic = there.outer.adopt("shop", "shop")
    plans(there, epic, ("shop", moved()), ("gates", NOTHING_LEFT))
    there.until(lambda: one.state(epic) == "done")
    return epic


def first_lines(one: OneOfThem, ticket: int) -> list[str]:
    """Of each gate that ran for it: which one, and what its command was."""
    logs = sorted(one.home.gates.glob(f"{ticket}-*.log"))
    return [log.read_text().splitlines()[0] for log in logs]


def folder(there: Together) -> Path:
    return there.home.project("shop").settings / "gates"


# ---- the epic -------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R9.3-2", "R4.2-3")
def test_ready_at_once_because_you_asked(there: Together, shop: Project):
    """The assistant and the product manager can both be told. The second one finds the epic that is there."""
    there.asks(f"Adopt it\n{does('swarm adopt shop\nswarm reply {here} Done')}")
    there.until(lambda: ("assistant", "Done") in there.shared.help())
    one = there["shop"]
    ((epic, story),) = one.all("SELECT epic, id FROM ticket WHERE level = 'story'")
    assert f"epic {epic}" in there.heard()
    assert one.core.not_agreed(epic) is None and one.state(epic) != "backlog"
    shown = one.core.shown(epic), one.core.shown(story)
    assert all(ticket is not None and "shop" in ticket.text for ticket in shown)
    assert shown[1] is not None and "`swarm.yaml`" in shown[1].text and "`just check`" in shown[1].text

    plans(there, epic, ("shop", HOLD))
    one.you("#product", f"Adopt it\n{does('swarm adopt shop')}")
    there.until(lambda: one.sessions("Pam") and f"epic {epic}" in one.heard_in(one.sessions("Pam")[-1]))
    assert len(one.all("SELECT 1 FROM ticket WHERE level = 'epic'")) == 1
    other = one.epic(f"echo 1 > one\n{HAND_IN}")  # which doesn't wait for it
    there.until(lambda: one.state(other) == "done")
    there.let_go()


def test_what_cannot_be_adopted(there: Together, shop: Project):
    with pytest.raises(Refusal, match="there is no repository velvet in shop, only shop"):
        there.outer.adopt("shop", "velvet")
    with pytest.raises(Refusal, match="there is no project velvet"):
        there.outer.adopt("velvet", "shop")
    epic = adopted(there)
    with pytest.raises(Refusal, match="shop is adopted already"):
        there.outer.adopt("shop", None)
    assert there["shop"].state(epic) == "done"


def test_a_cancelled_one_is_written_again(there: Together, shop: Project):
    one, first = there["shop"], there.outer.adopt("shop", None)
    assert there.outer.adopt("shop", None) == first
    one.cancel(first)
    there.until(lambda: one.state(first) == "cancelled")
    second = there.outer.adopt("shop", None)
    assert second != first and one.core.not_agreed(second) is None


def test_killed_while_it_is_written(there: Together, shop: Project):
    """The epic and that it's Ready are saved together, so none is left that waits for a yes."""
    there.close()
    code = f"from tests.projects.test_adopting import die_adopting; die_adopting({str(there.root)!r})"
    done = subprocess.run([sys.executable, "-c", code], cwd=stamp.ROOT, capture_output=True, text=True, timeout=120)
    assert done.returncode == -signal.SIGKILL, done.stdout + done.stderr
    there.open()
    one = there["shop"]
    assert one.all("SELECT id FROM ticket") == []
    epic = there.outer.adopt("shop", None)
    assert one.core.not_agreed(epic) is None


def die_adopting(root: str) -> None:
    save = handin.save

    def killed(con: Any, event: int, given: Input, *others: Any) -> None:
        if isinstance(given, ReadyFromImport):
            os.kill(os.getpid(), signal.SIGKILL)
        save(con, event, given, *others)

    handin.save = killed
    there = Together(Path(root))
    there.open()
    there.outer.adopt("shop", None)


@pytest.mark.rule("R9.3-2")
def test_it_is_tested_with_its_own_gates(there: Together, shop: Project):
    """Already before it's merged. And every step is there: the reviews, the whole suite and the merge."""
    assert not there.shown("shop").repositories[0].adopted
    epic, one = adopted(there), there["shop"]
    first, second, *_ = one.tasks(epic)  # then one for each merge
    assert all("(cd shop && just check) && sh gates/check" in line for line in first_lines(one, first))
    assert all(line.endswith(": (cd shop && just check)") for line in first_lines(one, second))
    assert any(line.startswith("verify") and "just verify" in line for line in first_lines(one, epic))
    roles = {role for (role,) in one.all("SELECT DISTINCT role FROM result WHERE kind = 'review'")}
    assert roles >= {"dev_lead", "qa_lead", "product_manager"}
    assert there.shown("shop").repositories[0].adopted
    assert "Swarm-Ticket" in shop.git("log", "-1", "--format=%B", "main")


def test_the_part_in_gates_goes_with_a_second_task(there: Together, shop: Project):
    """Then nothing but the repository says what its gates are, also after a restart."""
    adopted(there)
    assert not (folder(there) / "check").exists() and not (folder(there) / "verify").exists()
    there.restart()
    there.until(lambda: there.is_open("shop"))
    one = there["shop"]
    epic = one.epic(f"echo 1 > one\n{HAND_IN}", repositories=["shop"])
    there.until(lambda: one.state(epic) == "done")
    assert first_lines(one, one.tasks(epic)[0])[0].endswith(": (cd shop && just check)")
    assert len(there.requests_of_import("shop")) == 1


def test_an_epic_under_way_keeps_its_gates(there: Together, shop: Project):
    """Until main is brought into it."""
    one = there["shop"]
    epic = one.epic(f"{HOLD}\necho 1 > one\n{HAND_IN}", repositories=["shop"])
    there.until_held()
    adopting = there.outer.adopt("shop", None)
    plans(there, adopting, ("shop", moved()), ("gates", NOTHING_LEFT))
    there.until(lambda: one.state(adopting) == "done")
    there.let_go()
    there.until(lambda: one.state(epic) == "done")
    assert first_lines(one, one.tasks(epic)[0])[0].endswith(": sh gates/check")
    assert "just verify" in first_lines(one, epic)[-1]


def test_a_coder_may_change_swarm_yaml_under_review(there: Together):
    """It's a file like any other, and counts from the commit that has it."""
    shop = project(there, **own_gates())
    there.imports(shop, script=tries(check="", verify=""))
    ready(there)
    one = there["shop"]
    slower = f"echo 'check: {{silence_minutes: 33}}' > swarm.yaml\n{HAND_IN}"
    epic = one.epic(slower)
    there.until(lambda: one.state(epic) == "done")
    (task,) = one.tasks(epic)
    assert one.gates(task) and "33" in shop.git("show", "main:swarm.yaml")
    reviews = one.all("SELECT role FROM result WHERE kind = 'review' AND ticket = ? ORDER BY id", task)
    assert [role for (role,) in reviews] == ["dev_lead", "qa_lead"]


# ---- several repositories -------------------------------------------------------------------------------------------


@pytest.mark.rule("R9.3-3")
def test_one_adopted_and_one_imported(there: Together):
    """Both gates run. Only the adopted one shows the swarm, and only its files can be protected."""
    api, shop = project(there, "api", **own_gates()), project(there)
    there.imports(api, shop, script=tries(needs=BOTH))
    ready(there)
    one = there["shop"]
    epic = one.epic(
        *(f"echo 1 > {name}/one\n{HAND_IN}" for name in ("api", "shop")), chained=True, repositories=["api", "shop"]
    )
    there.until(lambda: one.state(epic) == "done")
    for ticket in (*one.tasks(epic), epic):
        assert all(
            "(cd api && just " in line and line.endswith(("sh gates/check", "sh gates/verify"))
            for line in first_lines(one, ticket)
        )
    assert "Swarm-Ticket" in api.git("log", "-1", "--format=%B", "main")
    assert "Swarm" not in shop.git("log", "--format=%B", "main")
    assert [one.adopted for one in there.shown("shop").repositories] == [True, False]

    file = there.home.project("shop").settings / "project.yaml"
    before = file.read_text()
    for name, state in (("shop", "wrong"), ("api", "ready")):
        there.close()
        file.write_text(before.replace("protected: []", f"protected: [{name}/docs/design/**]"))
        there.open()
        assert there.states() == {"shop": state}
    one = there["shop"]
    assert any("shop is only imported, so adopt it first" in text for text in there.told())
    lines = f"echo mine > api/docs/design/T1.md\n{HAND_IN}\ngit -C api checkout docs\necho 2 > api/two\n{HAND_IN}"
    epic = one.epic(lines, repositories=["api"])
    there.until(lambda: one.state(epic) == "done")
    assert "api/docs/design/T1.md is protected" in one.heard(one.tasks(epic)[0])


# ---- and back -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("while_it_runs", [True, False])
def test_swarm_yaml_taken_out_again(there: Together, while_it_runs: bool):
    """The import runs again, once."""
    shop = project(there, **own_gates())
    there.imports(shop, script=f"{tries(check='', verify='')}\nnext run\n{tries()}")
    ready(there)
    if not while_it_runs:
        there.close()
    shop.git("rm", "--quiet", "swarm.yaml")
    shop.git("commit", "--quiet", "-m", "Without the swarm")
    if while_it_runs:
        there["shop"].epic(f"echo 1 > one\n{HAND_IN}")  # for which main is fetched
    else:
        there.open()
    there.until(lambda: (folder(there) / "check").exists() and there.is_open("shop"))
    assert (folder(there) / "check").read_text() == "cd shop\nsh check.sh\n"
    assert not there.shown("shop").repositories[0].adopted
    there.restart()
    there.until(lambda: there.is_open("shop"))
    for _ in range(20):
        there.tick()
    assert len(there.requests_of_import("shop")) == 2
    assert not (there.home.folder / "imports" / "shop").exists()
