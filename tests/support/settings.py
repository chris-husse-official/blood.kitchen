"""Settings of a project without any files."""

from collections.abc import Collection, Mapping
from typing import Any

import yaml

from swarm_cafe.projects.settings import read_project, read_shared
from swarm_cafe.providers import REAL, Provider
from swarm_cafe.settings import Settings

ONE = {"name": "shop", "address": "https://github.com/acme/shop"}


def made(
    providers: Mapping[str, Provider] = REAL,
    *,
    shared: Mapping[str, Any] | None = None,
    gates: Mapping[str, Any] | None = None,
    adopted: Collection[str] | None = None,
    **project: Any,
) -> Settings:
    """`project`, `shared` and `gates`: what is in each file. All that is left out has its default."""
    text = yaml.safe_dump({"repositories": [ONE]} | project, sort_keys=False)
    there = read_shared(yaml.safe_dump(dict(shared or {})), providers)
    return read_project(
        "shop", text, None if gates is None else yaml.safe_dump(dict(gates)), there, providers, adopted=adopted
    )
