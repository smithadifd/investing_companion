"""The log lines around API tokens: their full text, and no token in any of them."""

import logging
from datetime import datetime, timedelta, timezone

import pytest

from app.core.api_token_access import SCOPE_ADVISOR_WRITE, redact_tokens
from app.services.api_token import ApiTokenService, generate_api_token
from tests.test_api.test_route_guards import _bearer, _mint

GUARD_LOG = "app.core.api_token_access"
AUTH_LOG = "app.core.dependencies"
SERVICE_LOG = "app.services.api_token"


def _lines(caplog, name: str) -> list[tuple[int, str]]:
    return [(r.levelno, r.getMessage()) for r in caplog.records if r.name == name]


def _assert_no_token(lines: list[tuple[int, str]], token: str) -> None:
    assert lines
    for _, message in lines:
        assert token not in message
        assert token.split("_", 2)[2] not in message


# ---------------------------------------------------------------------------
# A rejected token: the line names its public prefix
# ---------------------------------------------------------------------------
async def test_hash_mismatch_line(db, test_user, caplog):
    row, token = await _mint(db, test_user)
    tampered = token + "x"
    with caplog.at_level(logging.DEBUG, logger=SERVICE_LOG):
        assert await ApiTokenService(db).authenticate(tampered) is None
    lines = _lines(caplog, SERVICE_LOG)
    assert lines == [
        (
            logging.WARNING,
            f"API token rejected: hash mismatch prefix={row.token_prefix}",
        )
    ]
    _assert_no_token(lines, token)


async def test_revoked_line(db, test_user, caplog):
    row, token = await _mint(db, test_user)
    await ApiTokenService(db).revoke(row)
    with caplog.at_level(logging.DEBUG, logger=SERVICE_LOG):
        assert await ApiTokenService(db).authenticate(token) is None
    lines = _lines(caplog, SERVICE_LOG)
    assert lines == [
        (
            logging.WARNING,
            f"API token rejected: revoked id={row.id} prefix={row.token_prefix}",
        )
    ]
    _assert_no_token(lines, token)


async def test_expired_line(db, test_user, caplog):
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    row, token = await _mint(db, test_user, expires_at=past)
    with caplog.at_level(logging.DEBUG, logger=SERVICE_LOG):
        assert await ApiTokenService(db).authenticate(token) is None
    lines = _lines(caplog, SERVICE_LOG)
    assert lines == [
        (
            logging.WARNING,
            f"API token rejected: expired id={row.id} prefix={row.token_prefix}",
        )
    ]
    _assert_no_token(lines, token)


# ---------------------------------------------------------------------------
# An accepted token: with and without the scope the route needs
# ---------------------------------------------------------------------------
async def test_authenticated_line(client, db, test_user, caplog):
    row, token = await _mint(db, test_user, scopes=(SCOPE_ADVISOR_WRITE,))
    with caplog.at_level(logging.DEBUG, logger=AUTH_LOG):
        resp = await client.get("/api/v1/alerts", headers=_bearer(token))
    assert resp.status_code == 200, resp.text
    lines = _lines(caplog, AUTH_LOG)
    assert lines == [
        (
            logging.INFO,
            f"API token authenticated id={row.id} prefix={row.token_prefix} "
            f"user_id={test_user.id} route=GET /api/v1/alerts",
        )
    ]
    _assert_no_token(lines, token)


async def test_missing_scope_line(client, db, test_user, caplog):
    row, token = await _mint(db, test_user)
    with caplog.at_level(logging.DEBUG, logger=AUTH_LOG):
        resp = await client.get("/api/v1/alerts", headers=_bearer(token))
    assert resp.status_code == 403
    lines = _lines(caplog, AUTH_LOG)
    assert lines == [
        (
            logging.WARNING,
            f"API token id={row.id} prefix={row.token_prefix} lacks the scope "
            "for GET /api/v1/alerts",
        )
    ]
    _assert_no_token(lines, token)


# ---------------------------------------------------------------------------
# A closed route with a token in its path. The server decodes a path once, so
# each "%25.." below reaches the guard as a "%.." that is still encoded.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "spell",
    [
        pytest.param(lambda t: t, id="plain"),
        pytest.param(lambda t: "%2569" + t[1:], id="prefix-letter-encoded"),
        pytest.param(lambda t: "%252569" + t[1:], id="prefix-letter-encoded-deeper"),
        pytest.param(lambda t: t.replace("_", "%255F"), id="underscores-encoded"),
        pytest.param(
            lambda t: t.replace("_", "%255f"), id="underscores-encoded-lowercase"
        ),
        pytest.param(lambda t: t[:12] + "%255F" + t[13:], id="separator-encoded"),
        pytest.param(
            lambda t: "".join(f"%25{ord(c):02X}" for c in t),
            id="every-character-encoded",
        ),
    ],
)
async def test_closed_route_line_redacts_a_token_in_the_path(client, caplog, spell):
    token, _ = generate_api_token()
    with caplog.at_level(logging.DEBUG, logger=GUARD_LOG):
        resp = await client.get(
            f"/api/v1/watchlists/{spell(token)}/items", headers=_bearer(token)
        )
    assert resp.status_code == 403
    lines = _lines(caplog, GUARD_LOG)
    assert lines == [
        (
            logging.WARNING,
            "API token refused for non-allow-listed route GET "
            "/api/v1/watchlists/ict_[redacted]/items",
        )
    ]
    _assert_no_token(lines, token)


def test_redaction_leaves_other_encoded_text_alone():
    text = "/api/v1/equity/%5EGSPC/%69%63/a%20b"
    assert redact_tokens(text) == text
