"""What the swarm has to know about a provider of models. Everything else about it is ACPX's job."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol

from swarm_cafe.settings import Model


@dataclass(frozen=True)
class Trouble:
    """Why a provider doesn't work for us right now, which isn't the agent's fault."""

    kind: Literal["usage_limit", "sign_in", "passing"]
    text: str
    until: datetime | None  # when a usage limit is over, if the provider says it


class Provider(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def models(self) -> tuple[str, ...]: ...

    @property
    def efforts(self) -> tuple[str, ...]: ...

    @property
    def secret_variable(self) -> str:
        """The environment variable that gives an agent its sign-in."""
        ...

    @property
    def how_to_sign_in(self) -> str:
        """Where you get what `swarmcafe auth` asks for."""
        ...

    @property
    def cheapest(self) -> Model:
        """What a new sign-in is tried with."""
        ...

    def agent(self, model: Model) -> list[str]:
        """What goes between `acpx --approve-all --format json --json-strict` and the verb."""
        ...

    def trouble(self, line: Mapping[str, Any]) -> Trouble | None:
        """What a line of ACPX's output says about the provider, if it says something."""
        ...


from swarm_cafe.providers.claude import Claude  # noqa: E402  it needs `Trouble` from above

REAL: dict[str, Provider] = {"claude": Claude()}
