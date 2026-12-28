"""The folder of a namespace, with its settings, its sign-ins and everything else it keeps."""

import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import cast

from swarm_cafe.settings import DEFAULT

_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*")
_SLOTS = "slots"


class BadName(Exception):
    pass


class Damaged(Exception):
    """The file with the sign-ins can't be read. What is in it is never said."""


def remove_folder(there: Path) -> None:
    """With everything in it, but nothing behind a link."""
    there.chmod(0o700)
    for path, folders, _ in os.walk(there):
        for name in folders:
            folder = Path(path, name)
            if not folder.is_symlink():
                folder.chmod(0o700)  # some tools make their package folders read-only
    shutil.rmtree(there)


class Home:
    def __init__(self, root: Path, namespace: str):
        if not _NAME.fullmatch(namespace):
            allowed = "Use letters, digits, -, _ and ., and no . at the start"
            raise BadName(f"{namespace!r} can't be the name of a namespace. {allowed}")
        if namespace == _SLOTS:
            raise BadName(f"{namespace!r} can't be the name of a namespace. That folder belongs to all namespaces")
        self.root = root
        self.namespace = namespace

    @property
    def folder(self) -> Path:
        return self.root / self.namespace

    @property
    def option(self) -> str:
        """What a command needs to be about this namespace."""
        return "" if self.namespace == "default" else f" --namespace {self.namespace}"

    @property
    def config(self) -> Path:
        return self.folder / "config.yaml"

    @property
    def database(self) -> Path:
        return self.folder / "swarm.db"

    @property
    def copies(self) -> Path:
        """Of the database, each from before a migration. Only you remove one."""
        return self.folder / "copies"

    @property
    def runs(self) -> Path:
        return self.folder / "runs"

    @property
    def sockets(self) -> Path:
        """Versions before kept the sockets of their runs there."""
        return self.folder / "sockets"

    @property
    def agents(self) -> Path:
        """A folder for the container of each agent, with all that can be written in it beside the project's files."""
        return self.folder / "agents"

    @property
    def gates(self) -> Path:
        return self.folder / "gates"

    @property
    def repo(self) -> Path:
        """The central copy."""
        return self.folder / "repo.git"

    @property
    def folder_update(self) -> Path:
        """It's there while the project's folder is being updated, so that the next start can finish that."""
        return self.folder / "folder-update.json"

    @property
    def worktrees(self) -> Path:
        return self.folder / "worktrees"

    @property
    def owners(self) -> Path:
        """Which epic has which worktree. No container sees it."""
        return self.folder / "worktree-owners"

    @property
    def caches(self) -> Path:
        return self.folder / "cache"

    @property
    def ci_worktree(self) -> Path:
        """The one that CI has for all epics and tasks. No coder builds in it."""
        return self.folder / "ci-worktree"

    @property
    def ci_caches(self) -> Path:
        """CI's own package folders. No container but the CI agent's gets them."""
        return self.folder / "ci-cache"

    @property
    def chat(self) -> Path:
        """What you wrote in the chat with a command, as long as the swarm hasn't taken it in."""
        return self.folder / "chat"

    @property
    def merge_requests(self) -> Path:
        """What the stand-in for a service with merge requests keeps."""
        return self.folder / "merge-requests.db"

    @property
    def github(self) -> Path:
        """What was heard from GitHub, and what the swarm has done there."""
        return self.folder / "github.db"

    @property
    def slots(self) -> Path:
        """The machine's, which all namespaces share. Containers see them, so nothing else may be there."""
        return self.root / _SLOTS

    @property
    def holders(self) -> Path:
        """Who holds each slot. All namespaces share it, no container sees it, and no namespace can have this name."""
        return self.root / ".holders"

    def create(self) -> bool:
        """Whether the settings are new."""
        if self.config.exists():
            return False
        self._write(self.config, DEFAULT, 0o644)
        return True

    def remove(self) -> None:
        remove_folder(self.folder)

    def sign_in(self, provider: str) -> str | None:
        """Raises `Damaged`, and so does `save_sign_in`."""
        return self._sign_ins().get(provider)

    def save_sign_in(self, provider: str, secret: str) -> None:
        self._write(self._secrets, json.dumps({**self._sign_ins(), provider: secret}, indent=2) + "\n", 0o600)

    @property
    def _secrets(self) -> Path:
        return self.folder / "sign-ins.json"

    def _sign_ins(self) -> dict[str, str]:
        try:
            found: object = json.loads(self._secrets.read_text())
        except FileNotFoundError:
            return {}
        except ValueError:
            found = None
        if isinstance(found, dict):
            there = cast(dict[str, object], found)
            sign_ins = {name: secret for name, secret in there.items() if isinstance(secret, str)}
            if len(sign_ins) == len(there):
                return sign_ins
        again = f"Remove it, and sign in again with `swarmcafe login <provider>{self.option}`"
        raise Damaged(f"{self._secrets} is damaged. {again}")

    def _write(self, path: Path, text: str, mode: int) -> None:
        """All of it or nothing, and nobody else can read it at any moment."""
        self.folder.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(dir=self.folder, prefix=f".{path.name}-")  # with mode 0600
        try:
            with os.fdopen(handle, "w") as file:
                file.write(text)
                file.flush()
                os.fsync(file.fileno())
            os.chmod(name, mode)
            os.replace(name, path)
        except BaseException:
            os.unlink(name)
            raise
