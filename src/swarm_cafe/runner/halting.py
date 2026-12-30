"""What is kept of an agent's session while it's halted, so that it goes on in another container.

ACPX and Claude Code find a session again by two folders in the agent's home, at the same place and with the same
working directory. Whatever is in them was written by an agent, so no link in them is followed.
"""

import json
import os
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from swarm_cafe.home import remove_folder, write_whole
from swarm_cafe.runner.containers import Container

KEPT = (Path(".acpx", "sessions"), Path(".claude", "projects"))  # of the home. Without them there is no session
LOCKS = (".lock", ".guard")  # these name a process of the container that is gone
MOST = 512 << 20  # bytes of a session. No real one has a tenth of that
GOES_ON = "SWARM_GOES_ON"  # the variable that says that the session is there already
PAUSED = "You were paused in the middle of your work"  # how the request begins with which a session goes on
_STATE = "state.json"
_HOME = "home"


class Lost(Exception):
    """Why a session can't go on. Then its work starts over."""


@dataclass(frozen=True)
class Paused:
    """A session that can go on."""

    folder: Path
    state: Mapping[str, Any]  # what the swarm itself knows about it


def keep_session(container: Container, there: Path, clean: Callable[[bytes], bytes] = lambda text: text) -> None:
    """Before the container is emptied, and once nothing of the agent runs in it any more. `clean`: takes the sign-in
    out. It only counts once `keep_state` has added to it. Raises `Lost` and `OSError`."""
    if there.exists():
        remove_folder(there)
    left = [MOST]
    for part in KEPT:
        with _opened(_home(container)) as at:
            for name in part.parts:
                at.enter(name)
            to = there / _HOME / part
            to.mkdir(parents=True)
            _copy(at.folder, to, clean, left)


def put_back(container: Container, there: Path) -> None:
    """Into a container in which nothing runs yet. Raises `Lost`."""
    try:
        with _opened(there / _HOME) as at:
            _copy(at.folder, _home(container), lambda text: text, [MOST])
    except OSError as error:
        raise Lost(f"it couldn't be put back: {error}") from None


def keep_state(there: Path, state: Mapping[str, Any]) -> None:
    write_whole(there / _STATE, json.dumps(state), 0o600)


def paused(there: Path) -> Paused | None:
    """None: nothing is kept there, or not all of it."""
    try:
        state: object = json.loads((there / _STATE).read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None
    return Paused(there, cast(dict[str, Any], state)) if isinstance(state, dict) else None


def forget(there: Path) -> None:
    """Raises `OSError`."""
    if there.exists():
        remove_folder(there)


def without(secret: str) -> Callable[[bytes], bytes]:
    """Also as it looks inside a text in JSON."""
    forms = {secret.encode(), json.dumps(secret)[1:-1].encode(), json.dumps(secret, ensure_ascii=False)[1:-1].encode()}

    def clean(text: bytes) -> bytes:
        for form in forms - {b""}:
            text = text.replace(form, "•••".encode())
        return text

    return clean


def goes_on(why: str, late: str | None = None) -> str:
    """What a session is told that goes on. `late`: what came of something that ran on without it."""
    parts = [
        f"{PAUSED}, since {why}. Now you go on where you were. Your last command may have stopped half way, so look at "
        "what it did before you run it again. Don't repeat what is done already."
    ]
    if late:
        parts.append(f"What ran on meanwhile has ended:\n\n{late}")
    return "\n\n".join(parts) + "\n"


# ---- its files ------------------------------------------------------------------------------------------------------


def _home(container: Container) -> Path:
    return container.folder.parent / _HOME


class _opened:
    """A folder by its number, so nothing can be put in its place meanwhile."""

    _HOW = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

    def __init__(self, folder: Path):
        self.folder = os.open(folder, self._HOW)

    def enter(self, name: str) -> None:
        try:
            inside = os.open(name, self._HOW, dir_fd=self.folder)
        except OSError as error:
            raise Lost(f"its session has no folder {name}: {error.strerror}") from None
        os.close(self.folder)
        self.folder = inside

    def __enter__(self) -> _opened:
        return self

    def __exit__(self, *_: object) -> None:
        os.close(self.folder)


def _copy(folder: int, to: Path, clean: Callable[[bytes], bytes], left: list[int]) -> None:
    """`left`: how many bytes it may still be."""
    for name in os.listdir(folder):
        kind = os.stat(name, dir_fd=folder, follow_symlinks=False).st_mode
        if stat.S_ISDIR(kind):
            inside = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
            try:
                (to / name).mkdir(mode=0o700, exist_ok=True)
                _copy(inside, to / name, clean, left)
            finally:
                os.close(inside)
        elif stat.S_ISREG(kind) and not name.endswith(LOCKS):
            # it can be a pipe by now, and nobody may wait for that
            file = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
            with os.fdopen(file, "rb") as source:
                if not stat.S_ISREG(os.fstat(file).st_mode):
                    continue
                data = source.read(left[0] + 1)
            left[0] -= len(data)
            if left[0] < 0:
                raise Lost("its session is too large to be kept")
            with os.fdopen(os.open(to / name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as target:
                target.write(clean(data))
