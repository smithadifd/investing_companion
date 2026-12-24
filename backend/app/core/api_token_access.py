"""Deny-by-default route policy for API-token requests.

An API token (``Authorization: Bearer ict_...``) may reach ONLY the
(method, path) pairs listed in ``API_TOKEN_ROUTE_ALLOWLIST``, and only when the
token carries one of the scopes that entry names. Every other route - including
any route added in future - answers 403 to an API token.

The policy is enforced twice, both from this one table:

* ``ApiTokenRouteGuardMiddleware`` rejects a token-bearing request for a
  non-allow-listed route before routing, so it covers routes that have no auth
  dependency at all (``/health``, ``/docs``, the login endpoints, ...).
* ``get_current_principal`` and ``get_current_user_optional``
  (``app.core.dependencies``) re-check the same table for every route that looks
  at the caller's login, so the policy still holds if the middleware is ever
  absent (e.g. a sub-application).

To open a new route to API tokens, add ONE line to the table below (templates
may use ``{id}`` / ``{symbol}`` / ``{uuid}``; see ``_PLACEHOLDERS``).
"""

import logging
import re
from urllib.parse import unquote_to_bytes

from fastapi.security.utils import get_authorization_scheme_param
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger(__name__)

# Every API token starts with this; a JWT never does (JWTs start with "eyJ").
API_TOKEN_PREFIX = "ict_"

SCOPE_PACK_READ = "pack:read"
SCOPE_APP_READ = "app:read"
SCOPE_ADVISOR_WRITE = "advisor:write"
KNOWN_SCOPES = frozenset({SCOPE_PACK_READ, SCOPE_APP_READ, SCOPE_ADVISOR_WRITE})

# Path templates. A segment is either a literal or one of these placeholders;
# placeholders match a WHOLE segment only (never a prefix, never across "/").
#   {id}     - ASCII digits only
#   {symbol} - an uppercase ticker: optional leading "^", then A-Z/0-9 and
#              interior "." or "-" (so "AAPL", "BRK.B", "^GSPC"; not "search",
#              not "..")
#   {uuid}   - a canonical hyphenated UUID (8-4-4-4-12 hex); events are keyed
#              by UUID, not by integer id
_PLACEHOLDERS: dict[str, re.Pattern[str]] = {
    "{id}": re.compile(r"[0-9]+"),
    "{uuid}": re.compile(
        r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    ),
    "{symbol}": re.compile(r"\^?[A-Z0-9][A-Z0-9.\-]*"),
}

_A = "/api/v1"

_PACK = frozenset({SCOPE_PACK_READ})
_READ = frozenset({SCOPE_APP_READ})
_WRITE = frozenset({SCOPE_ADVISOR_WRITE})
_READ_OR_WRITE = _READ | _WRITE

