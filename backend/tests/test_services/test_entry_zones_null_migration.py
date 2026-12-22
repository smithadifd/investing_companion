"""Migration 20261221_001 turns JSON-null entry zones into SQL NULL.

The suite builds its schema with ``create_all``, so this drives the migration
module's own ``upgrade()``/``downgrade()`` on the test connection, the same way
``test_trade_quantity_constraint`` does.
"""

import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.factories import (
    create_test_equity,
    create_test_watchlist,
    create_test_watchlist_item,
)

# backend/tests/test_services/<this file> -> backend/
_BACKEND_ROOT = Path(__file__).resolve().parents[2]
MIGRATION_PATH = (
    _BACKEND_ROOT
    / "alembic"
    / "versions"
    / "20261221_001_entry_zones_json_null_to_sql_null.py"
)

STORED = text(
    "SELECT entry_zones IS NULL AS sql_null, jsonb_typeof(entry_zones) AS kind, "
    "entry_zones FROM watchlist_items WHERE id = :id"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location("_mig_20261221_001", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None, f"cannot load {MIGRATION_PATH}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_migration(sync_session, direction: str) -> None:
    migration = _load_migration()
    connection = sync_session.connection()
    with Operations.context(MigrationContext.configure(connection)):
        getattr(migration, direction)()


async def _stored(db: AsyncSession, item_id: int):
    return (await db.execute(STORED, {"id": item_id})).one()


def test_migration_follows_the_current_head():
    migration = _load_migration()
    assert migration.revision == "20261221_001"
    assert migration.down_revision == "20260930_001"


async def test_upgrade_turns_json_null_into_sql_null_and_leaves_zones_alone(
    db: AsyncSession,
):
    wl = await create_test_watchlist(db, name="Migration Zones")
    json_null = await create_test_watchlist_item(
        db, wl, await create_test_equity(db, symbol="MZN1")
    )
    with_zones = await create_test_watchlist_item(
        db,
        wl,
        await create_test_equity(db, symbol="MZZ1"),
        entry_zones=[{"tier": "Add", "low": "10", "high": "12"}],
    )
    empty = await create_test_watchlist_item(
        db,
        wl,
        await create_test_equity(db, symbol="MZE1"),
        entry_zones=[],
    )
    await db.execute(
        text("UPDATE watchlist_items SET entry_zones = 'null'::jsonb WHERE id = :id"),
        {"id": json_null.id},
    )
    assert (await _stored(db, json_null.id)).kind == "null"

    await db.run_sync(_run_migration, "upgrade")

    assert (await _stored(db, json_null.id)).sql_null is True
    zones = await _stored(db, with_zones.id)
    assert zones.entry_zones == [{"tier": "Add", "low": "10", "high": "12"}]
    # Only JSON null is backfilled; an empty list is left as it was.
    assert (await _stored(db, empty.id)).entry_zones == []

    # Downgrade is a no-op: the row stays SQL NULL.
    await db.run_sync(_run_migration, "downgrade")
    assert (await _stored(db, json_null.id)).sql_null is True
