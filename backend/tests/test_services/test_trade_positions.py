"""Per-account position math: FIFO within an account, distinct positions per
account, and that the aggregate views are unchanged."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.trade import TradeType
from app.schemas.equity import QuoteResponse
from app.schemas.trade import TradeCreate
from app.services.context_pack import ContextPackService
from app.services.trade import TradeService
from tests.factories import (
    create_test_account,
    create_test_equity,
)


def _at(days_ago: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days_ago)


async def _buy(service, user_id, equity_id, qty, price, account_id, days_ago):
    return await service.create_trade(
        user_id,
        TradeCreate(
            equity_id=equity_id,
            trade_type=TradeType.BUY,
            quantity=Decimal(str(qty)),
            price=Decimal(str(price)),
            executed_at=_at(days_ago),
            account_id=account_id,
        ),
    )


async def _sell(service, user_id, equity_id, qty, price, account_id, days_ago):
    return await service.create_trade(
        user_id,
        TradeCreate(
            equity_id=equity_id,
            trade_type=TradeType.SELL,
            quantity=Decimal(str(qty)),
            price=Decimal(str(price)),
            executed_at=_at(days_ago),
            account_id=account_id,
        ),
    )


class TestPerAccountPositions:
    async def test_same_ticker_two_accounts_two_positions(
        self, db: AsyncSession, test_user
    ):
        service = TradeService(db)
        equity = await create_test_equity(db, symbol="DUAL")
        roth = await create_test_account(db, test_user, name="Roth")
        taxable = await create_test_account(
            db, test_user, name="Taxable", display_order=1
        )
        await db.commit()

        await _buy(service, test_user.id, equity.id, 10, 100, roth.id, 10)
        await _buy(service, test_user.id, equity.id, 5, 200, taxable.id, 9)

        per_account = await service.get_open_positions(test_user.id, by_account=True)
        by_acct = {p.account_id: p for p in per_account}
        assert set(by_acct) == {roth.id, taxable.id}
        assert by_acct[roth.id].quantity == Decimal("10")
        assert by_acct[roth.id].account.name == "Roth"
        assert by_acct[taxable.id].quantity == Decimal("5")

        # Aggregate view collapses to one position summing both accounts
        aggregate = await service.get_open_positions(test_user.id, by_account=False)
        assert len(aggregate) == 1
        assert aggregate[0].quantity == Decimal("15")
        assert aggregate[0].account_id is None

    async def test_fifo_matching_stays_within_account(
        self, db: AsyncSession, test_user
    ):
        service = TradeService(db)
        equity = await create_test_equity(db, symbol="FIFO")
        roth = await create_test_account(db, test_user, name="Roth")
        taxable = await create_test_account(
            db, test_user, name="Taxable", display_order=1
        )
        await db.commit()

        # Roth: buy 10 @ 100. Taxable: buy 10 @ 200 (cheaper basis is in Roth).
        await _buy(service, test_user.id, equity.id, 10, 100, roth.id, 10)
        await _buy(service, test_user.id, equity.id, 10, 200, taxable.id, 9)
        # Sell 10 @ 150 in Roth -> must match the Roth buy (100), not Taxable (200).
        closing = await _sell(service, test_user.id, equity.id, 10, 150, roth.id, 1)
        assert closing.position_closed is True  # Roth is now flat

        per_account = await service.get_open_positions(test_user.id, by_account=True)
        # Roth position is closed (qty 0, excluded); only Taxable remains open
        assert [p.account_id for p in per_account] == [taxable.id]

        # Roth realized P&L = 10 * (150 - 100) = 500, scoped to that account
        all_positions = await service._calculate_positions(
            test_user.id, equity_id=equity.id, with_quotes=False, by_account=True
        )
        roth_pos = next(p for p in all_positions if p.account_id == roth.id)
        taxable_pos = next(p for p in all_positions if p.account_id == taxable.id)
        assert roth_pos.realized_pnl == Decimal("500")
        assert taxable_pos.realized_pnl == Decimal("0")

    async def test_unassigned_bucket_is_its_own_position(
        self, db: AsyncSession, test_user
    ):
        service = TradeService(db)
        equity = await create_test_equity(db, symbol="UNAS")
        roth = await create_test_account(db, test_user, name="Roth")
        await db.commit()

        await _buy(service, test_user.id, equity.id, 4, 50, roth.id, 5)
        await _buy(service, test_user.id, equity.id, 6, 60, None, 4)  # unassigned

        per_account = await service.get_open_positions(test_user.id, by_account=True)
        by_acct = {p.account_id: p for p in per_account}
        assert by_acct[roth.id].quantity == Decimal("4")
        assert by_acct[None].quantity == Decimal("6")
        assert by_acct[None].account is None

    async def test_close_in_one_account_not_a_close_when_other_holds(
        self, db: AsyncSession, test_user
    ):
        """Selling the full taxable lot while the Roth still holds is a close
        for the taxable account (position_closed True) - it keys off the
        trade's own account, not the aggregate."""
        service = TradeService(db)
        equity = await create_test_equity(db, symbol="SPLIT")
        roth = await create_test_account(db, test_user, name="Roth")
        taxable = await create_test_account(
            db, test_user, name="Taxable", display_order=1
        )
        await db.commit()

        await _buy(service, test_user.id, equity.id, 10, 100, roth.id, 10)
        await _buy(service, test_user.id, equity.id, 10, 100, taxable.id, 9)
        closing = await _sell(service, test_user.id, equity.id, 10, 120, taxable.id, 1)
        assert closing.position_closed is True
        assert closing.account_id == taxable.id
        assert closing.account.name == "Taxable"

    async def test_reassigning_account_repartitions_pairs(
        self, db: AsyncSession, test_user
    ):
        service = TradeService(db)
        equity = await create_test_equity(db, symbol="MOVE")
        roth = await create_test_account(db, test_user, name="Roth")
        taxable = await create_test_account(
            db, test_user, name="Taxable", display_order=1
        )
        await db.commit()

        buy = await _buy(service, test_user.id, equity.id, 10, 100, roth.id, 10)
        # Sell in Roth - matches the Roth buy.
        from app.schemas.trade import TradeUpdate

        await _sell(service, test_user.id, equity.id, 10, 150, roth.id, 1)
        # Move the opening buy to Taxable: the Roth sell can no longer match it,
        # so Roth is now an unmatched short-ish leftover and pairs change.
        await service.update_trade(
            buy.id, test_user.id, TradeUpdate(account_id=taxable.id)
        )

        positions = await service._calculate_positions(
            test_user.id, equity_id=equity.id, with_quotes=False, by_account=True
        )
        by_acct = {p.account_id: p for p in positions}
        # Roth now only has the sell (net -10); Taxable only the buy (net +10).
        assert by_acct[roth.id].quantity == Decimal("-10")
        assert by_acct[taxable.id].quantity == Decimal("10")

    async def test_invalid_account_rejected_on_create(
        self, db: AsyncSession, test_user
    ):
        service = TradeService(db)
        equity = await create_test_equity(db, symbol="BADACC")
        other = await create_test_account(db, await _other_user(db), name="Not Mine")
        await db.commit()

        # An account that isn't this user's is refused (returns None)
        result = await service.create_trade(
            test_user.id,
            TradeCreate(
                equity_id=equity.id,
                trade_type=TradeType.BUY,
                quantity=Decimal("1"),
                price=Decimal("10"),
                executed_at=_at(1),
                account_id=other.id,
            ),
        )
        assert result is None


