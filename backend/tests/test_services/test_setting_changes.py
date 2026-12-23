"""The database keeps a record of every change to a level, an alert or a
playbook entry, whoever writes it.

Most writes here are plain table updates, because the record must not depend on
the application code. The tests that need real commits are in
``test_setting_changes_writer.py``.
"""

import json
import re
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.actor import ACTOR_WEB, set_actor
from app.db.models.alert import Alert
from app.db.models.ratio import Ratio
from app.db.models.trigger import Trigger, TriggerAlertLink
from app.db.models.watchlist import WatchlistItem
from app.db.setting_changes_sql import COVERED_FIELDS, LEFT_OUT_COLUMNS, TABLES
from app.schemas.trigger import TriggerCreate, TriggerUpdate
from app.schemas.watchlist import EntryZone, WatchlistItemUpdate
from app.services.trigger import TriggerService
from app.services.watchlist import WatchlistService
from tests.factories import (
    create_test_alert,
    create_test_equity,
    create_test_user,
    create_test_watchlist,
    create_test_watchlist_item,
)

MODELS = {"watchlist_item": WatchlistItem, "alert": Alert, "trigger": Trigger}
ZONES = [{"tier": "Add", "low": "10", "high": "12"}]
LOWER_ZONES = [{"tier": "Add", "low": "9", "high": "12"}]
CHANGED = {"changed": True}
NOW = datetime(2026, 12, 22, 15, 0, tzinfo=timezone.utc)


def _moved(old, new) -> dict:
    return {"old": old, "new": new}


# (object type, column) -> (new value, expected entry), both from the world.
# One line per covered setting; test_every_covered_setting_has_a_case keeps it
# complete.
CASES = {
    ("watchlist_item", "equity_id"): (
        lambda w: w.other_equity_id,
        lambda w: _moved(w.equity_id, w.other_equity_id),
    ),
    ("watchlist_item", "watchlist_id"): (
        lambda w: w.other_list_id,
        lambda w: _moved(w.list_id, w.other_list_id),
    ),
    ("watchlist_item", "target_price"): (
        lambda w: Decimal("45"),
        lambda w: _moved("50.00", "45.00"),
    ),
    ("watchlist_item", "entry_zones"): (
        lambda w: LOWER_ZONES,
        lambda w: _moved(ZONES, LOWER_ZONES),
    ),
    ("watchlist_item", "catalyst_tags"): (
        lambda w: ["uranium", "gas"],
        lambda w: _moved(["uranium"], ["uranium", "gas"]),
    ),
    ("watchlist_item", "track_calendar"): (
        lambda w: False,
        lambda w: _moved(True, False),
    ),
    ("watchlist_item", "notes"): (lambda w: "other note", lambda w: CHANGED),
    ("watchlist_item", "thesis"): (lambda w: "other thesis", lambda w: CHANGED),
    ("alert", "name"): (
        lambda w: "Renamed alert",
        lambda w: _moved("Test Alert", "Renamed alert"),
    ),
    ("alert", "equity_id"): (
        lambda w: w.other_equity_id,
        lambda w: _moved(w.equity_id, w.other_equity_id),
    ),
    ("alert", "ratio_id"): (
        lambda w: w.ratio_id,
        lambda w: _moved(None, w.ratio_id),
    ),
    ("alert", "watchlist_item_id"): (
        lambda w: w.item_id,
        lambda w: _moved(None, w.item_id),
    ),
    ("alert", "condition_type"): (
        lambda w: "below",
        lambda w: _moved("above", "below"),
    ),
    ("alert", "threshold_value"): (
        lambda w: Decimal("90.5"),
        lambda w: _moved("100.000000", "90.500000"),
    ),
    ("alert", "comparison_period"): (lambda w: "1d", lambda w: _moved(None, "1d")),
    ("alert", "is_active"): (lambda w: False, lambda w: _moved(True, False)),
    ("alert", "cooldown_minutes"): (lambda w: 30, lambda w: _moved(60, 30)),
    ("alert", "confirm_checks"): (lambda w: 3, lambda w: _moved(None, 3)),
    ("alert", "notes"): (lambda w: "a note", lambda w: CHANGED),
    ("trigger", "name"): (
        lambda w: "Renamed entry",
        lambda w: _moved("Entry", "Renamed entry"),
    ),
    ("trigger", "rule"): (lambda w: "if y", lambda w: _moved("if x", "if y")),
    ("trigger", "action"): (lambda w: "sell", lambda w: _moved("buy", "sell")),
    ("trigger", "tier"): (lambda w: "red", lambda w: _moved(None, "red")),
    ("trigger", "status"): (
        lambda w: "retired",
        lambda w: _moved("active", "retired"),
    ),
    ("trigger", "execution_note"): (lambda w: "done", lambda w: CHANGED),
}


