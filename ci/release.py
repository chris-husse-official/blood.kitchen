"""Makes an official release of the commit that is checked out: `python -m ci.release`, in the release workflow.

Only the standard library, because the workflow runs it without the project's packages.
"""

import re
import subprocess
import sys
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime

VERSION = re.compile(r"(v\d{4}\.\d{2}\.\d{2})(?:\.(\d+))?")

Call = Callable[[list[str]], str]  # runs a command and returns what it prints, and raises when it fails


class AlreadyReleased(Exception):
    """The commit already has the tag of a release."""


def call(command: list[str]) -> str:
    return subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True).stdout


def next_version(day: date, tags: Iterable[str]) -> str:
    """The date, and from the second release of a day on also its number."""
    first = f"v{day:%Y.%m.%d}"
    versions = [found for tag in tags if (found := VERSION.fullmatch(tag))]
    numbers = [int(found[2] or 1) for found in versions if found[1] == first]
    return f"{first}.{max(numbers) + 1}" if numbers else first


def release(day: date, call: Call) -> str:
    commit = call(["git", "rev-parse", "HEAD"]).strip()
    for tag in call(["git", "tag", "--points-at", "HEAD"]).splitlines():
        if VERSION.fullmatch(tag):
            raise AlreadyReleased(f"this commit is already released as {tag}")
    version = next_version(day, call(["git", "tag", "--list"]).splitlines())
    # the tag goes to the commit that was tested, even if main has moved since
    create = ["gh", "release", "create", version, "--target", commit, "--title", f"swarm.cafe {version}"]
    call([*create, "--generate-notes", "--latest"])
    return version


def main() -> int:
    try:
        print(release(datetime.now(UTC).date(), call))
    except AlreadyReleased as refused:
        print(refused, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
