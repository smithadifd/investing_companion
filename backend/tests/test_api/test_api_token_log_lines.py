"""The log lines around API tokens: their full text, and no token in any of them."""

import logging
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException, Request

from app.core.api_token_access import (
    SCOPE_ADVISOR_WRITE,
    SCOPE_PACK_READ,
    ApiTokenRouteGuardMiddleware,
    redact_tokens,
)
from app.core.dependencies import _principal_from_api_token
from app.services.api_token import ApiTokenService, generate_api_token
from tests.test_api.test_route_guards import _bearer, _mint

GUARD_LOG = "app.core.api_token_access"
AUTH_LOG = "app.core.dependencies"
SERVICE_LOG = "app.services.api_token"

MADE_UP = "ict_madeup00_not-a-real-token_123"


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
            "/api/v1/watchlists/ict_[redacted]",
        )
    ]
    _assert_no_token(lines, token)


# ---------------------------------------------------------------------------
# The method: a caller can send any text as one
# ---------------------------------------------------------------------------
async def _refuse(scope: dict) -> None:
    """Send ``scope``, with an API token, to the guard; the app is never reached."""

    async def unreachable(scope, receive, send):
        raise AssertionError("the guard let the request through")

    async def send(message):
        pass

    headers = [(b"authorization", b"Bearer " + MADE_UP.encode())]
    guard = ApiTokenRouteGuardMiddleware(unreachable)
    await guard({"headers": headers, **scope}, None, send)


@pytest.mark.parametrize(
    ("method", "logged"),
    [
        *((m, m) for m in "GET HEAD POST PUT PATCH DELETE OPTIONS".split()),
        ("get", "other"),
        ("GET ", "other"),
        ("BREW", "other"),
        (MADE_UP, "other"),
        ("GET\nWARNING a line of its own", "other"),
    ],
)
async def test_refusal_line_names_only_a_usual_method(caplog, method, logged):
    with caplog.at_level(logging.DEBUG, logger=GUARD_LOG):
        await _refuse({"type": "http", "method": method, "path": "/nowhere"})
    assert _lines(caplog, GUARD_LOG) == [
        (
            logging.WARNING,
            f"API token refused for non-allow-listed route {logged} /nowhere",
        )
    ]


async def test_refusal_line_of_a_websocket(caplog):
    with caplog.at_level(logging.DEBUG, logger=GUARD_LOG):
        await _refuse({"type": "websocket", "path": f"/nowhere/{MADE_UP}"})
    assert _lines(caplog, GUARD_LOG) == [
        (
            logging.WARNING,
            "API token refused for non-allow-listed route "
            "WEBSOCKET /nowhere/ict_[redacted]",
        )
    ]


@pytest.mark.parametrize("held", [True, False], ids=["scope-held", "scope-missing"])
async def test_auth_lines_name_only_a_usual_method(db, test_user, caplog, held):
    """The route table is read without regard to case, so "get" comes this far."""
    scopes = (SCOPE_ADVISOR_WRITE,) if held else (SCOPE_PACK_READ,)
    row, token = await _mint(db, test_user, scopes=scopes)
    request = Request(
        {"type": "http", "method": "get", "path": "/api/v1/alerts", "headers": []}
    )
    with caplog.at_level(logging.DEBUG, logger=AUTH_LOG):
        if held:
            await _principal_from_api_token(request, token, db)
        else:
            with pytest.raises(HTTPException):
                await _principal_from_api_token(request, token, db)
    assert _lines(caplog, AUTH_LOG) == [
        (
            logging.INFO,
            f"API token authenticated id={row.id} prefix={row.token_prefix} "
            f"user_id={test_user.id} route=other /api/v1/alerts",
        )
        if held
        else (
            logging.WARNING,
            f"API token id={row.id} prefix={row.token_prefix} lacks the scope "
            "for other /api/v1/alerts",
        )
    ]


# ---------------------------------------------------------------------------
# Escapes whose own characters are escaped again
# ---------------------------------------------------------------------------
def _escape(char: str) -> str:
    return f"%{ord(char):02x}"


