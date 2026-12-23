"""An alert switched on again, or a tier moved or added again, starts fresh.

What an alert remembers between checks (the crossing side, the sustained count,
the per-tier entry-zone state) must describe the settings and the active period
it has now. A tier that starts over must also never reuse a message key, or the
unique key on the outbox silently refuses its next message.

These tests go through the real services on a session that really commits: a
refused key is undone with a savepoint, which the shared ``db`` fixture cannot
reproduce.
"""

import asyncio
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.alert import Alert, AlertDelivery
from app.db.models.equity import Equity
from app.db.models.user import User
from app.schemas.alert import AlertUpdate
from app.schemas.equity import QuoteResponse
from app.schemas.watchlist import WatchlistItemUpdate
from app.services.alert import AlertService
from app.services.watchlist import WatchlistService
from tests.factories import (
    create_test_alert,
    create_test_equity,
    create_test_user,
    create_test_watchlist,
    create_test_watchlist_item,
)

T1 = {"tier": "T1", "low": "50", "high": "52"}
T2 = {"tier": "T2", "low": "44", "high": "46"}
DEEP = {"tier": "Deep", "low": None, "high": "40"}

both_switches = pytest.mark.parametrize("how", ["update", "toggle"])


@pytest_asyncio.fixture
async def live(engine):
    """A committed user and equity, and a session configured like the app's."""
    suffix = uuid.uuid4().hex[:8]
    async with AsyncSession(engine, expire_on_commit=False) as setup:
        user = await create_test_user(setup, email=f"stale-{suffix}@example.com")
        equity = await create_test_equity(setup, symbol=f"SS{suffix[:5].upper()}")
        await setup.commit()
        user_id, equity_id = user.id, equity.id
    try:
        async with AsyncSession(
            engine, expire_on_commit=False, autoflush=False
        ) as session:
            yield SimpleNamespace(
                db=session, engine=engine, user_id=user_id, equity=equity
            )
    finally:
        async with AsyncSession(engine) as cleanup:
            await cleanup.execute(delete(User).where(User.id == user_id))
            await cleanup.execute(delete(Equity).where(Equity.id == equity_id))
            await cleanup.commit()


def _service(db: AsyncSession, price: float) -> AlertService:
    quote = QuoteResponse(
        symbol="TEST",
        price=price,
        change=0.0,
        change_percent=0.0,
        volume=1_000_000,
        high=price,
        low=price,
        open=price,
        previous_close=price,
        market_cap=None,
        timestamp=datetime.now(timezone.utc),
    )
    service = AlertService(db)
    service.provider = AsyncMock(get_quote=AsyncMock(return_value=quote))
    return service


async def _check(live, alert_id: int, price: float) -> bool:
    """One scheduled check, on the alert as the database has it."""
    alert = await live.db.get(Alert, alert_id, populate_existing=True)
    fired, error = await _service(live.db, price).process_alert(alert)
    assert error is None
    return fired


async def _switch(live, alert_id: int, how: str, active: bool) -> None:
    service = AlertService(live.db, live.user_id)
    if how == "toggle":
        response = await service.toggle_alert(alert_id)
    else:
        response = await service.update_alert(alert_id, AlertUpdate(is_active=active))
    assert response.is_active is active


async def _stored(live, alert_id: int):
    """The remembered state as columns, so nothing comes from session memory."""
    return (
        await live.db.execute(
            select(
                Alert.was_above_threshold,
                Alert.consecutive_met_count,
                Alert.zone_state,
            ).where(Alert.id == alert_id)
        )
    ).one()


async def _tiers(live, alert_id: int) -> dict:
    return (await _stored(live, alert_id)).zone_state or {}


async def _keys(live, alert_id: int) -> list[str]:
    """The message key of every message enqueued for the alert, oldest first."""
    rows = await live.db.scalars(
        select(AlertDelivery.idempotency_key)
        .where(AlertDelivery.alert_id == alert_id)
        .order_by(AlertDelivery.id)
    )
    return list(rows)


async def _price_alert(live, condition: str, confirm_checks: int | None = None) -> int:
    alert = await create_test_alert(
        live.db,
        live.equity,
        condition_type=condition,
        threshold_value=100.0,
        confirm_checks=confirm_checks,
        user_id=live.user_id,
    )
    await live.db.commit()
    return alert.id


