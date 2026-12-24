"""The ``app:read`` API-token scope: live data, and nothing that changes it."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.api_token_access import (
    API_TOKEN_ROUTE_ALLOWLIST,
    SCOPE_ADVISOR_WRITE,
    SCOPE_APP_READ,
    SCOPE_PACK_READ,
)
from app.db.base import Base
from app.db.models.alert import AlertHistory
from app.db.models.economic_event import EconomicEvent
from app.db.models.equity import Equity
from app.db.models.price_history import PriceHistory
from app.schemas.equity import QuoteResponse
from app.schemas.trigger import TriggerCreate
from app.services.api_token import ApiTokenService
from app.services.data_providers.yahoo import YahooFinanceProvider
from app.services.equity import EquityService
from app.services.trigger import TriggerService
from tests.factories import (
    create_test_account,
    create_test_alert,
    create_test_equity,
    create_test_lesson,
    create_test_trade,
    create_test_user,
    create_test_watchlist,
    create_test_watchlist_item,
)
from tests.test_api.test_route_guards import (
    MISSING_SCOPE_DETAIL,
    _bearer,
    _mint,
    _raw_token,
)

A = "/api/v1"
EVENTS = f"{A}/events"
HISTORY = f"{A}/alerts/history"
PORTFOLIO = f"{A}/trades/portfolio"

# What each scope opens, written out: a line too many in the table fails here.
SHARED_READS = {
    ("GET", f"{A}/alerts"),
    ("GET", f"{A}/watchlists"),
    ("GET", f"{A}/watchlists/{{id}}"),
    ("GET", f"{A}/triggers"),
    ("GET", f"{A}/triggers/{{id}}"),
    ("GET", f"{A}/accounts"),
}
OPENED = {
    SCOPE_PACK_READ: {
        ("GET", f"{A}/export/context-pack"),
        ("GET", f"{A}/export/outbox-status"),
        ("GET", f"{A}/export/contract-docs"),
    },
    SCOPE_APP_READ: SHARED_READS
    | {
        ("GET", f"{A}/alerts/history"),
        ("GET", f"{A}/trades/portfolio"),
        ("GET", f"{A}/events"),
        ("GET", f"{A}/lessons"),
    },
    SCOPE_ADVISOR_WRITE: SHARED_READS
    | {
        ("POST", f"{A}/alerts"),
        ("PUT", f"{A}/alerts/{{id}}"),
        ("DELETE", f"{A}/alerts/{{id}}"),
        ("POST", f"{A}/watchlists"),
        ("POST", f"{A}/watchlists/{{id}}/items"),
        ("PUT", f"{A}/watchlists/{{id}}/items/{{id}}"),
        ("POST", f"{A}/ratios"),
        ("POST", f"{A}/events"),
        ("PUT", f"{A}/events/{{uuid}}"),
        ("DELETE", f"{A}/events/{{uuid}}"),
        ("POST", f"{A}/trades"),
        ("POST", f"{A}/triggers"),
        ("PUT", f"{A}/triggers/{{id}}"),
        ("POST", f"{A}/triggers/{{id}}/retire"),
        ("POST", f"{A}/lessons"),
        ("POST", f"{A}/export/handoff-receipts"),
        ("GET", f"{A}/equity/{{symbol}}"),
    },
}


@pytest.mark.parametrize("scope", sorted(OPENED))
def test_a_scope_opens_exactly_the_written_routes(scope):
    table = {r for r, scopes in API_TOKEN_ROUTE_ALLOWLIST.items() if scope in scopes}
    assert table == OPENED[scope]


def test_app_read_opens_no_method_but_get():
    methods = {
        method
        for (method, _), scopes in API_TOKEN_ROUTE_ALLOWLIST.items()
        if SCOPE_APP_READ in scopes
    }
    assert methods == {"GET"}


# ---------------------------------------------------------------------------
# Every opened route, with real rows of two users
# ---------------------------------------------------------------------------
class _FixedProvider:
    """Stands in for the price provider and counts what it is asked for."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def get_quote(self, symbol: str) -> QuoteResponse:
        self.asked.append(symbol)
        return QuoteResponse(
            symbol=symbol,
            price=Decimal("120"),
            change=Decimal("2"),
            change_percent=Decimal("1.7"),
            open=Decimal("118"),
            high=Decimal("121"),
            low=Decimal("117"),
            previous_close=Decimal("118"),
            volume=1_000,
            timestamp=datetime.now(timezone.utc),
        )


@pytest.fixture
def provider(monkeypatch) -> _FixedProvider:
    fixed = _FixedProvider()
    monkeypatch.setattr("app.services.equity.get_quote_provider", lambda: fixed)
    return fixed


