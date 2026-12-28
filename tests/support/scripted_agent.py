"""An agent that speaks ACP over standard input, as Claude's adapter does, and does what the text of its ticket says.

A ticket has a block for each role that does something of its own, which begins with its name: ```script qa_lead. Every
line of it is a command for the shell, in the project's folder. `next turn` ends what is done for one request, and
`next run` what is done in one run of this role for this ticket. The last run is repeated. `fail <JSON>` ends a turn
with that error. A role without a block says yes to everything: it starts, plans one task, builds, approves, answers.
`as usual` is what it does then.

What the owner writes can have such blocks too. A wish begins a thread in #product. Without a block for whoever answers
it, it becomes an epic. The epic and its story both get the blocks of the wish, but
```script epic qa_lead only is in the epic, and ```script story qa_lead in the story. What begins with ```script task
goes on from the story to its task, as the coder's and the QA lead's do. A follow-up only gets the coder's.

A file script-<ticket>-<role> beside this program comes before a block. A real agent that reads the ticket, or is asked
about it, then sees nothing of it.

In a block for the `model` is what it answers when it has to decide what was said: JSON with what isn't a yes, `wait`,
or the answer as it is. Without it that is yes to all, but for `asks`: nobody has asked something then. In JSON that has
`asks`, what the request doesn't ask is left out. When it's asked who has to wake up for messages, a line
`wakes: dev-lead, coder` in a message says it, and without one it's nobody. A block for the `model` works there too.

An employee that was woken up in the chat does what a block of `sh` in a new message says, when it has to answer that
message or its tag is in the line `wakes:`. `{here}` stands for the number of the message. What it has sent already in a
session that broke off isn't sent again. When it's shown a question from the merge request that came meanwhile, it does
that block too. Without a block, it answers "Fine" when it has to. For the product manager a
block ```script product_manager does the same, and "Fine" follows when it sends no message.

A request of nobody only shows whether the sign-in is right: any is, but `wrong`, `busy` and `used-up`. It only needs
Python, so it also runs in a container.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

TYPE_CHECKING = False  # loading `typing` takes long, and this starts for each command, as do the imports in functions
if TYPE_CHECKING:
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
        session = os.urandom(16).hex()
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
    import subprocess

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
        todo += asked_meanwhile(done.stdout)  # which this loop comes to as well
    spent(session, 0.25 * there["done"])


def speak(session: str, text: str) -> None:
    update(session, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}})


def spent(session: str, amount: float) -> None:
    cost = {"amount": amount, "currency": "USD"}
    update(session, {"sessionUpdate": "usage_update", "used": 1, "size": 100, "cost": cost})


def decision(text: str) -> str:
    """What a model says about all that was said until now. The last thing counts."""
    import textwrap

    form = json.loads(text.strip().splitlines()[-1])
    if any(isinstance(value, list) for value in form.values()):
        return wake_ups(text, form)
    yes = {name: name != "asks" for name in form}
    last = re.split(r"^(?:The .* (?:said about the ticket|replied)|On the merge request):$", text, flags=re.MULTILINE)[
        -1
    ]
    block = re.search(r"^    ```script model\n(.*?)^    ```", last, re.MULTILINE | re.DOTALL)
    if block is None:
        return json.dumps(yes)
    return as_told(textwrap.dedent(block[1]), text, yes)


def wake_ups(text: str, nobody: dict[str, list[str]]) -> str:
    """Who has to wake up, as the new messages say it."""
    import textwrap

    chosen, scripts = dict(nobody), list[str]()
    for number, said in re.findall(r"^Message (\d+), new, .*:\n\n((?:    .*\n|\n)*)", text, re.MULTILINE):
        said = textwrap.dedent(said)
        names = re.search(r"^wakes: (.*)$", said, re.MULTILINE)
        chosen[number] = [name.strip() for name in names[1].split(",")] if names else []
        scripts += re.findall(r"^```script model\n(.*?)^```", said, re.MULTILINE | re.DOTALL)
    # counted by the script, since another message can be in the next try
    return as_told(scripts[0], scripts[0], chosen) if scripts else json.dumps(chosen)


def as_told(script: str, name: str, usual: dict[str, Any]) -> str:
    """What the block of a model says for this one of the requests with this name."""
    import hashlib

    chosen = this_run(script, f"model-{hashlib.sha256(name.encode()).hexdigest()[:16]}").strip()
    if chosen.startswith("fail "):
        raise Failed(json.loads(chosen.removeprefix("fail ")))
    if chosen == "wait":
        Path(os.environ["SCRIPTED"], "held").touch()
        while not Path(os.environ["SCRIPTED"], "go").exists():
            time.sleep(0.02)
        return json.dumps(usual)
    if not chosen.startswith("{"):
        return chosen
    said = json.loads(chosen)
    if "asks" in said:
        said = {name: value for name, value in said.items() if name in usual}
    return json.dumps(usual | said)


def turns(text: str) -> list[list[str]]:
    """What this run does. Which one it is, is counted in a folder that outlives the containers."""
    if "\n## What is new\n" in text:
        return session(text)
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


def session(text: str) -> list[list[str]]:
    """What an employee does about all that is new for it in the chat."""
    import hashlib
    import textwrap

    who, role = re.match(r"You are (.*?), an? ", text), ROLE.search(text)
    assert who and role
    manager = role[1] == "product manager"
    blocks = "sh|script product_manager" if manager else "sh"
    tag = re.sub(r"\s+", "-", who[1].casefold())
    new = text.partition("\n## What is new\n")[2].partition("\n## ")[0]
    done = text.partition("\n## What is done already\n")[2].partition("\n## ")[0]
    todo: list[list[str]] = [[]]
    for thread in re.split(r"^### ", new + "\n", flags=re.MULTILINE)[1:]:
        answer: list[str] = []
        for number, about, block in re.findall(
            r"^Message (\d+) from .*? \((new.*)\):\n\n((?:    .*\n|\n)*)", thread, re.MULTILINE
        ):
            said, must = textwrap.dedent(block), "you have to answer it" in about
            names = re.search(r"^wakes: (.*)$", said, re.MULTILINE)
            called = names is not None and tag in [name.strip() for name in names[1].split(",")]
            script = re.search(rf"^```(?:{blocks})\n(.*?)^```", said, re.MULTILINE | re.DOTALL)
            wishes = manager and thread.startswith(f"Thread {number} in #product")
            if wishes and must and script is None:
                todo[-1] += wish(said, number, done)
            elif script is not None and (must or called):
                name = f"chat-{hashlib.sha256((tag + said).encode()).hexdigest()[:16]}"
                first, *others = in_turns(this_run(script[1].replace("{here}", number), name))
                todo[-1] += [line for line in first if not is_sent(line, done)]
                todo += others
                if "```sh\n" not in said and "swarm message" not in script[1]:
                    answer = fine(number)
            elif must:  # what was written meanwhile changes nothing
                answer = fine(number)
        todo[-1] += answer
    return todo


def asked_meanwhile(shown: str) -> list[str]:
    """What it does about the questions from the merge request that it's shown instead of sending its message."""
    import textwrap

    todo: list[str] = []
    new = shown.partition("This was written meanwhile:\n")[2]
    for number, block in re.findall(r"^Message (\d+) from .*:\n\n((?:    .*\n|\n)*)", new, re.MULTILINE):
        script = re.search(r"^```sh\n(.*?)^```", textwrap.dedent(block), re.MULTILINE | re.DOTALL)
        if script is not None and f"Answer it with `swarm message {number} " in new:
            todo += in_turns(script[1].replace("{here}", number))[0]
    return todo


