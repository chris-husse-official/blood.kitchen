"""An agent that speaks ACP over standard input, as Claude's adapter does, and does what the text of its ticket says.

A ticket has a block for each role that does something of its own, which begins with its name: ```script qa_lead. Every
line of it is a command for the shell, in the project's folder. `next turn` ends what is done for one request, and
`next run` what is done in one run of this role for this ticket. The last run is repeated. `fail <JSON>` ends a turn
with that error. A role without a block says yes to everything: it starts, plans one task, builds, approves, answers.
`as usual` is what it does then.

What the owner says can have such blocks too. In one for the product manager is what they do with that message. Without
it a wish becomes an epic, and other messages get no answer. The epic and its story both get the blocks of the wish, but
```script epic qa_lead only is in the epic, and ```script story qa_lead in the story. What begins with ```script task
goes on from the story to its task, as the coder's and the QA lead's do. A follow-up only gets the coder's.

A file script-<ticket>-<role> beside this program comes before a block. A real agent that reads the ticket, or is asked
about it, then sees nothing of it.

In a block for the `model` is what it answers when it has to decide what was said: JSON with what isn't a yes, `wait`,
or the answer as it is. Without it that is yes to all.

A request of nobody only shows whether the sign-in is right: any is, but `wrong`, `busy` and `used-up`. It only needs
Python, so it also runs in a container.
"""

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import textwrap
import time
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
ROLE = re.compile(r"^You are .*?, an? ([\w ]+?) in a team")


def main() -> None:
    for line in sys.stdin:
        said = answer(json.loads(line))
        if said is not None:
            say(said)


def answer(given: dict[str, Any]) -> dict[str, Any] | None:
    """What is said in the end. None: nobody asked anything. acpx.py uses this too."""
    if "id" not in given or "method" not in given:
        return None
    try:
        return {"id": given["id"], "result": handle(given["method"], given.get("params") or {})}
    except Failed as failed:
        return {"id": given["id"], "error": failed.error}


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
    if there["turns"] is None and not ROLE.search(text):
        error = SIGN_INS.get(os.environ["SCRIPTED_SIGN_IN"])
        if error:
            raise Failed(error)
        if "\n## Your answer\n" in text:
            speak(session, decision(text))
            spent(session, 0.25)
        return
    if there["turns"] is None:  # the first request has the ticket
        there["turns"] = turns(text)
    todo = there["turns"][there["done"]] if there["done"] < len(there["turns"]) else []
    there["done"] += 1
    save(session, there)
    for line in todo:
        if line.startswith("fail "):
            raise Failed(json.loads(line.removeprefix("fail ")))
        done = subprocess.run(["sh", "-c", line], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        speak(session, f"$ {line}\n{done.stdout}(exit code {done.returncode})\n")
    spent(session, 0.25 * there["done"])


def speak(session: str, text: str) -> None:
    update(session, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}})


def spent(session: str, amount: float) -> None:
    cost = {"amount": amount, "currency": "USD"}
    update(session, {"sessionUpdate": "usage_update", "used": 1, "size": 100, "cost": cost})


def decision(text: str) -> str:
    """What a model says about all that was said until now. The last thing counts."""
    yes = dict.fromkeys(json.loads(text.strip().splitlines()[-1]), True)
    last = re.split(r"^(?:The .* (?:said about the ticket|replied)|On the merge request):$", text, flags=re.MULTILINE)[
        -1
    ]
    block = re.search(r"^    ```script model\n(.*?)^    ```", last, re.MULTILINE | re.DOTALL)
    if block is None:
        return json.dumps(yes)
    chosen = this_run(textwrap.dedent(block[1]), f"model-{hashlib.sha256(text.encode()).hexdigest()[:16]}").strip()
    if chosen.startswith("fail "):
        raise Failed(json.loads(chosen.removeprefix("fail ")))
    if chosen == "wait":
        Path(os.environ["SCRIPTED"], "held").touch()
        while not Path(os.environ["SCRIPTED"], "go").exists():
            time.sleep(0.02)
        return json.dumps(yes)
    return json.dumps(yes | json.loads(chosen)) if chosen.startswith("{") else chosen


def turns(text: str) -> list[list[str]]:
    """What this run does. Which one it is, is counted in a folder that outlives the containers."""
    if "\n## The new messages\n" in text:
        return messages(text)
    who, ticket = ROLE.search(text), re.search(r"^# (?:Epic|Story|Task) (\d+): ", text, re.MULTILINE)
    assert who and ticket, "the request has no ticket"
    role = who[1].lower().replace(" ", "_")
    own = text.partition("\n## It's part of story ")[0]  # the blocks there are for those who work on the story
    script = re.search(rf"^```script {role}\n(.*?)^```", own, re.MULTILINE | re.DOTALL)
    usual = says_yes(role, int(ticket[1]), text)
    beside = Path(os.environ["SCRIPTED"], f"script-{ticket[1]}-{role}")
    if beside.exists():
        lines = beside.read_text()
    elif script is not None:
        lines = script[1]
    else:
        return [usual]
    todo = in_turns(this_run(lines, f"{ticket[1]}-{role}"))
    return [[one for line in turn for one in (usual if line == "as usual" else [line])] for turn in todo]


