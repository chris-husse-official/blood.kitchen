"""The file of a run: every line of the agent as it came, and between them what the swarm did, each a line of JSON.

Only the swarm's own lines have the key `swarm`. What the next run has to know about this one is read from here.
"""

import json
import os
import threading
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, cast

HIDDEN = "•••"


class Record:
    def __init__(self, path: Path, secret: str | None = None):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        # also as it looks inside a text in JSON
        self._secrets = {secret, json.dumps(secret)[1:-1]} if secret else set[str]()
        self._lock = threading.Lock()
        self._file = path.open("a", encoding="utf-8", errors="replace")
        if self._file.tell() > 0:  # whoever wrote before may have been killed in the middle of a line
            self._file.write("\n")

    def clean(self, text: str) -> str:
        """Without the sign-in."""
        for secret in self._secrets:
            text = text.replace(secret, HIDDEN)
        return text

    def heard(self, line: str) -> dict[str, Any]:
        """What the agent said. Gives it back as it was, or {} when it's no message."""
        try:
            read = json.loads(line)
        except ValueError, RecursionError:
            read = None
        message = cast(dict[str, Any], read) if isinstance(read, dict) else {}
        # JSON may have a line break between its parts, and what follows it would read as a line of its own
        if not message or "swarm" in message or "\n" in line or "\r" in line:
            line = json.dumps({"output": line}, ensure_ascii=False)
        with self._lock:
            self._file.write(self.clean(line) + "\n")
            self._file.flush()
        return message

    def say(self, what: str, at: datetime, **values: object) -> None:
        line = json.dumps({"swarm": what, "at": at.isoformat(), **values}, ensure_ascii=False)
        with self._lock:
            self._file.write(self.clean(line) + "\n")
            self._file.flush()
            os.fsync(self._file.fileno())

    def close(self) -> None:
        with self._lock:
            self._file.close()


def last(path: Path, what: str) -> Mapping[str, Any] | None:
    """The last line of this kind that the swarm wrote."""
    found: Mapping[str, Any] | None = None
    try:
        with path.open(encoding="utf-8", errors="replace") as file:
            for line in file:
                if '"swarm"' not in line:
                    continue
                try:
                    said = json.loads(line)
                except ValueError:
                    continue  # it was killed while it wrote this
                if isinstance(said, dict) and said.get("swarm") == what:  # pyright: ignore[reportUnknownMemberType]
                    found = cast(dict[str, Any], said)
    except FileNotFoundError:
        return None
    return found


def cost_of(message: Mapping[str, Any]) -> float | None:
    """What the session has cost until now, in US dollars, if a message of the agent says it."""
    try:
        cost = message["params"]["update"]["cost"]
        return float(cost["amount"]) if cost["currency"] == "USD" else None
    except KeyError, TypeError, ValueError:
        return None


def cost(path: Path) -> float | None:
    """What a session has cost, from its file."""
    found: float | None = None
    with path.open(encoding="utf-8", errors="replace") as file:
        for line in file:
            if '"cost"' in line:
                try:
                    found = cost_of(json.loads(line)) or found
                except ValueError:
                    continue
    return found
