"""A playbook entry shows the reader's own linked alerts."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.api_token_access import SCOPE_APP_READ
from app.schemas.trigger import TriggerCreate, TriggerSignal, TriggerUpdate
from app.services.context_pack import ContextPackService
from app.services.trigger import TriggerService
from tests.factories import create_test_alert, create_test_equity, create_test_user
from tests.test_api.test_route_guards import _bearer, _mint

URL = "/api/v1/triggers"


@pytest_asyncio.fixture
async def world(db: AsyncSession, test_user) -> SimpleNamespace:
    """Two users with one alert each, one quiet and one that has just fired, and
    entries linked to both, to one or to none of them."""
    other = await create_test_user(db, email="other-links@example.com")
    equity = await create_test_equity(db, symbol="LINK")
    mine = await create_test_alert(
        db, equity, name="MINE", last_checked_value=50, user_id=test_user.id
    )
    theirs = await create_test_alert(
        db,
        equity,
        name="THEIRS",
        last_checked_value=99,
        last_triggered_at=datetime.now(timezone.utc),
        user_id=other.id,
    )
    entries = {
        name: await TriggerService(db).create_trigger(
            TriggerCreate(name=name, rule="r", action="a", alert_ids=alert_ids)
        )
        for name, alert_ids in (
            ("both", [mine.id, theirs.id]),
            ("only mine", [mine.id]),
            ("only theirs", [theirs.id]),
            ("none", []),
        )
    }
    return SimpleNamespace(
        user_id=test_user.id,
        mine=mine.id,
        theirs=theirs.id,
        ids={name: entry.id for name, entry in entries.items()},
    )


async def _links(db: AsyncSession, entry_id: int) -> set[int]:
    rows = await db.scalars(
        text("SELECT alert_id FROM trigger_alerts WHERE trigger_id = :id"),
        {"id": entry_id},
    )
    return set(rows.all())


@pytest.mark.parametrize("by_token", [True, False], ids=["token", "login"])
async def test_an_entry_shows_only_the_readers_alerts(
    client: AsyncClient, db: AsyncSession, test_user, auth_headers, world, by_token
):
    headers = auth_headers
    if by_token:
        headers = _bearer((await _mint(db, test_user, scopes=(SCOPE_APP_READ,)))[1])

    listed = await client.get(URL, headers=headers)
    assert listed.status_code == 200, listed.text
    singles = [
        await client.get(f"{URL}/{entry_id}", headers=headers)
        for entry_id in world.ids.values()
    ]
    assert [r.status_code for r in singles] == [200] * 4

    for response in (listed, *singles):
        assert "THEIRS" not in response.text
    for entries in (listed.json()["data"], [r.json()["data"] for r in singles]):
        shown = {
            e["name"]: (e["signal"], [a["id"] for a in e["alerts"]]) for e in entries
        }
        # The same answer as for the entry without the other user's alert.
        assert shown == {
            "both": ("armed", [world.mine]),
            "only mine": ("armed", [world.mine]),
            "only theirs": ("unwatched", []),
            "none": ("unwatched", []),
        }
    # Reading takes no link away.
    assert await _links(db, world.ids["both"]) == {world.mine, world.theirs}


async def test_without_a_user_every_linked_alert_counts(db: AsyncSession, world):
    entries = {t.name: t for t in await TriggerService(db).list_triggers()}
    assert {a.id for a in entries["both"].alerts} == {world.mine, world.theirs}
    assert entries["both"].signal == TriggerSignal.HIT
    assert entries["only theirs"].signal == TriggerSignal.HIT


@pytest.mark.parametrize("keep_mine", [True, False], ids=["kept", "removed"])
async def test_a_save_keeps_the_links_the_reader_does_not_see(
    authed_client: AsyncClient, db: AsyncSession, world, keep_mine
):
    entry_id = world.ids["both"]
    chosen = {world.mine} if keep_mine else set()

    saved = await authed_client.put(
        f"{URL}/{entry_id}", json={"name": "renamed", "alert_ids": sorted(chosen)}
    )

    assert saved.status_code == 200, saved.text
    assert "THEIRS" not in saved.text
    assert await _links(db, entry_id) == chosen | {world.theirs}


async def test_a_save_adds_a_link_beside_the_hidden_one(
    authed_client: AsyncClient, db: AsyncSession, world
):
    entry_id = world.ids["only theirs"]
    saved = await authed_client.put(
        f"{URL}/{entry_id}", json={"alert_ids": [world.mine]}
    )
    assert saved.status_code == 200, saved.text
    assert await _links(db, entry_id) == {world.mine, world.theirs}


async def test_a_save_without_a_user_replaces_every_link(db: AsyncSession, world):
    entry_id = world.ids["both"]
    await TriggerService(db).update_trigger(
        entry_id, TriggerUpdate(alert_ids=[world.mine])
    )
    assert await _links(db, entry_id) == {world.mine}


@pytest.mark.parametrize(
    ("chosen", "expected"),
    [
        ([1, 2], [1, 2]),
        ([0, 1, 2], [0, 1, 2]),
        ([0], [0]),
        ([], []),
        (None, [0, 1]),
    ],
    ids=["replaced", "added", "removed", "emptied", "not named"],
)
async def test_the_answer_to_a_save_is_what_the_next_read_shows(
    authed_client: AsyncClient, db: AsyncSession, test_user, chosen, expected
):
    equity = await create_test_equity(db, symbol="SAVE")
    ids = [
        (await create_test_alert(db, equity, name=f"A{n}", user_id=test_user.id)).id
        for n in range(3)
    ]
    entry = await TriggerService(db, test_user.id).create_trigger(
        TriggerCreate(name="saved", rule="r", action="a", alert_ids=ids[:2])
    )
    body = {"name": "renamed"}
    if chosen is not None:
        body["alert_ids"] = [ids[n] for n in chosen]

    # Each request has a session of its own; the tests share one, so it is
    # emptied before each request.
    db.expunge_all()
    saved = await authed_client.put(f"{URL}/{entry.id}", json=body)
    db.expunge_all()
    read = await authed_client.get(f"{URL}/{entry.id}")

    assert (saved.status_code, read.status_code) == (200, 200), saved.text
    wanted = {ids[n] for n in expected}
    assert await _links(db, entry.id) == wanted
    assert {a["id"] for a in read.json()["data"]["alerts"]} == wanted
    assert saved.json()["data"] == read.json()["data"]


async def test_a_rejected_save_leaves_the_links(
    authed_client: AsyncClient, db: AsyncSession, world
):
    entry_id = world.ids["only mine"]
    saved = await authed_client.put(
        f"{URL}/{entry_id}", json={"alert_ids": [world.theirs]}
    )
    assert saved.status_code == 422, saved.text
    assert await _links(db, entry_id) == {world.mine}


async def test_the_pack_counts_only_the_users_alerts(db: AsyncSession, world):
    pack = await ContextPackService(db).build(world.user_id)
    shown = {t.name: (t.signal, t.linked_alert_ids) for t in pack.triggers}
    assert shown == {
        "both": ("armed", [world.mine]),
        "only mine": ("armed", [world.mine]),
        "only theirs": ("unwatched", []),
        "none": ("unwatched", []),
    }
