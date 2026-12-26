"""Real agents, on Sonnet with medium effort. Only `just e2e-tests` runs these tests.

In a test of one role, only that role is real. All others are scripted (tests/support/scripted_agent.py), so it's the
only one that costs anything, and what it gets to see is the same each time.
"""

import os
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any, Protocol

import pytest
import yaml

from swarm_cafe.core.inputs import StoryText
from swarm_cafe.home import Home
from swarm_cafe.providers import REAL
from swarm_cafe.workflow.types import OWNER
from tests.docker.conftest import own_namespace
from tests.repo.conftest import Project
from tests.support import shop
from tests.support.swarms import SECRET, TEAM, SwarmUnderTest

VARIABLE = "CLAUDE_CODE_OAUTH_TOKEN"
MODEL = "sonnet medium"
ROLES = {**TEAM, "Ada": "coder"}


class Hidden(dict[str, str]):
    """Pytest shows the arguments of a failed test."""

    def __repr__(self) -> str:
        return "a sign-in"


@pytest.fixture(scope="session")
def sign_in() -> Hidden:
    yours = Home(Path.home() / ".swarmcafe", "e2e")
    found = os.environ.get(VARIABLE) or yours.sign_in("claude")
    if not found:
        pytest.fail(
            f"There is no sign-in for Claude: {VARIABLE} isn't set, and {yours.folder} has none. Set the variable, or "
            "run `swarmcafe auth claude --namespace e2e`"
        )
    return Hidden({VARIABLE: found})


class RealTeam(SwarmUnderTest):
    def until(self, condition: Callable[[], object], seconds: float | None = None) -> None:
        """Doesn't go on without a provider: a usage limit can last for hours."""

        def happened() -> object:
            waiting = self.core.providers_waiting()
            assert "claude" not in waiting, f"Claude can't be used now: {waiting['claude']}, {self.says}"
            return condition()

        super().until(happened, seconds)

    def until_handed_in(self, role: str, ticket: int | None = None) -> None:
        """What the first run of this role for the ticket was for. Without a ticket, it's the one with your messages."""
        query = "SELECT how, file FROM run WHERE role = ? AND ticket IS ? ORDER BY id LIMIT 1"
        self.until(lambda: any(how for how, _ in self.all(query, role, ticket)))
        [(how, file)] = self.all(query, role, ticket)
        assert how == "handed_in", f"{self.says}\n{Path(file).read_text()[-4000:]}"

    def begun(self, title: str, text: str, *stories: StoryText) -> tuple[int, list[int]]:
        """An epic that you agreed to and that has started, and the numbers of its stories. No agent did that."""
        epic = self.agreed(text, title=title, stories=stories)
        self.start(epic)
        return epic, [row[0] for row in self.all("SELECT id FROM ticket WHERE parent = ? ORDER BY id", epic)]

    def findings(self, role: str) -> list[tuple[int, str]]:
        """What this role found: the ticket that each is on, and all that it says."""
        query = """SELECT f.ticket, f.what || char(10) || f.place || char(10) || f.fix
            FROM finding f JOIN result r ON r.id = f.event WHERE r.role = ? ORDER BY f.id"""
        return [(ticket, text) for ticket, text in self.all(query, role)]

    def asked_you(self) -> list[str]:
        """Every question that somebody asked you, or passed on to you."""
        asked = self.all("SELECT text FROM result WHERE kind = 'question' AND asked = ?", OWNER)
        return [text for (text,) in asked + self.all("SELECT text FROM passed_on WHERE to_role = ?", OWNER)]


class Opens(Protocol):
    def __call__(self, *real: str, **settings: Any) -> AbstractContextManager[RealTeam]: ...


@pytest.fixture
def opens(tmp_path: Path, sign_in: Hidden) -> Opens:
    """A swarm on the shop, in which these roles are real."""

    @contextmanager
    def open_it(*real: str, **settings: Any) -> Generator[RealTeam]:
        project = Project(tmp_path / "shop")
        project.git("rm", "--quiet", "-r", ".")
        project.save(shop.FILES, "a shop")
        with own_namespace() as (containers, name):
            home = Home(tmp_path / "home", name)
            home.create()
            usual = {
                "project": str(project.path),
                "protected": [shop.PAGE],
                "default_provider": "scripted",
                "providers": {},
                "employees": [
                    {"name": name, "role": role}
                    | (
                        {"provider": "claude", "model": MODEL}
                        if role in real
                        else {"provider": "scripted", "model": "one"}
                    )
                    for name, role in ROLES.items()
                ],
                "gates": {"check": {"command": "sh check.sh"}, "verify": {"command": "sh verify.sh"}},
                "tools": {"caches": {"SCRIPTED": "scripted"}},
            }
            home.config.write_text(yaml.safe_dump(usual | settings))
            home.save_sign_in("scripted", SECRET)
            home.save_sign_in("claude", sign_in[VARIABLE])
            there = RealTeam(home.root, containers, [], namespace=name, patience=20 * 60, real=REAL)
            there.open()
            try:
                containers.build(there.settings.tools)
                yield there
            finally:
                there.close()

    return open_it