@pytest_asyncio.fixture
async def world(db: AsyncSession) -> SimpleNamespace:
    """One object of each kind, and the ids of what they can be moved to."""
    user = await create_test_user(db)
    equity = await create_test_equity(db, symbol="CHGA")
    other_equity = await create_test_equity(db, symbol="CHGB")
    watchlist = await create_test_watchlist(db, name="Levels", user_id=user.id)
    other_list = await create_test_watchlist(db, name="Other", user_id=user.id)
    ratio = Ratio(name="A to B", numerator_symbol="CHGA", denominator_symbol="CHGB")
    db.add(ratio)
    item = await create_test_watchlist_item(
        db,
        watchlist,
        equity,
        notes="note",
        thesis="thesis",
        target_price=Decimal("50"),
        entry_zones=ZONES,
        catalyst_tags=["uranium"],
    )
    alert = await create_test_alert(db, equity, user_id=user.id)
    trigger = Trigger(name="Entry", rule="if x", action="buy", user_id=user.id)
    db.add(trigger)
    await db.flush()
    return SimpleNamespace(
        user_id=user.id,
        equity=equity,
        equity_id=equity.id,
        other_equity_id=other_equity.id,
        list_id=watchlist.id,
        other_list_id=other_list.id,
        ratio_id=ratio.id,
        item_id=item.id,
        alert_id=alert.id,
        trigger_id=trigger.id,
        ids={"watchlist_item": item.id, "alert": alert.id, "trigger": trigger.id},
    )


async def _records(db: AsyncSession, object_type: str, object_id: int) -> list:
    """Every record of one object, oldest first."""
    result = await db.execute(
        text(
            "SELECT * FROM setting_changes WHERE object_type = :type "
            "AND object_id = :id ORDER BY id"
        ),
        {"type": object_type, "id": object_id},
    )
    return list(result.all())


async def _write(db: AsyncSession, object_type: str, object_id: int, **values) -> None:
    table = MODELS[object_type].__table__
    await db.execute(update(table).where(table.c.id == object_id).values(values))


async def _write_json(db: AsyncSession, item_id: int, column: str, value) -> None:
    """Store raw JSON text (or SQL NULL) in a JSON column of an item."""
    assert column in ("entry_zones", "catalyst_tags")
    await db.execute(
        text(
            f"UPDATE watchlist_items SET {column} = CAST(:value AS jsonb) "
            "WHERE id = :id"
        ),
        {"value": value, "id": item_id},
    )


async def _revision(db: AsyncSession, object_type: str, object_id: int):
    return await db.scalar(
        text(f"SELECT revision FROM {TABLES[object_type]} WHERE id = :id"),
        {"id": object_id},
    )


# --- every covered setting -------------------------------------------------


def test_every_covered_setting_has_a_case():
    covered = {
        (object_type, column)
        for object_type in MODELS
        for column in COVERED_FIELDS[object_type]
    }
    assert set(CASES) == covered


