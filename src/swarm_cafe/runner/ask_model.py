"""One short request to a model, in a container without a project. It knows nothing about what it's for."""

import shutil
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from threading import Event
from typing import Any, cast

from swarm_cafe.home import Home
from swarm_cafe.providers import Provider, Trouble
from swarm_cafe.runner.containers import Containers, Job, Mount, package_folders
from swarm_cafe.runner.image import INSIDE, PYTHON, SOCKET
from swarm_cafe.runner.record import Record
from swarm_cafe.runner.tool import Reply, Request, Tool
from swarm_cafe.settings import Model, Tools

LOOK = 0.1  # seconds between two looks at whether it has to stop
LONGEST = 120.0  # seconds that an answer may take


def ask_model(
    request: str,
    name: str,
    model: Model,
    provider: Provider,
    secret: str,
    home: Home,
    tools: Tools,
    containers: Containers,
    record: Path,
    clock: Callable[[], datetime],
    stop: Event,
) -> str | Trouble:
    """What it answers, or why there is no answer. Raises `ContainersFailed`.

    `name`: of its container and its folder, so no other request has it. `record`: the file that keeps what is said.
    """
    folder = home.sockets / name
    work = folder / "work"
    work.mkdir(parents=True)
    kept = Record(record, secret)
    trouble: Trouble | None = None
    said: list[str] = []
    codes: list[object] = []  # with which the request ended

    def handle(given: Request) -> Reply:
        nonlocal trouble
        match given.verb:
            case "request":
                return Reply(True, request)
            case "line":
                message = kept.heard(str(given.arguments.get("text", "")))
                trouble = provider.trouble(message) or trouble
                said.append(_text(message))
                return Reply(True, "")
            case "turn-ended":
                codes.append(given.arguments.get("code"))
                return Reply(True, "", ends=True)
            case verb:
                return Reply(False, f"There is nothing to do with {verb} here.")

    def heard(line: str) -> None:
        kept.heard(line)

    packages, variables = package_folders(home.caches, tools)
    job = Job(
        name=name,
        command=(PYTHON, f"{INSIDE}/agent.py", model.effort or "", *provider.agent(model)),
        folder=work,
        mounts=(Mount(work, writable=True), *packages, Mount(folder, target=Path(SOCKET).parent)),
        variables={**variables, "SWARM_SOCKET": SOCKET},
        secrets={provider.secret_variable: secret},
    )
    try:
        tool = Tool(folder / Path(SOCKET).name, handle)
        try:
            running = containers.start(job, heard)
            try:
                started = clock()
                while (ended := running.wait(LOOK)) is None and not stop.is_set():
                    if (clock() - started).total_seconds() > LONGEST:
                        break
            finally:
                running.kill()
        finally:
            tool.close()
        if codes == [0]:
            kept.say("ended", clock(), why="it has answered")
            return kept.clean("".join(said))
        if trouble is None or stop.is_set():
            why = "the agent broke" if ended is not None else f"it didn't answer for {LONGEST:.0f} seconds"
            trouble = Trouble("passing", "it was stopped" if stop.is_set() else f"{why}. {record} says more", None)
        kept.say("ended", clock(), why=trouble.text)
        return replace(trouble, text=kept.clean(trouble.text))
    finally:
        kept.close()
        shutil.rmtree(folder, ignore_errors=True)


def _text(message: dict[str, Any]) -> str:
    """The part of its answer that is in this message."""
    try:
        update = message["params"]["update"]
        if message["method"] == "session/update" and update["sessionUpdate"] == "agent_message_chunk":
            return cast(str, update["content"]["text"])
    except KeyError, TypeError:
        pass
    return ""
