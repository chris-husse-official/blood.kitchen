"""Remembers in dvc.lock with which files each heavy part last passed.

The file is committed. So a pull request can show that its heavy parts passed, without running them again: DVC compares
the hashes in it with the files. It proves nothing against somebody who edits it, which is why everything runs in full
before a change gets into main.
"""

import hashlib
import json
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from checks import stamp

LOCK = "dvc.lock"
PATIENCE = 30.0  # seconds to wait while another run in this checkout uses DVC

type Inputs = Mapping[str, Sequence[str]]  # the globs of what each part reads


class RecordsFailed(Exception):
    pass


def outdated(inputs: Inputs, root: Path = stamp.ROOT) -> dict[str, str]:
    """The parts that haven't passed with the files as they are now, and what has changed for each."""
    _write_stages(inputs, root)
    changed: dict[str, list[Any]] = json.loads(_dvc(root, "status", "--json"))
    lock = root / LOCK
    recorded = lock.read_text().splitlines() if lock.exists() else []
    return {name: _reason(changed[name], f"  {name}:" in recorded) for name in inputs if name in changed}


def save(names: Sequence[str], inputs: Inputs, root: Path = stamp.ROOT) -> None:
    """These parts have passed with the files as they are now."""
    _write_stages(inputs, root)
    _dvc(root, "commit", "--force", *names)


def _write_stages(inputs: Inputs, root: Path) -> None:
    stages: dict[str, Any] = {}
    for name, patterns in inputs.items():
        files = stamp.files(patterns, root)
        # DVC never runs this command. It notices when the command changes, but not when a file is gone
        names = hashlib.sha256("\n".join(files).encode()).hexdigest()[:16]
        stages[name] = {"cmd": f"echo {name}, {len(files)} files, {names}", "deps": files}
    text = json.dumps({"stages": stages}, indent=1)
    file = root / "dvc.yaml"
    if not file.exists() or file.read_text() != text:
        file.write_text(text)


def _reason(changes: list[Any], recorded: bool) -> str:
    if not recorded:
        return "it has no record yet"
    files = [file for change in changes if isinstance(change, dict) for file in change.get("changed deps", {})]  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
    if not files:
        return "files were removed"
    more = f" and {len(files) - 1} more" if len(files) > 1 else ""  # pyright: ignore[reportUnknownArgumentType]
    return f"{files[0]}{more} changed"


def _dvc(root: Path, *arguments: str) -> str:
    until = time.monotonic() + PATIENCE
    while True:
        done = subprocess.run([sys.executable, "-m", "dvc", *arguments], cwd=root, capture_output=True, text=True)
        if done.returncode == 0:
            return done.stdout
        said = done.stdout + done.stderr
        if "acquire lock" not in said or time.monotonic() > until:
            raise RecordsFailed(
                f"DVC failed. If {LOCK} has a conflict, take either side and run `just verify`:\n{said}"
            )
        time.sleep(0.2)