@pytest.mark.parametrize(
    ("object_type", "column"), list(CASES), ids=lambda value: str(value)
)
async def test_one_change_gives_one_record(
    db: AsyncSession, world, object_type: str, column: str
):
    new_value, expected = CASES[(object_type, column)]
    object_id = world.ids[object_type]
    has_revision = object_type != "trigger"
    before = await _records(db, object_type, object_id)
    old_revision = await _revision(db, object_type, object_id) if has_revision else None
    await set_actor(db, ACTOR_WEB)

    await _write(db, object_type, object_id, **{column: new_value(world)})

    records = await _records(db, object_type, object_id)
    assert [r.action for r in before] == ["created"]
    assert len(records) == 2
    record = records[-1]
    assert record.action == "changed"
    assert record.changes == {column: expected(world)}
    assert (record.actor_kind, record.actor_name) == ("web", None)
    assert record.user_id == world.user_id
    assert record.changed_at is not None
    if has_revision:
        new_revision = await _revision(db, object_type, object_id)
        assert new_revision != old_revision
        assert record.revision_before == old_revision
        assert record.revision_after == new_revision
    else:
        assert (record.revision_before, record.revision_after) == (None, None)


async def test_label_and_symbol_are_those_after_the_change(db: AsyncSession, world):
    await _write(
        db,
        "watchlist_item",
        world.item_id,
        watchlist_id=world.other_list_id,
        equity_id=world.other_equity_id,
    )
    created, changed = await _records(db, "watchlist_item", world.item_id)
    assert (created.label, created.symbol) == ("Levels", "CHGA")
    assert (changed.label, changed.symbol) == ("Other", "CHGB")

    (alert,) = await _records(db, "alert", world.alert_id)
    assert (alert.label, alert.symbol) == ("Test Alert", "CHGA")
    (trigger,) = await _records(db, "trigger", world.trigger_id)
    assert (trigger.label, trigger.symbol) == ("Entry", None)


async def test_created_record_holds_what_was_set(db: AsyncSession, world):
    (created,) = await _records(db, "watchlist_item", world.item_id)
    assert created.changes == {
        "equity_id": _moved(None, world.equity_id),
        "watchlist_id": _moved(None, world.list_id),
        "target_price": _moved(None, "50.00"),
        "entry_zones": _moved(None, ZONES),
        "catalyst_tags": _moved(None, ["uranium"]),
        "track_calendar": _moved(None, True),
        "notes": CHANGED,
        "thesis": CHANGED,
    }
    assert created.revision_before is None
    assert created.revision_after == await _revision(
        db, "watchlist_item", world.item_id
    )


# --- the three places that name the covered columns ------------------------


@pytest.mark.parametrize("object_type", list(TABLES))
async def test_every_column_is_covered_or_left_out(db: AsyncSession, object_type: str):
    """A new column on one of the four tables must be placed on one side."""
    result = await db.scalars(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = :name"
        ),
        {"name": TABLES[object_type]},
    )
    covered = set(COVERED_FIELDS[object_type])
    left_out = set(LEFT_OUT_COLUMNS[object_type])
    assert not covered & left_out
    assert set(result.all()) == covered | left_out


@pytest.mark.parametrize(
    ("object_type", "count"),
    [("watchlist_item", 2), ("alert", 2), ("trigger", 1), ("trigger_alert", 1)],
)
async def test_when_clauses_name_exactly_the_covered_columns(
    db: AsyncSession, object_type: str, count: int
):
    """Read from the database, so it holds for the clause that really runs."""
    definitions = (
        await db.scalars(
            text(
                "SELECT pg_get_triggerdef(t.oid) FROM pg_trigger t "
                "WHERE t.tgrelid = CAST(:name AS regclass) AND NOT t.tgisinternal "
                "AND pg_get_triggerdef(t.oid) LIKE '% UPDATE ON %'"
            ),
            {"name": TABLES[object_type]},
        )
    ).all()
    assert len(definitions) == count
    for definition in definitions:
        pairs = re.findall(
            r"old\.(\w+)\)?(?:::\w+)? IS DISTINCT FROM \(?new\.(\w+)", definition
        )
        assert all(old == new for old, new in pairs), definition
        assert {old for old, _ in pairs} == set(COVERED_FIELDS[object_type]), definition


