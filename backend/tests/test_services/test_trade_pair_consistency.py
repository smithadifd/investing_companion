"""Stored FIFO matches stay exact when trades of one stock change at the same time,
and a trade is stored together with its matches or not at all.

Each test uses separate sessions with their own transactions, as two requests
have. The overlap is forced: one writer is held at its commit until the other
has either finished or is seen waiting on it in Postgres.
"""

import asyncio
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.equity import Equity
from app.db.models.trade import Trade, TradePair, TradeType
from app.db.models.user import User
from app.schemas.trade import TradeCreate, TradeUpdate
from app.services import trade as trade_module
from app.services.trade import TradeService
from tests.factories import create_test_equity, create_test_trade, create_test_user

LIMIT_SECONDS = 20


def _at(day: int) -> datetime:
    return datetime(2026, 3, day, 15, 0, tzinfo=timezone.utc)


@pytest_asyncio.fixture
async def ledger(engine):
    """A committed user and stock with one buy of 10 at 100, removed afterwards."""
    suffix = uuid.uuid4().hex[:8]
    async with AsyncSession(engine, expire_on_commit=False) as s:
        user = await create_test_user(s, email=f"pairs-{suffix}@example.com")
        equity = await create_test_equity(s, symbol=f"PC{suffix[:6]}")
        buy = await create_test_trade(s, equity, user, executed_at=_at(1))
        await s.commit()
    try:
        yield SimpleNamespace(user_id=user.id, equity_id=equity.id, buy_id=buy.id)
    finally:
        async with AsyncSession(engine) as s:
            await s.execute(delete(User).where(User.id == user.id))
            await s.execute(delete(Equity).where(Equity.id == equity.id))
            await s.commit()


@pytest_asyncio.fixture
async def writer(engine):
    """Opens services on connections of their own, with the app's session options."""
    opened = []

    async def _open() -> SimpleNamespace:
        conn = await engine.connect()
        session = AsyncSession(bind=conn, expire_on_commit=False, autoflush=False)
        opened.append((conn, session))
        pid = await session.scalar(text("SELECT pg_backend_pid()"))
        await session.rollback()
        return SimpleNamespace(session=session, pid=pid, service=TradeService(session))

    yield _open
    for conn, session in opened:
        await session.close()
        await conn.close()


def _hold_commit(session: AsyncSession, when=None):
    """Make ``session`` stop just before the first commit for which ``when`` holds."""
    reached, release = asyncio.Event(), asyncio.Event()
    commit = session.commit

    async def _commit():
        await session.flush()
        if not reached.is_set() and (when is None or await when()):
            reached.set()
            await release.wait()
        await commit()

    session.commit = _commit  # type: ignore[method-assign]
    return reached, release


async def _finished_or_waiting(engine, task: asyncio.Task, pid: int) -> None:
    """Return once ``task`` is done or its connection waits for another one."""
    async with engine.connect() as conn:
        while not task.done():
            if await conn.scalar(
                text("SELECT cardinality(pg_blocking_pids(:pid)) > 0"), {"pid": pid}
            ):
                return


async def _overlap(engine, first, second, first_call, second_call, when=None):
    """Run ``second_call`` while ``first_call`` is held just before its commit."""
    reached, release = _hold_commit(first.session, when)
    async with asyncio.timeout(LIMIT_SECONDS):
        one = asyncio.create_task(first_call)
        await reached.wait()
        two = asyncio.create_task(second_call)
        await _finished_or_waiting(engine, two, second.pid)
        release.set()
        return await asyncio.gather(one, two, return_exceptions=True)


async def _matches(engine, ledger) -> list[tuple[int, int, Decimal, Decimal]]:
    async with AsyncSession(engine) as s:
        rows = await s.execute(
            select(
                TradePair.open_trade_id,
                TradePair.close_trade_id,
                TradePair.quantity_matched,
                TradePair.realized_pnl,
            )
            .where(
                TradePair.user_id == ledger.user_id,
                TradePair.equity_id == ledger.equity_id,
            )
            .order_by(TradePair.close_trade_id, TradePair.id)
        )
        return [tuple(r) for r in rows]


def _sell(ledger, quantity: str, price: str, day: int) -> TradeCreate:
    return TradeCreate(
        equity_id=ledger.equity_id,
        trade_type=TradeType.SELL,
        quantity=Decimal(quantity),
        price=Decimal(price),
        executed_at=_at(day),
    )


