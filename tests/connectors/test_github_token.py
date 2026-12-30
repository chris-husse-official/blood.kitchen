"""Tokens for GitHub: an app's, which end after an hour, and those of your own account."""

import json
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from subprocess import CalledProcessError
from typing import Any

import pytest

from swarm_cafe.connectors.github_api import Api
from swarm_cafe.connectors.github_token import NotInstalled, Tokens, name_for
from swarm_cafe.connectors.merge_requests import SignInRefused, Unreachable
from swarm_cafe.home import Home
from swarm_cafe.repo.git import Git
from tests.support.fake_github import Answer, FakeGitHub
from tests.support.git_over_http import git_over_http

LOGIN = "swarmcafe login github --namespace shop"
LINK = "https://github.com/apps/swarm-cafe-1a2b/installations/new"


def problems(tokens: Tokens, repository: str) -> list[str]:
    """What is wrong when it's tried."""
    try:
        tokens.try_it(repository)
    except SignInRefused as refused:
        return [str(refused)]
    return []


@dataclass
class There:
    fake: FakeGitHub
    home: Home
    now: datetime = datetime(2026, 12, 27, 12, tzinfo=UTC)
    gh: str | Exception = "of-gh\n"  # what it says

    def __post_init__(self) -> None:
        self.ran: list[list[str]] = []
        self.fake.clock = lambda: self.now
        self.tokens = Tokens(self.home, "acme", self.run, lambda: self.now, self.fake.url)

    def token(self) -> str:
        return self.tokens.for_repository(self.fake.repository)

    def problems(self) -> list[str]:
        return problems(self.tokens, self.fake.repository)

    def run(self, command: list[str]) -> str:
        self.ran.append(command)
        if isinstance(self.gh, Exception):
            raise self.gh
        return self.gh

    def as_app(self, owner: str | None = None, **changes: Any) -> None:
        """Without the owner, as step 6 saved it."""
        made = self.fake.make_app()
        secret = {"way": "app"} | {name: made[name] for name in ("id", "slug", "client_id", "pem")}
        name = "github" if owner is None else name_for(owner)
        self.home.save_sign_in(name, json.dumps(secret | changes))

    def as_account(self) -> None:
        self.home.save_sign_in("github", '{"way": "account"}')


@pytest.fixture
def there(tmp_path: Path) -> Generator[There]:
    with FakeGitHub(Git(tmp_path / "there.git")) as fake:
        yield There(fake, Home(tmp_path / "home", "shop"))


def test_a_token_is_for_one_repository_and_is_renewed(there: There):
    there.as_app()
    there.fake.installed = True
    assert there.token() == "app-token-1"
    assert there.fake.tokens_for == [{"repositories": ["shop"]}]
    asked = len(there.fake.asked)
    there.now += timedelta(minutes=54)
    assert there.token() == "app-token-1" and len(there.fake.asked) == asked
    there.now += timedelta(minutes=1)  # 5 minutes before its end
    assert there.token() == "app-token-2"
    assert there.tokens.bot() == "swarm-cafe-1a2b[bot]" and there.problems() == []


def test_git_gets_another_token_when_one_is_refused_early(there: There, tmp_path: Path):
    there.as_app()
    there.fake.installed = True
    assert there.token() == "app-token-1"
    (tmp_path / "web").mkdir()
    Git(tmp_path / "web/shop.git").run("init", "--quiet", "--bare")
    with git_over_http(tmp_path / "web", "app-token-2") as service:
        git = Git(tmp_path / "repo.git", there.token, service.url, there.tokens.forget)
        git.run("ls-remote", f"{service.url}/shop.git")
        assert service.given[0] == "app-token-1" and service.given[-1] == "app-token-2"
    assert there.token() == "app-token-2"  # it's kept


def test_the_api_gets_another_token_when_one_is_refused_early(there: There):
    there.as_app()
    there.fake.installed = True
    api = Api(there.fake.repository, there.token, there.fake.url, apart=0, forget=there.tokens.forget)
    assert api.may_push() and len(there.fake.tokens_for) == 1
    there.fake.withdrawn = {"app-token-1"}
    assert api.may_push() and len(there.fake.tokens_for) == 2
    there.fake.withdrawn |= {"app-token-2", "app-token-3"}
    with pytest.raises(SignInRefused, match="doesn't accept"):  # it's tried again only once
        api.may_push()
    assert len(there.fake.tokens_for) == 3


def test_only_the_refused_token_is_forgotten(there: There):
    """Another thread can have asked for a new one meanwhile."""
    there.as_app()
    there.fake.installed = True
    there.token()
    there.tokens.forget("app-token-1")
    assert there.token() == "app-token-2"
    there.tokens.forget("app-token-1")
    assert there.token() == "app-token-2"


def test_another_sign_in_counts_at_once(there: There):
    there.as_app()
    there.fake.installed = True
    there.token()
    there.as_account()
    assert there.token() == "of-gh" and there.tokens.bot() is None