@pytest.mark.parametrize("object_type", list(MODELS))
async def test_the_comparison_knows_exactly_the_covered_columns(
    db: AsyncSession, object_type: str
):
    seen = set()
    for column in {*COVERED_FIELDS[object_type], *LEFT_OUT_COLUMNS[object_type]}:
        diff = await db.scalar(
            text(
                "SELECT setting_change_diff(:type, "
                "jsonb_build_object(CAST(:column AS text), 1), "
                "jsonb_build_object(CAST(:column AS text), 2))"
            ),
            {"type": object_type, "column": column},
        )
        if diff:
            seen.add(column)
    assert seen == set(COVERED_FIELDS[object_type])


# --- what leaves no record -------------------------------------------------


async def test_a_price_check_leaves_no_record(db: AsyncSession, world):
    state = {
        "last_triggered_at": NOW,
        "last_checked_value": Decimal("99.5"),
        "last_checked_at": NOW,
        "was_above_threshold": True,
        "zone_state": {"Add": {"armed": True}},
        "consecutive_met_count": 2,
        "updated_at": NOW,
    }
    # Everything on the list of an alert but its identity.
    assert set(state) == LEFT_OUT_COLUMNS["alert"] - {
        "id",
        "user_id",
        "created_at",
        "revision",
    }
    revision = await _revision(db, "alert", world.alert_id)

    await _write(db, "alert", world.alert_id, **state)

    assert await _revision(db, "alert", world.alert_id) == revision
    assert len(await _records(db, "alert", world.alert_id)) == 1


async def test_display_order_and_execution_time_leave_no_record(
    db: AsyncSession, world
):
    await _write(db, "trigger", world.trigger_id, display_order=9, executed_at=NOW)
    assert len(await _records(db, "trigger", world.trigger_id)) == 1


async def test_the_same_form_saved_again_leaves_no_record(
    db: AsyncSession, world, monkeypatch
):
    service = WatchlistService(db, world.user_id)
    monkeypatch.setattr(
        service.equity_service, "get_quote", AsyncMock(return_value=None)
    )

    def form(low: str, high: str) -> WatchlistItemUpdate:
        return WatchlistItemUpdate(
            notes="note",
            thesis="thesis",
            target_price=Decimal(low),
            track_calendar=True,
            entry_zones=[EntryZone(tier="Half", low=Decimal(low), high=Decimal(high))],
            catalyst_tags=["gas"],
        )

    await service.update_item(world.list_id, world.item_id, form("50", "52"))
    saved = await _records(db, "watchlist_item", world.item_id)
    revision = await _revision(db, "watchlist_item", world.item_id)

    await service.update_item(world.list_id, world.item_id, form("50.0", "52.00"))

    assert await _records(db, "watchlist_item", world.item_id) == saved
    assert await _revision(db, "watchlist_item", world.item_id) == revision


@pytest.mark.parametrize(
    ("column", "first", "second"),
    [
        (
            "entry_zones",
            '[{"tier": "A", "low": "50", "high": "52"}]',
            '[{"tier": "A", "low": "50.0", "high": "52.00"}]',
        ),
        (
            "entry_zones",
            '[{"tier": "A", "low": "50", "high": null}]',
            '[{"tier": "A", "low": 50.0, "high": null}]',
        ),
        (
            "entry_zones",
            '[{"tier": "A", "high": "46"}]',
            '[{"tier": "A", "low": null, "high": "46"}]',
        ),
        (
            "entry_zones",
            '[{"tier": "A", "low": "1E+2"}]',
            '[{"tier": "A", "low": "100"}]',
        ),
        ("entry_zones", None, "null"),
        ("entry_zones", None, "[]"),
        ("entry_zones", "null", "[]"),
        ("catalyst_tags", None, "null"),
        ("catalyst_tags", None, "[]"),
        ("catalyst_tags", "null", "[]"),
    ],
)
async def test_two_spellings_of_the_same_value_leave_no_record(
    db: AsyncSession, world, column: str, first: str | None, second: str | None
):
    await _write_json(db, world.item_id, column, first)
    saved = await _records(db, "watchlist_item", world.item_id)
    revision = await _revision(db, "watchlist_item", world.item_id)

    await _write_json(db, world.item_id, column, second)
    assert await _records(db, "watchlist_item", world.item_id) == saved
    assert await _revision(db, "watchlist_item", world.item_id) == revision

    await _write_json(db, world.item_id, column, first)
    assert await _records(db, "watchlist_item", world.item_id) == saved