async def test_two_sales_saved_at_once_are_each_matched_once(engine, ledger, writer):
    first, second = await writer(), await writer()

    async def has_matches() -> bool:
        return bool(
            await first.session.scalar(
                select(func.count(TradePair.id)).where(
                    TradePair.equity_id == ledger.equity_id
                )
            )
        )

    one, two = await _overlap(
        engine,
        first,
        second,
        first.service.create_trade(ledger.user_id, _sell(ledger, "5", "110", 5)),
        second.service.create_trade(ledger.user_id, _sell(ledger, "3", "120", 6)),
        when=has_matches,
    )

    assert await _matches(engine, ledger) == [
        (ledger.buy_id, one.id, Decimal("5"), Decimal("50.00")),
        (ledger.buy_id, two.id, Decimal("3"), Decimal("60.00")),
    ]


async def test_matching_uses_trades_as_stored_not_as_read_earlier(
    engine, ledger, writer
):
    early, other = await writer(), await writer()
    # Kept in a variable: the session itself holds its rows only weakly.
    read_earlier = await early.session.get(Trade, ledger.buy_id)
    await other.service.update_trade(
        ledger.buy_id, ledger.user_id, TradeUpdate(price=Decimal("80"))
    )

    sale = await early.service.create_trade(
        ledger.user_id, _sell(ledger, "10", "110", 5)
    )

    assert await _matches(engine, ledger) == [
        (read_earlier.id, sale.id, Decimal("10"), Decimal("300.00"))
    ]


async def test_deleting_a_sale_waits_for_a_rebuild_of_its_stock(engine, ledger, writer):
    first, second = await writer(), await writer()
    sale = await first.service.create_trade(
        ledger.user_id, _sell(ledger, "10", "110", 5)
    )

    _, deleted = await _overlap(
        engine,
        first,
        second,
        first.service._recalculate_pairs(ledger.user_id, ledger.equity_id),
        second.service.delete_trade(sale.id, ledger.user_id),
    )

    assert deleted is True
    assert await _matches(engine, ledger) == []


async def test_a_trade_deleted_twice_at_once_is_deleted_once(engine, ledger, writer):
    first, second = await writer(), await writer()

    results = await _overlap(
        engine,
        first,
        second,
        first.service.delete_trade(ledger.buy_id, ledger.user_id),
        second.service.delete_trade(ledger.buy_id, ledger.user_id),
    )

    assert results == [True, False]


@pytest.mark.parametrize("sale_first", [True, False], ids=["sale-first", "edit-first"])
async def test_a_sale_and_an_edit_saved_at_once_both_count(
    engine, ledger, writer, sale_first
):
    seller, editor = await writer(), await writer()
    save = seller.service.create_trade(ledger.user_id, _sell(ledger, "10", "110", 5))
    edit = editor.service.update_trade(
        ledger.buy_id, ledger.user_id, TradeUpdate(price=Decimal("80"))
    )

    if sale_first:
        sale, edited = await _overlap(engine, seller, editor, save, edit)
    else:
        edited, sale = await _overlap(engine, editor, seller, edit, save)

    assert not [r for r in (sale, edited) if isinstance(r, BaseException)]
    assert await _matches(engine, ledger) == [
        (ledger.buy_id, sale.id, Decimal("10"), Decimal("300.00"))
    ]


async def test_an_edit_of_a_trade_deleted_meanwhile_finds_nothing(
    engine, ledger, writer
):
    first, second = await writer(), await writer()

    results = await _overlap(
        engine,
        first,
        second,
        first.service.delete_trade(ledger.buy_id, ledger.user_id),
        second.service.update_trade(
            ledger.buy_id, ledger.user_id, TradeUpdate(price=Decimal("80"))
        ),
    )

    assert results == [True, None]


async def test_an_edit_starts_from_the_trade_as_stored(engine, ledger, writer):
    early, other = await writer(), await writer()
    # Kept in a variable: the session itself holds its rows only weakly.
    read_earlier = await early.session.get(Trade, ledger.buy_id)
    assert read_earlier.price == Decimal("100")
    await other.service.update_trade(
        ledger.buy_id, ledger.user_id, TradeUpdate(price=Decimal("80"))
    )

    # Back to the price this session read: no change against the old row.
    await early.service.update_trade(
        ledger.buy_id, ledger.user_id, TradeUpdate(price=Decimal("100"))
    )

    assert await _stored(engine, ledger) == [("buy", 10, 100)]


# --- A trade and its matches are stored together, or neither is ---------------


class Fault(Exception):
    """The error the tests below put into the middle of a save."""


def _raise_fault(*_args):
    raise Fault


