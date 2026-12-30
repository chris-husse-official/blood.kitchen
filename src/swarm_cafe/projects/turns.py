"""How the projects share the coders: there is one maximum for all, and whoever has work gets the next one in turn."""

from collections.abc import Collection

from swarm_cafe.scheduler.plan import in_turn


class Turns:
    def __init__(self, coders: int, projects: Collection[str] = ()):
        """`coders`: how many may work at once, in all projects together."""
        self._coders = coders
        self._busy: dict[str, int] = {}
        self._waiting: set[str] = set()  # who has work for one more coder. One that wasn't looked at yet can have it
        self._last: str | None = None  # who got one last
        for project in projects:
            self.comes(project)

    def comes(self, project: str) -> None:
        self._busy[project] = 0
        self._waiting.add(project)

    def gone(self, project: str) -> None:
        self._busy.pop(project, None)
        self._waiting.discard(project)

    def coders(self, project: str) -> int:
        """How many it may still start now. Only one when others wait too, and then it's their turn."""
        free = max(self._coders - sum(self._busy.values()), 0)
        others = self._waiting - {project}
        if not others or free == 0:
            return free
        return int(self.next([*others, project]) == project)

    def next(self, waiting: Collection[str]) -> str | None:
        """The one after whoever had the last turn."""
        return next(iter(in_turn(waiting, self._last)), None)

    def looked(self, project: str, *, busy: int, waits: bool, took: bool) -> None:
        """What came of its turn. `busy`: its coders that work now. `waits`: it could start one more. `took`: it has
        started one, or an epic."""
        self._busy[project] = busy
        (self._waiting.add if waits else self._waiting.discard)(project)
        if took:
            self._last = project