async def test_a_moved_bound_is_stored_in_the_plain_form(db: AsyncSession, world):
    await _write_json(
        db, world.item_id, "entry_zones", '[{"tier": "Add", "low": 9.50}]'
    )
    record = (await _records(db, "watchlist_item", world.item_id))[-1]
    assert record.changes == {
        "entry_zones": _moved(ZONES, [{"tier": "Add", "low": "9.5", "high": None}])
    }


async def test_zones_are_recorded_in_the_stored_order(db: AsyncSession, world):
    """The order here is neither that of the tier names nor its reverse."""
    zones = [
        {"tier": "Half", "low": "20", "high": "22"},
        {"tier": "Add", "low": "10", "high": "12"},
        {"tier": "Starter", "low": "30", "high": "32"},
    ]
    await _write_json(db, world.item_id, "entry_zones", json.dumps(zones))
    record = (await _records(db, "watchlist_item", world.item_id))[-1]
    assert record.changes == {"entry_zones": _moved(ZONES, zones)}


@pytest.mark.parametrize("cleared", ["[]", "null", None])
async def test_cleared_zones_give_a_record(
    db: AsyncSession, world, cleared: str | None
):
    revision = await _revision(db, "watchlist_item", world.item_id)

    await _write_json(db, world.item_id, "entry_zones", cleared)

    created, *changed = await _records(db, "watchlist_item", world.item_id)
    assert [r.changes for r in changed] == [{"entry_zones": _moved(ZONES, None)}]
    assert await _revision(db, "watchlist_item", world.item_id) != revision


# --- stored data of an unexpected shape ------------------------------------


@pytest.mark.parametrize(
    "broken",
    [
        [{"tier": "Add", "low": "cheap", "high": "12"}],
        [{"tier": "Add", "low": "1e999999", "high": "12"}],
        [{"tier": "Add", "low": {"at": 1}, "high": [2]}],
        [{"low": "1.0"}],
        ["starter", "full"],
        [1, None],
        {"tier": "Add", "low": "1.0"},
        "cheap",
        5,
        False,
    ],
    ids=lambda value: json.dumps(value),
)
async def test_unexpected_zones_never_stop_a_write(db: AsyncSession, world, broken):
    await _write_json(db, world.item_id, "entry_zones", json.dumps(broken))
    await _write(db, "watchlist_item", world.item_id, target_price=Decimal("45"))
    await _write_json(db, world.item_id, "entry_zones", json.dumps(LOWER_ZONES))

    _, into, beside, out_of = await _records(db, "watchlist_item", world.item_id)
    assert into.changes == {"entry_zones": _moved(ZONES, broken)}
    assert beside.changes == {"target_price": _moved("50.00", "45.00")}
    assert out_of.changes == {"entry_zones": _moved(broken, LOWER_ZONES)}


async def test_tags_as_json_null_do_not_stop_a_write(db: AsyncSession, world):
    await _write_json(db, world.item_id, "catalyst_tags", "null")
    await _write(db, "watchlist_item", world.item_id, target_price=Decimal("45"))
    await _write_json(db, world.item_id, "catalyst_tags", '["gas"]')

    _, into, beside, out_of = await _records(db, "watchlist_item", world.item_id)
    assert into.changes == {"catalyst_tags": _moved(["uranium"], None)}
    assert beside.changes == {"target_price": _moved("50.00", "45.00")}
    assert out_of.changes == {"catalyst_tags": _moved(None, ["gas"])}


# --- who made the change ---------------------------------------------------


