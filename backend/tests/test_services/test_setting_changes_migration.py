"""Migration 20261222_001 builds the same record as the models do, and starts it
with one baseline row per object.

The suite builds its schema with ``create_all``. The migration's own
``downgrade()`` takes that schema to the revision before it, with rows in the
tables, and its ``upgrade()`` is compared with what ``create_all`` had built.
Everything runs in the test's outer transaction and is rolled back.
"""

import importlib.util
from decimal import Decimal
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.trigger import Trigger, TriggerAlertLink
from tests.factories import (
    create_test_alert,
    create_test_equity,
    create_test_user,
    create_test_watchlist,
    create_test_watchlist_item,
)

# backend/tests/test_services/<this file> -> backend/
_BACKEND_ROOT = Path(__file__).resolve().parents[2]
MIGRATION_PATH = (
    _BACKEND_ROOT / "alembic" / "versions" / "20261222_001_add_setting_changes.py"
)
OBJECT_TABLES = {
    "watchlist_item": "watchlist_items",
    "alert": "alerts",
    "trigger": "triggers",
}
SNAPSHOT = {
    "columns": """
        SELECT table_name, column_name, data_type, character_maximum_length,
               is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name IN ('setting_changes', 'watchlist_items', 'alerts',
                             'triggers', 'trigger_alerts')
        ORDER BY 1, 2
    """,
    "indexes": """
        SELECT indexname, indexdef FROM pg_indexes
        WHERE schemaname = current_schema() AND tablename = 'setting_changes'
        ORDER BY 1
    """,
    "functions": """
        SELECT proname, pg_get_functiondef(oid) FROM pg_proc
        WHERE proname IN ('setting_change_diff', 'record_setting_change')
        ORDER BY 1
    """,
    "triggers": """
        SELECT tgname, tgenabled, pg_get_triggerdef(oid) FROM pg_trigger
        WHERE NOT tgisinternal
          AND tgrelid IN ('watchlist_items'::regclass, 'alerts'::regclass,
                          'triggers'::regclass, 'trigger_alerts'::regclass)
        ORDER BY 1
    """,
}


