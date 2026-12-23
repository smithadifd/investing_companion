"""The record names who made the change, in every transaction of a request.

These tests commit for real, on an engine of their own whose pool holds one
connection. The shared ``db`` fixture keeps one outer transaction open, so a
writer named once would last through every "commit" there, and a name left on a
pooled connection could not show either.

Whatever a test commits is found again by its unique e-mail and symbol and
removed in the fixture's ``finally``, on another connection.
"""

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.api_token_access import SCOPE_ADVISOR_WRITE
from app.core.dependencies import get_current_principal
from app.db.session import get_db
from app.services.api_token import ApiTokenService
from app.services.auth import AuthService
from tests.factories import create_test_alert, create_test_equity, create_test_user

TOKEN_NAME = "morning advisor"


async def _set_threshold(db: AsyncSession, alert_id: int, value: int) -> None:
    await db.execute(
        text("UPDATE alerts SET threshold_value = :value WHERE id = :id"),
        {"value": Decimal(value), "id": alert_id},
    )


def _probe_app(sessions: async_sessionmaker) -> FastAPI:
    """Routes that use the app's own login dependency and commit twice.

    The paths are allow-listed for API tokens in the app.
    """
    probe = FastAPI()

    async def _db():
        async with sessions() as session:
            yield session

    probe.dependency_overrides[get_db] = _db

    @probe.put("/api/v1/alerts/{alert_id}")
    async def change_twice(
        alert_id: int,
        rollback_between: bool = False,
        _principal=Depends(get_current_principal),
        db: AsyncSession = Depends(get_db),
    ):
        await _set_threshold(db, alert_id, 11)
        await db.commit()
        if rollback_between:
            await _set_threshold(db, alert_id, 12)
            await db.rollback()
        await _set_threshold(db, alert_id, 13)
        await db.commit()
        return {"pid": await db.scalar(text("SELECT pg_backend_pid()"))}

    @probe.get("/api/v1/alerts")
    async def read(
        _principal=Depends(get_current_principal),
        db: AsyncSession = Depends(get_db),
    ):
        return {
            "actor": await db.scalar(text("SELECT current_setting('app.actor', true)"))
        }

    return probe


async def _remove(engine: AsyncEngine, email: str, symbol: str) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SET LOCAL lock_timeout = '10s'"))
        user_id = await conn.scalar(
            text("SELECT id FROM users WHERE email = :email"), {"email": email}
        )
        alert_ids = (
            await conn.scalars(
                text("SELECT id FROM alerts WHERE user_id = :id"), {"id": user_id}
            )
        ).all()
        await conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
        await conn.execute(
            text("DELETE FROM equities WHERE symbol = :symbol"), {"symbol": symbol}
        )
        # Last: the deletions above are recorded too.
        await conn.execute(
            text(
                "DELETE FROM setting_changes WHERE user_id = :id OR "
                "(object_type = 'alert' AND object_id = ANY(CAST(:alerts AS integer[])))"
            ),
            {"id": user_id, "alerts": list(alert_ids)},
        )


@pytest_asyncio.fixture
async def live(engine):
    suffix = uuid.uuid4().hex[:8]
    email, symbol = f"writer-{suffix}@example.com", f"WR{suffix[:6].upper()}"
    own = create_async_engine(engine.url, pool_size=1, max_overflow=0, pool_timeout=10)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as setup:
            user = await create_test_user(setup, email=email)
            equity = await create_test_equity(setup, symbol=symbol)
            alert = await create_test_alert(setup, equity, user_id=user.id)
            _, token = await ApiTokenService(setup).create(
                user.id, TOKEN_NAME, [SCOPE_ADVISOR_WRITE]
            )
            await setup.commit()
            login, _ = AuthService(setup)._create_access_token(user.id)
        sessions = async_sessionmaker(own, expire_on_commit=False, autoflush=False)
        transport = ASGITransport(app=_probe_app(sessions))
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield SimpleNamespace(
                engine=engine,
                sessions=sessions,
                client=client,
                alert_id=alert.id,
                login={"Authorization": f"Bearer {login}"},
                token={"Authorization": f"Bearer {token}"},
            )
    finally:
        await own.dispose()
        await _remove(engine, email, symbol)


async def _changes(live) -> list:
    """What another connection sees: committed records only."""
    async with live.engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT changes -> 'threshold_value' ->> 'new' AS new, "
                "actor_kind, actor_name FROM setting_changes "
                "WHERE object_type = 'alert' AND object_id = :id "
                "AND action = 'changed' ORDER BY id"
            ),
            {"id": live.alert_id},
        )
        return [tuple(row) for row in result.all()]


async def _put(live, headers: dict, **params) -> int:
    response = await live.client.put(
        f"/api/v1/alerts/{live.alert_id}", headers=headers, params=params
    )
    assert response.status_code == 200, response.text
    return response.json()["pid"]


@pytest.mark.parametrize(
    ("credential", "writer"),
    [("login", ("web", None)), ("token", ("token", TOKEN_NAME))],
)
async def test_both_commits_of_a_request_name_the_writer(live, credential, writer):
    await _put(live, getattr(live, credential))
    assert await _changes(live) == [
        ("11.000000", *writer),
        ("13.000000", *writer),
    ]


async def test_the_writer_is_named_again_after_a_rollback(live):
    await _put(live, live.login, rollback_between=True)
    assert await _changes(live) == [
        ("11.000000", "web", None),
        ("13.000000", "web", None),
    ]


async def test_the_writer_does_not_stay_on_the_pooled_connection(live):
    request_pid = await _put(live, live.token)

    async with live.sessions() as session:
        assert await session.scalar(text("SELECT pg_backend_pid()")) == request_pid
        await _set_threshold(session, live.alert_id, 21)
        await session.commit()

    assert (await _changes(live))[-1] == ("21.000000", "unknown", None)


async def test_a_get_names_no_writer(live):
    response = await live.client.get("/api/v1/alerts", headers=live.login)
    assert response.status_code == 200, response.text
    assert not response.json()["actor"]


async def test_a_refused_change_leaves_neither_change_nor_record(live):
    with pytest.raises(RuntimeError, match="refused"):
        async with live.sessions() as session:
            await _set_threshold(session, live.alert_id, 31)
            seen_inside = await session.scalar(
                text(
                    "SELECT count(*) FROM setting_changes WHERE object_type = 'alert' "
                    "AND object_id = :id AND action = 'changed'"
                ),
                {"id": live.alert_id},
            )
            assert seen_inside == 1
            raise RuntimeError("refused")

    assert await _changes(live) == []
    async with live.engine.connect() as conn:
        stored = await conn.scalar(
            text("SELECT threshold_value FROM alerts WHERE id = :id"),
            {"id": live.alert_id},
        )
    assert stored == Decimal("100")
