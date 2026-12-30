"""Which epic has which folder with worktrees, and which of the folders for reading are taken.

An epic's folder has a worktree of each repository, beside each other. Whose it is, and which worktrees are finished, is
in a folder of its own. Agents can write everywhere among the worktrees, so nothing there is believed.
"""

import os
import threading
from collections.abc import Callable
from itertools import count
from pathlib import Path

from swarm_cafe.repo.git import is_folder, make_sure

_FREE = ""


class NotCheckedOut(Exception):
    """The worktree is missing, or it has something else in it than the task it was asked about."""


class Folders:
    def __init__(self, folder: Path, owners: Path):
        self.folder = folder.absolute()
        self.owned = owners.absolute()  # the files that say whose they are, and which worktrees are finished
        self.lock = threading.RLock()
        self._taken: set[Path] = set()  # those for reading that somebody has

    def ready(self, folder: Path, repository: str) -> Path:
        """The file that is there once the worktree of this repository is finished."""
        return self.owned / f"{folder.name}.{repository}.ready"

    # ---- of the epics -----------------------------------------------------------------------------------------------

    def owners(self) -> dict[Path, str]:
        """The epic of each folder. One without this file was never finished."""
        files = sorted(self.owned.glob("*.epic"), key=lambda file: int(file.stem))
        return {self.folder / file.stem: file.read_text().strip() for file in files}

    def epics(self) -> list[int]:
        return sorted(int(owner) for owner in self.owners().values() if owner != _FREE)

    def find(self, epic: int) -> Path | None:
        return next((folder for folder, owner in self.owners().items() if owner == str(epic)), None)

    def of(self, epic: int) -> Path:
        folder = self.find(epic)
        if folder is None:
            raise NotCheckedOut(f"epic {epic} has no worktree")
        return folder

    def take(self, epic: int, usable: Callable[[Path], bool], fill: Callable[[Path], None]) -> Path:
        """`usable`: whether nothing in it was replaced by something else. `fill`: makes the worktrees it lacks."""
        with self.lock:
            owners = self.owners()
            for folder, owner in owners.items():
                if owner == str(epic):
                    make_sure(folder)
                    fill(folder)
                    return folder
            for folder, owner in owners.items():
                if owner == _FREE and is_folder(folder) and usable(folder):
                    fill(folder)
                    self._give(folder, str(epic))
                    return folder
            folders = (self.folder / str(number) for number in count(1))
            folder = next(one for one in folders if one not in owners and not is_something_else(one) and usable(one))
            fill(folder)
            self._give(folder, str(epic))
            return folder

    def release(self, epic: int) -> None:
        with self.lock:
            for folder, owner in self.owners().items():
                if owner == str(epic):
                    self._give(folder, _FREE)

    def _give(self, folder: Path, owner: str) -> None:
        self.owned.mkdir(parents=True, exist_ok=True)
        new = self.owned / f".{folder.name}.new"
        new.write_text(owner)
        os.replace(new, self.owned / f"{folder.name}.epic")

    # ---- for reading ------------------------------------------------------------------------------------------------

    def take_for_reading(self) -> Path:
        """Nobody else gets it until `free`, or until the next start."""
        with self.lock:
            folders = (self.folder / f"read-{number}" for number in count(1))
            folder = next(one for one in folders if one not in self._taken)
            self._taken.add(folder)
            return folder

    def keep(self, folder: Path) -> None:
        """It was taken before the last start, and still is."""
        with self.lock:
            self._taken.add(folder)

    def free(self, folder: Path) -> None:
        with self.lock:
            self._taken.discard(folder)


def is_something_else(path: Path) -> bool:
    """Where a folder is or would be."""
    return os.path.lexists(path) and not is_folder(path)
