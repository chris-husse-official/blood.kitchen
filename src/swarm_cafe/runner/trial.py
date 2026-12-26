"""Tries a sign-in with one short request, in a container like that of an agent."""

import secrets
import shutil
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from swarm_cafe.home import Home
from swarm_cafe.providers import Provider, Trouble
from swarm_cafe.runner.containers import Containers, Job, Mount, package_folders
from swarm_cafe.runner.image import INSIDE, PYTHON, SOCKET
from swarm_cafe.runner.record import Record
from swarm_cafe.runner.tool import Reply, Request, Tool
from swarm_cafe.settings import Tools

REQUEST = "Reply with OK"
LONGEST = 120.0  # seconds


def trial(
    provider: Provider, secret: str, home: Home, tools: Tools, containers: Containers, clock: Callable[[], datetime]
) -> Trouble | None:
    """None: it works. Raises `ContainersFailed`. What is said about it is kept beside the files of the runs."""
    name = f"auth-{secrets.token_hex(4)}"
    folder = home.sockets / name
    work = folder / "work"
    work.mkdir(parents=True)
    record = Record(home.runs / f"{name}.ndjson", secret)
    trouble: Trouble | None = None
    codes: list[object] = []  # with which the request ended

    def handle(given: Request) -> Reply:
        nonlocal trouble
        match given.verb:
            case "request":
                return Reply(True, REQUEST)
            case "line":
                trouble = provider.trouble(record.heard(str(given.arguments.get("text", "")))) or trouble
                return Reply(True, "")
            case "turn-ended":
                codes.append(given.arguments.get("code"))
                return Reply(True, "", ends=True)
            case verb:
                return Reply(False, f"There is nothing to do with {verb} here.")

    def heard(line: str) -> None:
        record.heard(line)

    model = provider.cheapest
    packages, variables = package_folders(home, tools)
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
                ended = running.wait(LONGEST)
            finally:
                running.kill()
        finally:
            tool.close()
        if codes == [0]:
            record.say("ended", clock(), why="it works")
            return None
        if trouble is None:
            why = f"it didn't answer for {LONGEST:.0f} seconds" if ended is None else "the agent broke"
            trouble = Trouble("passing", f"{why}. {record.path} says more", None)
        record.say("ended", clock(), why=trouble.text)
        return replace(trouble, text=record.clean(trouble.text))
    finally:
        record.close()
        shutil.rmtree(folder, ignore_errors=True)
