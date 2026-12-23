"""A performance period selects matches by the date of the closing trade."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.trade import TradePair, TradeType
from app.services.trade import TradeService
from tests.factories import create_test_equity, create_test_trade

JANUARY_SALE = datetime(2026, 1, 20, 15, 0, tzinfo=timezone.utc)
MARCH_SALE = datetime(2026, 3, 10, 15, 0, tzinfo=timezone.utc)
SECOND = timedelta(seconds=1)


async def _closed(
    db, user, symbol, *, closed_at, pnl, calculated_at=None, pair_id=None
):
    """One buy and one sale, with their match stored as given."""
    equity = await create_test_equity(db, symbol=symbol)
    buy = await create_test_trade(
        db, equity, user, executed_at=closed_at - timedelta(days=10)
    )
    sale = await create_test_trade(
        db, equity, user, trade_type=TradeType.SELL, executed_at=closed_at
    )
    pair = TradePair(
        user_id=user.id,
        equity_id=equity.id,
        open_trade_id=buy.id,
        close_trade_id=sale.id,
        quantity_matched=Decimal("10"),
        realized_pnl=Decimal(pnl),
        holding_period_days=10,
    )
    if calculated_at is not None:
        pair.calculated_at = calculated_at
    if pair_id is not None:
        pair.id = pair_id
    db.add(pair)
    await db.flush()


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (None, None, "70"),
        (JANUARY_SALE, None, "70"),
        (JANUARY_SALE + SECOND, None, "-30"),
        (None, MARCH_SALE, "70"),
        (None, MARCH_SALE - SECOND, "100"),
        (JANUARY_SALE, JANUARY_SALE, "100"),
    ],
    ids=["all", "from-sale", "after-sale", "to-sale", "before-sale", "one-moment"],
)
async def test_period_is_measured_on_the_closing_trade(
    db: AsyncSession, test_user, start, end, expected
):
    # Both matches are worked out now, long after the sales they describe.
    await _closed(db, test_user, "PERJAN", closed_at=JANUARY_SALE, pnl="100")
    await _closed(db, test_user, "PERMAR", closed_at=MARCH_SALE, pnl="-30")

    report = await TradeService(db).get_performance(test_user.id, start, end)

    assert report.metrics.total_realized_pnl == Decimal(expected)


async def test_streak_follows_the_sales_not_the_last_rebuild(
    db: AsyncSession, test_user
):
    rebuilt = datetime(2026, 5, 1, tzinfo=timezone.utc)
    await _closed(
        db,
        test_user,
        "STRJAN",
        closed_at=JANUARY_SALE,
        pnl="100",
        calculated_at=rebuilt,
    )
    await _closed(
        db,
        test_user,
        "STRMAR",
        closed_at=MARCH_SALE,
        pnl="-30",
        calculated_at=rebuilt - timedelta(days=30),
    )

    report = await TradeService(db).get_performance(test_user.id)

    assert report.metrics.current_streak == -1


async def test_streak_of_sales_at_the_same_moment_follows_the_match_id(
    db: AsyncSession, test_user
):
    # The higher id is stored first, so storage order cannot stand in for it.
    await _closed(
        db, test_user, "TIEHIGH", closed_at=MARCH_SALE, pnl="-30", pair_id=900012
    )
    await _closed(
        db, test_user, "TIELOW", closed_at=MARCH_SALE, pnl="100", pair_id=900011
    )

    report = await TradeService(db).get_performance(test_user.id)

    assert report.metrics.current_streak == -1
