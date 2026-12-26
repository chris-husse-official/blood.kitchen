"""The command `swarm` of an agent: it asks the swarm over the socket of its run, and prints the answer.

What a command means and who may use it is decided there, so nothing in here protects anything.
"""

import json
import os
import socket
import sys
from typing import Any

LARGEST = 1 << 20  # bytes of a file


def ask(verb: str, **arguments: object) -> dict[str, Any]:
    """The answer: whether it's `ok`, its `text`, and whether the run `ends` with it."""
    with socket.socket(socket.AF_UNIX) as there:
        there.connect(os.environ["SWARM_SOCKET"])
        line = json.dumps({"verb": verb, "arguments": arguments}, ensure_ascii=False) + "\n"
        try:
            there.sendall(line.encode("utf-8", "replace"))
        except (BrokenPipeError, ConnectionResetError):
            pass  # it was refused before it was read to its end, and the answer says why
        with there.makefile("rb") as answer:
            said = answer.readline()
    if not said:
        raise ConnectionError("the swarm has stopped, or this run is over")
    return json.loads(said)


def files(words: list[str]) -> dict[str, str]:
    """What is in the files that these words name. Which of them are meant as files is decided there too."""
    found: dict[str, str] = {}
    options = [word.partition("=")[2] for word in words if word.startswith("--")]  # `--name=file`
    for word in (*words, *options):
        if os.path.isfile(word) and os.path.getsize(word) <= LARGEST:
            with open(word, encoding="utf-8", errors="replace") as file:
                found[word] = file.read()
    return found


def main(words: list[str]) -> int:
    try:
        answer = ask(words[0] if words else "help", words=words[1:], files=files(words[1:]))
    except OSError as error:
        print(f"The swarm doesn't answer: {error}", file=sys.stderr)
        return 1
    print(answer["text"], file=sys.stdout if answer["ok"] else sys.stderr)
    return 0 if answer["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
