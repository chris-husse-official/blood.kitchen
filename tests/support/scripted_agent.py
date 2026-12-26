"""An agent that speaks ACP over standard input, as Claude's adapter does, and does what its task's plan says.

The plan has a block that begins with ```script. Every line of it is a command for the shell, in the project's folder.
`next turn` ends what is done for one request, and `next run` what is done in one run. The last run is repeated.
`fail <JSON>` ends a turn with that error. A request without a task only shows whether the sign-in is right: any is, but
`wrong`, `busy` and `used-up`. It only needs Python, so it also runs in a container.
"""

import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

EFFORTS = ("low", "high")
# as Claude's adapter says it
SIGN_INS = {
    "wrong": {"code": -32000, "message": "Authentication required: wrong"},
    "busy": {"code": -32603, "message": "Overloaded", "data": {"errorKind": "overloaded"}},
    "used-up": {"code": -32003, "message": "You've hit your session limit"},
}


def main() -> None:
    for line in sys.stdin:
        given = json.loads(line)
        if "id" not in given or "method" not in given:
            continue
        try:
            answer = {"result": handle(given["method"], given.get("params") or {})}
        except Failed as failed:
            answer = {"error": failed.error}
        say({"id": given["id"], **answer})


class Failed(Exception):
    def __init__(self, error: dict[str, Any]):
        super().__init__(error)
        self.error = error


def handle(method: str, given: dict[str, Any]) -> dict[str, Any]:
    if method == "initialize":
        return {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}, "authMethods": []}
    if method == "session/new":
        session = str(uuid.uuid4())
        save(session, {"turns": None, "done": 0})
        return {"sessionId": session, "configOptions": options("low")}
    if method == "session/load":
        read(given["sessionId"])
        return {"configOptions": options("low")}
    if method == "session/set_config_option":
        if given["value"] not in EFFORTS:
            raise Failed({"code": -32602, "message": f"Invalid value for effort: {given['value']}"})
        return {"configOptions": options(given["value"])}
    if method == "session/prompt":
        prompt(given["sessionId"], "".join(part.get("text", "") for part in given["prompt"]))
        return {"stopReason": "end_turn"}
    raise Failed({"code": -32601, "message": f"Method not found: {method}"})


def options(effort: str) -> list[dict[str, Any]]:
    choices = [{"value": one, "name": one} for one in EFFORTS]
    return [{"id": "effort", "name": "Effort", "type": "select", "currentValue": effort, "options": choices}]


def prompt(session: str, text: str) -> None:
    there = read(session)
    if there["turns"] is None and "# Task " not in text:
        error = SIGN_INS.get(os.environ["SCRIPTED_SIGN_IN"])
        if error:
            raise Failed(error)
        return
    if there["turns"] is None:  # the first request has the task
        there["turns"] = turns(text)
    todo = there["turns"][there["done"]] if there["done"] < len(there["turns"]) else []
    there["done"] += 1
    save(session, there)
    for line in todo:
        if line.startswith("fail "):
            raise Failed(json.loads(line.removeprefix("fail ")))
        done = subprocess.run(["sh", "-c", line], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        said = {"type": "text", "text": f"$ {line}\n{done.stdout}(exit code {done.returncode})\n"}
        update(session, {"sessionUpdate": "agent_message_chunk", "content": said})
    cost = {"amount": 0.25 * there["done"], "currency": "USD"}
    update(session, {"sessionUpdate": "usage_update", "used": 1, "size": 100, "cost": cost})


def turns(text: str) -> list[list[str]]:
    """What this run does. Which one it is, is counted in a folder that outlives the containers."""
    ticket = re.search(r"^# Task (\d+)", text, re.MULTILINE)
    script = re.search(r"^```script\n(.*?)^```", text, re.MULTILINE | re.DOTALL)
    assert ticket and script, "the request has no task with a script"
    runs = script[1].split("next run\n")
    number = 0
    while True:
        try:
            Path(os.environ["SCRIPTED"], f"{ticket[1]}-{number}").touch(exist_ok=False)
            break
        except FileExistsError:
            number += 1
    chosen = runs[min(number, len(runs) - 1)]
    return [[line for line in turn.splitlines() if line.strip()] for turn in chosen.split("next turn\n")]


def file(session: str) -> Path:
    return Path(os.environ["HOME"], ".scripted", f"{session}.json")


def save(session: str, there: dict[str, Any]) -> None:
    file(session).parent.mkdir(parents=True, exist_ok=True)
    file(session).write_text(json.dumps(there))


def read(session: str) -> dict[str, Any]:
    try:
        return json.loads(file(session).read_text())
    except FileNotFoundError:
        raise Failed({"code": -32002, "message": "Resource not found"}) from None


def update(session: str, what: dict[str, Any]) -> None:
    say({"method": "session/update", "params": {"sessionId": session, "update": what}})


def say(message: dict[str, Any]) -> None:
    print(json.dumps({"jsonrpc": "2.0", **message}), flush=True)


if __name__ == "__main__":
    main()