async def _item(live, zones: list[dict]) -> SimpleNamespace:
    watchlist = await create_test_watchlist(
        live.db, name="Stale state", user_id=live.user_id
    )
    item = await create_test_watchlist_item(
        live.db, watchlist, live.equity, entry_zones=zones
    )
    await live.db.commit()
    return SimpleNamespace(id=item.id, watchlist_id=watchlist.id)


async def _zone_alert(live, item, **kwargs) -> int:
    alert = await create_test_alert(
        live.db,
        live.equity,
        condition_type="entry_zone",
        threshold_value=0,
        watchlist_item_id=item.id,
        user_id=live.user_id,
        **kwargs,
    )
    await live.db.commit()
    return alert.id


async def _set_zones(live, item, zones: list[dict] | None) -> None:
    service = WatchlistService(live.db, live.user_id)
    service.equity_service.get_quote = AsyncMock(return_value=None)
    updated = await service.update_item(
        item.watchlist_id, item.id, WatchlistItemUpdate(entry_zones=zones)
    )
    assert updated is not None


async def _fire_t1(live, alert_id: int) -> None:
    """Baseline above T1, then enter it: one message, T1 disarmed."""
    assert await _check(live, alert_id, 55.0) is False
    assert await _check(live, alert_id, 51.0) is True
    assert len(await _keys(live, alert_id)) == 1


class TestSwitchedOnAgain:
    @both_switches
    @pytest.mark.parametrize(
        ("condition", "before", "after"),
        [("crosses_above", 95.0, 105.0), ("crosses_below", 105.0, 95.0)],
    )
    async def test_crossing_while_off_is_not_reported(
        self, live, how, condition, before, after
    ):
        alert_id = await _price_alert(live, condition)
        await _check(live, alert_id, before)
        assert (await _stored(live, alert_id)).was_above_threshold is (before > 100)

        # Off while the price crosses: no check sees it happen.
        await _switch(live, alert_id, how, False)
        await _switch(live, alert_id, how, True)

        assert await _check(live, alert_id, after) is False
        assert await _keys(live, alert_id) == []
        assert (await _stored(live, alert_id)).was_above_threshold is (after > 100)

        # Back over, then a crossing the alert was on for.
        assert await _check(live, alert_id, before) is False
        assert await _check(live, alert_id, after) is True
        assert len(await _keys(live, alert_id)) == 1

    @both_switches
    async def test_sustained_count_starts_at_zero(self, live, how):
        alert_id = await _price_alert(live, "crosses_above", confirm_checks=3)
        await _check(live, alert_id, 105.0)
        await _check(live, alert_id, 105.0)
        assert (await _stored(live, alert_id)).consecutive_met_count == 2

        await _switch(live, alert_id, how, False)
        await _switch(live, alert_id, how, True)
        assert (await _stored(live, alert_id)).consecutive_met_count == 0

        assert await _check(live, alert_id, 105.0) is False
        assert await _check(live, alert_id, 105.0) is False
        assert await _check(live, alert_id, 105.0) is True

    @both_switches
    async def test_fired_zone_alert_starts_fresh(self, live, how):
        item = await _item(live, [T1])
        alert_id = await _zone_alert(live, item)
        await _fire_t1(live, alert_id)

        await _switch(live, alert_id, how, False)
        await _switch(live, alert_id, how, True)
        assert await _tiers(live, alert_id) == {}

        # Still inside the zone: a baseline, not a message.
        assert await _check(live, alert_id, 51.0) is False
        state = (await _tiers(live, alert_id))["T1"]
        assert state["armed"] is False
        assert state["last_fired_at"] is None

        assert await _check(live, alert_id, 55.0) is False
        assert await _check(live, alert_id, 51.0) is True
        assert await _check(live, alert_id, 51.0) is False
        assert len(await _keys(live, alert_id)) == 2