@contextmanager
def _matching_fails():
    """Matching stops with an error, after the old matches were taken away."""
    with pytest.MonkeyPatch.context() as patch, pytest.raises(Fault):
        patch.setattr(trade_module, "_fee_per_share", _raise_fault)
        yield


async def _stored(engine, ledger) -> list[tuple[str, int, int]]:
    async with AsyncSession(engine) as s:
        rows = await s.execute(
            select(Trade.trade_type, Trade.quantity, Trade.price)
            .where(Trade.equity_id == ledger.equity_id)
            .order_by(Trade.id)
        )
        return [(t.value, int(q), int(p)) for t, q, p in rows]


async def test_a_new_trade_is_not_stored_when_matching_fails(engine, ledger, writer):
    w = await writer()

    with _matching_fails():
        await w.service.create_trade(ledger.user_id, _sell(ledger, "10", "110", 5))

    # Whoever goes on with this session must not store what the failure left.
    await w.session.commit()
    assert await _stored(engine, ledger) == [("buy", 10, 100)]


async def test_a_second_try_after_a_failure_stores_the_trade_once(
    engine, ledger, writer
):
    first, again = await writer(), await writer()
    sale = _sell(ledger, "10", "110", 5)
    with _matching_fails():
        await first.service.create_trade(ledger.user_id, sale)

    async with asyncio.timeout(LIMIT_SECONDS):
        stored = await again.service.create_trade(ledger.user_id, sale)

    assert await _stored(engine, ledger) == [("buy", 10, 100), ("sell", 10, 110)]
    assert await _matches(engine, ledger) == [
        (ledger.buy_id, stored.id, Decimal("10"), Decimal("100.00"))
    ]


async def test_an_edit_is_not_stored_when_matching_fails(engine, ledger, writer):
    w = await writer()
    await w.service.create_trade(ledger.user_id, _sell(ledger, "10", "110", 5))
    matches = await _matches(engine, ledger)

    with _matching_fails():
        await w.service.update_trade(
            ledger.buy_id, ledger.user_id, TradeUpdate(price=Decimal("80"))
        )

    await w.session.commit()
    assert await _stored(engine, ledger) == [("buy", 10, 100), ("sell", 10, 110)]
    assert len(matches) == 1
    assert await _matches(engine, ledger) == matches


async def test_a_trade_is_not_deleted_when_matching_fails(engine, ledger, writer):
    w = await writer()
    await w.service.create_trade(ledger.user_id, _sell(ledger, "10", "110", 5))
    matches = await _matches(engine, ledger)

    with _matching_fails():
        await w.service.delete_trade(ledger.buy_id, ledger.user_id)

    await w.session.commit()
    assert await _stored(engine, ledger) == [("buy", 10, 100), ("sell", 10, 110)]
    assert len(matches) == 1
    assert await _matches(engine, ledger) == matches


async def test_a_cancelled_save_stores_nothing_and_frees_the_lock(
    engine, ledger, writer
):
    sale = _sell(ledger, "10", "110", 5)
    held = asyncio.Event()

    async def request():
        # Closes the session on the way out, as the app's get_db does.
        async with AsyncSession(
            engine, expire_on_commit=False, autoflush=False
        ) as session:
            reached, _ = _hold_commit(session)
            save = asyncio.create_task(
                TradeService(session).create_trade(ledger.user_id, sale)
            )
            try:
                await reached.wait()
                held.set()
                await save
            except asyncio.CancelledError:
                save.cancel()
                await asyncio.gather(save, return_exceptions=True)
                raise

    async with asyncio.timeout(LIMIT_SECONDS):
        task = asyncio.create_task(request())
        await held.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await _stored(engine, ledger) == [("buy", 10, 100)]

        again = await writer()
        await again.service.create_trade(ledger.user_id, sale)
    assert await _stored(engine, ledger) == [("buy", 10, 100), ("sell", 10, 110)]


async def test_a_new_trade_is_not_stored_when_its_answer_fails(engine, ledger, writer):
    w = await writer()
    w.service._trade_to_response = _raise_fault

    with pytest.raises(Fault):
        await w.service.create_trade(ledger.user_id, _sell(ledger, "10", "110", 5))

    assert await _stored(engine, ledger) == [("buy", 10, 100)]


async def test_an_edit_is_not_stored_when_its_answer_fails(engine, ledger, writer):
    w = await writer()
    w.service._trade_to_response = _raise_fault

    with pytest.raises(Fault):
        await w.service.update_trade(
            ledger.buy_id, ledger.user_id, TradeUpdate(price=Decimal("80"))
        )

    assert await _stored(engine, ledger) == [("buy", 10, 100)]
