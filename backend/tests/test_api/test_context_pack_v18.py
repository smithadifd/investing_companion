"""Pack 1.8 against seeded data: stable ids, trigger-to-alert links, the close's
timestamp, and a thesis for every watchlist item."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import null, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.alert import AlertHistory
from app.db.models.price_history import PriceHistory
from app.db.models.watchlist import WatchlistItem
from app.schemas.context_pack import SCHEMA_VERSION, ContextPack
from app.schemas.trigger import TriggerCreate
from app.services.context_pack import ContextPackService
from app.services.equity import EquityService
from app.services.trigger import TriggerService
from tests.factories import (
    create_test_alert,
    create_test_equity,
    create_test_trade,
    create_test_watchlist,
    create_test_watchlist_item,
)

CLOSE_AT = datetime(2026, 1, 14, 21, 0, tzinfo=timezone.utc)


async def _seed(db: AsyncSession, user):
    """One alert that fired, a trigger on it, a target with a close, a thesis-only
    item, and a zone-only item with no stored close."""
    eq_target = await create_test_equity(db, symbol="V18T")
    eq_thesis = await create_test_equity(db, symbol="V18H")
    eq_zone = await create_test_equity(db, symbol="V18Z")

    alert = await create_test_alert(
        db,
        eq_target,
        name="V18T rung",
        condition_type="below",
        threshold_value=95.0,
        last_checked_value=100.0,
        user_id=user.id,
    )
    # Explicit ids keep each id apart from its neighbours' (history vs alert,
    # item vs equity), so a swapped id cannot pass by coincidence.
    db.add(
        AlertHistory(
            id=alert.id + 1000,
            alert_id=alert.id,
            triggered_value=94,
            threshold_value=95,
            notification_sent=False,
        )
    )

    wl = await create_test_watchlist(db, name="V18 Theme", user_id=user.id)
    target_item = WatchlistItem(
        id=eq_target.id + 1000,
        watchlist_id=wl.id,
        equity_id=eq_target.id,
        target_price=Decimal("120"),
        thesis="Target thesis",
    )
    db.add(target_item)
    await db.flush()
    thesis_item = await create_test_watchlist_item(
        db,
        wl,
        eq_thesis,
        thesis="Thesis with no target and no zones",
    )
    # No target and no zones at all: entry_zones is SQL NULL, the shape of a
    # row that was never given zones.
    await db.execute(
        update(WatchlistItem)
        .where(WatchlistItem.id == thesis_item.id)
        .values(entry_zones=null())
    )
    zone_item = await create_test_watchlist_item(
        db,
        wl,
        eq_zone,
        entry_zones=[{"tier": "Add", "low": "10", "high": "12"}],
    )
    db.add(
        PriceHistory(
            equity_id=eq_target.id,
            timestamp=CLOSE_AT,
            open=99,
            high=101,
            low=98,
            close=100,
        )
    )
    await db.flush()

    trigger = await TriggerService(db, user.id).create_trigger(
        TriggerCreate(name="V18 trigger", rule="if", action="do", alert_ids=[alert.id])
    )
    return {
        "alert": alert,
        "trigger": trigger,
        "target_item": target_item,
        "thesis_item": thesis_item,
        "zone_item": zone_item,
    }


class TestPack18Fields:
    async def test_pack_validates_and_carries_every_new_field(
        self, db: AsyncSession, test_user
    ):
        seeded = await _seed(db, test_user)

        pack = await ContextPackService(db).build(test_user.id)

        assert pack.schema_version == SCHEMA_VERSION == "1.8"
        # The JSON the endpoint serves validates back into the 1.8 model unchanged.
        assert ContextPack.model_validate(pack.model_dump(mode="json")) == pack

        alert = next(a for a in pack.active_alerts if a.name == "V18T rung")
        assert alert.id == seeded["alert"].id

        fired = next(t for t in pack.recent_triggers if t.alert_name == "V18T rung")
        assert fired.alert_id == seeded["alert"].id

        playbook = next(t for t in pack.triggers if t.name == "V18 trigger")
        assert playbook.id == seeded["trigger"].id
        assert playbook.linked_alert_ids == [seeded["alert"].id]

        target = next(w for w in pack.watchlist_targets if w.symbol == "V18T")
        assert target.id == seeded["target_item"].id
        assert target.latest_close == Decimal("100")
        assert target.latest_close_at == CLOSE_AT

        theses = {t.symbol: t for t in pack.watchlist_theses}
        assert theses["V18T"].id == seeded["target_item"].id
        assert theses["V18T"].watchlist == "V18 Theme"
        assert theses["V18T"].thesis == "Target thesis"

    async def test_thesis_only_item_is_in_theses_and_not_in_targets(
        self, db: AsyncSession, test_user
    ):
        seeded = await _seed(db, test_user)

        pack = await ContextPackService(db).build(test_user.id)

        theses = {t.symbol: t for t in pack.watchlist_theses}
        assert theses["V18H"].id == seeded["thesis_item"].id
        assert theses["V18H"].thesis == "Thesis with no target and no zones"
        # watchlist_targets keeps its meaning: target price or entry zones only.
        assert "V18H" not in [w.symbol for w in pack.watchlist_targets]
        # An item with zones and no thesis is a target, not a thesis.
        assert "V18Z" in [w.symbol for w in pack.watchlist_targets]
        assert "V18Z" not in theses

    async def test_thesis_reaches_the_pack_when_zones_are_stored_as_json_null(
        self, db: AsyncSession, test_user
    ):
        """Rows written before entry_zones stored None as SQL NULL hold JSON null.

        The thesis must reach watchlist_theses whichever way the zones were
        stored, and with no target and no zones the item is not a target.
        """
        equity = await create_test_equity(db, symbol="V18J")
        wl = await create_test_watchlist(db, name="V18 Json", user_id=test_user.id)
        item = await create_test_watchlist_item(
            db,
            wl,
            equity,
            thesis="Thesis on an item added the usual way",
        )
        await db.execute(
            text(
                "UPDATE watchlist_items SET entry_zones = 'null'::jsonb WHERE id = :id"
            ),
            {"id": item.id},
        )

        pack = await ContextPackService(db).build(test_user.id)

        theses = {t.symbol: t for t in pack.watchlist_theses}
        assert theses["V18J"].id == item.id
        assert theses["V18J"].thesis == "Thesis on an item added the usual way"
        assert "V18J" not in [w.symbol for w in pack.watchlist_targets]

    async def test_blank_thesis_is_not_a_thesis(self, db: AsyncSession, test_user):
        equity = await create_test_equity(db, symbol="V18B")
        wl = await create_test_watchlist(db, name="V18 Blank", user_id=test_user.id)
        await create_test_watchlist_item(db, wl, equity, thesis="   ")

        pack = await ContextPackService(db).build(test_user.id)

        assert "V18B" not in [t.symbol for t in pack.watchlist_theses]

    async def test_latest_close_at_is_unknown_without_a_stored_close(
        self, db: AsyncSession, test_user
    ):
        seeded = await _seed(db, test_user)

        pack = await ContextPackService(db).build(test_user.id)

        zone = next(w for w in pack.watchlist_targets if w.symbol == "V18Z")
        assert zone.id == seeded["zone_item"].id
        assert zone.latest_close is None
        assert zone.latest_close_at is None

    async def test_closes_signal_and_totals_of_ones_own_data(
        self, db: AsyncSession, test_user, monkeypatch
    ):
        """The whole target, playbook and totals parts, value by value."""

        async def no_quote(self, symbol):
            return None

        monkeypatch.setattr(EquityService, "get_quote", no_quote)
        seeded = await _seed(db, test_user)
        held = await create_test_equity(db, symbol="V18P")
        await create_test_trade(db, held, test_user)

        pack = (await ContextPackService(db).build(test_user.id)).model_dump(
            mode="json"
        )

        closes = {
            t["symbol"]: (
                t["latest_close"],
                t["latest_close_at"],
                t["percent_to_target"],
                [z["status"] for z in t["entry_zones"]],
            )
            for t in pack["watchlist_targets"]
        }
        assert closes == {
            "V18T": ("100.000000", "2026-01-14T21:00:00Z", "20.0", []),
            "V18Z": (None, None, None, ["unknown"]),
        }
        playbook = [(t["signal"], t["linked_alert_ids"]) for t in pack["triggers"]]
        assert playbook == [("armed", [seeded["alert"].id])]
        assert Decimal(pack["total_invested"]) == Decimal("1000")
        assert Decimal(pack["portfolio_value"]) == 0
        assert Decimal(pack["trade_summary"]["total_unrealized_pnl"]) == 0

    async def test_latest_close_at_belongs_to_the_newest_close(
        self, db: AsyncSession, test_user
    ):
        await _seed(db, test_user)
        equity = await create_test_equity(db, symbol="V18N")
        equity_id = equity.id
        wl = await create_test_watchlist(db, name="V18 Newest", user_id=test_user.id)
        await create_test_watchlist_item(db, wl, equity, target_price=Decimal("50"))
        older = CLOSE_AT - timedelta(days=1)
        # Newest written first, so insertion order cannot stand in for the sort.
        db.add(
            PriceHistory(
                equity_id=equity_id,
                timestamp=CLOSE_AT,
                open=44,
                high=45,
                low=43,
                close=44,
            )
        )
        db.add(
            PriceHistory(
                equity_id=equity_id,
                timestamp=older,
                open=40,
                high=41,
                low=39,
                close=40,
            )
        )
        await db.flush()

        pack = await ContextPackService(db).build(test_user.id)

        target = next(w for w in pack.watchlist_targets if w.symbol == "V18N")
        assert target.latest_close == Decimal("44")
        assert target.latest_close_at == CLOSE_AT