class TestStateIsKept:
    @pytest.mark.parametrize(
        "change",
        [
            {"name": "Renamed", "notes": "note", "cooldown_minutes": 30},
            {"is_active": True},
        ],
        ids=["other-fields", "already-active"],
    )
    async def test_active_to_active_loses_nothing(self, live, change):
        price_id = await _price_alert(live, "crosses_above", confirm_checks=3)
        await _check(live, price_id, 105.0)
        await _check(live, price_id, 105.0)
        zone_id = await _zone_alert(live, await _item(live, [T1]))
        await _fire_t1(live, zone_id)

        for alert_id in (price_id, zone_id):
            before = await _stored(live, alert_id)
            await AlertService(live.db, live.user_id).update_alert(
                alert_id, AlertUpdate(**change)
            )
            assert await _stored(live, alert_id) == before

    @both_switches
    async def test_switching_off_loses_nothing(self, live, how):
        price_id = await _price_alert(live, "crosses_above", confirm_checks=3)
        await _check(live, price_id, 105.0)
        zone_id = await _zone_alert(live, await _item(live, [T1]))
        await _fire_t1(live, zone_id)

        for alert_id in (price_id, zone_id):
            before = await _stored(live, alert_id)
            await _switch(live, alert_id, how, False)
            assert await _stored(live, alert_id) == before

    @pytest.mark.parametrize(
        "same",
        [
            [T1, DEEP],
            [
                {"tier": "T1", "low": 50.0, "high": 52.0},
                {"tier": "Deep", "low": None, "high": 40.0},
            ],
        ],
        ids=["as-stored", "as-the-web-form-sends-it"],
    )
    async def test_same_zones_sent_again_lose_nothing(self, live, same):
        item = await _item(live, [T1, DEEP])
        alert_id = await _zone_alert(live, item)
        await _fire_t1(live, alert_id)
        before = await _tiers(live, alert_id)

        await _set_zones(live, item, same)
        assert await _tiers(live, alert_id) == before


class TestMovedTier:
    async def test_moved_around_the_price_sets_a_baseline(self, live):
        item = await _item(live, [T1])
        alert_id = await _zone_alert(live, item)
        await _fire_t1(live, alert_id)

        await _set_zones(live, item, [{**T1, "low": "49", "high": "51.5"}])
        assert await _check(live, alert_id, 51.0) is False
        state = (await _tiers(live, alert_id))["T1"]
        assert state["armed"] is False
        assert state["last_fired_at"] is None

        assert await _check(live, alert_id, 55.0) is False
        assert await _check(live, alert_id, 51.0) is True
        assert await _check(live, alert_id, 51.0) is False
        assert len(await _keys(live, alert_id)) == 2

    async def test_moved_past_the_price_can_fire(self, live):
        # Without a cooldown, only a tier left disarmed can hold this back.
        item = await _item(live, [T1])
        alert_id = await _zone_alert(live, item, cooldown_minutes=0)
        await _fire_t1(live, alert_id)

        await _set_zones(live, item, [{**T1, "low": "53", "high": "56"}])
        assert await _check(live, alert_id, 51.0) is False
        assert await _check(live, alert_id, 54.0) is True
        assert len(await _keys(live, alert_id)) == 2

    async def test_other_tier_keeps_its_state(self, live):
        item = await _item(live, [T1, T2])
        alert_id = await _zone_alert(live, item)
        await _fire_t1(live, alert_id)
        before = await _tiers(live, alert_id)

        await _set_zones(live, item, [T1, {**T2, "high": "47"}])
        assert await _tiers(live, alert_id) == {"T1": before["T1"]}

        await _check(live, alert_id, 51.0)
        after = (await _tiers(live, alert_id))["T1"]
        assert after["armed"] is False
        assert after["last_fired_at"] == before["T1"]["last_fired_at"]

    async def test_open_bound_that_gets_a_value_counts_as_moved(self, live):
        item = await _item(live, [T1, DEEP])
        alert_id = await _zone_alert(live, item)
        await _fire_t1(live, alert_id)

        await _set_zones(live, item, [T1, {**DEEP, "low": "0"}])
        assert set(await _tiers(live, alert_id)) == {"T1"}

    async def test_every_alert_on_the_item_and_no_other(self, live):
        item = await _item(live, [T1])
        active_id = await _zone_alert(live, item)
        inactive_id = await _zone_alert(live, item)
        other_id = await _zone_alert(live, await _item(live, [T1]))
        for alert_id in (active_id, inactive_id, other_id):
            await _fire_t1(live, alert_id)
        await _switch(live, inactive_id, "toggle", False)
        other_before = await _tiers(live, other_id)

        await _set_zones(live, item, [{**T1, "high": "53"}])
        assert await _tiers(live, active_id) == {}
        assert await _tiers(live, inactive_id) == {}
        assert await _tiers(live, other_id) == other_before


