"""Real agents, on Sonnet with medium effort. Only `just e2e-tests` runs these tests.

In a test of one role, only that role is real. All others are scripted (tests/support/scripted_agent.py), so it's the
only one that costs anything, and what it gets to see is the same each time.
"""

import os
import secrets
import threading
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

import pytest
import yaml

from swarm_cafe.core.inputs import StoryText
from swarm_cafe.home import Home
from swarm_cafe.providers import REAL
from swarm_cafe.runner.ask_model import ask_model
from swarm_cafe.runner.containers import Container
from swarm_cafe.settings import Tools
from swarm_cafe.workflow.types import OWNER
from tests.docker.conftest import own_namespace
from tests.repo.conftest import Project
from tests.support import shop
from tests.support.machines_sign_in import FILE, VARIABLE, NoSignIn, only_in_memory, token
from tests.support.swarms import SECRET, TEAM, SwarmUnderTest

MODEL = "sonnet medium"
ROLES = {**TEAM, "Ada": "coder"}
NO_PROJECT = Tools("debian:trixie-slim", (), {})
type Asks = Callable[[str], str]


@pytest.fixture
def sign_in(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """As a variable, and read anew for each test. It's in no file but the one it comes from."""
    lasts = request.node.get_closest_marker("lasts")
    minutes = timedelta(minutes=lasts.args[0] if lasts else 20)
    try:
        found = token(os.environ, FILE, datetime.now(UTC), minutes)
    except NoSignIn as none:
        pytest.fail(str(none), pytrace=False)
    only_in_memory(monkeypatch, "claude")
    return {VARIABLE: found}


@pytest.fixture(scope="session")
def without_project(tmp_path_factory: pytest.TempPathFactory) -> Generator[tuple[Home, Container]]:
    """Where `asks` asks."""
    with own_namespace() as (containers, name):
        home = Home(tmp_path_factory.mktemp("asked"), name)
        home.create()
        containers.build(NO_PROJECT)
        container = containers.begin("asked", home.agents / "asked", ())
        try:
            yield home, container
        finally:
            container.stop()


@pytest.fixture
def asks(without_project: tuple[Home, Container], sign_in: dict[str, str]) -> Asks:
    """Gives back what a model answers to one short request, on Sonnet with low effort."""
    home, container = without_project
    provider = REAL["claude"]

    def ask(request: str) -> str:
        number = f"asked-{secrets.token_hex(4)}"
        who = (provider.cheapest, provider, sign_in[VARIABLE])
        where = (home, NO_PROJECT, container, home.root / f"{number}.ndjson")
        said = ask_model(request, number, *who, *where, lambda: datetime.now(UTC), threading.Event())
        assert isinstance(said, str), said
        return said

    return ask


class RealTeam(SwarmUnderTest):
    def until(self, condition: Callable[[], object], seconds: float | None = None) -> None:
        """Doesn't go on without a provider: a usage limit can last for hours."""

        def happened() -> object:
            waiting = self.core.providers_waiting()
            assert "claude" not in waiting, f"Claude can't be used now: {waiting['claude']}, {self.says}"
            return condition()

        super().until(happened, seconds)

    def until_handed_in(self, role: str, ticket: int | None = None) -> None:
        """What the first run of this role for the ticket was for. Without a ticket, it's one in the chat."""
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
def opens(tmp_path: Path, sign_in: dict[str, str]) -> Opens:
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
                "channels": {"product": ["Pam"], "dev": ["Dev", "Ada", "Quinn", "Cy"]},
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
