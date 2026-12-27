"""Proves all migrations anew, and migrates fuzzed and recorded databases: `just prove-all-migrations [--if-touched]`.

The job `migrations` of CI runs it, and no gate does: whoever changes the schema runs `just migration`, which proves and
tries the new migration. A pull request shows it when they didn't, or when a proof was made up.

--if-touched  only when this branch touches a migration, or what runs, proves or tries them: for pull requests
"""

import argparse
import sys
from collections.abc import Sequence

from checks.run import Part, available_cores, run
from migrations.check import git, touched

PYTEST = [sys.executable, "-m", "pytest", "tests/migrations", "-n"]
PARTS = {
    # fuzzed databases, filled from what the schema says, and recorded ones, in which the scripted epic goes on
    "migration-tests": Part([*PYTEST, "4", "-m", "migrations"], 4, None, {"migrations"}),
    # every migration anew, and then what CQL has to refuse
    "proofs": Part(
        [*PYTEST, "2", "-m", "proofs"],
        8,
        None,
        {"migrations"},
        first=[sys.executable, "-m", "migrations.prove", "src/swarm_cafe/store/migrations", "tests/migrations/example"],
    ),
}


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="just prove-all-migrations", description="Proves and tries every migration.")
    parser.add_argument("--if-touched", action="store_true", help="only when this branch touches one, or their tool")
    if parser.parse_args(arguments).if_touched and not touched(git):
        print("This branch touches no migration, nor what runs, proves or tries them. There is nothing to do")
        return 0
    return run(PARTS, cores=available_cores())


if __name__ == "__main__":
    sys.exit(main())