def fine(number: str) -> list[str]:
    return [f"swarm message {number} Fine || swarm message {number} Fine"]


def is_sent(line: str, done: str) -> bool:
    """Whether a session that broke off has sent this message."""
    import shlex

    if not line.startswith("swarm message "):
        return False
    return any(one.endswith(f": {shlex.split(line)[-1]}") for one in done.splitlines())


def wish(said: str, number: str, done: str) -> list[str]:
    """It becomes an epic, and its thread says so. What a session that broke off did isn't done again."""
    import shlex

    title = said.strip().splitlines()[0]
    story = {"title": "All of it", "text": blocks_of("story", said, without="epic"), "rules": {"1": "It works"}}
    text = blocks_of("epic", said, without="story|task")
    epic = shlex.quote(json.dumps({"title": title, "text": text, "stories": [story]}))
    file = f'"$HOME/epic-{number}.json"'
    write = [f"printf %s {epic} > {file}", f"swarm epic {file} --for {number}"]
    if re.search(rf"^- It wrote epic \d+: {re.escape(title)}$", done, re.MULTILINE):
        write = []
    say = f'swarm message {number} "It\'s epic, as you wanted. Do you agree to it?"'
    return [*write, *([] if f" in thread {number} of #" in done else [f"{say} || {say}"])]


def blocks_of(level: str, text: str, *, without: str) -> str:
    """The text for a ticket on this level, where its own blocks are like all others."""
    text = re.sub(rf"^```script (?:{without}) .*?^```\n?", "", text, flags=re.MULTILINE | re.DOTALL)
    return re.sub(rf"^```script {level} ", "```script ", text, flags=re.MULTILINE)


def says_yes(role: str, ticket: int, text: str) -> list[str]:
    import shlex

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
