"""The stored close on a watchlist item, in every answer that shows one."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.price_history import PriceHistory
from app.services.context_pack import ContextPackService
from app.services.equity import EquityService
from app.services.watchlist import WatchlistService
from tests.factories import (
    create_test_equity,
    create_test_watchlist,
    create_test_watchlist_item,
)

URL = "/api/v1/watchlists"
NEWEST = datetime(2026, 12, 10, 21, 0, tzinfo=timezone.utc)

# Stored closes per stock, as (days before NEWEST, close); never in time order,
# and the newest is neither the highest nor the lowest.
STORED = {
    "SEVERAL": [(1, "40"), (0, "44.5"), (3, "90")],
    "ONE": [(2, "7.25")],
    "NONE": [],
}
EXPECTED = {
    "SEVERAL": (Decimal("44.5"), NEWEST),
    "ONE": (Decimal("7.25"), NEWEST - timedelta(days=2)),
    "NONE": (None, None),
}


@pytest_asyncio.fixture
async def world(db: AsyncSession, test_user, monkeypatch) -> SimpleNamespace:
    async def no_quote(self, symbol: str):
        return None

    monkeypatch.setattr(EquityService, "get_quote", no_quote)
    watchlist = await create_test_watchlist(db, name="Closes", user_id=test_user.id)
    items = {}
    for symbol, closes in STORED.items():
        equity = await create_test_equity(db, symbol=symbol)
        for days, close in closes:
            db.add(
                PriceHistory(
                    equity_id=equity.id,
                    timestamp=NEWEST - timedelta(days=days),
                    open=1,
                    high=1,
                    low=1,
                    close=Decimal(close),
                )
            )
        item = await create_test_watchlist_item(
            db, watchlist, equity, target_price=Decimal("50")
        )
        items[symbol] = item.id
    await db.flush()
    return SimpleNamespace(user_id=test_user.id, watchlist_id=watchlist.id, items=items)


def _stored(item: dict) -> tuple[Decimal | None, datetime | None]:
    close, at = item["latest_close"], item["latest_close_at"]
    return (
        None if close is None else Decimal(close),
        None if at is None else datetime.fromisoformat(at),
    )


async def test_the_list_carries_the_newest_close_and_its_time(
    authed_client: AsyncClient, world
):
    for params in ({}, {"include_quotes": False}):
        response = await authed_client.get(f"{URL}/{world.watchlist_id}", params=params)
        items = response.json()["data"]["items"]
        assert {i["equity"]["symbol"]: _stored(i) for i in items} == EXPECTED


async def test_the_list_by_stock_carries_it(authed_client: AsyncClient, world):
    for symbol, expected in EXPECTED.items():
        response = await authed_client.get(f"{URL}/by-symbol/{symbol}")
        (item,) = response.json()["data"]
        assert _stored(item) == expected, symbol


async def test_a_changed_item_carries_it(authed_client: AsyncClient, world):
    for symbol, expected in EXPECTED.items():
        response = await authed_client.put(
            f"{URL}/{world.watchlist_id}/items/{world.items[symbol]}",
            json={"notes": "changed"},
        )
        assert response.status_code == 200, response.text
        assert _stored(response.json()["data"]) == expected, symbol


async def test_an_added_item_carries_it(
    authed_client: AsyncClient, db: AsyncSession, world
):
    second = await create_test_watchlist(db, name="Second", user_id=world.user_id)
    for symbol, expected in EXPECTED.items():
        response = await authed_client.post(
            f"{URL}/{second.id}/items", json={"symbol": symbol}
        )
        assert response.status_code == 201, response.text
        assert _stored(response.json()["data"]) == expected, symbol


async def test_the_pack_has_the_same_values(db: AsyncSession, world):
    pack = await ContextPackService(db).build(world.user_id)
    shown = {
        t.symbol: (t.latest_close, t.latest_close_at) for t in pack.watchlist_targets
    }
    assert shown == EXPECTED


async def test_the_number_of_queries_does_not_grow_with_the_list(
    db: AsyncSession, world
):
    short = await create_test_watchlist(db, name="Short", user_id=world.user_id)
    equity = await create_test_equity(db, symbol="SHORT")
    await create_test_watchlist_item(db, short, equity)
    service = WatchlistService(db, world.user_id)
    pack = ContextPackService(db)
    connection = (await db.connection()).sync_connection
    statements: list[str] = []

    def record(conn, cursor, statement, *args):
        statements.append(statement)

    async def count(call) -> tuple[int, int]:
        """(all queries, those that read stored prices)."""
        db.expunge_all()
        statements.clear()
        await call
        return len(statements), sum("price_history" in s for s in statements)

    event.listen(connection, "before_cursor_execute", record)
    try:
        one = await count(service.get_watchlist(short.id, include_quotes=False))
        three = await count(
            service.get_watchlist(world.watchlist_id, include_quotes=False)
        )
        targets = await count(pack.watchlist_targets(world.user_id))
    finally:
        event.remove(connection, "before_cursor_execute", record)

    assert one == three
    assert one[1] == 1
    assert targets[1] == 1