def _load_migration():
    spec = importlib.util.spec_from_file_location("_mig_20261222_001", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None, f"cannot load {MIGRATION_PATH}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_migration(sync_session, direction: str) -> None:
    migration = _load_migration()
    connection = sync_session.connection()
    with Operations.context(MigrationContext.configure(connection)):
        getattr(migration, direction)()


async def _snapshot(db: AsyncSession) -> dict[str, list[tuple]]:
    return {
        name: [tuple(row) for row in (await db.execute(text(sql))).all()]
        for name, sql in SNAPSHOT.items()
    }


async def _seed(db: AsyncSession) -> dict[str, int]:
    user = await create_test_user(db)
    equity = await create_test_equity(db, symbol="MIGA")
    other = await create_test_equity(db, symbol="MIGB")
    watchlist = await create_test_watchlist(db, name="Baseline", user_id=user.id)
    unowned = await create_test_watchlist(db, name="Old list")
    item = await create_test_watchlist_item(
        db,
        watchlist,
        equity,
        notes="secret note",
        thesis="secret thesis",
        target_price=Decimal("50"),
        entry_zones=[{"tier": "Add", "low": "10.0", "high": None}],
    )
    old_item = await create_test_watchlist_item(db, unowned, other)
    alert = await create_test_alert(db, equity, user_id=user.id)
    second = await create_test_alert(db, equity, name="Second", user_id=user.id)
    trigger = Trigger(name="Entry", rule="r", action="a", user_id=user.id)
    db.add(trigger)
    await db.flush()
    for alert_id in (second.id, alert.id):
        db.add(TriggerAlertLink(trigger_id=trigger.id, alert_id=alert_id))
    await db.flush()
    return {
        "user_id": user.id,
        "list_id": watchlist.id,
        "equity_id": equity.id,
        "other_equity_id": other.id,
        "item": item.id,
        "old_item": old_item.id,
        "alert": alert.id,
        "second_alert": second.id,
        "trigger": trigger.id,
    }


async def _record(db: AsyncSession, object_type: str, object_id: int):
    """The only record of an object; fails when there is not exactly one."""
    return (
        await db.execute(
            text(
                "SELECT * FROM setting_changes "
                "WHERE object_type = :type AND object_id = :id"
            ),
            {"type": object_type, "id": object_id},
        )
    ).one()


async def _assert_baseline_matches_the_objects(db: AsyncSession) -> None:
    for object_type, table in OBJECT_TABLES.items():
        objects = await db.scalars(text(f"SELECT id FROM {table} ORDER BY id"))
        baseline = await db.scalars(
            text(
                "SELECT object_id FROM setting_changes "
                "WHERE object_type = :type AND action = 'baseline' ORDER BY object_id"
            ),
            {"type": object_type},
        )
        assert baseline.all() == objects.all()
    assert (
        await db.scalar(
            text("SELECT count(*) FROM setting_changes WHERE action <> 'baseline'")
        )
        == 0
    )


def test_migration_follows_the_current_head():
    migration = _load_migration()
    assert migration.revision == "20261222_001"
    assert migration.down_revision == "20261221_001"


async def test_migration_and_models_build_the_same_schema(db: AsyncSession):
    await _seed(db)
    from_models = await _snapshot(db)
    assert len(from_models["functions"]) == 2
    assert len(from_models["triggers"]) == 14

    await db.run_sync(_run_migration, "downgrade")
    before = await _snapshot(db)
    assert before["functions"] == before["triggers"] == before["indexes"] == []
    assert not [
        row for row in before["columns"] if row[0] == "setting_changes" or row[1] == "revision"
    ]

    await db.run_sync(_run_migration, "upgrade")
    assert await _snapshot(db) == from_models


async def test_upgrade_locks_first_and_records_the_baseline_before_the_triggers(
    db: AsyncSession,
):
    """A change between the baseline and the triggers would be missed."""
    await db.run_sync(_run_migration, "downgrade")
    connection = (await db.connection()).sync_connection
    statements: list[str] = []

    def note(conn, cursor, statement, parameters, context, executemany):
        if "SAVEPOINT" not in statement:
            statements.append(" ".join(statement.split()))

    event.listen(connection, "before_cursor_execute", note)
    try:
        await db.run_sync(_run_migration, "upgrade")
    finally:
        event.remove(connection, "before_cursor_execute", note)

    assert statements[0] == (
        "LOCK TABLE watchlist_items, alerts, triggers, trigger_alerts "
        "IN ACCESS EXCLUSIVE MODE"
    )
    baseline = [
        n for n, sql in enumerate(statements)
        if sql.startswith("INSERT INTO setting_changes")
    ]
    triggers = [
        n for n, sql in enumerate(statements) if sql.startswith("CREATE TRIGGER")
    ]
    assert (len(baseline), len(triggers)) == (3, 14)
    assert max(baseline) < min(triggers)


async def test_baseline_up_down_and_up_again(db: AsyncSession):
    ids = await _seed(db)
    await db.run_sync(_run_migration, "downgrade")
    await db.run_sync(_run_migration, "upgrade")
    await _assert_baseline_matches_the_objects(db)

    item = await _record(db, "watchlist_item", ids["item"])
    assert item.changes == {
        "equity_id": {"old": None, "new": ids["equity_id"]},
        "watchlist_id": {"old": None, "new": ids["list_id"]},
        "target_price": {"old": None, "new": "50.00"},
        "entry_zones": {
            "old": None,
            "new": [{"tier": "Add", "low": "10", "high": None}],
        },
        "track_calendar": {"old": None, "new": True},
    }
    assert (item.user_id, item.label, item.symbol) == (
        ids["user_id"],
        "Baseline",
        "MIGA",
    )
    assert (item.actor_kind, item.actor_name) == ("unknown", None)
    assert item.revision_before is None
    assert item.revision_after == await db.scalar(
        text("SELECT revision FROM watchlist_items WHERE id = :id"), {"id": ids["item"]}
    )

    old_item = await _record(db, "watchlist_item", ids["old_item"])
    assert (old_item.user_id, old_item.label) == (None, "Old list")
    alert = await _record(db, "alert", ids["alert"])
    assert (alert.user_id, alert.label, alert.symbol) == (
        ids["user_id"],
        "Test Alert",
        "MIGA",
    )
    trigger = await _record(db, "trigger", ids["trigger"])
    assert trigger.changes["linked_alerts"] == {
        "old": None,
        "new": sorted([ids["alert"], ids["second_alert"]]),
    }

    # Changes are recorded from here on, and go with the table.
    await db.execute(
        text("UPDATE watchlist_items SET target_price = 45 WHERE id = :id"),
        {"id": ids["item"]},
    )
    assert (
        await db.scalar(
            text("SELECT count(*) FROM setting_changes WHERE action = 'changed'")
        )
        == 1
    )
    await db.run_sync(_run_migration, "downgrade")
    # Without the triggers a write still works.
    await db.execute(
        text("UPDATE watchlist_items SET target_price = 44 WHERE id = :id"),
        {"id": ids["item"]},
    )
    await db.run_sync(_run_migration, "upgrade")
    await _assert_baseline_matches_the_objects(db)
    item = await _record(db, "watchlist_item", ids["item"])
    assert item.changes["target_price"] == {"old": None, "new": "44.00"}


async def test_every_row_gets_a_revision_of_its_own(db: AsyncSession):
    ids = await _seed(db)
    await db.run_sync(_run_migration, "downgrade")
    await db.run_sync(_run_migration, "upgrade")

    # Written the way the code before this migration writes: no revision.
    await db.execute(
        text(
            "INSERT INTO watchlist_items (watchlist_id, equity_id, track_calendar) "
            "VALUES (:list_id, :equity_id, true)"
        ),
        {"list_id": ids["list_id"], "equity_id": ids["other_equity_id"]},
    )
    await db.execute(
        text(
            "INSERT INTO alerts (user_id, name, condition_type, threshold_value, "
            "is_active, cooldown_minutes) "
            "VALUES (:user_id, 'By old code', 'above', 1, true, 60)"
        ),
        {"user_id": ids["user_id"]},
    )
    for table in ("watchlist_items", "alerts"):
        total, distinct = (
            await db.execute(
                text(f"SELECT count(*), count(DISTINCT revision) FROM {table}")
            )
        ).one()
        assert total == distinct >= 3
