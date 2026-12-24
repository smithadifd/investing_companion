"""Demo seed: the whole run on an empty database, and every run after it.

These tests commit for real, through sessions set up like the app's own
(autoflush off), and read the result through a new session. The shared ``db``
fixture writes pending rows by itself and shows uncommitted ones, so it cannot
show a step that reads trades before they are stored, or matches that are never
committed.

The seed looks at whole tables, so each test starts and ends with empty ones.
"""

from decimal import Decimal

import pytest_asyncio
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

import scripts.seed_demo_users as seed
from app.db.base import Base
from app.db.models.alert import Alert
from app.db.models.equity import Equity
from app.db.models.trade import TradePair
from app.db.models.user import User
from app.services.data_providers.yahoo import YahooFinanceProvider
from tests.factories import create_test_alert, create_test_equity, create_test_user

# (symbol, shares matched, realized P&L) of the seeded sales.
NVDA_MATCH = ("NVDA", Decimal("15"), Decimal("3600"))
PLTR_MATCH = ("PLTR", Decimal("200"), Decimal("1250"))

SAMPLE_ALERTS = [
    ("AAPL Below $170", "AAPL", "below", Decimal("170"), True),
    ("GOOGL Above $180", "GOOGL", "above", Decimal("180"), False),
    ("MSFT Drop 5%", "MSFT", "percent_down", Decimal("5"), True),
    ("NVDA Above $800", "NVDA", "above", Decimal("800"), True),
]


async def _empty_all_tables(engine: AsyncEngine) -> None:
    names = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    async with engine.begin() as conn:
        await conn.execute(text("SET LOCAL lock_timeout = '10s'"))
        await conn.execute(text(f"TRUNCATE {names}"))


@pytest_asyncio.fixture
async def sessions(engine, monkeypatch):
    """The seed's session factory, on an empty test database."""

    async def info(self, symbol):
        return {"symbol": symbol, "longName": f"{symbol} Inc."}

    factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    monkeypatch.setattr(YahooFinanceProvider, "get_info", info)
    monkeypatch.setattr(seed, "AsyncSessionLocal", factory)
    monkeypatch.setattr(seed, "is_demo_mode", lambda: True)
    await _empty_all_tables(engine)
    try:
        yield factory
    finally:
        await _empty_all_tables(engine)


async def _all_rows(sessions) -> dict[str, list[tuple]]:
    """Every stored row of every table.

    Each run builds the matches anew, so their own id and time are left out.
    """
    rows = {}
    async with sessions() as db:
        for table in Base.metadata.sorted_tables:
            columns = [
                column
                for column in table.columns
                if table.name != "trade_pairs"
                or column.name not in ("id", "calculated_at")
            ]
            order = (
                [table.c.close_trade_id, table.c.open_trade_id]
                if table.name == "trade_pairs"
                else list(table.primary_key.columns)
            )
            result = await db.execute(select(*columns).order_by(*order))
            rows[table.name] = [tuple(row) for row in result.all()]
    return rows


async def _matches(sessions) -> list[tuple]:
    async with sessions() as db:
        result = await db.execute(
            select(Equity.symbol, TradePair.quantity_matched, TradePair.realized_pnl)
            .join(Equity, Equity.id == TradePair.equity_id)
            .join(User, User.id == TradePair.user_id)
            .where(User.email == seed.DEMO_EMAIL)
            .order_by(Equity.symbol)
        )
        return [tuple(row) for row in result.all()]


async def _alerts_of(sessions, email: str) -> list[tuple]:
    async with sessions() as db:
        result = await db.execute(
            select(
                Alert.name,
                Equity.symbol,
                Alert.condition_type,
                Alert.threshold_value,
                Alert.is_active,
            )
            .join(Equity, Equity.id == Alert.equity_id)
            .join(User, User.id == Alert.user_id)
            .where(User.email == email)
            .order_by(Alert.name)
        )
        return [tuple(row) for row in result.all()]


async def test_empty_database_is_seeded_and_a_second_run_changes_nothing(sessions):
    await seed.main()

    first = await _all_rows(sessions)
    assert await _alerts_of(sessions, seed.DEMO_EMAIL) == SAMPLE_ALERTS
    assert await _matches(sessions) == [NVDA_MATCH, PLTR_MATCH]
    assert {
        name: len(first[name])
        for name in ("users", "watchlists", "watchlist_items", "trades", "alerts")
    } == {
        "users": 1,
        "watchlists": 2,
        "watchlist_items": 11,
        "trades": 9,
        "alerts": 4,
    }

    await seed.main()

    assert await _all_rows(sessions) == first


async def test_another_users_alert_does_not_stop_the_demo_alerts(sessions):
    other = "seed-other@example.com"
    async with sessions() as db:
        user = await create_test_user(db, email=other)
        equity = await create_test_equity(db, symbol="AAPL")
        await create_test_alert(db, equity, name="Not the demo's", user_id=user.id)
        await db.commit()
    others_alerts = await _alerts_of(sessions, other)

    await seed.main()

    assert await _alerts_of(sessions, seed.DEMO_EMAIL) == SAMPLE_ALERTS
    assert await _alerts_of(sessions, other) == others_alerts


async def test_next_run_completes_a_database_with_only_some_stocks_matched(sessions):
    await seed.main()
    async with sessions() as db:
        nvda = select(Equity.id).where(Equity.symbol == "NVDA").scalar_subquery()
        await db.execute(delete(TradePair).where(TradePair.equity_id == nvda))
        await db.commit()
    assert await _matches(sessions) == [PLTR_MATCH]

    # Nothing after the matching commits in this run: the alerts exist already.
    await seed.main()

    assert await _matches(sessions) == [NVDA_MATCH, PLTR_MATCH]