# (HTTP method, path or path template) -> the scopes that open it. A token needs
# only one of them. This is the ONLY table; both enforcement layers read it.
# Templates use the placeholders above. Anything absent is denied.
#
# app:read opens reads only: a GET that stores anything of the user's does not
# belong to it. GET /equity/{symbol} is such a one, it adds an unknown stock.
API_TOKEN_ROUTE_ALLOWLIST: dict[tuple[str, str], frozenset[str]] = {
    # --- pack:read: the context pack ---
    ("GET", f"{_A}/export/context-pack"): _PACK,
    ("GET", f"{_A}/export/outbox-status"): _PACK,
    ("GET", f"{_A}/export/contract-docs"): _PACK,
    # --- app:read: live data that no advisor action needs ---
    ("GET", f"{_A}/alerts/history"): _READ,
    ("GET", f"{_A}/trades/portfolio"): _READ,
    ("GET", f"{_A}/events"): _READ,
    ("GET", f"{_A}/lessons"): _READ,
    # --- advisor:write: exactly what the advisor-actions vocabulary maps to;
    # app:read opens the same reads, except the equity lookup ---
    # alerts (GET list = name resolution)
    ("GET", f"{_A}/alerts"): _READ_OR_WRITE,
    ("POST", f"{_A}/alerts"): _WRITE,
    ("PUT", f"{_A}/alerts/{{id}}"): _WRITE,
    ("DELETE", f"{_A}/alerts/{{id}}"): _WRITE,
    # watchlists
    ("GET", f"{_A}/watchlists"): _READ_OR_WRITE,
    ("GET", f"{_A}/watchlists/{{id}}"): _READ_OR_WRITE,
    ("POST", f"{_A}/watchlists"): _WRITE,
    ("POST", f"{_A}/watchlists/{{id}}/items"): _WRITE,
    ("PUT", f"{_A}/watchlists/{{id}}/items/{{id}}"): _WRITE,
    # ratios
    ("POST", f"{_A}/ratios"): _WRITE,
    # economic events
    ("POST", f"{_A}/events"): _WRITE,
    ("PUT", f"{_A}/events/{{uuid}}"): _WRITE,
    ("DELETE", f"{_A}/events/{{uuid}}"): _WRITE,
    # trades: create only (no edit/delete); accounts: read only (name resolution)
    ("POST", f"{_A}/trades"): _WRITE,
    ("GET", f"{_A}/accounts"): _READ_OR_WRITE,
    # triggers (the reads give name resolution and a before-state for revert;
    # the context pack's trigger rows carry no id)
    ("GET", f"{_A}/triggers"): _READ_OR_WRITE,
    ("GET", f"{_A}/triggers/{{id}}"): _READ_OR_WRITE,
    ("POST", f"{_A}/triggers"): _WRITE,
    ("PUT", f"{_A}/triggers/{{id}}"): _WRITE,
    ("POST", f"{_A}/triggers/{{id}}/retire"): _WRITE,
    # lessons
    ("POST", f"{_A}/lessons"): _WRITE,
    # audit receipt
    ("POST", f"{_A}/export/handoff-receipts"): _WRITE,
    # equity lookup (symbol resolution)
    ("GET", f"{_A}/equity/{{symbol}}"): _WRITE,
}


def _compile(template: str) -> tuple[str | re.Pattern[str], ...]:
    return tuple(_PLACEHOLDERS.get(seg, seg) for seg in template.split("/"))


# Built once from the table above: literal entries for exact lookup (a template
# string must never match itself as a literal path), template entries pre-split.
_LITERALS: dict[tuple[str, str], frozenset[str]] = {
    k: v for k, v in API_TOKEN_ROUTE_ALLOWLIST.items() if "{" not in k[1]
}
_TEMPLATES: tuple[
    tuple[str, tuple[str | re.Pattern[str], ...], frozenset[str]], ...
] = tuple(
    (method, _compile(tpl), scopes)
    for (method, tpl), scopes in API_TOKEN_ROUTE_ALLOWLIST.items()
    if "{" in tpl
)


def normalize_template(path: str) -> str:
    """Collapse every ``{name}`` parameter to ``{}`` (for comparing a table
    template with a live FastAPI route path whose parameter names differ)."""
    return re.sub(r"\{[^}]*\}", "{}", path)


API_TOKEN_ROUTE_DENIED_DETAIL = "API tokens cannot access this endpoint"

# Where a token starts. Used to scrub client-controlled text before it is logged.
# The server decodes a path once, so a token that was percent-encoded more than
# once arrives still encoded: each prefix character also matches as "%69" or
# "%2569".
_PREFIX_ANY_SPELLING = "".join(
    f"(?:{re.escape(c)}|%(?:25)*(?i:{ord(c):02x}))" for c in API_TOKEN_PREFIX
)
_TOKEN_START = re.compile(_PREFIX_ANY_SPELLING)
_REDACTED = "ict_[redacted]"
_MAX_DECODE_ROUNDS = 10


def _fully_decoded(text: str) -> bytes | None:
    """``text`` percent-decoded until it no longer changes.

    None if it still changes after ``_MAX_DECODE_ROUNDS`` rounds. Only to be
    looked at, never logged: it can hold line breaks.
    """
    raw = text.encode("utf-8", "surrogatepass")
    for _ in range(_MAX_DECODE_ROUNDS + 1):
        decoded = unquote_to_bytes(raw)
        if decoded == raw:
            return raw
        raw = decoded
    return None