# Spellings of one character with the hex digits ``a`` and ``b``.
_NESTED = {
    "second": lambda a, b: f"%{a}{_escape(b)}",
    "first": lambda a, b: f"%{_escape(a)}{b}",
    "both": lambda a, b: f"%{_escape(a)}{_escape(b)}",
    "percent-second": lambda a, b: f"%25{a}{_escape(b)}",
    "percent-first": lambda a, b: f"%25{_escape(a)}{b}",
    "percent-both": lambda a, b: f"%25{_escape(a)}{_escape(b)}",
    "five-of-percent": lambda a, b: f"%2{_escape('5')}{a}{b}",
    "five-of-percent-both": lambda a, b: f"%2{_escape('5')}{_escape(a)}{_escape(b)}",
    "two-of-percent": lambda a, b: f"%{_escape('2')}5{a}{b}",
}
_HEX_SPELLINGS = [("i", "69"), ("c", "63"), ("t", "74"), ("_", "5F"), ("_", "5f")]


@pytest.mark.parametrize("nest", _NESTED.values(), ids=_NESTED.keys())
def test_nested_escapes_of_the_prefix_replace_the_whole_text(nest):
    spelled = {char + digits: nest(*digits) for char, digits in _HEX_SPELLINGS}
    for (char, _), nested in zip(_HEX_SPELLINGS, spelled.values(), strict=True):
        text = "/nowhere/" + MADE_UP.replace(char, nested, 1)
        assert redact_tokens(text) == "ict_[redacted]", text
    every = "".join(spelled[key] for key in ("i69", "c63", "t74", "_5F"))
    assert redact_tokens(f"/nowhere/{every}{MADE_UP[4:]}") == "ict_[redacted]"


def test_the_spellings_the_reviews_found():
    """The generated list above, for "i", written out."""
    assert [nest("6", "9") for nest in _NESTED.values()] == [
        "%6%39",
        "%%369",
        "%%36%39",
        "%256%39",
        "%25%369",
        "%25%36%39",
        "%2%3569",
        "%2%35%36%39",
        "%%32569",
    ]


async def test_refusal_line_of_a_nested_escape(caplog):
    path = "/nowhere/%6%39" + MADE_UP[1:]
    with caplog.at_level(logging.DEBUG, logger=GUARD_LOG):
        await _refuse({"type": "http", "method": "GET", "path": path})
    assert _lines(caplog, GUARD_LOG) == [
        (
            logging.WARNING,
            "API token refused for non-allow-listed route GET ict_[redacted]",
        )
    ]


def test_a_nested_escape_before_a_plain_token():
    text = f"/%6%39{MADE_UP[1:]}/{MADE_UP}"
    assert redact_tokens(text) == "ict_[redacted]"


@pytest.mark.parametrize("position", range(4))
def test_five_levels_of_percent_keep_the_text_before_the_token(position):
    deep = "%" + "25" * 5 + f"{ord(MADE_UP[position]):02X}"
    text = "/nowhere/" + MADE_UP[:position] + deep + MADE_UP[position + 1 :]
    assert redact_tokens(text) == "/nowhere/ict_[redacted]"


@pytest.mark.parametrize("cut", ["/", "%2F", ".", "?", " ", "\n"])
def test_a_token_cut_in_two_leaves_no_second_part(cut):
    text = f"/nowhere/{MADE_UP[:20]}{cut}{MADE_UP[20:]}"
    assert redact_tokens(text) == "/nowhere/ict_[redacted]"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "/api/v1/equity/%5EGSPC/%69%63/a%20b",
        "%5EGSPC",
        "BRK%2EB",
        "a%2520b",
        "%E2%82%AC",
        "%",
        "%zz",
        "%2%36%39ct_",  # decodes to "&9ct_"
        "a%0Ab",
        "\u20ac\udc80",
        "%" + "25" * 9 + "41",  # ten rounds to "A"
    ],
)
def test_text_without_a_token_is_unchanged(text):
    assert redact_tokens(text) == text


def test_text_that_needs_more_than_ten_rounds_is_replaced():
    assert redact_tokens("/nowhere/%" + "25" * 10 + "41") == "ict_[redacted]"


@pytest.mark.parametrize(
    ("text", "redacted"),
    [
        pytest.param("%25" * 33_334, "%25" * 33_334, id="many-escapes"),
        pytest.param("%" + "25" * 50_000, "ict_[redacted]", id="one-deep-escape"),
        pytest.param(
            "i%" + "25" * 50_000 + "63", "ict_[redacted]", id="deep-second-letter"
        ),
    ],
)
def test_a_long_text_ends_quickly(text, redacted):
    start = time.perf_counter()
    result = redact_tokens(text)
    assert time.perf_counter() - start < 0.5
    assert result == redacted
