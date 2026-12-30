"""`swarm-cafe/test-project` on the real GitHub, which was made for these tests, and `swarm-cafe/test-project-2` once
somebody has made that one. Nothing else is ever asked or changed.

The swarm signs in there as the trial app, or with your own account like a swarm without an app. The colleague is always
your own account. Everything is on branches whose names begin with the prefix of this run, also each test's `main`.

What a run changes is written down before (`BEGUN`). Its end puts everything back. When a run was killed, the next one
does that first. So only one run at a time may go on, and a lock on this machine sees to that.
"""

import fcntl
import json
import os
import re
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import IO, Any, Literal, override

from checks import stamp
from swarm_cafe.connectors.github_api import ADDRESS, Api, Denied
from swarm_cafe.connectors.github_token import Tokens, name_for, run_gh
from swarm_cafe.home import Home
from swarm_cafe.repo.central import Access, Central
from swarm_cafe.repo.git import Git
from swarm_cafe.repo.remote import Remote
from tests.connectors.suite import Main

REPOSITORY = "swarm-cafe/test-project"
SECOND = "swarm-cafe/test-project-2"  # for an epic over two repositories
_OWNER = REPOSITORY.split("/")[0]
APP = "SWARM_GITHUB_APP"  # the file with the trial app and its key, as GitHub gave it when the app was made
BEGUN = stamp.ROOT / ".cache/github-tests/begun.json"
LOCK = Path.home() / ".cache/swarm-cafe/github-tests.lock"  # the same one for every checkout
PAGE = 2  # so that lists have more than one, with little in them
_AT = f"/repos/{REPOSITORY}"
_RULESET = "/rulesets/30642947"
_RULES = ("name", "target", "enforcement", "bypass_actors", "conditions", "rules")
_IDS = {1514078482}  # of the repositories, which the addresses of further pages have
_OURS = re.compile(r"trial-[0-9a-f]{8}/")
type Who = Literal["app", "account"]


class NoSignIn(Exception):
    pass


class AnotherRun(Exception):
    pass


def only_there(path: str) -> None:
    """Refuses every address that isn't about the test repositories."""
    names = [re.escape(f"/repos/{one}") for one in (REPOSITORY, SECOND)] + [f"/repositories/{id}" for id in _IDS]
    there = rf"(?:{re.escape(ADDRESS)})?(?:/graphql$|(?:{'|'.join(names)})(?:[/?]|$))"
    if "/.." in path or not re.match(there, path):
        raise AssertionError(f"these tests may not ask for {path}")


class _OnlyThere(Api):
    @override
    def _call(
        self, verb: str, path: str, given: dict[str, Any] | None = None, tag: str | None = None
    ) -> tuple[dict[str, Any], Any]:
        only_there(path)
        return super()._call(verb, path, given, tag)


class SignIn(Home):
    """Only in memory: the key of the app stays in the one file where it is."""

    def __init__(self, root: Path, who: Who):
        super().__init__(root, "default")
        self._who = who

    @override
    def sign_ins(self) -> dict[str, str]:
        if self._who == "account":
            return {"github": json.dumps({"way": "account"})}
        if not (file := os.environ.get(APP)):
            raise NoSignIn(f"{APP} has to name the file with the trial app")
        made = json.loads(Path(file).read_text())
        kept = {"way": "app"} | {name: made[name] for name in ("id", "slug", "client_id", "pem")}
        return {name_for(_OWNER): json.dumps(kept)}


class _Tokens(Tokens):
    """For the first one. Your own account has the same for both."""

    def token(self) -> str:
        return self.for_repository(REPOSITORY)


def tokens(who: Who) -> _Tokens:
    return _Tokens(SignIn(Path("/nowhere"), who), _OWNER, run_gh, lambda: datetime.now(UTC))


def until[T](what: str, there: Callable[[], T], seconds: float = 30) -> T:
    """GitHub shows some things a moment after they were done."""
    end = time.monotonic() + seconds
    while not (found := there()):
        assert time.monotonic() < end, f"{what}: it didn't happen within {seconds} seconds"
        time.sleep(1)
    return found


@dataclass(frozen=True)
class Trial:
    """What the tests of one run have there. In each process of the run there is one."""

    prefix: str
    tokens: dict[Who, _Tokens]

    def api(self, who: Who, page: int = PAGE) -> Api:
        return _OnlyThere(REPOSITORY, self.tokens[who].token, page=page, forget=self.tokens[who].forget)

    def ask(self, verb: str, path: str, given: dict[str, Any] | None = None) -> Any:
        """As the colleague."""
        return self.api("account")._ask(verb, _AT + path, given)

    def has_second(self) -> bool:
        """Whether that one is there. From then on, the end of the run puts it in order too."""
        with _alone():
            try:
                found = _colleague(self.tokens["account"], SECOND)._ask("GET", f"/repos/{SECOND}")
            except Denied as error:
                if error.status == 404:
                    return False
                raise
            _IDS.add(found["id"])
            BEGUN.write_text(json.dumps(json.loads(BEGUN.read_text()) | {"second": found["id"]}))
        return True

    def central(self, repo: Path, main: str, prefix: str, who: Who, repository: str = REPOSITORY) -> Central:
        assert main.startswith(self.prefix) and prefix.startswith(self.prefix)
        there = self.tokens[who]
        assert repository == REPOSITORY or who == "account"
        url = f"https://github.com/{repository}"
        access = Access(f"{url}.git", "https://github.com", there.token, there.forget, "swarmcafe login github")
        return Central(repo, url, main, prefix, access)

    def protect(self, main: str) -> None:
        """From now on, this branch requires what main there does: the checks `check` and `verify`, up to date. And one
        approval, which main requires too until the run is over."""
        assert main.startswith(self.prefix)
        with _alone():
            there = self.ask("GET", _RULESET)
            rules = {name: deepcopy(there[name]) for name in _RULES}
            rules["conditions"]["ref_name"]["include"].append(f"refs/heads/{main}")
            for rule in rules["rules"]:
                if rule["type"] == "pull_request":
                    rule["parameters"]["required_approving_review_count"] = 1
            self.ask("PUT", _RULESET, rules)
        until("the rules of a branch", lambda: self.api("account").needs(main).approvals == 1)