async def test_direct_sql_is_recorded_as_unknown(db: AsyncSession, world):
    await db.execute(
        text("UPDATE alerts SET threshold_value = 7 WHERE id = :id"),
        {"id": world.alert_id},
    )
    record = (await _records(db, "alert", world.alert_id))[-1]
    assert record.changes == {"threshold_value": _moved("100.000000", "7.000000")}
    assert (record.actor_kind, record.actor_name) == ("unknown", None)


@pytest.mark.parametrize(
    ("said", "kind", "name"),
    [
        ("web", "web", None),
        ("token:advisor", "token", "advisor"),
        ("token:a:b", "token", "a:b"),
        ("token:" + "n" * 300, "token", "n" * 100),
        ("", "unknown", None),
        ("Web", "unknown", None),
        ("web ", "unknown", None),
        ("web:me", "unknown", None),
        ("token", "unknown", None),
        ("token:", "unknown", None),
        ("Token:advisor", "unknown", None),
        (" token:advisor", "unknown", None),
        ("script", "unknown", None),
    ],
)
async def test_only_the_two_known_forms_name_a_writer(
    db: AsyncSession, world, said: str, kind: str, name: str | None
):
    await db.execute(
        text("SELECT set_config('app.actor', :said, true)"), {"said": said}
    )
    await _write(db, "alert", world.alert_id, cooldown_minutes=5)
    record = (await _records(db, "alert", world.alert_id))[-1]
    assert (record.actor_kind, record.actor_name) == (kind, name)


# --- long notes ------------------------------------------------------------


async def test_the_text_of_a_note_is_nowhere_in_the_table(db: AsyncSession, world):
    old, new = f"old-{uuid.uuid4().hex}", f"new-{uuid.uuid4().hex}"
    note_columns = {
        (object_type, column)
        for object_type in MODELS
        for column, kind in COVERED_FIELDS[object_type].items()
        if kind == "note"
    }
    assert note_columns == {
        ("watchlist_item", "notes"),
        ("watchlist_item", "thesis"),
        ("alert", "notes"),
        ("trigger", "execution_note"),
    }
    for value in (old, new):
        for object_type, column in sorted(note_columns):
            await _write(db, object_type, world.ids[object_type], **{column: value})
    for object_type in MODELS:
        await db.execute(
            text(f"DELETE FROM {TABLES[object_type]} WHERE id = :id"),
            {"id": world.ids[object_type]},
        )
        records = await _records(db, object_type, world.ids[object_type])
        assert records[-1].action == "deleted"
        assert CHANGED in records[-1].changes.values()

    found = await db.scalar(
        text(
            "SELECT count(*) FROM setting_changes c "
            "WHERE strpos(CAST(to_jsonb(c) AS text), :old) > 0 "
            "OR strpos(CAST(to_jsonb(c) AS text), :new) > 0"
        ),
        {"old": old, "new": new},
    )
    assert found == 0


# --- deletions -------------------------------------------------------------


@pytest_asyncio.fixture
async def ladder(db: AsyncSession, world) -> SimpleNamespace:
    """Two items on one list, a zone alert on each, one entry linked to both."""
    second_equity = await create_test_equity(db, symbol="CHGC")
    second_item_id = await db.scalar(
        text(
            "INSERT INTO watchlist_items (watchlist_id, equity_id, track_calendar) "
            "VALUES (:list, :equity, true) RETURNING id"
        ),
        {"list": world.list_id, "equity": second_equity.id},
    )
    alerts = [
        await create_test_alert(
            db,
            equity,
            name=f"Zone {equity.symbol}",
            condition_type="entry_zone",
            threshold_value=0,
            watchlist_item_id=item_id,
            user_id=world.user_id,
        )
        for equity, item_id in (
            (world.equity, world.item_id),
            (second_equity, second_item_id),
        )
    ]
    alert_ids = sorted(a.id for a in alerts)
    entry = await TriggerService(db, world.user_id).create_trigger(
        TriggerCreate(name="Ladder", rule="r", action="a", alert_ids=alert_ids)
    )
    return SimpleNamespace(
        items={world.item_id: "CHGA", second_item_id: "CHGC"},
        alerts={a.id: a.name.removeprefix("Zone ") for a in alerts},
        alert_ids=alert_ids,
        entry_id=entry.id,
    )


