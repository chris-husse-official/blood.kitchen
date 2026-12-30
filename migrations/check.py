"""What `check` says about the versions of the schema: `python -m migrations.check`. It needs no Java.

The schema has to be that of the last version, and every version has to have the proof that was made for it. One that is
in main stays as it is, since a swarm may have run it. Only before its release may another one replace it.

CQL and E have to be in the repository too. When one is missing, it's downloaded there.
"""

import os
import re
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import yaml

from ci.release import newest
from migrations.prove import fits
from migrations.tools import ROOT, ToolsFailed, files
from swarm_cafe.store.versions import CHAIN, SHARED_CHAIN, Chain, joined, shape_of, tokens

_FOLDER = ROOT / "tests/migrations/example"
EXAMPLE = Chain(_FOLDER, _FOLDER / "schema.sql")  # what could come after version 1, treated like our own ones

# all that makes, runs, proves or tries a migration, from the root of the repository. The rest of the swarm's code is
# left out on purpose, though the recorded epics go on with it: docs/architecture/testing.md, section 8
TOUCHES = [
    str(CHAIN.folder.relative_to(ROOT)),
    str(SHARED_CHAIN.folder.relative_to(ROOT)),
    "tests/migrations",  # the example, the recorded databases and the tests
    "migrations",
    "tests/store/test_migrating.py",  # the tests of the example use it
    "tests/support",  # it records the databases, and plays the epic on in them
    "checks/download.py",
    "checks/run.py",  # it runs the parts of the job
    "src/swarm_cafe/chat/search.py",  # a migration fills the search index with it
    "src/swarm_cafe/store/migrating.py",
    "src/swarm_cafe/store/versions.py",
]

NO_MAIN = "Git can't compare this branch with origin/main. Run `git fetch origin` first"

type Git = Callable[[list[str]], str]  # runs it in the root of the repository, and raises when it fails


def problems(chain: Chain, git: Git) -> list[str]:
    numbers = chain.numbers()
    if not numbers:
        return [f"{chain.folder} has no versions"]
    found = _changed_schema(chain, numbers[-1])
    for number in numbers[1:]:
        found += [f"{chain.folder}: version {number} isn't proved. {reason}" for reason in fits(chain, number)]
    start = left_main(git)
    if start is None:
        return [*found, NO_MAIN]
    return found + _changed_in_main(chain, git, start)


def touched(git: Git) -> bool:
    """Whether this branch adds, changes or removes a migration, or changes what runs, proves or tries them."""
    start = left_main(git)
    if start is None:
        return True  # nothing shows that it doesn't
    changed = git(["diff", "--name-only", start, "--", *TOUCHES])
    return bool(changed or git(["ls-files", "--others", "--exclude-standard", "--", *TOUCHES]))


def left_main(git: Git) -> str | None:
    """Where the branch left main. What came to main later is no change of the branch."""
    try:
        return git(["merge-base", "origin/main", "HEAD"]).strip()
    except subprocess.CalledProcessError:
        return None


def last_in_main(chain: Chain, number: int, git: Git, start: str) -> str:
    """The last commit up to `start` that added or changed this version. Empty when main never had it."""
    path = chain.folder.resolve() / f"{number:04}.sql"
    return git(["log", "-1", "--diff-filter=AM", "--format=%H", start, "--", str(path)]).strip()


def _changed_schema(chain: Chain, last: int) -> list[str]:
    try:
        if shape_of(chain.schema.read_text(encoding="utf-8")) == shape_of(chain.snapshot(last)):
            return []
    except sqlite3.Error as error:
        return [f"SQLite can't read {chain.schema} or the snapshot of version {last}: {error}"]
    return [f"{chain.schema} has changed since version {last}, and has no migration: run `just migration`"]


def _changed_in_main(chain: Chain, git: Git, start: str) -> list[str]:
    top = Path(git(["rev-parse", "--show-toplevel"]).strip())
    folder = chain.folder.resolve().relative_to(top.resolve()).as_posix()

    def files(commit: str) -> list[str]:
        return [Path(path).name for path in git(["ls-tree", "--name-only", commit, f"{folder}/"]).splitlines()]

    def numbers(commit: str) -> set[int]:
        return {int(name[:4]) for name in files(commit) if re.fullmatch(r"\d{4}\.sql", name)}

    found: list[str] = []
    in_main, now = numbers(start), set(chain.numbers())
    for number in sorted(now):
        commit = start if number in in_main else last_in_main(chain, number, git, start)
        if not commit:
            continue
        saved = [name for name in files(commit) if name.startswith(f"{number:04}.") and not name.endswith(".json")]
        changed = [name for name in saved if not _same(chain.folder / name, git(["show", f"{commit}:{folder}/{name}"]))]
        if changed and number in in_main:
            found.append(
                f"{chain.folder}: version {number} is in main, where a swarm may have run it, and {', '.join(changed)} "
                "changed. Put it back. Another change of the schema gets a new number from `just migration`"
            )
        elif changed:
            found.append(
                f"{chain.folder}: version {number} was in main with something else in {', '.join(changed)}, and has "
                "been withdrawn. Its number can't be used again. Remove the version, and run `just migration`"
            )
    release = newest(git(["tag"]).splitlines())
    for number in sorted(numbers(release) - now) if release else []:
        if last_in_main(chain, number, git, start):  # else it only came to main after this branch had left
            found.append(
                f"{chain.folder}: version {number} was released with {release}, so swarms may have it, and it's gone. "
                "Put it back. If it's wrong, ask the owner"
            )
    return found


def _same(path: Path, before: str) -> bool:
    """Whether it still says the same, whatever its comments are."""
    try:
        now = path.read_text(encoding="utf-8")
        if path.suffix == ".yaml":
            return yaml.safe_load(now) == yaml.safe_load(before)
    except OSError, yaml.YAMLError:
        return False
    return joined(tokens(now)) == joined(tokens(before))


def git(arguments: list[str]) -> str:
    variables = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    done = subprocess.run(["git", *arguments], cwd=ROOT, env=variables, check=True, capture_output=True, text=True)
    return done.stdout


def main() -> int:
    try:
        files()
    except ToolsFailed as error:
        print(error)
        return 1
    found = [problem for chain in (CHAIN, SHARED_CHAIN, EXAMPLE) for problem in problems(chain, git)]
    print("\n".join(found or ["The schema has its migrations, and they have their proofs"]))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
