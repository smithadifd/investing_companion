"""watchlist_targets lists only items with a target price or at least one zone.

Absent zones used to be stored as JSON null, which SQL ``IS NOT NULL`` counts
as a value, so items with nothing to act on appeared in the pack. SQL NULL,
JSON null and an empty list all mean "no zones", in the JSON pack and in its
markdown rendering.
"""

from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.context_pack import ContextPackService, render_markdown
from app.services.equity import EquityService
from tests.factories import (
    create_test_equity,
    create_test_watchlist,
    create_test_watchlist_item,
)

TARGETS_HEADING = "## Watchlist targets & entry zones"
ZONES = [{"tier": "Starter", "low": "50", "high": "52"}]
STORED_ZONES = text(
    "SELECT entry_zones IS NULL AS sql_null, jsonb_typeof(entry_zones) AS kind "
    "FROM watchlist_items WHERE id = :id"
)


@pytest.fixture
def no_quote(monkeypatch):
    """Adding an item fetches a quote; keep it off the network."""

    async def _none(self, symbol: str):
        return None

    monkeypatch.setattr(EquityService, "get_quote", _none)


def _items_url(watchlist_id: int) -> str:
    return f"/api/v1/watchlists/{watchlist_id}/items"


async def _setup(db: AsyncSession, user, symbol: str):
    """A watchlist owned by the user, an equity to add, and a control target.

    The control item has a target, so the markdown targets section is always
    rendered and an absent symbol is absent from a section that exists.
    """
    equity = await create_test_equity(db, symbol=symbol)
    control = await create_test_equity(db, symbol=f"{symbol}C")
    wl = await create_test_watchlist(db, name=f"{symbol} Targets", user_id=user.id)
    await create_test_watchlist_item(db, wl, control, target_price=Decimal("10"))
    return wl, equity


def _targets_section(md: str) -> str:
    assert TARGETS_HEADING in md
    section = md.split(TARGETS_HEADING, 1)[1]
    return section.split("\n## ", 1)[0]


async def _listed(db: AsyncSession, user, symbol: str) -> tuple[bool, bool]:
    """Whether the symbol is in watchlist_targets (JSON) and the markdown section."""
    pack = await ContextPackService(db).build(user.id)
    in_json = symbol in [w.symbol for w in pack.watchlist_targets]
    in_md = f"- {symbol} (" in _targets_section(render_markdown(pack))
    return in_json, in_md


async def _stored(db: AsyncSession, item_id: int):
    return (await db.execute(STORED_ZONES, {"id": item_id})).one()


async def test_item_added_through_api_with_no_target_and_no_zones_is_absent(
    authed_client: AsyncClient, db: AsyncSession, test_user, no_quote
):
    wl, equity = await _setup(db, test_user, "WTN1")

    resp = await authed_client.post(_items_url(wl.id), json={"equity_id": equity.id})
    assert resp.status_code == 201, resp.text

    assert await _listed(db, test_user, "WTN1") == (False, False)


async def test_api_add_stores_absent_zones_as_sql_null(
    authed_client: AsyncClient, db: AsyncSession, test_user, no_quote
):
    wl, equity = await _setup(db, test_user, "WTN2")

    resp = await authed_client.post(_items_url(wl.id), json={"equity_id": equity.id})
    assert resp.status_code == 201, resp.text

    stored = await _stored(db, resp.json()["data"]["id"])
    assert stored.sql_null is True, f"absent zones stored as JSON {stored.kind}"


async def test_item_with_zones_stored_as_json_null_is_absent(
    db: AsyncSession, test_user
):
    wl, equity = await _setup(db, test_user, "WTJ1")
    item = await create_test_watchlist_item(db, wl, equity)
    await db.execute(
        text("UPDATE watchlist_items SET entry_zones = 'null'::jsonb WHERE id = :id"),
        {"id": item.id},
    )
    assert (await _stored(db, item.id)).kind == "null"

    assert await _listed(db, test_user, "WTJ1") == (False, False)


async def test_item_with_empty_zones_and_no_target_is_absent(
    db: AsyncSession, test_user
):
    wl, equity = await _setup(db, test_user, "WTE1")
    item = await create_test_watchlist_item(db, wl, equity, entry_zones=[])
    assert (await _stored(db, item.id)).kind == "array"

    assert await _listed(db, test_user, "WTE1") == (False, False)


async def test_item_with_target_and_no_zones_is_present(
    authed_client: AsyncClient, db: AsyncSession, test_user, no_quote
):
    wl, equity = await _setup(db, test_user, "WTT1")

    resp = await authed_client.post(
        _items_url(wl.id), json={"equity_id": equity.id, "target_price": "50"}
    )
    assert resp.status_code == 201, resp.text

    assert await _listed(db, test_user, "WTT1") == (True, True)
    pack = await ContextPackService(db).build(test_user.id)
    target = next(w for w in pack.watchlist_targets if w.symbol == "WTT1")
    assert target.target_price == Decimal("50")
    assert target.entry_zones == []


async def test_item_with_zones_and_no_target_is_present(
    authed_client: AsyncClient, db: AsyncSession, test_user, no_quote
):
    wl, equity = await _setup(db, test_user, "WTZ1")

    resp = await authed_client.post(
        _items_url(wl.id), json={"equity_id": equity.id, "entry_zones": ZONES}
    )
    assert resp.status_code == 201, resp.text

    assert await _listed(db, test_user, "WTZ1") == (True, True)
    pack = await ContextPackService(db).build(test_user.id)
    target = next(w for w in pack.watchlist_targets if w.symbol == "WTZ1")
    assert target.target_price is None
    assert [z.tier for z in target.entry_zones] == ["Starter"]


async def test_clearing_zones_through_api_removes_the_item(
    authed_client: AsyncClient, db: AsyncSession, test_user, no_quote
):
    wl, equity = await _setup(db, test_user, "WTX1")
    item = await create_test_watchlist_item(db, wl, equity, entry_zones=ZONES)
    assert await _listed(db, test_user, "WTX1") == (True, True)

    resp = await authed_client.put(
        f"{_items_url(wl.id)}/{item.id}", json={"entry_zones": None}
    )
    assert resp.status_code == 200, resp.text

    assert (await _stored(db, item.id)).sql_null is True
    assert await _listed(db, test_user, "WTX1") == (False, False)
