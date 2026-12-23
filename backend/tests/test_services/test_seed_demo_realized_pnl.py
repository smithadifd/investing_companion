"""Demo seed: realized P&L matches the seeded sales."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import scripts.seed_demo_users as seed
from app.db.models.trade import Trade, TradePair, TradeType
from app.services.trade import TradeService
from tests.factories import create_test_equity, create_test_trade, create_test_user

# PLTR: 200 x (28.75 - 22.50) = 1,250. NVDA: 15 x (720 - 480) = 3,600.
PLTR_REALIZED = Decimal("1250")
NVDA_REALIZED = Decimal("3600")


async def _realized(db: AsyncSession, user_id) -> tuple[Decimal, dict[str, Decimal]]:
    """The two sources of the trades page's Realized P&L: portfolio and performance."""
    service = TradeService(db)

    async def no_quote(symbol):
        return None

    service.equity_service.get_quote = no_quote
    portfolio = await service.get_portfolio(user_id)
    performance = await service.get_performance(user_id)
    assert performance.metrics.total_realized_pnl == portfolio.total_realized_pnl
    return portfolio.total_realized_pnl, {
        p.equity.symbol: p.realized_pnl for p in portfolio.positions
    }


async def _trade_rows(db: AsyncSession, user_id) -> list[tuple]:
    stmt = (
        select(
            Trade.id, Trade.trade_type, Trade.quantity, Trade.price, Trade.executed_at
        )
        .where(Trade.user_id == user_id)
        .order_by(Trade.id)
    )
    return [tuple(row) for row in (await db.execute(stmt)).all()]


async def test_fresh_seed_shows_the_realized_pnl_of_its_sales(db: AsyncSession):
    for symbol in ["AAPL", "MSFT", "NVDA", "GOOGL", "PLTR", "AMZN"]:
        await create_test_equity(db, symbol=symbol)
    user = await create_test_user(db, email="seed-pnl-fresh@example.com")

    await seed.seed_trades(db, user.id)

    total, by_symbol = await _realized(db, user.id)
    assert total == PLTR_REALIZED + NVDA_REALIZED
    assert by_symbol["PLTR"] == PLTR_REALIZED
    assert by_symbol["NVDA"] == NVDA_REALIZED
    assert by_symbol["AAPL"] == 0


async def test_next_seed_corrects_a_database_seeded_without_matches(db: AsyncSession):
    user = await create_test_user(db, email="seed-pnl-old@example.com")
    pltr = await create_test_equity(db, symbol="PLTR")
    nvda = await create_test_equity(db, symbol="NVDA")
    now = datetime.now(timezone.utc)
    for equity, trade_type, quantity, price, days_ago in [
        (nvda, TradeType.BUY, "40", "480.00", 150),
        (nvda, TradeType.SELL, "15", "720.00", 45),
        (pltr, TradeType.BUY, "200", "22.50", 75),
        (pltr, TradeType.SELL, "200", "28.75", 30),
    ]:
        await create_test_trade(
            db,
            equity,
            user,
            trade_type=trade_type,
            quantity=Decimal(quantity),
            price=Decimal(price),
            executed_at=now - timedelta(days=days_ago),
        )
    trades_before = await _trade_rows(db, user.id)
    assert (await _realized(db, user.id))[0] == 0

    await seed.seed_trades(db, user.id)

    total, by_symbol = await _realized(db, user.id)
    assert total == PLTR_REALIZED + NVDA_REALIZED
    assert by_symbol == {"PLTR": PLTR_REALIZED, "NVDA": NVDA_REALIZED}
    assert await _trade_rows(db, user.id) == trades_before

    # The seed runs on every deploy: another run must not count a sale twice.
    await seed.seed_trades(db, user.id)

    pairs = (
        await db.execute(select(TradePair.id).where(TradePair.user_id == user.id))
    ).all()
    assert len(pairs) == 2
    assert (await _realized(db, user.id))[0] == PLTR_REALIZED + NVDA_REALIZED
