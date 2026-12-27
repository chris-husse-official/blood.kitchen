"""How the tests with real models get their sign-in. No model is asked here."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from swarm_cafe.home import Home
from tests.support.machines_sign_in import NoSignIn, Token, only_in_memory, token

NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)
HOUR = timedelta(hours=1)


def saved(folder: Path, left: timedelta, access: object = "machine's") -> Path:
    file = folder / "credentials.json"
    until = int((NOW + left).timestamp() * 1000)
    there = {"accessToken": access, "refreshToken": "never-this", "expiresAt": until}
    file.write_text(json.dumps({"claudeAiOauth": there}))
    return file


def test_the_variable_comes_first(tmp_path: Path):
    for file in (saved(tmp_path, HOUR), tmp_path / "none"):
        assert token({"CLAUDE_CODE_OAUTH_TOKEN": "from-ci"}, file, NOW, HOUR) == "from-ci"


def test_otherwise_its_the_machines_and_read_anew_each_time(tmp_path: Path):
    file = saved(tmp_path, 2 * HOUR)
    before = file.read_bytes()
    assert token({}, file, NOW, HOUR) == "machine's" and file.read_bytes() == before
    saved(tmp_path, 2 * HOUR, "renewed")
    assert token({"CLAUDE_CODE_OAUTH_TOKEN": ""}, file, NOW, HOUR) == "renewed"


def test_too_little_time_left_is_said(tmp_path: Path):
    assert token({}, saved(tmp_path, HOUR), NOW, HOUR) == "machine's"
    with pytest.raises(NoSignIn, match="ends in 59 minutes, and this test may take 60") as short:
        token({}, saved(tmp_path, HOUR - timedelta(seconds=1)), NOW, HOUR)
    with pytest.raises(NoSignIn, match="has ended") as over:
        token({}, saved(tmp_path, -HOUR), NOW, HOUR)
    for said in (short, over):
        assert "machine's" not in str(said.value) and "never-this" not in str(said.value)


@pytest.mark.parametrize("text", ["{", "[]", "{}", '{"claudeAiOauth": {"accessToken": "", "expiresAt": 1}}', None])
def test_without_one_it_says_where_it_looked(tmp_path: Path, text: str | None):
    file = tmp_path / "credentials.json"
    if text is not None:
        file.write_text(text)
    with pytest.raises(NoSignIn, match="CLAUDE_CODE_OAUTH_TOKEN isn't set") as none:
        token({}, file, NOW, HOUR)
    assert str(file) in str(none.value)


@pytest.mark.parametrize("access", [None, "", 5, ["machine's"]])
def test_only_a_text_is_a_sign_in(tmp_path: Path, access: object):
    with pytest.raises(NoSignIn, match="has none"):
        token({}, saved(tmp_path, 2 * HOUR, access), NOW, HOUR)


def test_a_failed_test_doesnt_show_it():
    given = Token("a-secret")
    assert "a-secret" not in repr(given) and "a-secret" not in repr({"variable": given})
    assert f"{given}" == "a-secret" and json.dumps(given) == '"a-secret"'


def test_a_swarm_gets_it_without_a_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    only_in_memory(monkeypatch, "claude")
    home = Home(tmp_path, "one")
    assert home.sign_in("claude") is None
    home.save_sign_in("scripted", "on-disk")
    home.save_sign_in("claude", "a-secret")
    assert (Home(tmp_path, "one").sign_in("claude"), home.sign_in("scripted")) == ("a-secret", "on-disk")
    assert not any("a-secret" in file.read_text() for file in tmp_path.rglob("*") if file.is_file())
