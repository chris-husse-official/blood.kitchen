"""The real GitHub. Only `just github-tests` runs these tests, with the trial app from the file in `SWARM_GITHUB_APP`
as the swarm, and your own account from `gh` as the colleague."""

import os
import re
import secrets
from typing import IO, Any

import pytest

from swarm_cafe.connectors.merge_requests import SignInRefused
from swarm_cafe.repo.git import Git
from tests.support import real_github
from tests.support.real_github import Trial

_LOCK = pytest.StashKey[IO[str]]()
_RUN = "SWARM_GITHUB_RUN"  # the prefix of this run's branches, which all its processes share


def pytest_configure(config: pytest.Config) -> None:
    if config.option.markexpr != "github":
        return
    config.option.tbstyle = "short"  # a longer one shows what functions were given, such as the app's key
    if not hasattr(config, "workerinput"):  # before any worker starts
        if not config.option.collectonly:
            try:
                config.stash[_LOCK] = real_github.only_run()  # until this process ends, so also while it cleans up
            except real_github.AnotherRun as other:
                raise pytest.UsageError(str(other)) from None
        os.environ[_RUN] = f"trial-{secrets.token_hex(4)}/"


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session: pytest.Session) -> None:
    """Once, when all processes of the run have ended."""
    if session.config.option.markexpr == "github" and not hasattr(session.config, "workerinput"):
        real_github.end(os.environ[_RUN])


@pytest.fixture(scope="session")
def trial() -> Trial:
    if _RUN not in os.environ:
        pytest.fail("Run it with `just github-tests`", pytrace=False)
    try:
        return real_github.begin(os.environ[_RUN])
    except (real_github.NoSignIn, SignInRefused) as none:
        pytest.fail(str(none), pytrace=False)


@pytest.fixture
def name(request: pytest.FixtureRequest) -> str:
    """Of this test, as a part of the names of its branches."""
    return re.sub(r"\W+", "-", request.node.nodeid.partition("::")[2]).strip("-").lower()


@pytest.fixture(autouse=True)
def nobodys_address(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """GitHub gives a commit to whoever has its address. This one can't be anybody's."""
    variables = Git._variables

    def without(self: Git, *given: Any) -> dict[str, str]:
        address = "noreply@swarm.cafe.invalid"
        return variables(self, *given) | {"GIT_AUTHOR_EMAIL": address, "GIT_COMMITTER_EMAIL": address}

    monkeypatch.setattr(Git, "_variables", without)