async def _seed(db: AsyncSession, user, tag: str) -> SimpleNamespace:
    """One row of everything a token can read; every text in it carries ``tag``."""
    equity = await create_test_equity(db, symbol=f"{tag}EQ", name=f"{tag} Corp")
    db.add(
        PriceHistory(
            equity_id=equity.id,
            timestamp=datetime(2026, 12, 1, tzinfo=timezone.utc),
            open=1,
            high=1,
            low=1,
            close=1,
        )
    )
    watchlist = await create_test_watchlist(db, name=f"{tag} list", user_id=user.id)
    await create_test_watchlist_item(
        db, watchlist, equity, thesis=f"{tag} thesis", target_price=Decimal("50")
    )
    alert = await create_test_alert(
        db, equity, name=f"{tag} alert", last_checked_value=50, user_id=user.id
    )
    db.add(
        AlertHistory(
            alert_id=alert.id,
            triggered_value=100,
            threshold_value=100,
            notification_sent=False,
        )
    )
    entry = await TriggerService(db, user.id).create_trigger(
        TriggerCreate(name=f"{tag} entry", rule="r", action="a", alert_ids=[alert.id])
    )
    account = await create_test_account(db, user, name=f"{tag} account")
    await create_test_trade(db, equity, user, account_id=account.id)
    await create_test_lesson(db, equity, user, lesson=f"{tag} lesson")
    db.add(
        EconomicEvent(
            event_type="custom",
            user_id=user.id,
            event_date=date.today() + timedelta(days=3),
            title=f"{tag} event",
        )
    )
    await db.flush()
    return SimpleNamespace(
        user=user, alert_id=alert.id, watchlist_id=watchlist.id, entry_id=entry.id
    )


@pytest_asyncio.fixture
async def world(db: AsyncSession, test_user, provider) -> SimpleNamespace:
    other = await create_test_user(db, email="other-reader@example.com")
    mine = await _seed(db, test_user, "MINE")
    theirs = await _seed(db, other, "THEIRS")
    db.add(
        EconomicEvent(
            event_type="cpi",
            event_date=date.today() + timedelta(days=2),
            title="PUBLIC event",
            source="seed",
        )
    )
    await db.flush()
    row, token = await _mint(db, test_user, scopes=(SCOPE_APP_READ,))
    return SimpleNamespace(
        mine=mine, theirs=theirs, token_id=row.id, token=token, provider=provider
    )


def _opened_urls(mine: SimpleNamespace) -> list[str]:
    """A URL with a real row behind it for every route of the scope."""
    ids = {
        f"{A}/watchlists/{{id}}": f"{A}/watchlists/{mine.watchlist_id}",
        f"{A}/triggers/{{id}}": f"{A}/triggers/{mine.entry_id}",
    }
    urls = [ids.get(path, path) for _, path in sorted(OPENED[SCOPE_APP_READ])]
    assert not [url for url in urls if "{" in url]
    return urls


async def _all_rows(db: AsyncSession) -> dict[str, list[dict]]:
    """Every row of every table, in a fixed order."""
    rows = {}
    for table in Base.metadata.sorted_tables:
        result = await db.execute(select(table))
        rows[table.name] = sorted((dict(r) for r in result.mappings()), key=repr)
    return rows


async def test_reading_every_route_changes_only_the_last_used_time(
    client: AsyncClient, db: AsyncSession, world
):
    before = await _all_rows(db)
    for name in "alerts alert_history watchlist_items triggers trigger_alerts".split():
        assert before[name], name
    for name in "accounts trades economic_events lessons setting_changes".split():
        assert before[name], name

    urls = _opened_urls(world.mine)
    urls += [f"{url}?include_quotes=false" for url in urls]
    for url in urls:
        response = await client.get(url, headers=_bearer(world.token))
        assert response.status_code == 200, (url, response.text)

    after = await _all_rows(db)
    used = {
        moment: [
            r.pop("last_used_at")
            for r in rows["api_tokens"]
            if r["id"] == world.token_id
        ]
        for moment, rows in (("before", before), ("after", after))
    }
    assert used["before"] == [None]
    assert used["after"][0] is not None
    assert after == before


async def test_every_route_shows_the_owners_rows_and_nobody_elses(
    client: AsyncClient, world
):
    for url in _opened_urls(world.mine):
        response = await client.get(url, headers=_bearer(world.token))
        assert response.status_code == 200, (url, response.text)
        assert "THEIRS" not in response.text, url
        if url == HISTORY:  # its rows name the alert by id only
            alerts = [row["alert_id"] for row in response.json()["data"]]
            assert alerts == [world.mine.alert_id]
        else:
            assert "MINE" in response.text, url


async def test_another_users_rows_are_not_found_by_id(client: AsyncClient, world):
    for path in (
        f"watchlists/{world.theirs.watchlist_id}",
        f"triggers/{world.theirs.entry_id}",
    ):
        response = await client.get(f"{A}/{path}", headers=_bearer(world.token))
        assert response.status_code == 404, path


