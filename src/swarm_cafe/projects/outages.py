"""Tells you when a service can't be reached, once for all projects that use it, and once when that is over."""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from swarm_cafe.core.shown import as_time
from swarm_cafe.projects.store import OUTAGE, OVER, SharedStore
from swarm_cafe.runner.service import Contact, Kind, Outage, first

AWAY = timedelta(minutes=10)  # so long, a service can be away before you're told
_KEY = re.compile(rf"{OUTAGE}(away|sign-in) of (.*) since (\S+)", re.DOTALL)

type _Which = tuple[Kind, str]  # with the name of the service


@dataclass(frozen=True)
class Reached:
    """What a project knows about the services that it uses."""

    contact: Contact
    where: str  # the one that `Contact` has no name for


class Outages:
    def __init__(self, shared: SharedStore, clock: Callable[[], datetime], say: Callable[[str], None]):
        self._shared = shared
        self._clock = clock
        self._say = say
        self._told: dict[_Which, str] = {}  # the key of each that you know and that isn't over, also from before
        for key in shared.outages():
            if found := _KEY.fullmatch(key):
                self._told["sign-in" if found[1] == "sign-in" else "away", found[2]] = key

    def look(self, projects: Sequence[Reached]) -> None:
        """At a sign-in that doesn't work you're told at once, and of the rest once it has lasted. That the file with
        the sign-ins is damaged, the accounts tell you."""
        found: dict[_Which, list[Outage]] = {}
        for one in projects:
            for there in one.contact.outages():
                found.setdefault((there.kind, there.where or one.where), []).append(there)
        now = {which: replace(first(there), last=max(one.last for one in there)) for which, there in found.items()}
        for (kind, where), there in now.items():
            if there.of_all:
                continue
            if (kind, where) not in self._told and (kind == "sign-in" or there.last - there.since >= AWAY):
                key = f"{OUTAGE}{kind} of {where} since {there.since.isoformat()}"
                self._tell(key, self._about(where, there))
                self._told[kind, where] = key
        for (kind, where), key in list(self._told.items()):
            answered = any(one.contact.answered(None if one.where == where else where) for one in projects)
            if answered and not any(name == where for _, name in now):
                what = f"{where} can be reached again" if kind == "away" else f"The sign-in for {where} works again"
                self._tell(f"{OVER}{key}", f"{what}, so everything goes on.")
                del self._told[kind, where]

    def _about(self, where: str, there: Outage) -> str:
        waits = "Until then no new epic starts, and none is merged. What has started is still built"
        if there.kind == "sign-in":
            return f"The sign-in for {where} doesn't work: {there.text}. {waits}. Afterwards it goes on by itself."
        since = as_time(there.since, self._clock())
        return f"{where} can't be reached since {since}. {waits}. The swarm tries it again by itself."

    def _tell(self, key: str, text: str) -> None:
        if self._shared.tell(key, text):
            self._say(f"for you: {text}")
