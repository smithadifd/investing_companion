"""The events symbol filter is read-only and runs before pagination."""

from datetime import date, timedelta

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.economic_event import EconomicEvent
from app.db.models.equity import Equity
from tests.factories import create_test_equity


@pytest_asyncio.fixture
async def matching_events(db: AsyncSession) -> list[EconomicEvent]:
    requested = await create_test_equity(db, symbol="ZQEVTA")
    other = await create_test_equity(db, symbol="ZQEVTB")
    today = date.today()
    events = [
        EconomicEvent(
            equity_id=equity_id,
            event_type="custom",
            event_date=today + timedelta(days=day),
            title=f"Invented event {day}",
        )
        for day, equity_id in enumerate(
            [other.id, None, requested.id, other.id, requested.id, requested.id]
        )
    ]
    db.add_all(events)
    await db.flush()
    return [events[2], events[4], events[5]]


@pytest.mark.parametrize("symbol", ["ZQEVTA", "zqevta"])
async def test_symbol_returns_only_matching_events(
    authed_client: AsyncClient, matching_events: list[EconomicEvent], symbol: str
):
    response = await authed_client.get(
        "/api/v1/events", params={"equity_symbol": symbol}
    )

    assert response.status_code == 200, response.text
    assert [event["id"] for event in response.json()["data"]] == [
        str(event.id) for event in matching_events
    ]


async def test_unknown_symbol_returns_empty_without_creating_equity(
    authed_client: AsyncClient,
    db: AsyncSession,
    matching_events: list[EconomicEvent],
):
    before = await db.scalar(select(func.count(Equity.id)))
    response = await authed_client.get(
        "/api/v1/events", params={"equity_symbol": "ZQEVTUNKNOWN"}
    )

    assert response.status_code == 200, response.text
    assert response.json()["data"] == []
    assert await db.scalar(select(func.count(Equity.id))) == before


@pytest.mark.parametrize("offset", [0, 1, 2, 3])
async def test_pagination_counts_only_matching_events(
    authed_client: AsyncClient, matching_events: list[EconomicEvent], offset: int
):
    response = await authed_client.get(
        "/api/v1/events",
        params={"equity_symbol": "ZQEVTA", "limit": 1, "offset": offset},
    )

    assert response.status_code == 200, response.text
    assert [event["id"] for event in response.json()["data"]] == [
        str(event.id) for event in matching_events[offset : offset + 1]
    ]
