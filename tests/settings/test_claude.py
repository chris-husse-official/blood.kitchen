"""What the swarm has to know about Claude."""

from datetime import UTC, datetime
from typing import Any

import pytest

from swarm_cafe.providers import REAL, Trouble
from swarm_cafe.runner import trial
from swarm_cafe.settings import Model

CLAUDE = REAL["claude"]
RESET = datetime(2027, 1, 1, 18, tzinfo=UTC)
REJECTED = {"status": "rejected", "resetsAt": int(RESET.timestamp()), "rateLimitType": "five_hour"}


def failed(code: int, message: str, **data: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": 4, "error": {"code": code, "message": message, **({"data": data} if data else {})}}


def test_how_claude_is_started():
    assert CLAUDE.agent(Model("claude", "opus", "high")) == ["--model", "opus", "claude"]
    assert CLAUDE.secret_variable == "CLAUDE_CODE_OAUTH_TOKEN"


def test_how_to_sign_in_to_claude_and_how_that_is_tried():
    assert "`claude setup-token`" in CLAUDE.how_to_sign_in
    assert CLAUDE.cheapest == Model("claude", "sonnet", "low")
    assert trial.REQUEST == "Reply with OK"


@pytest.mark.parametrize(
    ("line", "kind", "until"),
    [
        (failed(-32000, "Authentication required"), "sign_in", None),
        (
            failed(
                -32603,
                "Failed to authenticate. API Error: 401 OAuth access token has expired",
                errorKind="authentication_failed",
            ),
            "sign_in",
            None,
        ),
        (
            failed(
                -32603,
                "Failed to authenticate: OAuth token revoked. Please log in again or contact your administrator.",
                errorKind="authentication_failed",
            ),
            "sign_in",
            None,
        ),
        (
            failed(
                -32603,
                "Failed to authenticate. API Error: 403 OAuth token has been revoked",
                errorKind="authentication_failed",
            ),
            "sign_in",
            None,
        ),
        (
            failed(
                -32603,
                "Your organization has disabled Claude subscription access for Claude Code",
                errorKind="oauth_org_not_allowed",
            ),
            "sign_in",
            None,
        ),
        (
            failed(
                -32003,
                "You've hit your session limit · resets 6pm",
                resetsAt="2027-01-01T18:00:00.000Z",
                errorKind="rate_limit",
                rateLimit=REJECTED,
            ),
            "usage_limit",
            RESET,
        ),
        (failed(-32003, "Quota exceeded", errorKind="rate_limit", rateLimit=REJECTED), "usage_limit", RESET),
        (failed(-32003, "Quota exceeded", errorKind="rate_limit"), "usage_limit", None),
        (failed(-32003, "Quota exceeded", resetsAt="soon"), "usage_limit", None),
        (
            failed(-32603, "You've hit your weekly limit · resets Mon", errorKind="rate_limit"),
            "usage_limit",
            None,
        ),
        (
            failed(
                -32603,
                "API Error: Server is temporarily limiting requests",
                errorKind="rate_limit",
            ),
            "passing",
            None,
        ),
        (failed(-32603, "API Error: Repeated 529 Overloaded errors.", errorKind="overloaded"), "passing", None),
        (failed(-32603, "API Error: 500 Internal server error", errorKind="server_error"), "passing", None),
        (failed(-32603, "API Error: Repeated 529 Overloaded errors."), "passing", None),
    ],
)
def test_what_claude_says_when(line: dict[str, Any], kind: str, until: datetime | None):
    assert CLAUDE.trouble(line) == Trouble(kind, line["error"]["message"], until)  # pyright: ignore[reportArgumentType]


@pytest.mark.parametrize(
    "line",
    [
        failed(-32602, "Invalid value for config option effort: huge"),
        failed(-32002, "Resource not found", sessionId="x"),
        failed(-32603, "There's an issue with the selected model", errorKind="model_not_found"),
        failed(-32603, "Failed to authenticate. API Error: 403 Forbidden", errorKind="authentication_failed"),
        {"jsonrpc": "2.0", "id": 4, "result": {"stopReason": "end_turn"}},
        {"jsonrpc": "2.0", "method": "session/update", "params": {"text": "Overloaded. You've hit your session limit"}},
        {"error": "Overloaded"},
        {"error": {"code": -32603, "message": None, "data": "x"}},
        {},
    ],
)
def test_everything_else_is_no_trouble_of_the_provider(line: dict[str, Any]):
    assert CLAUDE.trouble(line) is None