def this_run(script: str, name: str) -> str:
    """The part for this one of the runs with this name."""
    runs = script.split("next run\n")
    number = 0
    while True:
        try:
            Path(os.environ["SCRIPTED"], f"{name}-{number}").touch(exist_ok=False)
            break
        except FileExistsError:
            number += 1
    return runs[min(number, len(runs) - 1)]


def in_turns(script: str) -> list[list[str]]:
    return [[line for line in turn.splitlines() if line.strip()] for turn in script.split("next turn\n")]


def messages(text: str) -> list[list[str]]:
    """What the product manager does with what the owner said. What a run did that broke off isn't done again."""
    new = text.partition("\n## The new messages\n")[2].partition("\n## ")[0]
    done = text.partition("\n## What is done already\n")[2].partition("\n## ")[0]
    todo: list[list[str]] = [[]]
    for about, block in re.findall(r"^The owner(.*):\n\n((?:    .*\n|\n)*)", new + "\n", re.MULTILINE):
        said = textwrap.dedent(block).strip()
        script = re.search(r"^```script product_manager\n(.*?)^```", said, re.MULTILINE | re.DOTALL)
        if script is not None:
            name = f"messages-{hashlib.sha256(said.encode()).hexdigest()[:16]}"
            first, *others = in_turns(this_run(script[1], name))
            todo[-1] += first
            todo += others
        elif not about:
            todo[-1] += wish(said, done)
    return todo


def wish(said: str, done: str) -> list[str]:
    story = {"title": "All of it", "text": blocks_of("story", said, without="epic"), "rules": {"1": "It works"}}
    text = blocks_of("epic", said, without="story|task")
    epic = shlex.quote(json.dumps({"title": said.splitlines()[0], "text": text, "stories": [story]}))
    write = (
        [] if "- It wrote epic" in done else [f'printf %s {epic} > "$HOME/epic.json"', 'swarm epic "$HOME/epic.json"']
    )
    answer = [] if "- It said" in done else ['swarm say "It\'s epic, as you wanted. Do you agree to it?"']
    return [*write, *answer]


def blocks_of(level: str, text: str, *, without: str) -> str:
    """The text for a ticket on this level, where its own blocks are like all others."""
    text = re.sub(rf"^```script (?:{without}) .*?^```\n?", "", text, flags=re.MULTILINE | re.DOTALL)
    return re.sub(rf"^```script {level} ", "```script ", text, flags=re.MULTILINE)


def says_yes(role: str, ticket: int, text: str) -> list[str]:
    asked = re.search(r"^## Your request\n\n(\w+)", text, re.MULTILINE)
    rules = [int(number) for number in re.findall(r"^- Rule (\d+): ", text, re.MULTILINE)]
    match asked[1] if asked else "Build":
        case "Build":
            tests = "".join(f" --test {rule}=test_{rule}" for rule in rules)
            return [f"echo built >> built-{ticket}", f"swarm hand-in --message 'Build it'{tests}"]
        case "Start":
            return ["swarm start"]
        case "Review":
            return ["swarm review --text Fine"]
        case "Answer":
            return ["swarm answer 'Like this'"]
        case "Plan":
            # the epic has what its reviewers do in the epic
            roles = "coder" if re.search(r"^# Epic ", text, re.MULTILINE) else r"coder|qa_lead|task \w+"
            blocks = re.findall(rf"^```script (?:{roles})\n.*?^```", text, re.MULTILINE | re.DOTALL)
            blocks = [blocks_of("task", block, without="none") for block in blocks]
            findings = [int(number) for number in re.findall(r"^- Finding (\d+): ", text, re.MULTILINE)]
            what = "\n\n".join(["Build all of it", *blocks])
            task = {"title": f"All of {ticket}", "text": what, "covers": rules, "fixes": findings}
            plan = shlex.quote(json.dumps({"tasks": [task]}))
            return [f'printf %s {plan} > "$HOME/plan.json"', 'swarm plan "$HOME/plan.json"']
        case "Test":
            return ["rm -f broken", "swarm hand-in --fix 'Removed what was broken'"]
        case "Solve":  # both sides stay
            files = re.findall(r"^- (.+) \(yours\)$", text, re.MULTILINE)
            marks = "/^<<<<<<< /d; /^=======$/d; /^>>>>>>> /d"
            return [f"sed -i '{marks}' {shlex.join(files)}", "swarm protect --message 'Both sides'"]
        case other:
            raise AssertionError(f"nobody knows how to say yes to {other}")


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