async def test_app_read_is_refused_at_the_equity_lookup_and_stores_nothing(
    client: AsyncClient, db: AsyncSession, world, monkeypatch
):
    """The lookup stores a stock the app does not know yet, so it stays closed.

    The stand-ins below would let it find and store one.
    """

    async def get_info(self, symbol: str) -> dict:
        return {"symbol": symbol, "longName": "Stored by a read"}

    async def get_fundamentals(self, symbol: str) -> None:
        return None

    monkeypatch.setattr(YahooFinanceProvider, "get_info", get_info)
    monkeypatch.setattr(EquityService, "get_fundamentals", get_fundamentals)
    stocks = select(func.count(Equity.id))
    before = await db.scalar(stocks)
    response = await client.get(f"{A}/equity/ZZZZ", headers=_bearer(world.token))
    after = await db.scalar(stocks)
    assert (response.status_code, after) == (403, before)


# ---------------------------------------------------------------------------
# /events answers without a login too; a token is still checked
# ---------------------------------------------------------------------------
def _titles(response) -> set[str]:
    assert response.status_code == 200, response.text
    return {event["title"] for event in response.json()["data"]}


async def test_events_without_a_login_are_the_public_ones(client: AsyncClient, world):
    assert _titles(await client.get(EVENTS)) == {"PUBLIC event"}


async def test_events_with_a_login_or_the_scope_include_the_owners(
    client: AsyncClient, world, auth_headers
):
    expected = {"PUBLIC event", "MINE event"}
    assert _titles(await client.get(EVENTS, headers=auth_headers)) == expected
    by_token = await client.get(EVENTS, headers=_bearer(world.token))
    assert _titles(by_token) == expected


@pytest.mark.parametrize("scope", [SCOPE_PACK_READ, SCOPE_ADVISOR_WRITE])
async def test_events_refuse_a_token_without_the_scope(
    client: AsyncClient, db: AsyncSession, test_user, scope
):
    _, token = await _mint(db, test_user, scopes=(scope,))
    response = await client.get(EVENTS, headers=_bearer(token))
    assert response.status_code == 403
    assert response.json()["detail"] == MISSING_SCOPE_DETAIL


async def test_events_refuse_an_invalid_token(
    client: AsyncClient, db: AsyncSession, test_user
):
    row, revoked = await _mint(db, test_user, scopes=(SCOPE_APP_READ,))
    await ApiTokenService(db).revoke(row)
    past = datetime.now(timezone.utc) - timedelta(seconds=1)
    expired = await _raw_token(db, test_user, [SCOPE_APP_READ], expires_at=past)
    for kind, token in (
        ("made up", "ict_x"),
        ("revoked", revoked),
        ("expired", expired),
    ):
        response = await client.get(EVENTS, headers=_bearer(token))
        assert response.status_code == 401, kind


async def test_events_refuse_the_token_of_a_disabled_user(
    client: AsyncClient, db: AsyncSession
):
    user = await create_test_user(db, email="disabled@example.com", is_active=False)
    _, token = await _mint(db, user, scopes=(SCOPE_APP_READ,))
    response = await client.get(EVENTS, headers=_bearer(token))
    assert response.status_code == 403


# ---------------------------------------------------------------------------
# For a program that reads on a schedule
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("include", [False, True])
async def test_quotes_are_asked_for_only_when_included(
    client: AsyncClient, world, monkeypatch, include
):
    """Counted before the quote cache, which can answer without the provider."""
    asked: list[str] = []

    async def get_quote(self, symbol: str) -> None:
        asked.append(symbol)

    monkeypatch.setattr(EquityService, "get_quote", get_quote)
    for url in (PORTFOLIO, f"{A}/watchlists/{world.mine.watchlist_id}"):
        response = await client.get(
            url, params={"include_quotes": include}, headers=_bearer(world.token)
        )
        assert response.status_code == 200, response.text
    assert asked == (["MINEEQ", "MINEEQ"] if include else [])


async def test_a_portfolio_without_quotes_has_null_for_every_price(
    client: AsyncClient, world
):
    response = await client.get(
        PORTFOLIO, params={"include_quotes": False}, headers=_bearer(world.token)
    )
    data = response.json()["data"]
    (position,) = data["positions"]
    for field in ("current_value", "total_unrealized_pnl", "day_change"):
        assert data[field] is None, field
    for field in (
        "current_price",
        "current_value",
        "unrealized_pnl",
        "unrealized_pnl_percent",
        "day_change",
        "day_change_percent",
    ):
        assert position[field] is None, field
    assert Decimal(position["quantity"]) == 10
    assert Decimal(data["total_invested"]) == 1000


@pytest.mark.parametrize(
    ("params", "status"),
    [
        ({"limit": 0}, 422),
        ({"limit": 1}, 200),
        ({"limit": 500}, 200),
        ({"limit": 501}, 422),
        ({"offset": -1}, 422),
        ({"offset": 0}, 200),
    ],
    ids=str,
)
async def test_alert_history_bounds(authed_client: AsyncClient, params, status):
    response = await authed_client.get(HISTORY, params=params)
    assert response.status_code == status
