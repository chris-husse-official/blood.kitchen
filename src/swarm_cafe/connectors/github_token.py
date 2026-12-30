"""What lets the swarm in on GitHub: a token of its app, for one repository and an hour, or of your own account.

An app belongs to one owner of repositories, so there can be one for each. Your own account covers all that it can
reach. What you signed in with last counts, where it covers the repository.
"""

import json
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

from swarm_cafe.connectors.github_api import ADDRESS, Api, AppApi, Denied
from swarm_cafe.connectors.merge_requests import SignInRefused, SignInsDamaged
from swarm_cafe.home import Damaged, Home

EARLY = timedelta(minutes=5)  # before its end, a token is renewed
INSTALL_GH = "`gh`, the command of GitHub, isn't on this machine. Install it as https://cli.github.com says"
GITHUB = "github"  # in the file: your own account, or an app from when there was only one
_OF_APP = {"id": int, "slug": str, "client_id": str, "pem": str}


class NotInstalled(SignInRefused):
    """The app is there, but not for this repository. The text has the link."""


class LacksRights(SignInRefused):
    """GitHub takes the sign-in, but it may not do all that the swarm needs."""

    def __init__(self, text: str, *, everywhere: bool):
        """`everywhere`: in each repository, not only in the one that was asked about."""
        super().__init__(text)
        self.everywhere = everywhere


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
        raise SignInRefused(f"{INSTALL_GH}, and run `{login}` again", login) from None
    except OSError, subprocess.SubprocessError:
        pass
    raise SignInRefused(f"`gh` isn't signed in to GitHub. Run `{login}`", login)


def wrong_with_account(api: Api, repository: str) -> LacksRights | None:
    try:
        if api.may_push():
            if api.may_change_ci() is not False:
                return None
            wrong = "`gh` is signed in without the right to change the workflows of a project's CI"
            how = "Run `gh auth refresh --scopes workflow`"
            return LacksRights(f"{wrong}, so GitHub would refuse every branch that does. {how}", everywhere=True)
    except Denied:  # GitHub doesn't say whether it exists
        pass
    how = "Ask somebody who manages it for the right to write, or sign in as an app"
    wrong = f"your account on GitHub may not write to {repository}, or it isn't there"
    return LacksRights(f"{wrong}. {how}", everywhere=False)


def install_link(slug: str) -> str:
    return f"https://github.com/apps/{slug}/installations/new"


def name_for(owner: str) -> str:
    """Of the owner's app in the file."""
    return f"{GITHUB}:{owner.lower()}"


def is_github(name: str) -> bool:
    return name.split(":")[0] == GITHUB


class Tokens:
    """For the repositories of one owner. It can be used by several threads.

    The sign-in is read each time, so a new one counts at once."""

    def __init__(
        self,
        home: Home,
        owner: str,
        run: Callable[[list[str]], str],
        clock: Callable[[], datetime],
        address: str = ADDRESS,
    ):
        """`run` gives what a command prints, and raises what `subprocess.run` does."""
        self._home = home
        self._owner = owner
        self._run = run
        self._clock = clock
        self._address = address
        self._login = f"swarmcafe login github{home.option}"
        self._kept: dict[str, _Kept] = {}  # by the repository
        self._lock = threading.Lock()

    def for_repository(self, repository: str) -> str:
        """One that is good for 5 minutes at least. Raises `Unreachable`, or `SignInRefused` with what to do."""
        secret, given = self._sign_in(repository)
        if given["way"] == "account":
            return of_account(self._run, self._login)
        with self._lock:
            kept = self._kept.get(repository)
            if kept is None or kept.secret != secret or self._clock() >= kept.until - EARLY:
                kept = self._kept[repository] = _Kept(secret, *self._of_app(given, repository))
            return kept.token

    def forget(self, token: str) -> None:
        """GitHub refused it before its end, so the next one is new. One that came after it stays."""
        with self._lock:
            self._kept = {repository: kept for repository, kept in self._kept.items() if kept.token != token}

    def bot(self) -> str | None:
        """The name that the app writes under. None with your own account, or without a sign-in."""
        try:
            _, given = self._sign_in()
        except SignInRefused:
            return None
        return f"{given['slug']}[bot]" if given["way"] == "app" else None

    def try_it(self, repository: str) -> None:
        """Whether it may write there. Raises `Unreachable`, or `SignInRefused` with what to do."""
        self.for_repository(repository)
        if self.bot() is not None:
            return  # the app has its rights since it was made
        api = Api(repository, lambda: self.for_repository(repository), self._address, sign_in=self._login)
        if wrong := wrong_with_account(api, repository):
            raise wrong

    def _sign_in(self, repository: str | None = None) -> tuple[str, dict[str, Any]]:
        """`repository`: one that it's for, to say so when there is none."""
        try:
            there = self._home.sign_ins()
        except Damaged as damaged:
            raise SignInsDamaged(str(damaged)) from None
        secret = next((there[name] for name in reversed(there) if name in (GITHUB, name_for(self._owner))), None)
        if secret is None:
            raise self._none(repository if any(is_github(name) for name in there) else None)
        try:
            found: object = json.loads(secret)
        except ValueError:
            found = None
        given = cast(dict[str, Any], found) if isinstance(found, dict) else {}
        whole = given.get("way") == "app" and all(isinstance(given.get(name), kind) for name, kind in _OF_APP.items())
        if not whole and given.get("way") != "account":
            raise SignInRefused(f"the sign-in for GitHub is damaged. Run `{self._login}`", self._login)
        return secret, given

    def _none(self, repository: str | None) -> SignInRefused:
        """`repository`: when there are others, since then the command has to know for whom."""
        if repository is None:
            return SignInRefused(f"there is no sign-in for GitHub. Run `{self._login}`", self._login)
        command = f"swarmcafe login github {repository}{self._home.option}"
        return SignInRefused(
            f"there is no sign-in for what {self._owner} has on GitHub, only for others. Run `{command}`", command
        )

    def _of_app(self, given: dict[str, Any], repository: str) -> tuple[str, datetime]:
        slug = given["slug"]
        try:
            app = AppApi(given["client_id"], given["pem"], self._address, sign_in=self._login)
            made = app.token(repository)
            others = made is None and app.owner().lower() != self._owner.lower()
        except Denied as denied:  # it says nothing about any epic
            about = f"GitHub gives the app {slug} no token: {denied.said}"
            raise SignInRefused(f"{about}. See https://github.com/apps/{slug}, or run `{self._login}`") from None
        if others:  # it was made when there was only one, and nobody else can install it
            raise self._none(repository)
        if made is None:
            link = install_link(slug)
            raise NotInstalled(f"the app {slug} isn't installed for {repository}. Install it there: {link}", link)
        return made
