"""The sign-in of the tests with real models: the one that Claude Code already has on this machine.

It's only read, and never saved, shown or renewed. Claude Code renews it itself, so every test reads it anew.
"""

import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from swarm_cafe.home import Home

VARIABLE = "CLAUDE_CODE_OAUTH_TOKEN"
FILE = Path.home() / ".claude" / ".credentials.json"


class NoSignIn(Exception):
    pass


class Token(str):
    """Pytest shows the values of a failed test."""

    def __repr__(self) -> str:
        return "a sign-in"


def token(variables: Mapping[str, str], file: Path, now: datetime, lasts: timedelta) -> Token:
    """`lasts`: how long the test may take. Nobody knows how long the one in the variable is valid."""
    if given := variables.get(VARIABLE):
        return Token(given)
    try:
        there = json.loads(file.read_text())["claudeAiOauth"]
        access = there["accessToken"]
        found = Token(access if isinstance(access, str) else "")
        until = datetime.fromtimestamp(there["expiresAt"] / 1000, UTC)
    except OSError, ValueError, KeyError, TypeError:
        found, until = Token(), now
    if not found:
        raise NoSignIn(f"There is no sign-in for Claude: {VARIABLE} isn't set, and {file} has none") from None
    left = until - now
    if left < lasts:
        ends = f"ends in {left // timedelta(minutes=1)} minutes" if left > timedelta() else "has ended"
        raise NoSignIn(
            f"The sign-in in {file} {ends}, and this test may take {lasts // timedelta(minutes=1)}. Claude Code renews "
            "it while it's used on this machine. Run the test again after that"
        )
    return found


def only_in_memory(monkeypatch: pytest.MonkeyPatch, provider: str) -> None:
    """No `Home` writes the sign-in for this provider into a file."""
    kept: dict[Path, str] = {}
    read, save = Home.sign_in, Home.save_sign_in

    def sign_in(home: Home, name: str) -> str | None:
        return kept.get(home.folder) if name == provider else read(home, name)

    def save_sign_in(home: Home, name: str, secret: str) -> None:
        if name == provider:
            kept[home.folder] = secret
        else:
            save(home, name, secret)

    monkeypatch.setattr(Home, "sign_in", sign_in)
    monkeypatch.setattr(Home, "save_sign_in", save_sign_in)
