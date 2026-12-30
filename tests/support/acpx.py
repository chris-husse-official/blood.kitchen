"""A stand-in for ACPX, as far as inside/agent.py uses it. Like the real one, it prints all messages both ways.

Each command starts the agent again and loads the session, as ACPX does when the agent is gone. An agent that is a
Python program runs in this process: starting another one each time would take most of the time of a test.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

TYPE_CHECKING = False  # `typing` takes long to load, and this starts for each command
if TYPE_CHECKING:
    from typing import Any


class Agent:
    def __init__(self, command: str):
        found = re.search(r'"(/[^"]+\.py)"', command)  # the first program that it names is there on this machine
        assert found is not None, command
        self._agent = _loaded(Path(found[1]))
        self._number = 0

    def ask(self, method: str, **params: Any) -> dict[str, Any]:
        """The result. An error ends this program with exit code 1."""
        self._number += 1
        line = json.dumps({"jsonrpc": "2.0", "id": self._number, "method": method, "params": params})
        print(line, flush=True)
        answer = self._agent.answer(json.loads(line))
        assert answer is not None
        self._agent.say(answer)
        if "error" in answer:
            sys.exit(1)
        return answer["result"]


def _loaded(program: Path) -> Any:
    sys.path.insert(0, str(program.parent))
    return __import__(program.stem)


def main(words: list[str]) -> None:
    """As inside/agent.py calls it, and in no other way. `argparse` would take a quarter of the time of a whole call."""
    match words:
        case ["--approve-all", "--format", "json", "--json-strict", "--agent", command, *asked]:
            pass
        case _:
            sys.exit(f"error: these arguments aren't known here: {words}")
    folder = Path(os.environ["HOME"], ".acpx", "sessions")
    folder.mkdir(parents=True, exist_ok=True)
    match asked:
        case ["sessions", "new", "--name", name]:
            new = _begun(command).ask("session/new", cwd=os.getcwd(), mcpServers=[])
            (folder / name).write_text(new["sessionId"])
        case ["set", key, value, "-s", name]:
            agent, session = _loaded_session(command, folder / name)
            agent.ask("session/set_config_option", sessionId=session, configId=key, value=value)
        case ["prompt", "-s", name, "-f", "-"]:
            agent, session = _loaded_session(command, folder / name)
            agent.ask("session/prompt", sessionId=session, prompt=[{"type": "text", "text": sys.stdin.read()}])
        case _:
            sys.exit(f"error: these arguments aren't known here: {asked}")


def _begun(command: str) -> Agent:
    agent = Agent(command)
    agent.ask("initialize", protocolVersion=1)
    return agent


def _loaded_session(command: str, file: Path) -> tuple[Agent, str]:
    agent, session = _begun(command), file.read_text()
    agent.ask("session/load", sessionId=session, cwd=os.getcwd(), mcpServers=[])
    return agent, session


if __name__ == "__main__":
    main(sys.argv[1:])