async def _other_user(db: AsyncSession):
    from tests.factories import create_test_user

    return await create_test_user(db, email="someone-else@example.com")


class TestAggregateUnchanged:
    async def test_portfolio_totals_match_across_modes(
        self, db: AsyncSession, test_user
    ):
        service = TradeService(db)
        asked = _stub_quotes(service)
        equity = await create_test_equity(db, symbol="AGG")
        roth = await create_test_account(db, test_user, name="Roth")
        taxable = await create_test_account(
            db, test_user, name="Taxable", display_order=1
        )
        await db.commit()

        await _buy(service, test_user.id, equity.id, 10, 100, roth.id, 10)
        await _buy(service, test_user.id, equity.id, 10, 100, taxable.id, 9)

        agg = await service.get_portfolio(test_user.id, by_account=False)
        per = await service.get_portfolio(test_user.id, by_account=True)

        assert agg.total_invested == per.total_invested == Decimal("2000")
        # Aggregate = one position; per-account = two
        assert len(agg.positions) == 1
        assert len(per.positions) == 2
        assert asked == ["AGG"] * 3  # one quote per position, all from the stub


def _quote(symbol, price, change, percent, previous_close="100", stale=False):
    return QuoteResponse(
        symbol=symbol,
        price=Decimal(price),
        change=Decimal(change),
        change_percent=Decimal(percent),
        open=Decimal(price),
        high=Decimal(price),
        low=Decimal(price),
        previous_close=None if previous_close is None else Decimal(previous_close),
        volume=1000,
        timestamp=datetime.now(timezone.utc),
        stale=stale,
    )


