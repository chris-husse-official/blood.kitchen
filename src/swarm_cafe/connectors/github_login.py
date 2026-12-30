"""Signs in to GitHub, as an app that is made for the swarm, or with your own account.

GitHub makes an app from a manifest, which a browser has to send it. So there is a page on this machine that does it.
GitHub then sends the browser back to that page with a code, and the app's key is what the code is exchanged for.
"""

import getpass
import html
import json
import os
import queue
import secrets
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Self, TextIO
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from swarm_cafe.connectors.github_api import ADDRESS, Anybody, Api, AppApi, Denied
from swarm_cafe.connectors.github_token import (
    GITHUB,
    INSTALL_GH,
    Tokens,
    install_link,
    is_github,
    name_for,
    of_account,
    run_gh,
    wrong_with_account,
)
from swarm_cafe.connectors.merge_requests import Refused, SignInRefused, Unreachable
from swarm_cafe.home import Home
from swarm_cafe.providers import NoLogin

LIMIT = 600.0  # seconds that signing in may take
_BETWEEN = 3.0  # seconds between two looks whether the app is installed
_RETURNS = 10.0  # seconds that the browser gets to come back once the app is installed, so it doesn't find nobody
_WEB = "https://github.com"
_RIGHTS = dict.fromkeys(("contents", "pull_requests", "workflows", "actions"), "write") | dict.fromkeys(
    ("checks", "statuses", "metadata", "administration"), "read"
)


