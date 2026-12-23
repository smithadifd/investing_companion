"""Updating a watchlist item: a sent value is stored, a sent null clears, and a
field that was not sent stays as it is."""

from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.watchlist import WatchlistItem
from app.schemas.equity import QuoteResponse
from app.schemas.watchlist import WatchlistItemUpdate
from app.services.equity import EquityService
from app.services.watchlist import WatchlistService
from tests.factories import (
    create_test_equity,
    create_test_watchlist,
    create_test_watchlist_item,
)

STORED = {
    "notes": "Old note",
    "target_price": Decimal("51.50"),
    "thesis": "Old thesis",
}


def _quote() -> QuoteResponse:
    return QuoteResponse(
        symbol="NUL",
        price=51.0,
        change=0.0,
        change_percent=0.0,
        volume=1_000,
        high=51.0,
        low=51.0,
        open=51.0,
        previous_close=51.0,
        market_cap=None,
        timestamp=datetime.now(timezone.utc),
    )


def _service(db: AsyncSession) -> WatchlistService:
    service = WatchlistService(db)
    service.equity_service.get_quote = AsyncMock(return_value=_quote())
    return service


async def _item(db: AsyncSession, *, user_id=None, **fields) -> WatchlistItem:
    equity = await create_test_equity(db, symbol="NUL")
    watchlist = await create_test_watchlist(db, user_id=user_id)
    return await create_test_watchlist_item(db, watchlist, equity, **fields)


async def _fresh(db: AsyncSession, item_id: int) -> WatchlistItem:
    """The row as the database holds it, not as the session last saw it."""
    result = await db.execute(
        select(WatchlistItem)
        .where(WatchlistItem.id == item_id)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one()


def _values(row: WatchlistItem) -> dict:
    return {field: getattr(row, field) for field in STORED}


@pytest.mark.parametrize("field", list(STORED))
async def test_null_clears_only_that_field(db: AsyncSession, field: str):
    item = await _item(db, **STORED)

    await _service(db).update_item(
        item.watchlist_id, item.id, WatchlistItemUpdate(**{field: None})
    )

    assert _values(await _fresh(db, item.id)) == {**STORED, field: None}


async def test_fields_not_sent_stay(db: AsyncSession):
    item = await _item(db, **STORED)

    await _service(db).update_item(
        item.watchlist_id, item.id, WatchlistItemUpdate(catalyst_tags=["natgas"])
    )

    row = await _fresh(db, item.id)
    assert row.catalyst_tags == ["natgas"]
    assert _values(row) == STORED


async def test_sent_values_are_stored(db: AsyncSession):
    item = await _item(db, **STORED)
    sent = {
        "notes": "New note",
        "target_price": Decimal("60.25"),
        "thesis": "New thesis",
    }

    await _service(db).update_item(
        item.watchlist_id, item.id, WatchlistItemUpdate(**sent)
    )

    assert _values(await _fresh(db, item.id)) == sent


@pytest.mark.parametrize("tracked", [True, False])
async def test_null_track_calendar_is_ignored(db: AsyncSession, tracked: bool):
    item = await _item(db, track_calendar=tracked)

    await _service(db).update_item(
        item.watchlist_id, item.id, WatchlistItemUpdate(track_calendar=None)
    )

    assert (await _fresh(db, item.id)).track_calendar is tracked


async def test_literal_null_over_http_clears(
    authed_client: AsyncClient, db: AsyncSession, test_user, monkeypatch
):
    monkeypatch.setattr(EquityService, "get_quote", AsyncMock(return_value=_quote()))
    item = await _item(db, user_id=test_user.id, **STORED)

    response = await authed_client.put(
        f"/api/v1/watchlists/{item.watchlist_id}/items/{item.id}",
        content='{"notes": null, "target_price": null, "thesis": null}',
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 200, response.text
    assert _values(await _fresh(db, item.id)) == dict.fromkeys(STORED)