async def _assert_one_deletion_each(db, world, ladder, *, list_name: str) -> None:
    for item_id, symbol in ladder.items.items():
        deleted = [
            r
            for r in await _records(db, "watchlist_item", item_id)
            if r.action == "deleted"
        ]
        assert len(deleted) == 1
        assert deleted[0].user_id == world.user_id
        assert (deleted[0].label, deleted[0].symbol) == (list_name, symbol)
        assert deleted[0].revision_before is not None
        assert deleted[0].revision_after is None
    for alert_id, symbol in ladder.alerts.items():
        deleted = [
            r for r in await _records(db, "alert", alert_id) if r.action == "deleted"
        ]
        assert len(deleted) == 1
        assert deleted[0].user_id == world.user_id
        assert (deleted[0].label, deleted[0].symbol) == (f"Zone {symbol}", symbol)


async def test_a_renamed_list_deleted_through_the_service(
    db: AsyncSession, world, ladder
):
    await db.execute(
        text("UPDATE watchlists SET name = 'Levels 2027' WHERE id = :id"),
        {"id": world.list_id},
    )
    db.expunge_all()

    assert await WatchlistService(db, world.user_id).delete_watchlist(world.list_id)

    await _assert_one_deletion_each(db, world, ladder, list_name="Levels 2027")
    # The entry is still there and has lost both alerts.
    links = [r.changes for r in await _records(db, "trigger", ladder.entry_id)][-2:]
    assert sorted(c["linked_alert"]["old"] for c in links) == ladder.alert_ids
    assert all(c["linked_alert"]["new"] is None for c in links)


async def test_a_renamed_list_deleted_by_direct_sql(db: AsyncSession, world, ladder):
    """The list is gone when its items go, so the last recorded name is used."""
    for statement in (
        "UPDATE watchlists SET name = 'Levels 2027' WHERE id = :id",
        "DELETE FROM watchlists WHERE id = :id",
    ):
        await db.execute(text(statement), {"id": world.list_id})

    await _assert_one_deletion_each(db, world, ladder, list_name="Levels")


async def test_a_deleted_stock_leaves_its_symbol_in_the_record(db: AsyncSession, world):
    await db.execute(
        text("DELETE FROM equities WHERE id = :id"), {"id": world.equity_id}
    )
    for object_type in ("watchlist_item", "alert"):
        record = (await _records(db, object_type, world.ids[object_type]))[-1]
        assert (record.action, record.symbol) == ("deleted", "CHGA")


# --- linked alerts ---------------------------------------------------------


@pytest_asyncio.fixture
async def linked(db: AsyncSession, world) -> SimpleNamespace:
    """An entry with the first two of three alerts, linked in reverse order."""
    alerts = [
        await create_test_alert(
            db, world.equity, name=f"Secret name {n}", user_id=world.user_id
        )
        for n in range(3)
    ]
    ids = sorted(a.id for a in alerts)
    service = TriggerService(db, world.user_id)
    entry = await service.create_trigger(
        TriggerCreate(name="Linked", rule="r", action="a", alert_ids=[ids[1], ids[0]])
    )
    return SimpleNamespace(service=service, ids=ids, entry_id=entry.id)


async def _link_ids(db: AsyncSession, entry_id: int) -> list[int]:
    rows = await db.scalars(
        text("SELECT alert_id FROM trigger_alerts WHERE trigger_id = :id ORDER BY 1"),
        {"id": entry_id},
    )
    return list(rows.all())


async def test_links_are_added_in_ascending_order(db: AsyncSession, linked):
    created, *links = await _records(db, "trigger", linked.entry_id)
    assert created.action == "created"
    assert [r.action for r in links] == ["changed", "changed"]
    assert [r.changes for r in links] == [
        {"linked_alert": _moved(None, alert_id)} for alert_id in linked.ids[:2]
    ]


