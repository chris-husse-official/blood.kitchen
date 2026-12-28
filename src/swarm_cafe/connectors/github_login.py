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
    INSTALL_GH,
    Tokens,
    install_link,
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
        repository: str,
        show: Callable[[str], None],
        clock: Callable[[], datetime],
        address: str = ADDRESS,
    ):
        self._home = home
        self._repository = repository
        self._owner = repository.split("/")[0]
        self._show = show
        self._address = address
        self._command = f"swarmcafe login github{home.option}"
        self._tokens = Tokens(home, repository, run_gh, clock, address)

    # ---- as an app --------------------------------------------------------------------------------------------------

    def as_app(self) -> None:
        until = time.monotonic() + LIMIT
        try:
            slug = self._made_before()
            if slug is not None:
                self._show(f"The app {slug} is there from an earlier sign-in, so it's used again.")
                try:
                    self._tokens.token()
                    return
                except SignInRefused as refused:
                    self._show(f"It doesn't work yet: {refused}")
                    self._show("Once that's done, this goes on by itself.")
                self._wait_until_installed(until, threading.Event())
                return
            organization = Anybody(self._address).is_organization(self._owner)
        except Unreachable as away:
            raise NoLogin(f"{away}. Run `{self._command}` again later") from None
        except Denied:
            wrong = f"nobody is named {self._owner} on GitHub"
            raise NoLogin(f"{wrong}. Check the address of the project in {self._home.config}") from None
        with _Page(self._repository, organization, self._make) as page:
            self._how_to_get_there(page.port)
            self._show(f"Open this page in your browser: {page.url}/")
            slug = page.made(until)
            if slug is None:
                raise NoLogin(f"nobody made the app within {LIMIT / 60:.0f} minutes. Run `{self._command}` again")
            self._show(f"Install the app for {self._repository} there, if GitHub doesn't ask you: {install_link(slug)}")
            self._wait_until_installed(until, page.back)
            page.back.wait(_RETURNS)

    def _made_before(self) -> str | None:
        """A private app can only be installed by its owner. And one that was deleted is of no use."""
        try:
            secret = json.loads(self._home.sign_in("github") or "{}")
            app = AppApi(secret["client_id"], secret["pem"], self._address)
            return secret["slug"] if app.owner().lower() == self._owner.lower() else None
        except ValueError, KeyError, TypeError, Denied, SignInRefused:
            return None

    def _make(self, code: str) -> str:
        """Saves it at once, since GitHub gives the key only once."""
        made = Anybody(self._address).app_from(code)
        secret = {"way": "app"} | {name: made[name] for name in ("id", "slug", "client_id", "pem")}
        self._home.save_sign_in("github", json.dumps(secret))
        return made["slug"]

    def _how_to_get_there(self, port: int) -> None:
        """Over SSH, the browser is on another computer, where `localhost` is that one."""
        given = os.environ.get("SSH_CONNECTION", "").split()
        if len(given) != 4:
            return
        host, at = given[2:]
        other = "" if at == "22" else f" -p {at}"
        self._show("You're here over SSH. So run this on your own computer first, and leave it open:")
        self._show(f"  ssh -L {port}:localhost:{port}{other} {getpass.getuser()}@{host}")

    def _wait_until_installed(self, until: float, back: threading.Event) -> None:
        """`back`: the browser came back from GitHub, so it should be."""
        while True:
            came_back = back.is_set()
            try:
                self._tokens.token()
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

    def as_account(self, stdin: TextIO) -> None:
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
            api = Api(self._repository, lambda: token, self._address, sign_in="gh auth login")
            problems = wrong_with_account(api, self._repository)
        except SignInRefused as refused:
            raise NoLogin(str(refused)) from None
        except Unreachable as away:
            raise NoLogin(f"{away}. Run `{self._command}` again later") from None
        if problems:
            raise NoLogin("\n".join([*problems, f"Then run `{self._command}` again"]))
        self._home.save_sign_in("github", json.dumps({"way": "account"}))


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
