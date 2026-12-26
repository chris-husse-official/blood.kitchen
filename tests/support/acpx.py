"""A stand-in for ACPX, as far as inside/agent.py uses it. Like the real one, it prints all messages both ways.

Each command starts the agent again and loads the session, as ACPX does when the agent is gone. An agent that is a
Python program runs in this process: starting another one each time would take most of the time of a test.
"""

import argparse
import importlib.util
import json
import os
import re
import sys
from pathlib import Path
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
    found = importlib.util.spec_from_file_location(program.stem, program)
    assert found is not None and found.loader is not None
    module = importlib.util.module_from_spec(found)
    found.loader.exec_module(module)
    return module


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--approve-all", action="store_true", required=True)
    parser.add_argument("--format", choices=["json"], required=True)
    parser.add_argument("--json-strict", action="store_true", required=True)
    parser.add_argument("--agent", required=True)
    verbs = parser.add_subparsers(dest="verb", required=True)
    sessions = verbs.add_parser("sessions")
    sessions.add_argument("new", choices=["new"])
    sessions.add_argument("--name", required=True)
    option = verbs.add_parser("set")
    option.add_argument("key")
    option.add_argument("value")
    option.add_argument("-s", dest="name", required=True)
    prompt = verbs.add_parser("prompt")
    prompt.add_argument("-s", dest="name", required=True)
    prompt.add_argument("-f", choices=["-"], required=True)
    given = parser.parse_args()

    folder = Path(os.environ["HOME"], ".acpx")
    folder.mkdir(exist_ok=True)
    agent = Agent(given.agent)
    agent.ask("initialize", protocolVersion=1)
    if given.verb == "sessions":
        new = agent.ask("session/new", cwd=os.getcwd(), mcpServers=[])
        (folder / given.name).write_text(new["sessionId"])
        return
    session = (folder / given.name).read_text()
    agent.ask("session/load", sessionId=session, cwd=os.getcwd(), mcpServers=[])
    if given.verb == "set":
        agent.ask("session/set_config_option", sessionId=session, configId=given.key, value=given.value)
    else:
        agent.ask("session/prompt", sessionId=session, prompt=[{"type": "text", "text": sys.stdin.read()}])


if __name__ == "__main__":
    main()