async def test_the_same_links_saved_again_leave_no_record(db: AsyncSession, linked):
    saved = await _records(db, "trigger", linked.entry_id)
    first, second, _ = linked.ids
    await linked.service.update_trigger(
        linked.entry_id, TriggerUpdate(alert_ids=[second, first, second])
    )
    assert await _records(db, "trigger", linked.entry_id) == saved
    assert await _link_ids(db, linked.entry_id) == [first, second]


async def test_one_link_added_and_one_removed_give_two_records(
    db: AsyncSession, linked
):
    saved = await _records(db, "trigger", linked.entry_id)
    first, second, third = linked.ids
    await linked.service.update_trigger(
        linked.entry_id, TriggerUpdate(alert_ids=[third, second])
    )
    new = (await _records(db, "trigger", linked.entry_id))[len(saved) :]
    assert [r.changes for r in new] == [
        {"linked_alert": _moved(first, None)},
        {"linked_alert": _moved(None, third)},
    ]
    assert await _link_ids(db, linked.entry_id) == [second, third]


async def test_a_link_removed_from_one_entry_stays_on_the_other(
    db: AsyncSession, linked
):
    first, second, _ = linked.ids
    other = await linked.service.create_trigger(
        TriggerCreate(name="Other", rule="r", action="a", alert_ids=[first])
    )
    saved = await _records(db, "trigger", linked.entry_id)
    saved_other = await _records(db, "trigger", other.id)

    await linked.service.update_trigger(
        linked.entry_id, TriggerUpdate(alert_ids=[second])
    )

    assert await _link_ids(db, linked.entry_id) == [second]
    assert await _link_ids(db, other.id) == [first]
    new = (await _records(db, "trigger", linked.entry_id))[len(saved) :]
    assert [r.changes for r in new] == [{"linked_alert": _moved(first, None)}]
    assert await _records(db, "trigger", other.id) == saved_other


async def test_an_empty_list_removes_every_link(db: AsyncSession, linked):
    await linked.service.update_trigger(linked.entry_id, TriggerUpdate(alert_ids=[]))
    assert await _link_ids(db, linked.entry_id) == []


async def test_a_link_moved_by_direct_sql_gives_a_removal_and_an_addition(
    db: AsyncSession, linked
):
    first, _, third = linked.ids
    saved = await _records(db, "trigger", linked.entry_id)
    await db.execute(
        update(TriggerAlertLink.__table__)
        .where(
            TriggerAlertLink.__table__.c.trigger_id == linked.entry_id,
            TriggerAlertLink.__table__.c.alert_id == first,
        )
        .values(alert_id=third)
    )
    new = (await _records(db, "trigger", linked.entry_id))[len(saved) :]
    assert [r.changes for r in new] == [
        {"linked_alert": _moved(first, None)},
        {"linked_alert": _moved(None, third)},
    ]


async def test_an_entry_deleted_through_the_service_gives_one_record(
    db: AsyncSession, linked
):
    saved = await _records(db, "trigger", linked.entry_id)

    assert await linked.service.delete_trigger(linked.entry_id)

    new = (await _records(db, "trigger", linked.entry_id))[len(saved) :]
    assert [r.action for r in new] == ["deleted"]
    assert new[0].changes["linked_alerts"] == _moved(linked.ids[:2], None)
    assert new[0].label == "Linked"
    assert await _link_ids(db, linked.entry_id) == []
    assert await linked.service.get_trigger(linked.entry_id) is None


async def test_a_linked_alert_is_recorded_by_id_only(db: AsyncSession, linked):
    """An old entry without an owner can hold another user's alert."""
    await db.execute(
        text("UPDATE triggers SET user_id = NULL WHERE id = :id"),
        {"id": linked.entry_id},
    )
    await linked.service.update_trigger(
        linked.entry_id, TriggerUpdate(alert_ids=[linked.ids[2]])
    )
    await linked.service.delete_trigger(linked.entry_id)

    records = await _records(db, "trigger", linked.entry_id)
    assert records[-1].user_id is None
    assert not any(
        "Secret name" in json.dumps([r.label, r.symbol, r.changes]) for r in records
    )
