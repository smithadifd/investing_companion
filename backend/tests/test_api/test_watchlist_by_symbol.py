"""GET /watchlists/by-symbol/{symbol}: the equity page's thesis panel source."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.api_token_access import (
    API_TOKEN_ROUTE_DENIED_DETAIL,
    SCOPE_ADVISOR_WRITE,
    SCOPE_PACK_READ,
    accepted_scopes,
)
from app.schemas.equity import QuoteResponse
from app.services.auth import AuthService
from app.services.equity import EquityService
from tests.factories import (
    create_test_equity,
    create_test_user,
    create_test_watchlist,
    create_test_watchlist_item,
)
from tests.test_api.test_route_guards import _bearer, _mint

URL = "/api/v1/watchlists/by-symbol"

ZONES = [
    {"tier": "Starter", "low": "50", "high": "52"},
    {"tier": "Aggressive", "low": None, "high": "46"},
]


def _quote(price: float) -> QuoteResponse:
    return QuoteResponse(
        symbol="THS",
        price=price,
        change=0.0,
        change_percent=0.0,
        volume=1_000,
        high=price,
        low=price,
        open=price,
        previous_close=price,
        market_cap=None,
        timestamp=datetime.now(timezone.utc),
    )


@pytest.fixture
def quote_at_51(monkeypatch):
    calls: list[str] = []

    async def fake_get_quote(self, symbol: str):
        calls.append(symbol)
        return _quote(51.0)

    monkeypatch.setattr(EquityService, "get_quote", fake_get_quote)
    return calls


async def _headers(db: AsyncSession, user) -> dict:
    token, _ = AuthService(db)._create_access_token(user.id)
    return {"Authorization": f"Bearer {token}"}


async def test_requires_auth(client: AsyncClient):
    resp = await client.get(f"{URL}/THS")
    assert resp.status_code == 401


async def test_returns_each_list_holding_the_symbol(
    client: AsyncClient, db: AsyncSession, quote_at_51
):
    user = await create_test_user(db, email="ths-owner@example.com")
    equity = await create_test_equity(db, symbol="THS", name="Thesis Corp")
    other = await create_test_equity(db, symbol="OTH", name="Other Corp")
    core = await create_test_watchlist(db, name="Core", user_id=user.id)
    swing = await create_test_watchlist(db, name="Swing", user_id=user.id)
    await create_test_watchlist_item(
        db,
        core,
        equity,
        thesis="Margins recover as input costs fall.",
        target_price=Decimal("60"),
        notes="Watch the Q3 guide.",
        entry_zones=ZONES,
    )
    await create_test_watchlist_item(db, swing, equity)
    await create_test_watchlist_item(db, swing, other, thesis="not this one")

    resp = await client.get(f"{URL}/ths", headers=await _headers(db, user))

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert [row["watchlist_name"] for row in data] == ["Core", "Swing"]
    core_row = data[0]
    assert core_row["watchlist_id"] == core.id
    assert core_row["thesis"] == "Margins recover as input costs fall."
    assert Decimal(core_row["target_price"]) == Decimal("60")
    assert core_row["notes"] == "Watch the Q3 guide."
    assert core_row["equity"]["symbol"] == "THS"
    assert [z["tier"] for z in core_row["zone_statuses"]] == ["Starter", "Aggressive"]
    assert [z["status"] for z in core_row["zone_statuses"]] == ["in_zone", "above"]
    assert data[1]["thesis"] is None
    assert data[1]["zone_statuses"] == []
    # One quote for the symbol, shared by every row
    assert quote_at_51 == ["THS"]


async def test_another_users_lists_are_not_returned(
    client: AsyncClient, db: AsyncSession, quote_at_51
):
    owner = await create_test_user(db, email="ths-a@example.com")
    stranger = await create_test_user(db, email="ths-b@example.com")
    equity = await create_test_equity(db, symbol="THS")
    private = await create_test_watchlist(db, name="A only", user_id=owner.id)
    await create_test_watchlist_item(db, private, equity, thesis="private thesis")

    resp = await client.get(f"{URL}/THS", headers=await _headers(db, stranger))

    assert resp.status_code == 200
    assert resp.json()["data"] == []


async def test_symbol_on_no_watchlist_is_empty(
    client: AsyncClient, db: AsyncSession, quote_at_51
):
    user = await create_test_user(db, email="ths-none@example.com")
    await create_test_equity(db, symbol="THS")

    resp = await client.get(f"{URL}/NOPE", headers=await _headers(db, user))

    assert resp.status_code == 200
    assert resp.json()["data"] == []
    assert quote_at_51 == []


def test_route_is_not_on_the_api_token_allow_list():
    assert accepted_scopes("GET", f"{URL}/AAPL") is None


async def test_api_token_is_refused(client: AsyncClient, db: AsyncSession, test_user):
    token = (await _mint(db, test_user, scopes=(SCOPE_PACK_READ, SCOPE_ADVISOR_WRITE)))[
        1
    ]

    resp = await client.get(f"{URL}/AAPL", headers=_bearer(token))

    assert resp.status_code == 403
    assert resp.json()["detail"] == API_TOKEN_ROUTE_DENIED_DETAIL
