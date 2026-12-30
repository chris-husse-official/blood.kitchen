"""Starts an agent through ACPX and passes on everything it says: agent.py <effort, or ''> <what ACPX needs for it>…

The swarm says what the agent is asked. After each turn it says how it goes on: with another request, or not at all.
With the variable SWARM_GOES_ON, its session was put back into the home of this container, and goes on.
"""

import os
import subprocess
import sys
import tempfile

import swarm  # it's beside this file

ACPX = ["acpx", "--approve-all", "--format", "json", "--json-strict"]
SESSION = "run"
LONGEST = 1_000_000  # characters of a line that go through the socket


def main(arguments: list[str]) -> int:
    effort, *agent = arguments
    is_new = not os.environ.get("SWARM_GOES_ON")
    code = _run([*ACPX, *agent, "sessions", "new", "--name", SESSION]) if is_new else 0
    if code == 0 and effort and is_new:  # one that goes on has it already
        code = _run([*ACPX, *agent, "set", "effort", effort, "-s", SESSION])
    request = swarm.ask("request")["text"]
    while True:
        if code == 0:
            code = _run([*ACPX, *agent, "prompt", "-s", SESSION, "-f", "-"], request)
        answer = swarm.ask("turn-ended", code=code)
        if answer["ends"]:
            return 0
        request = answer["text"]


def _run(command: list[str], text: str = "") -> int:
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as given:
        given.write(text)
        given.seek(0)
        with subprocess.Popen(
            command,
            stdin=given,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
        ) as process:
            assert process.stdout is not None
            for line in process.stdout:
                line = line.rstrip("\n")
                if len(line) > LONGEST:
                    print(line, flush=True)  # the swarm reads this too
                else:
                    swarm.ask("line", text=line)
    return process.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
