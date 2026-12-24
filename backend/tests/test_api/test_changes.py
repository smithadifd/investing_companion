"""GET /api/v1/changes: the caller's records and those without an owner."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.api_token_access import (
    API_TOKEN_ROUTE_DENIED_DETAIL,
    SCOPE_ADVISOR_WRITE,
    SCOPE_APP_READ,
    SCOPE_PACK_READ,
)
from app.db.models.setting_change import SettingChange
from app.services.api_token import ApiTokenService
from app.services.equity import EquityService
from tests.factories import (
    create_test_alert,
    create_test_equity,
    create_test_user,
    create_test_watchlist,
    create_test_watchlist_item,
)

URL = "/api/v1/changes"
START = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _row(user_id, object_id: int, **fields) -> SettingChange:
    values = {
        "object_type": "alert",
        "action": "changed",
        "label": f"row {object_id}",
        "symbol": "ROWS",
        "changes": {"threshold_value": {"old": "1", "new": "2"}},
        "actor_kind": "web",
        **fields,
    }
    return SettingChange(user_id=user_id, object_id=object_id, **values)


async def _get(client: AsyncClient, **params) -> dict:
    response = await client.get(URL, params=params)
    assert response.status_code == 200, response.text
    return response.json()


async def _ids(client: AsyncClient, **params) -> list[int]:
    return [row["object_id"] for row in (await _get(client, **params))["data"]]


async def test_own_and_unowned_records_but_never_another_users(
    authed_client: AsyncClient, db: AsyncSession, test_user
):
    other = await create_test_user(db, email="other-changes@example.com")
    equity = await create_test_equity(db, symbol="OWNR")
    items = {}
    for name, owner in (("mine", test_user.id), ("old", None), ("theirs", other.id)):
        watchlist = await create_test_watchlist(db, name=name, user_id=owner)
        items[name] = (await create_test_watchlist_item(db, watchlist, equity)).id
    await create_test_alert(db, equity, name="their alert", user_id=other.id)

    body = await _get(authed_client, symbol="OWNR")

    assert [row["object_id"] for row in body["data"]] == [items["old"], items["mine"]]
    assert {row["label"] for row in body["data"]} == {"mine", "old"}
    assert body["meta"]["total"] == 2


async def test_a_price_changed_on_an_old_list_is_shown(
    authed_client: AsyncClient, db: AsyncSession, monkeypatch
):
    monkeypatch.setattr(EquityService, "get_quote", AsyncMock(return_value=None))
    equity = await create_test_equity(db, symbol="OLDL")
    watchlist = await create_test_watchlist(db, name="Old list")
    item = await create_test_watchlist_item(
        db, watchlist, equity, target_price=Decimal("50")
    )

    saved = await authed_client.put(
        f"/api/v1/watchlists/{watchlist.id}/items/{item.id}",
        json={"target_price": "45"},
    )
    assert saved.status_code == 200, saved.text

    row = (await _get(authed_client, symbol="oldl"))["data"][0]
    changed_at = row.pop("changed_at")
    assert datetime.fromisoformat(changed_at).tzinfo is not None
    assert row.pop("id") > 0
    # The whole answer: no owner, and no revision.
    assert row == {
        "object_type": "watchlist_item",
        "object_id": item.id,
        "label": "Old list",
        "symbol": "OLDL",
        "action": "changed",
        "changes": {"target_price": {"old": "50.00", "new": "45.00"}},
        "actor_kind": "web",
        "actor_name": None,
    }


async def test_filters(authed_client: AsyncClient, db: AsyncSession, test_user):
    db.add_all(
        [
            _row(test_user.id, 1, action="baseline", changed_at=START),
            _row(test_user.id, 2, changed_at=START + timedelta(days=1)),
            _row(
                test_user.id,
                2,
                object_type="trigger",
                action="deleted",
                changed_at=START + timedelta(days=2),
            ),
            _row(test_user.id, 4, symbol="ELSE", changed_at=START + timedelta(days=3)),
        ]
    )
    await db.flush()

    assert await _ids(authed_client, symbol="ELSE") == [4]
    rows = {"symbol": "ROWS"}
    assert await _ids(authed_client, **rows) == [2, 2, 1]
    assert await _ids(authed_client, **rows, object_type="trigger") == [2]
    assert await _ids(authed_client, **rows, object_type="alert") == [2, 1]
    assert await _ids(authed_client, **rows, object_id=1) == [1]
    assert await _ids(authed_client, **rows, object_type="alert", object_id=2) == [2]
    assert await _ids(authed_client, **rows, action="baseline") == [1]
    # Several actions: how a reader leaves the baseline out.
    assert await _ids(authed_client, **rows, action=["changed", "deleted"]) == [2, 2]
    since = START + timedelta(days=1)
    assert await _ids(authed_client, **rows, since=since.isoformat()) == [2, 2]


async def test_pages_of_fifty_newest_first(
    authed_client: AsyncClient, db: AsyncSession, test_user
):
    for object_id in range(1, 54):
        db.add(_row(test_user.id, object_id))
        await db.flush()

    first = await _get(authed_client, symbol="ROWS")
    second = await _get(authed_client, symbol="ROWS", page=2)

    assert [r["object_id"] for r in first["data"]] == list(range(53, 3, -1))
    assert [r["object_id"] for r in second["data"]] == [3, 2, 1]
    meta = {k: second["meta"][k] for k in ("total", "page", "per_page", "pages")}
    assert meta == {"total": 53, "page": 2, "per_page": 50, "pages": 2}
    assert await _ids(authed_client, symbol="ROWS", page=3) == []


@pytest.mark.parametrize(
    "params",
    [
        {"object_type": "watchlist"},
        {"object_type": "Alert"},
        {"action": "edited"},
        {"since": "2026-12-01T00:00:00"},
        {"since": "yesterday"},
        {"page": 0},
        {"object_id": 2**31},
    ],
    ids=str,
)
async def test_an_unknown_filter_value_is_refused(authed_client: AsyncClient, params):
    response = await authed_client.get(URL, params=params)
    assert response.status_code == 422


async def test_needs_a_login(client: AsyncClient):
    assert (await client.get(URL)).status_code == 401


@pytest.mark.parametrize("scope", [SCOPE_PACK_READ, SCOPE_ADVISOR_WRITE])
async def test_an_api_token_is_refused(
    client: AsyncClient, db: AsyncSession, test_user, scope: str
):
    _, token = await ApiTokenService(db).create(test_user.id, "reader", [scope])
    response = await client.get(URL, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403
    assert response.json()["detail"] == API_TOKEN_ROUTE_DENIED_DETAIL


async def test_app_read_is_refused_and_a_session_is_not(
    client: AsyncClient, db: AsyncSession, test_user, auth_headers
):
    other = await create_test_user(db, email="other-changes@example.com")
    db.add_all([_row(test_user.id, 1), _row(None, 2), _row(other.id, 3)])
    await db.flush()
    _, token = await ApiTokenService(db).create(test_user.id, "r", [SCOPE_APP_READ])

    by_token = await client.get(
        URL, params={"symbol": "ROWS"}, headers={"Authorization": f"Bearer {token}"}
    )
    by_session = await client.get(URL, params={"symbol": "ROWS"}, headers=auth_headers)

    assert by_token.status_code == 403, by_token.text
    assert by_token.json()["detail"] == API_TOKEN_ROUTE_DENIED_DETAIL
    assert by_session.status_code == 200, by_session.text
    assert {row["object_id"] for row in by_session.json()["data"]} == {1, 2}