class TestTierAddedAgain:
    @pytest.mark.parametrize("check_between", [True, False])
    async def test_next_entry_sends_exactly_one_message(self, live, check_between):
        item = await _item(live, [T1, T2])
        alert_id = await _zone_alert(live, item)
        await _fire_t1(live, alert_id)

        await _set_zones(live, item, [T2])
        if check_between:
            assert await _check(live, alert_id, 55.0) is False
        await _set_zones(live, item, [T1, T2])

        assert await _check(live, alert_id, 55.0) is False
        assert await _check(live, alert_id, 51.0) is True
        assert await _check(live, alert_id, 51.0) is False
        keys = await _keys(live, alert_id)
        assert len(keys) == 2
        assert len(set(keys)) == 2

    async def test_removed_tier_is_forgotten_at_once(self, live):
        item = await _item(live, [T1, T2])
        alert_id = await _zone_alert(live, item)
        await _fire_t1(live, alert_id)

        await _set_zones(live, item, [T2])
        assert set(await _tiers(live, alert_id)) == {"T2"}

    async def test_added_tier_drops_state_left_from_before(self, live):
        """State for a tier the item no longer has, as older code left it."""
        item = await _item(live, [T2])
        alert_id = await _zone_alert(
            live,
            item,
            zone_state={
                "T1": {"armed": False, "last_fired_at": "2026-12-01T15:00:00+00:00"}
            },
        )

        await _set_zones(live, item, [T1, T2])
        assert await _tiers(live, alert_id) == {}

    async def test_cleared_and_restored_zones_start_fresh(self, live):
        item = await _item(live, [T1])
        alert_id = await _zone_alert(live, item)
        await _fire_t1(live, alert_id)

        await _set_zones(live, item, None)
        assert await _check(live, alert_id, 51.0) is False
        await _set_zones(live, item, [T1])

        assert await _check(live, alert_id, 55.0) is False
        assert await _check(live, alert_id, 51.0) is True
        assert len(await _keys(live, alert_id)) == 2


class TestMessageKey:
    async def test_start_time_is_set_once_and_used_until_the_first_fire(self, live):
        item = await _item(live, [T1])
        alert_id = await _zone_alert(live, item, cooldown_minutes=0)
        await _check(live, alert_id, 55.0)
        started_at = (await _tiers(live, alert_id))["T1"]["started_at"]

        await _check(live, alert_id, 55.0)
        assert (await _tiers(live, alert_id))["T1"]["started_at"] == started_at

        assert await _check(live, alert_id, 51.0) is True
        fired = (await _tiers(live, alert_id))["T1"]
        assert fired["started_at"] == started_at

        await _check(live, alert_id, 55.0)
        assert await _check(live, alert_id, 51.0) is True
        prefix = f"alert:{alert_id}:zone:T1:"
        assert await _keys(live, alert_id) == [
            prefix + started_at,
            prefix + fired["last_fired_at"],
        ]

    async def test_entry_stored_without_a_start_time_keeps_its_key(self, live):
        item = await _item(live, [T1])
        alert_id = await _zone_alert(
            live, item, zone_state={"T1": {"armed": True, "last_fired_at": None}}
        )

        await _check(live, alert_id, 55.0)
        assert await _tiers(live, alert_id) == {
            "T1": {"armed": True, "last_fired_at": None}
        }
        assert await _check(live, alert_id, 51.0) is True
        assert await _keys(live, alert_id) == [f"alert:{alert_id}:zone:T1:init"]

    async def test_longest_tier_name_fits_the_column(self, live):
        name = "T" * 40  # the longest the schema accepts
        item = await _item(live, [T2])
        await _set_zones(live, item, [{**T1, "tier": name}])
        alert_id = await _zone_alert(live, item)
        await _fire_t1(live, alert_id)

        key = (await _keys(live, alert_id))[0]
        largest = key.replace(f"alert:{alert_id}:", f"alert:{2**31 - 1}:")
        assert name in largest
        assert len(largest) <= AlertDelivery.__table__.c.idempotency_key.type.length

    async def test_two_checks_at_once_on_a_fresh_tier_send_one_message(self, live):
        item = await _item(live, [T1])
        alert_id = await _zone_alert(live, item)
        await _fire_t1(live, alert_id)
        await _set_zones(live, item, [{**T1, "low": "49"}])
        await _check(live, alert_id, 55.0)

        async with (
            AsyncSession(live.engine, expire_on_commit=False) as s1,
            AsyncSession(live.engine, expire_on_commit=False) as s2,
        ):
            # Both read the same committed state before either one writes.
            a1 = await s1.get(Alert, alert_id)
            a2 = await s2.get(Alert, alert_id)
            r1, r2 = await asyncio.gather(
                _service(s1, 51.0).process_alert(a1),
                _service(s2, 51.0).process_alert(a2),
            )
        assert sorted([r1[0], r2[0]]) == [False, True]
        assert r1[1] is None and r2[1] is None
        assert len(await _keys(live, alert_id)) == 2
