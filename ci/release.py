"""Makes an official release of the commit that is checked out: `python -m ci.release <run number>`, in the release
workflow.

Only the standard library, because the workflow runs it without the project's packages.
"""

import argparse
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime

VERSION = re.compile(r"v\d{4}\.\d{2}\.\d{2}\.\d+")

Call = Callable[[list[str]], str]  # runs a command and returns what it prints, and raises when it fails


class AlreadyReleased(Exception):
    """A release already contains the commit."""


def call(command: list[str]) -> str:
    return subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True).stdout


def version(day: date, number: int) -> str:
    return f"v{day:%Y.%m.%d}.{number}"


def release(day: date, number: int, call: Call) -> str:
    commit = call(["git", "rev-parse", "HEAD"]).strip()
    # a later release counts too: else repeating an old run would make an older commit the latest release
    for tag in call(["git", "tag", "--contains", "HEAD"]).splitlines():
        if VERSION.fullmatch(tag):
            raise AlreadyReleased(f"nothing to release: {tag} already contains this commit")
    name = version(day, number)
    # the tag goes to the commit that was tested, even if main has moved since
    create = ["gh", "release", "create", name, "--target", commit, "--title", f"swarm.cafe {name}"]
    call([*create, "--generate-notes", "--latest"])
    return name


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ci.release", description="Releases the checked-out commit.")
    parser.add_argument("number", type=int, help="the number of the workflow's run, the last part of the version")
    number = parser.parse_args(arguments).number
    try:
        print(release(datetime.now(UTC).date(), number, call))
    except AlreadyReleased as reason:
        print(reason)
    return 0


if __name__ == "__main__":
    sys.exit(main())