def redact_tokens(text: str) -> str:
    """Return ``text`` without any API token, so that it is safe to log.

    Text without a token comes back unchanged. From the first token on, the rest
    is dropped: a token cut by "/" or "." would leave its second part behind.
    If what is left still spells the prefix once decoded (an escape can itself be
    escaped, as in "%6%39" for "i"), or cannot be decoded to the end, the whole
    text is replaced.
    """
    found = _TOKEN_START.search(text)
    kept = text if found is None else text[: found.start()]
    decoded = _fully_decoded(kept)
    if decoded is None or API_TOKEN_PREFIX.encode() in decoded:
        return _REDACTED
    return text if found is None else kept + _REDACTED


# "WEBSOCKET" is this module's own word for a WebSocket handshake.
_LOGGABLE_METHODS = frozenset(
    {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "WEBSOCKET"}
)


def loggable_method(method: str) -> str:
    """``method`` if it is one of the usual ones, else "other".

    The caller chooses the method, and it can be any text.
    """
    return method if method in _LOGGABLE_METHODS else "other"


def route_path(scope: Scope) -> str:
    """The request path relative to the app, as Starlette routing matches it.

    ``root_path`` (a deployment prefix such as ``/invest``) is stripped only
    when ``path`` actually starts with it at a segment boundary; otherwise the
    path is used unchanged. Mirrors ``starlette._utils.get_route_path``.
    """
    path: str = scope["path"]
    root_path: str = scope.get("root_path", "")
    if not root_path or not path.startswith(root_path):
        return path
    if path == root_path:
        return ""
    if path[len(root_path)] == "/":
        return path[len(root_path) :]
    return path


def is_api_token(credential: str | None) -> bool:
    """True if a bearer credential is an API token rather than a JWT."""
    return bool(credential) and credential.startswith(API_TOKEN_PREFIX)


def accepted_scopes(method: str, path: str) -> frozenset[str] | None:
    """The scopes that open (method, path) to an API token; any one is enough.

    None means the route is closed to every token. Literal entries match
    exactly; template entries match segment by segment (same segment count, each
    placeholder fully matching its segment).
    """
    method = method.upper()
    exact = _LITERALS.get((method, path))
    if exact is not None:
        return exact
    segments = path.split("/")
    for m, parts, scopes in _TEMPLATES:
        if m != method or len(parts) != len(segments):
            continue
        if all(
            seg == part if isinstance(part, str) else part.fullmatch(seg) is not None
            for part, seg in zip(parts, segments)
        ):
            return scopes
    return None


def bearer_credential(headers: Headers) -> str | None:
    """Extract the bearer credential exactly as ``HTTPBearer`` does."""
    authorization = headers.get("Authorization")
    scheme, credentials = get_authorization_scheme_param(authorization)
    if not authorization or scheme.lower() != "bearer" or not credentials:
        return None
    return credentials


class ApiTokenRouteGuardMiddleware:
    """Reject API-token requests to any route outside the allow-list.

    Pure ASGI (no response buffering). It never looks up the token - an
    allow-listed request passes through to the auth dependency, which validates
    the token and its scope; everything else is refused here with 403.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            credential = bearer_credential(Headers(scope=scope))
            if is_api_token(credential):
                method = (
                    scope.get("method", "GET")
                    if scope["type"] == "http"
                    else "WEBSOCKET"
                )
                path = route_path(scope)
                if accepted_scopes(method, path) is None:
                    logger.warning(
                        "API token refused for non-allow-listed route %s %s",
                        loggable_method(method),
                        redact_tokens(path),
                    )
                    if scope["type"] == "websocket":
                        await send({"type": "websocket.close", "code": 1008})
                        return
                    response = JSONResponse(
                        {"detail": API_TOKEN_ROUTE_DENIED_DETAIL}, status_code=403
                    )
                    await response(scope, receive, send)
                    return
        await self.app(scope, receive, send)