def _stub_quotes(service: TradeService, *quotes: QuoteResponse) -> list[str]:
    """Pin the quote boundary; a symbol without a quote is a failed lookup.
    Returns the list of symbols asked for, which grows as they are."""
    by_symbol = {q.symbol: q for q in quotes}
    asked: list[str] = []

    async def _get_quote(symbol: str):
        asked.append(symbol)
        return by_symbol.get(symbol)

    service.equity_service.get_quote = _get_quote  # type: ignore[method-assign]
    return asked


class TestDayChange:
    async def _hold(self, db, user, service, **quantities):
        """Open one position per symbol; a negative quantity is a short."""
        equities = {s: await create_test_equity(db, symbol=s) for s in quantities}
        await db.commit()
        for symbol, qty in quantities.items():
            trade = _buy if qty > 0 else _sell
            await trade(service, user.id, equities[symbol].id, abs(qty), 90, None, 5)
        return equities

    async def test_long_and_short_move_in_opposite_directions(
        self, db: AsyncSession, test_user
    ):
        service = TradeService(db)
        await self._hold(db, test_user, service, LONG=10, SHRT=-4)
        asked = _stub_quotes(
            service,
            _quote("LONG", "102", "2", "2"),
            _quote("SHRT", "103", "3", "3"),
        )

        portfolio = await service.get_portfolio_view(test_user.id)
        by_symbol = {p.equity.symbol: p for p in portfolio.positions}

        assert by_symbol["LONG"].day_change == Decimal("20")
        assert by_symbol["LONG"].day_change_percent == Decimal("2")
        assert by_symbol["SHRT"].day_change == Decimal("-12")
        assert by_symbol["SHRT"].day_change_percent == Decimal("-3")
        assert by_symbol["LONG"].quote_stale is False
        assert portfolio.day_change == Decimal("8")
        assert portfolio.unpriced_count == 0
        assert sorted(asked) == ["LONG", "SHRT"]  # one quote per open position

    async def test_missing_quote_is_null_and_counted(self, db: AsyncSession, test_user):
        service = TradeService(db)
        await self._hold(db, test_user, service, HAVE=10, GONE=7)
        _stub_quotes(service, _quote("HAVE", "102", "2", "2"))

        portfolio = await service.get_portfolio_view(test_user.id)
        gone = next(p for p in portfolio.positions if p.equity.symbol == "GONE")

        assert gone.day_change is None
        assert gone.day_change_percent is None
        assert gone.quote_stale is None
        assert portfolio.unpriced_count == 1
        assert portfolio.position_count == 2
        assert portfolio.current_value == Decimal("1020")
        assert portfolio.day_change == Decimal("20")

    async def test_all_quotes_missing_has_no_total(self, db: AsyncSession, test_user):
        service = TradeService(db)
        await self._hold(db, test_user, service, GONE=7, LOST=3)
        _stub_quotes(service)

        portfolio = await service.get_portfolio_view(test_user.id)

        assert portfolio.current_value is None
        assert portfolio.total_unrealized_pnl is None
        assert portfolio.day_change is None
        assert portfolio.unpriced_count == portfolio.position_count == 2

    async def test_without_quotes_nothing_is_asked_and_no_gap_reads_as_zero(
        self, db: AsyncSession, test_user
    ):
        service = TradeService(db)
        await self._hold(db, test_user, service, LONG=10, SHRT=-4)
        asked = _stub_quotes(
            service,
            _quote("LONG", "102", "2", "2"),
            _quote("SHRT", "103", "3", "3"),
        )

        portfolio = await service.get_portfolio_view(test_user.id, with_quotes=False)

        assert asked == []
        for position in portfolio.positions:
            assert (
                position.current_price,
                position.current_value,
                position.unrealized_pnl,
                position.unrealized_pnl_percent,
                position.day_change,
                position.day_change_percent,
                position.quote_stale,
            ) == (None,) * 7
        assert portfolio.current_value is None
        assert portfolio.total_unrealized_pnl is None
        assert portfolio.day_change is None
        assert portfolio.unpriced_count == portfolio.position_count == 2
        # What needs no price is complete.
        assert {p.equity.symbol: p.quantity for p in portfolio.positions} == {
            "LONG": Decimal("10"),
            "SHRT": Decimal("-4"),
        }
        assert portfolio.total_invested == Decimal("1260")

    async def test_without_quotes_a_closed_position_gives_no_total_either(
        self, db: AsyncSession, test_user
    ):
        service = TradeService(db)
        equities = await self._hold(db, test_user, service, DONE=10)
        await _sell(service, test_user.id, equities["DONE"].id, 10, 110, None, 1)
        _stub_quotes(service)

        portfolio = await service.get_portfolio_view(test_user.id, with_quotes=False)

        assert portfolio.position_count == 0
        assert portfolio.current_value is None
        assert portfolio.total_unrealized_pnl is None
        assert portfolio.total_realized_pnl == Decimal("200")

    async def test_context_pack_total_stays_zero_when_nothing_is_priced(
        self, db: AsyncSession, test_user
    ):
        """The pack exports ``get_portfolio``'s total; only the app's own view
        turns an unpriced total into null."""
        pack_service = ContextPackService(db)
        await self._hold(db, test_user, pack_service.trade_service, GONE=7)
        _stub_quotes(pack_service.trade_service)

        pack = await pack_service.build(test_user.id)

        assert pack.portfolio_value == Decimal("0")
        assert pack.trade_summary.total_unrealized_pnl == Decimal("0")
        assert "day_change" not in pack.positions[0].model_dump()

    async def test_stale_quote_is_marked(self, db: AsyncSession, test_user):
        service = TradeService(db)
        await self._hold(db, test_user, service, SLOW=10)
        _stub_quotes(service, _quote("SLOW", "102", "2", "2", stale=True))

        portfolio = await service.get_portfolio_view(test_user.id)

        assert portfolio.positions[0].quote_stale is True
        assert portfolio.day_change == Decimal("20")

    async def test_price_without_previous_close_has_no_day_change(
        self, db: AsyncSession, test_user
    ):
        """Providers send a change of 0 when there is nothing to measure from."""
        service = TradeService(db)
        await self._hold(db, test_user, service, NEWS=10)
        _stub_quotes(service, _quote("NEWS", "102", "0", "0", previous_close=None))

        portfolio = await service.get_portfolio_view(test_user.id)

        assert portfolio.positions[0].day_change is None
        assert portfolio.day_change is None
        assert portfolio.current_value == Decimal("1020")
        assert portfolio.unpriced_count == 0

    async def test_change_without_previous_close_is_kept(
        self, db: AsyncSession, test_user
    ):
        """A real change is known even when the previous close is not sent."""
        service = TradeService(db)
        await self._hold(db, test_user, service, MOVD=10)
        _stub_quotes(service, _quote("MOVD", "102", "2", "2", previous_close=None))

        portfolio = await service.get_portfolio_view(test_user.id)

        assert portfolio.positions[0].day_change == Decimal("20")
        assert portfolio.positions[0].day_change_percent == Decimal("2")
        assert portfolio.day_change == Decimal("20")

    async def test_flat_day_is_zero_not_null(self, db: AsyncSession, test_user):
        service = TradeService(db)
        await self._hold(db, test_user, service, FLAT=10)
        _stub_quotes(service, _quote("FLAT", "100", "0", "0"))

        portfolio = await service.get_portfolio_view(test_user.id)

        assert portfolio.day_change == Decimal("0")

    async def test_closed_position_is_not_unpriced(self, db: AsyncSession, test_user):
        service = TradeService(db)
        equities = await self._hold(db, test_user, service, DONE=10)
        await _sell(service, test_user.id, equities["DONE"].id, 10, 110, None, 1)
        asked = _stub_quotes(service, _quote("DONE", "102", "2", "2"))

        portfolio = await service.get_portfolio_view(test_user.id)

        assert portfolio.positions[0].quantity == 0
        assert portfolio.positions[0].day_change is None
        assert portfolio.unpriced_count == 0
        assert portfolio.position_count == 0
        assert portfolio.day_change is None
        assert portfolio.current_value == 0  # nothing held, so zero is complete
        assert asked == []