@pytest.mark.rule("R9.1-9")
def test_apps_of_two_owners(there: There):
    """Each owner has its own app, and what one is for is never asked for with the other's key."""
    there.as_app(owner="acme")
    there.fake.installed = True
    assert there.token() == "app-token-1"
    others = Tokens(there.home, "globex", there.run, lambda: there.now, there.fake.url)
    asked = len(there.fake.asked)
    with pytest.raises(SignInRefused, match="Run `swarmcafe login github globex/library --namespace shop`"):
        others.for_repository("globex/library")
    assert len(there.fake.asked) == asked
    there.fake.repository, there.fake.app, there.fake.app_owner = "globex/library", None, "globex"
    there.as_app(owner="globex")
    assert others.for_repository("globex/library") == "app-token-2" and problems(others, "globex/library") == []
    assert there.fake.tokens_for == [{"repositories": ["shop"]}, {"repositories": ["library"]}]


@pytest.mark.rule("R9.1-9")
def test_your_own_account_covers_all(there: There):
    """Also what an app is there for, as long as it was signed in with last."""
    there.as_app(owner="acme")
    there.fake.installed = True
    there.as_account()
    for owner in ("acme", "globex"):
        tokens = Tokens(there.home, owner, there.run, lambda: there.now, there.fake.url)
        assert tokens.for_repository(f"{owner}/shop") == "of-gh" and tokens.bot() is None
    there.home.save_sign_in(name_for("acme"), there.home.sign_ins()[name_for("acme")])  # signed in with again
    assert there.token() == "app-token-1" and there.tokens.bot() == "swarm-cafe-1a2b[bot]"


def test_a_sign_in_of_step_6_still_works(there: There):
    """There was one for everything, without its owner. It says so when it isn't for this one."""
    there.as_app()
    there.fake.installed = True
    assert list(there.home.sign_ins()) == ["github"] and there.token() == "app-token-1"
    others = Tokens(there.home, "globex", there.run, lambda: there.now, there.fake.url)
    (problem,) = problems(others, "globex/library")
    assert "no sign-in for what globex has on GitHub" in problem and "login github globex/library" in problem


def test_the_app_isnt_installed_for_the_repository(there: There):
    there.as_app()
    with pytest.raises(NotInstalled, match="isn't installed for acme/shop"):
        there.token()
    (problem,) = there.problems()
    assert LINK in problem
    there.fake.installed = True
    there.fake.refuses_tokens = Answer(422, "There is at least one repository that does not exist")
    assert there.problems() == [problem]


def no_app(there: There) -> None:
    there.as_app()
    there.fake.app = None


def another_key(there: There) -> None:
    there.as_app()
    there.fake.make_app()


def no_key(there: There) -> None:
    there.as_app(pem="nonsense")


def suspended(there: There) -> None:
    there.as_app()
    there.fake.installed = True
    there.fake.refuses_tokens = Answer(403, "This installation has been suspended")


def no_sign_in(there: There) -> None:
    pass


def damaged(there: There) -> None:
    there.home.save_sign_in("github", '{"way": "app"}')


def signed_out(there: There) -> None:
    there.as_account()
    there.gh = CalledProcessError(1, ["gh"])


def without_gh(there: There) -> None:
    there.as_account()
    there.gh = FileNotFoundError("gh")


@pytest.mark.parametrize(
    "wrong",
    [no_app, another_key, no_key, suspended, no_sign_in, damaged, signed_out, without_gh],
    ids=lambda w: w.__name__,
)
def test_a_sign_in_that_doesnt_work_says_what_to_do(there: There, wrong: Any):
    """It's never an answer about an epic."""
    wrong(there)
    with pytest.raises(SignInRefused) as refused:
        there.token()
    told = str(refused.value)
    expected = {suspended: "https://github.com/apps/swarm-cafe-1a2b", without_gh: "https://cli.github.com"}
    assert expected.get(wrong, f"`{LOGIN}`") in told and "nonsense" not in told
    assert there.problems() == [told]


def test_when_github_is_away_nobody_knows(there: There):
    there.as_app()
    there.fake.away = True
    with pytest.raises(Unreachable):
        there.token()
    with pytest.raises(Unreachable):
        there.problems()


def test_the_token_of_your_account_is_asked_for_each_time(there: There):
    there.as_account()
    there.gh = there.fake.token + "\n"
    assert there.token() == there.token() == there.fake.token
    assert there.ran == [["gh", "auth", "token", "--hostname", "github.com"]] * 2
    assert there.problems() == []
    there.fake.person(there.fake.me, "read")
    (problem,) = there.problems()
    assert "may not write to acme/shop" in problem
    there.gh = "another"
    (problem,) = there.problems()
    assert f"`{LOGIN}`" in problem


@pytest.mark.parametrize("scopes", [None, "", "repo, workflow"])
def test_an_account_that_may_change_the_ci_or_doesnt_say(there: There, scopes: str | None):
    there.as_account()
    there.gh, there.fake.scopes = there.fake.token, scopes
    assert there.problems() == []


def test_an_account_that_may_not_change_the_ci(there: There):
    there.as_account()
    there.gh, there.fake.scopes = there.fake.token, "gist, read:org, repo"
    (problem,) = there.problems()
    assert "`gh auth refresh --scopes workflow`" in problem