class RealMain(Main):
    """A branch of its own there, that stands for main. Its commits are made here, and are there once it moves."""

    def __init__(
        self,
        repo: Path,
        trial: Trial,
        name: str,
        who: Who = "app",
        files: dict[str, str] | None = None,
        repository: str = REPOSITORY,
    ):
        """`name`: of the test. No two tests have the same commits, since checks belong to a commit."""
        self.branch = f"{trial.prefix}{name}/main"
        self.prefix = f"{trial.prefix}{name}/swarm/"
        self.central = trial.central(repo, self.branch, self.prefix, who, repository)
        self.remote = Remote(self.central)
        super().__init__(repo, {"README.md": f"A shop for {name}\n", **(files or {})})
        self.git = self.central.git

    @property
    @override
    def at(self) -> str:
        there = self.remote.at(self.branch)
        assert there is not None
        return there

    @property
    @override
    def versions(self) -> list[str]:
        at = self.at
        self.remote.fetch(at)
        return self._run("rev-list", "--first-parent", "--reverse", at).split()

    @override
    def move(self, to: str) -> None:
        assert self.remote.push(to, self.branch, self.remote.at(self.branch))

    @override
    def tree(self, commit: str) -> str:
        self.remote.fetch(commit)
        return super().tree(commit)


# ---- the beginning and the end of a run ------------------------------------------------------------------------------


def only_run(file: Path = LOCK) -> IO[str]:
    """Holds the lock until it's closed, or this process ends."""
    file.parent.mkdir(parents=True, exist_ok=True)
    lock = file.open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        raise AnotherRun(
            "another run of `just github-tests` is going on on this machine. Wait until it's over"
        ) from None
    return lock


def begin(prefix: str) -> Trial:
    """Every process of the run calls it, and the first one writes down what is there."""
    assert _OURS.fullmatch(prefix)
    given: dict[Who, _Tokens] = {"app": tokens("app"), "account": tokens("account")}
    for one in given.values():
        one.token()  # without one of them, nothing begins
    with _alone():
        before = json.loads(BEGUN.read_text()) if BEGUN.exists() else None
        if before is not None and before["prefix"] != prefix:
            _put_back(before, given["account"])
            before = None
        rules = _colleague(given["account"])._ask("GET", _AT + _RULESET)
        if before is None:
            if any("trial-" in name for name in rules["conditions"]["ref_name"]["include"]):
                raise AssertionError(
                    "a run goes on on another machine, or was killed there or in another checkout: see the ruleset"
                )
            BEGUN.write_text(json.dumps({"prefix": prefix, "ruleset": rules}))
    return Trial(prefix, given)


def end(prefix: str) -> None:
    """Of the whole run, also when it failed. Nothing of it is left there then."""
    if not BEGUN.exists():
        return
    with _alone():
        begun = json.loads(BEGUN.read_text())
        if begun["prefix"] == prefix:
            _put_back(begun, tokens("account"))


def _put_back(begun: dict[str, Any], account: _Tokens) -> None:
    prefix, before, api = begun["prefix"], begun["ruleset"], _colleague(account)
    assert _OURS.fullmatch(prefix)
    if _without_time(api._ask("GET", _AT + _RULESET)) != _without_time(before):
        api._ask("PUT", _AT + _RULESET, {name: before[name] for name in _RULES})
    now = api._ask("GET", _AT + _RULESET)
    assert _without_time(now) == _without_time(before), f"the ruleset isn't as it was. {BEGUN} has what it was"

    _remove_branches(REPOSITORY, prefix, account)
    if "second" in begun:
        _IDS.add(begun["second"])
        _remove_branches(SECOND, prefix, account)
    BEGUN.unlink()


def _remove_branches(repository: str, prefix: str, account: _Tokens) -> None:
    api, at = _colleague(account, repository), f"/repos/{repository}"

    def branches() -> list[str]:
        return [one["ref"] for one in api._list(f"{at}/git/matching-refs/heads/{prefix}")]

    def requests() -> list[int]:
        found = api._list(f"{at}/pulls", state="open")
        return [one["number"] for one in found if one["head"]["ref"].startswith(prefix)]

    if there := branches():  # at once, and GitHub closes their requests by itself
        assert all(branch.startswith(f"refs/heads/{prefix}") for branch in there)
        with TemporaryDirectory() as repo:
            git = Git(Path(repo), account.token, forget=account.forget)
            git.run("init", "--quiet", "--bare")
            git.run("push", "--quiet", "--", f"https://github.com/{repository}.git", *(f":{one}" for one in there))
    until(f"everything of the run in {repository} is gone", lambda: not branches() and not requests())


def _colleague(account: _Tokens, repository: str = REPOSITORY) -> Api:
    return _OnlyThere(repository, account.token, forget=account.forget)


def _without_time(rules: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in rules.items() if name != "updated_at"}


@contextmanager
def _alone() -> Generator[None]:
    """The only process of this run that does this now."""
    BEGUN.parent.mkdir(parents=True, exist_ok=True)
    with BEGUN.with_name("lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield
