"""What lets the swarm in on GitHub: a token of its app, for one repository and an hour, or of your own account."""

import json
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

from swarm_cafe.connectors.github_api import ADDRESS, Api, AppApi, Denied
from swarm_cafe.connectors.merge_requests import SignInRefused
from swarm_cafe.home import Damaged, Home

EARLY = timedelta(minutes=5)  # before its end, a token is renewed
INSTALL_GH = "`gh`, the command of GitHub, isn't on this machine. Install it as https://cli.github.com says"
_OF_APP = {"id": int, "slug": str, "client_id": str, "pem": str}


class NotInstalled(SignInRefused):
    """The app is there, but not for this repository. The text has the link."""


@dataclass(frozen=True)
class _Kept:
    secret: str  # the sign-in it was made with
    token: str
    until: datetime


def run_gh(command: list[str]) -> str:
    """What it prints. What it says about an error is never repeated."""
    done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True, timeout=30)
    return done.stdout


def of_account(run: Callable[[list[str]], str], login: str) -> str:
    """The token of your own account, from `gh`. `login`: the command that signs in again."""
    try:
        if token := run(["gh", "auth", "token", "--hostname", "github.com"]).strip():
            return token
    except FileNotFoundError:
        raise SignInRefused(f"{INSTALL_GH}, and run `{login}` again") from None
    except OSError, subprocess.SubprocessError:
        pass
    raise SignInRefused(f"`gh` isn't signed in to GitHub. Run `{login}`")


def wrong_with_account(api: Api, repository: str) -> list[str]:
    try:
        if api.may_push():
            if api.may_change_ci() is not False:
                return []
            wrong = "`gh` is signed in without the right to change the workflows of a project's CI"
            how = "Run `gh auth refresh --scopes workflow`"
            return [f"{wrong}, so GitHub would refuse every branch that does. {how}"]
    except Denied:  # GitHub doesn't say whether it exists
        pass
    how = "Ask somebody who manages it for the right to write, or sign in as an app"
    return [f"your account on GitHub may not write to {repository}, or it isn't there. {how}"]


def install_link(slug: str) -> str:
    return f"https://github.com/apps/{slug}/installations/new"


class Tokens:
    """For one repository, `owner/name`. It can be used by several threads.

    The sign-in is read each time, so a new one counts at once."""

    def __init__(
        self,
        home: Home,
        repository: str,
        run: Callable[[list[str]], str],
        clock: Callable[[], datetime],
        address: str = ADDRESS,
    ):
        """`run` gives what a command prints, and raises what `subprocess.run` does."""
        self._home = home
        self._repository = repository
        self._run = run
        self._clock = clock
        self._address = address
        self._login = f"swarmcafe login github{home.option}"
        self._kept: _Kept | None = None
        self._lock = threading.Lock()

    def token(self) -> str:
        """One that is good for 5 minutes at least. Raises `Unreachable`, or `SignInRefused` with what to do."""
        secret, given = self._sign_in()
        if given["way"] == "account":
            return of_account(self._run, self._login)
        with self._lock:
            kept = self._kept
            if kept is None or kept.secret != secret or self._clock() >= kept.until - EARLY:
                kept = self._kept = _Kept(secret, *self._of_app(given))
            return kept.token

    def forget(self, token: str) -> None:
        """GitHub refused it before its end, so the next one is new. One that came after it stays."""
        with self._lock:
            if self._kept is not None and self._kept.token == token:
                self._kept = None

    def bot(self) -> str | None:
        """The name that the app writes under. None with your own account, or without a sign-in."""
        try:
            _, given = self._sign_in()
        except SignInRefused:
            return None
        return f"{given['slug']}[bot]" if given["way"] == "app" else None

    def problems(self) -> list[str]:
        """Tries it. Raises `Unreachable`, since then nobody knows."""
        try:
            self.token()
            if self.bot() is not None:
                return []  # the app has its rights since it was made
            api = Api(self._repository, self.token, self._address, sign_in=self._login)
            return wrong_with_account(api, self._repository)
        except SignInRefused as refused:
            return [str(refused)]

    def _sign_in(self) -> tuple[str, dict[str, Any]]:
        try:
            secret = self._home.sign_in("github")
        except Damaged as damaged:
            raise SignInRefused(str(damaged)) from None
        if secret is None:
            raise SignInRefused(f"there is no sign-in for GitHub. Run `{self._login}`")
        try:
            found: object = json.loads(secret)
        except ValueError:
            found = None
        given = cast(dict[str, Any], found) if isinstance(found, dict) else {}
        whole = given.get("way") == "app" and all(isinstance(given.get(name), kind) for name, kind in _OF_APP.items())
        if not whole and given.get("way") != "account":
            raise SignInRefused(f"the sign-in for GitHub is damaged. Run `{self._login}`")
        return secret, given

    def _of_app(self, given: dict[str, Any]) -> tuple[str, datetime]:
        slug = given["slug"]
        try:
            app = AppApi(given["client_id"], given["pem"], self._address, sign_in=self._login)
            made = app.token(self._repository)
        except Denied as denied:  # it says nothing about any epic
            about = f"GitHub gives the app {slug} no token: {denied.said}"
            raise SignInRefused(f"{about}. See https://github.com/apps/{slug}, or run `{self._login}`") from None
        if made is None:
            how = f"Install it there: {install_link(slug)}"
            raise NotInstalled(f"the app {slug} isn't installed for {self._repository}. {how}")
        return made