class GitHubLogin:
    """Both ways save the sign-in, and raise `NoLogin` with what's wrong and what to do."""

    def __init__(
        self,
        home: Home,
        show: Callable[[str], None],
        clock: Callable[[], datetime],
        address: str = ADDRESS,
    ):
        self._home = home
        self._show = show
        self._address = address
        self._command = f"swarmcafe login github{home.option}"
        self._clock = clock

    # ---- as an app --------------------------------------------------------------------------------------------------

    def as_app(self, repository: str) -> None:
        """`repository`: one that it's for. The app then belongs to the owner, who can install it for more of them."""
        until, owner = time.monotonic() + LIMIT, repository.split("/")[0]
        tokens = Tokens(self._home, owner, run_gh, self._clock, self._address)

        def works() -> None:
            tokens.for_repository(repository)

        try:
            slug = self._made_before(owner)
            if slug is not None:
                self._show(f"The app {slug} is there from an earlier sign-in, so it's used again.")
                try:
                    works()
                    return
                except SignInRefused as refused:
                    self._show(f"It doesn't work yet: {refused}")
                    self._show("Once that's done, this goes on by itself.")
                self._wait_until_installed(works, until, threading.Event())
                return
            organization = Anybody(self._address).is_organization(owner)
        except Unreachable as away:
            raise NoLogin(f"{away}. Run `{self._command}` again later") from None
        except Denied:
            raise NoLogin(f"nobody is named {owner} on GitHub. Check the address of the repository") from None
        with _Page(repository, organization, lambda code: self._make(owner, code)) as page:
            self._how_to_get_there(page.port)
            self._show(f"Open this page in your browser: {page.url}/")
            slug = page.made(until)
            if slug is None:
                raise NoLogin(f"nobody made the app within {LIMIT / 60:.0f} minutes. Run `{self._command}` again")
            self._show(f"Install the app for {repository} there, if GitHub doesn't ask you: {install_link(slug)}")
            self._wait_until_installed(works, until, page.back)
            page.back.wait(_RETURNS)

    def _made_before(self, owner: str) -> str | None:
        """A private app can only be installed by its owner. And one that was deleted is of no use."""
        for name in (name_for(owner), GITHUB):  # the other one is from when there was only one app
            try:
                secret = json.loads(self._home.sign_in(name) or "{}")
                app = AppApi(secret["client_id"], secret["pem"], self._address)
                if app.owner().lower() == owner.lower():
                    self._save(owner, secret)
                    return secret["slug"]
            except ValueError, KeyError, TypeError, Denied, SignInRefused:
                pass
        return None

    def _make(self, owner: str, code: str) -> str:
        """Saves it at once, since GitHub gives the key only once."""
        made = Anybody(self._address).app_from(code)
        self._save(owner, {"way": "app"} | {name: made[name] for name in ("id", "slug", "client_id", "pem")})
        return made["slug"]

    def _keep_the_first_app(self) -> None:
        """From when there was only one sign-in. Your own account is saved in its place, and its key would be gone."""
        try:
            secret = json.loads(self._home.sign_in(GITHUB) or "{}")
            if secret["way"] != "app":
                return
        except ValueError, KeyError, TypeError:
            return
        try:
            owner = AppApi(secret["client_id"], secret["pem"], self._address).owner()
        except KeyError, TypeError, Denied, SignInRefused, Unreachable:
            owner = f"#{secret.get('id')}"  # no owner's name can have that in it
        self._save(owner, secret)

    def _save(self, owner: str, secret: dict[str, Any]) -> None:
        self._home.save_sign_in(name_for(owner), json.dumps(secret))

    def _how_to_get_there(self, port: int) -> None:
        """Over SSH, the browser is on another computer, where `localhost` is that one."""
        given = os.environ.get("SSH_CONNECTION", "").split()
        if len(given) != 4:
            return
        host, at = given[2:]
        other = "" if at == "22" else f" -p {at}"
        self._show("You're here over SSH. So run this on your own computer first, and leave it open:")
        self._show(f"  ssh -L {port}:localhost:{port}{other} {getpass.getuser()}@{host}")

    def _wait_until_installed(self, works: Callable[[], None], until: float, back: threading.Event) -> None:
        """`back`: the browser came back from GitHub, so it should be."""
        while True:
            came_back = back.is_set()
            try:
                works()
                return
            except (SignInRefused, Unreachable) as error:  # GitHub may not know a new app everywhere yet
                wrong = str(error)
            if came_back:
                back.clear()
                self._show(f"That isn't all yet: {wrong}")
            if time.monotonic() >= until:
                raise NoLogin(f"{wrong}\nThen run `{self._command}` again. It takes the same app")
            back.wait(_BETWEEN)

    # ---- with your own account --------------------------------------------------------------------------------------

    def as_account(self, stdin: TextIO, repository: str | None) -> None:
        """`repository`: one that it has to be able to write to. It covers every other one that it can reach too."""
        if shutil.which("gh") is None:
            raise NoLogin(f"{INSTALL_GH}. Then run `{self._command}` again, or sign in as an app")
        self._show("The pull requests will be your own, so you can't approve them on GitHub yourself.")
        try:
            of_account(run_gh, self._command)
        except SignInRefused:
            self._show("`gh` isn't signed in yet, so it asks you now.")
            # without the right for workflows, no branch that changes a file of the project's CI can be pushed
            login = ["gh", "auth", "login", "--hostname", "github.com", "--web", "--scopes", "workflow"]
            if subprocess.run(login, stdin=stdin).returncode != 0:
                again = f"Run `{self._command}` again"
                raise NoLogin(f"`gh auth login` ended without a sign-in. {again}") from None
        try:
            token = of_account(run_gh, self._command)
            wrong = None
            if repository is not None:
                api = Api(repository, lambda: token, self._address, sign_in="gh auth login")
                wrong = wrong_with_account(api, repository)
        except SignInRefused as refused:
            raise NoLogin(str(refused)) from None
        except Unreachable as away:
            raise NoLogin(f"{away}. Run `{self._command}` again later") from None
        if wrong is not None:
            raise NoLogin(f"{wrong}\nThen run `{self._command}` again")
        self._keep_the_first_app()
        self._home.save_sign_in(GITHUB, json.dumps({"way": "account"}))
        if apps := sorted(
            name.partition(":")[2] for name in self._home.sign_ins() if name != GITHUB and is_github(name)
        ):
            self._show(f"It's used from now on also where an app was: for {', '.join(apps)}. The apps stay saved.")


