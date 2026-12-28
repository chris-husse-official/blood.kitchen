"""Tries a sign-in with one short request, in a container of its own. No swarm has to run for that."""

import secrets
from collections.abc import Callable
from datetime import datetime
from threading import Event

from swarm_cafe.home import Home
from swarm_cafe.providers import Provider, Trouble
from swarm_cafe.runner.ask_model import ask_model
from swarm_cafe.runner.containers import Containers, package_folders
from swarm_cafe.settings import Tools

REQUEST = "Reply with OK"


def trial(
    provider: Provider, secret: str, home: Home, tools: Tools, containers: Containers, clock: Callable[[], datetime]
) -> Trouble | None:
    """None: it works. Raises `ContainersFailed`. What is said about it is kept beside the files of the runs."""
    name = f"auth-{secrets.token_hex(4)}"
    packages, _ = package_folders(home.caches, tools)
    container = containers.begin(name, home.agents / name, packages)
    try:
        there = (home, tools, container, home.runs / f"{name}.ndjson", clock, Event())
        said = ask_model(REQUEST, name, provider.cheapest, provider, secret, *there)
    finally:
        container.stop()
    return said if isinstance(said, Trouble) else None
