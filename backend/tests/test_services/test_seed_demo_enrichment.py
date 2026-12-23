"""Demo seed: the thesis/entry-zone enrichment on named synthetic items."""

import contextlib

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import scripts.seed_demo_users as seed
from app.db.models.equity import Equity
from app.db.models.watchlist import Watchlist, WatchlistItem
from app.services.entry_zones import parse_zones
from tests.factories import (
    create_test_equity,
    create_test_user,
    create_test_watchlist,
    create_test_watchlist_item,
)

SEEDED_TICKERS = [
    "AAPL",
    "MSFT",
    "GOOGL",
    "AMZN",
    "NVDA",
    "META",
    "PLTR",
    "SNOW",
    "CRWD",
    "NET",
    "DDOG",
]


@pytest.fixture
def demo_mode(monkeypatch):
    monkeypatch.setattr(seed, "is_demo_mode", lambda: True)


@pytest.fixture
def not_demo_mode(monkeypatch):
    monkeypatch.setattr(seed, "is_demo_mode", lambda: False)


async def _equities(db: AsyncSession) -> dict[str, Equity]:
    return {
        s: await create_test_equity(db, symbol=s, name=f"{s} Inc.")
        for s in SEEDED_TICKERS
    }


async def _old_seed(db: AsyncSession, equities: dict[str, Equity]) -> None:
    """The watchlists a demo database seeded before the enrichment existed holds."""
    tech = await create_test_watchlist(db, name="Tech Giants")
    growth = await create_test_watchlist(db, name="Growth Picks")
    for s in ["AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META"]:
        await create_test_watchlist_item(db, tech, equities[s])
    for s in ["PLTR", "SNOW", "CRWD", "NET", "DDOG"]:
        await create_test_watchlist_item(db, growth, equities[s])


async def _items(db: AsyncSession) -> dict[tuple[str, str], WatchlistItem]:
    rows = (
        await db.execute(
            select(WatchlistItem, Watchlist.name, Equity.symbol)
            .join(Watchlist, Watchlist.id == WatchlistItem.watchlist_id)
            .join(Equity, Equity.id == WatchlistItem.equity_id)
            .where(Watchlist.user_id.is_(None))
            .execution_options(populate_existing=True)
        )
    ).all()
    return {(name, symbol): item for item, name, symbol in rows}


def test_demo_values_are_valid_entry_zones():
    assert len(seed.DEMO_THESES) >= 2
    for values in seed.DEMO_THESES.values():
        assert values["thesis"].strip()
        assert parse_zones(values["entry_zones"])


async def test_fresh_database_gets_the_values(db: AsyncSession, demo_mode):
    await _equities(db)
    user = await create_test_user(db, email="seed-fresh@example.com")

    await seed.seed_watchlists(db, user.id)
    written = await seed.enrich_demo_theses(db)

    items = await _items(db)
    assert written == 2 * len(seed.DEMO_THESES)
    for key, values in seed.DEMO_THESES.items():
        assert items[key].thesis == values["thesis"]
        assert items[key].entry_zones == values["entry_zones"]
    assert items[("Tech Giants", "MSFT")].thesis is None
    assert items[("Tech Giants", "MSFT")].entry_zones is None


async def test_previously_seeded_database_gets_them_added(db: AsyncSession, demo_mode):
    await _old_seed(db, await _equities(db))
    user = await create_test_user(db, email="seed-old@example.com")

    # The watchlist seed skips because watchlists already exist ...
    await seed.seed_watchlists(db, user.id)
    # ... so the enrichment is what brings the values to this database.
    written = await seed.enrich_demo_theses(db)

    items = await _items(db)
    assert written == 2 * len(seed.DEMO_THESES)
    for key, values in seed.DEMO_THESES.items():
        assert items[key].thesis == values["thesis"]
        assert items[key].entry_zones == values["entry_zones"]


async def test_edited_values_are_not_overwritten(db: AsyncSession, demo_mode):
    equities = await _equities(db)
    tech = await create_test_watchlist(db, name="Tech Giants")
    own_zones = [{"tier": "Mine", "low": None, "high": "100"}]
    await create_test_watchlist_item(
        db, tech, equities["AAPL"], thesis="My own AAPL thesis", entry_zones=own_zones
    )
    # Only the thesis was edited here; the empty zones still get filled.
    await create_test_watchlist_item(
        db, tech, equities["NVDA"], thesis="My own NVDA thesis"
    )

    written = await seed.enrich_demo_theses(db)

    items = await _items(db)
    assert items[("Tech Giants", "AAPL")].thesis == "My own AAPL thesis"
    assert items[("Tech Giants", "AAPL")].entry_zones == own_zones
    assert items[("Tech Giants", "NVDA")].thesis == "My own NVDA thesis"
    assert (
        items[("Tech Giants", "NVDA")].entry_zones
        == seed.DEMO_THESES[("Tech Giants", "NVDA")]["entry_zones"]
    )
    assert written == 1


async def test_second_run_changes_nothing(db: AsyncSession, demo_mode):
    await _old_seed(db, await _equities(db))

    first = await seed.enrich_demo_theses(db)
    before = {k: (v.thesis, v.entry_zones) for k, v in (await _items(db)).items()}
    second = await seed.enrich_demo_theses(db)
    after = {k: (v.thesis, v.entry_zones) for k, v in (await _items(db)).items()}

    assert first > 0
    assert second == 0
    assert after == before


async def test_does_nothing_outside_demo_mode(db: AsyncSession, not_demo_mode):
    await _old_seed(db, await _equities(db))

    written = await seed.enrich_demo_theses(db)

    assert written == 0
    for item in (await _items(db)).values():
        assert item.thesis is None
        assert item.entry_zones is None


async def test_user_owned_list_with_a_demo_name_is_left_alone(
    db: AsyncSession, demo_mode
):
    equities = await _equities(db)
    owner = await create_test_user(db, email="seed-owner@example.com")
    mine = await create_test_watchlist(db, name="Tech Giants", user_id=owner.id)
    item = await create_test_watchlist_item(db, mine, equities["AAPL"])

    written = await seed.enrich_demo_theses(db)

    await db.refresh(item)
    assert written == 0
    assert item.thesis is None
    assert item.entry_zones is None


async def test_main_runs_the_enrichment_after_the_watchlist_seed(monkeypatch):
    calls: list[str] = []
    session = object()

    @contextlib.asynccontextmanager
    async def fake_session():
        yield session

    class FakeUser:
        id = 1

    async def record(name, result=None):
        calls.append(name)
        return result

    async def fake_user(db):
        assert db is session
        return await record("user", FakeUser())

    async def fake_named(name):
        async def _fn(db, *args):
            assert db is session
            return await record(name)

        return _fn

    monkeypatch.setattr(seed, "AsyncSessionLocal", fake_session)
    monkeypatch.setattr(seed, "seed_demo_user", fake_user)
    monkeypatch.setattr(seed, "seed_watchlists", await fake_named("watchlists"))
    monkeypatch.setattr(seed, "enrich_demo_theses", await fake_named("enrich"))
    monkeypatch.setattr(seed, "seed_trades", await fake_named("trades"))
    monkeypatch.setattr(seed, "seed_alerts", await fake_named("alerts"))

    await seed.main()

    assert calls.index("enrich") == calls.index("watchlists") + 1