class _Page:
    """The page for the browser. It's only there for this machine, and only as long as the sign-in lasts."""

    def __init__(self, repository: str, organization: bool, make: Callable[[str], str]):
        """`make` exchanges GitHub's code for the app, and gives its name in addresses."""
        self._repository = repository
        self._organization = organization
        self._make = make
        self._state = secrets.token_urlsafe(24)
        self._made: queue.Queue[str | Exception] = queue.Queue()
        self._lock = threading.Lock()
        self._used = False
        self.back = threading.Event()
        # a browser can open connections that it says nothing on, so each has a thread
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True
        self.port = self._server.server_port
        self.url = f"http://localhost:{self.port}"

    def __enter__(self) -> Self:
        threading.Thread(target=self._server.serve_forever, args=(0.1,), daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    def made(self, until: float) -> str | None:
        """The app's name in addresses. None: it took too long. Raises `NoLogin`."""
        try:
            made = self._made.get(timeout=max(0, until - time.monotonic()))
        except queue.Empty:
            return None
        if isinstance(made, Exception):
            raise NoLogin(f"the app's key didn't arrive: {made}\nRun the same command again")
        return made

    def _manifest(self) -> dict[str, Any]:
        return {
            "name": f"swarm-cafe-{secrets.token_hex(4)}",  # names are unique on all of GitHub
            "url": f"{_WEB}/{self._repository}",
            "public": False,
            "redirect_url": f"{self.url}/created",
            "setup_url": f"{self.url}/installed",
            "setup_on_update": True,
            "default_permissions": _RIGHTS,
        }

    def _answer(self, path: str, asked: dict[str, list[str]]) -> tuple[int, str, str]:
        """The number, the text, and where to go on."""
        match path:
            case "/":
                return 200, self._first(), ""
            case "/ready":
                return 200, self._form(), ""
            case "/created":
                return self._created(asked.get("state", [""])[0], asked.get("code", [""])[0])
            case "/installed":
                return 200, "<p>GitHub is done. Go back to your terminal, which says whether everything works.</p>", ""
            case _:
                return 404, "<p>There is no such page.</p>", ""

    def _first(self) -> str:
        """GitHub loses the manifest when it has to ask for a sign-in first."""
        there = f"{_WEB}/login?{urlencode({'return_to': f'{self.url}/ready'})}"
        return (
            f'<p>First, <a href="{html.escape(there)}" target="_blank" rel="noopener">sign in to GitHub</a>.</p>'
            '<p>If you are signed in, or GitHub doesn\'t bring you back, <a href="/ready">go on here</a>.</p>'
        )

    def _form(self) -> str:
        where = f"/organizations/{quote(self._repository.split('/')[0])}" if self._organization else ""
        action = f"{_WEB}{where}/settings/apps/new?{urlencode({'state': self._state})}"
        return (
            f"<p>GitHub makes an app for the swarm. Then choose the repository {html.escape(self._repository)}.</p>"
            f'<form method="post" action="{html.escape(action)}">'
            f'<input type="hidden" name="manifest" value="{html.escape(json.dumps(self._manifest()))}">'
            "<button>Make the app on GitHub</button></form>"
        )

    def _created(self, state: str, code: str) -> tuple[int, str, str]:
        with self._lock:
            right = secrets.compare_digest(state.encode(errors="replace"), self._state.encode())
            if not right or not code or self._used:
                return 404, "<p>There is no such page.</p>", ""
            self._used = True
        try:
            slug = self._make(code)
        except (Refused, Unreachable, SignInRefused, OSError) as error:
            self._made.put(error)
            return 502, f"<p>That didn't work: {html.escape(str(error))}. Go back to your terminal.</p>", ""
        self._made.put(slug)
        return 302, "", install_link(slug)

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        page = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                there = urlsplit(self.path)
                status, text, to = page._answer(there.path, parse_qs(there.query))  # pyright: ignore[reportPrivateUsage]
                self.send_response(status)
                if to:
                    self.send_header("Location", to)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                title = "<title>swarm.cafe</title><h1>The swarm on GitHub</h1>"
                self.wfile.write(f'<!doctype html><html lang="en">{title}{text}</html>'.encode())
                self.wfile.flush()
                if there.path == "/installed":
                    page.back.set()  # only now, since the page can be gone right after it

            def log_message(self, format: str, *args: Any) -> None:
                pass  # the addresses have the code in them

        return Handler
