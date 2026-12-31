"""Economic event service - business logic for calendar and event operations."""

import logging
import uuid
from dataclasses import dataclass, field as dc_field
from datetime import date, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.economic_event import EconomicEvent, EventSource, EventType
from app.db.models.equity import Equity
from app.db.models.watchlist import Watchlist, WatchlistItem
from app.schemas.economic_event import (
    CalendarDay,
    CalendarMonth,
    EconomicEventCreate,
    EconomicEventResponse,
    EconomicEventUpdate,
    EquityBrief,
    EventFilters,
    EventImportance,
    EventStats,
    EventType as EventTypeSchema,
    EQUITY_EVENT_TYPES,
    MACRO_EVENT_TYPES,
    UpcomingEventsResponse,
)
from app.services.data_providers.yahoo import YahooFinanceProvider
from app.services.equity import EquityService

if TYPE_CHECKING:
    from app.services.data_providers.fred import MacroEventSpec

logger = logging.getLogger(__name__)

# Matches a GDP recurrence_key still on the pre-migration
# ``gdp_<year>_<month>`` format (no estimate-ordinal suffix) -- e.g.
# "gdp_2025_01". Byte-for-byte the same pattern used by the migration's own
# WHERE clause (GDP_REKEY_UPGRADE_SQL / GDP_REKEY_DOWNGRADE_SQL in
# app/db/migrations_sql.py) and by alembic/versions/
# 20260723_001_regrain_gdp_recurrence_keys.py, so "does a stale row exist"
# here means exactly "has that migration's UPDATE not (yet) touched this
# row" -- see retire_orphaned_macro_events's pre-delete guard below.
_LEGACY_GDP_RECURRENCE_KEY_PATTERN = r"^gdp_[0-9]{4}_[0-9]{2}$"


class MacroKeyMigrationPendingError(RuntimeError):
    """Raised by ``retire_orphaned_macro_events`` when GDP rows still carry
    pre-migration recurrence keys.

    Migration ``20260723_001_regrain_gdp_recurrence_keys`` re-keys every
    already-seeded GDP row from the old ``gdp_<year>_<month>`` format to a
    new estimate-ordinal-suffixed format (e.g. ``gdp_2026_04_third``). Until
    that migration has run, ``current_keys`` (always computed in the new
    format by the current application code) can never contain an old-format
    key, so every legacy GDP row would look like an orphan and get deleted
    instead of re-keyed -- real GDP history loss, not a false positive. This
    error means: the migration has not been applied to this database (not
    run yet, ran partially, or this is a fresh/restored/staging DB) -- run
    ``alembic upgrade head`` and retry.
    """


@dataclass
class EarningsSupersedePlan:
    """What to do with an equity's future earnings rows given Yahoo's date."""

    move: EconomicEvent | None = None  # stale yahoo row to re-date in place
    delete: list[EconomicEvent] = dc_field(default_factory=list)
    blocked_by: list[EconomicEvent] = dc_field(default_factory=list)  # non-yahoo rows
    manual_mismatch: bool = False


def plan_earnings_supersede(
    future_rows: list[EconomicEvent], yahoo_date: date, today: date | None = None
) -> EarningsSupersedePlan:
    """Pure planning step (no DB): decide how to reconcile upcoming earnings rows.

    ``future_rows`` are the equity's earnings rows dated today or later. Rows from
    any source other than Yahoo (manual, seed, ...) are never modified; if one
    exists Yahoo's date is not applied, a disagreement is flagged, and Yahoo rows
    after today beside it are deleted so the non-Yahoo row is the only upcoming
    date. Otherwise stale Yahoo rows are re-dated in place (earliest wins,
    preserving its id) or deleted if a row on Yahoo's date already exists.

    A row dated ``today`` is never moved or deleted: it may be a report that just
    happened while Yahoo already shows next quarter. It still counts as "a row on
    Yahoo's date" and still blocks when it is non-Yahoo.
    Idempotent: with a single row already on ``yahoo_date`` the plan is empty.
    """
    today = today or date.today()
    plan = EarningsSupersedePlan()
    plan.blocked_by = [r for r in future_rows if r.source != EventSource.YAHOO.value]
    movable = [
        r
        for r in future_rows
        if r.source == EventSource.YAHOO.value and r.event_date > today
    ]
    if plan.blocked_by:
        plan.manual_mismatch = any(r.event_date != yahoo_date for r in plan.blocked_by)
        plan.delete = movable
        return plan
    stale = sorted(
        (r for r in movable if r.event_date != yahoo_date), key=lambda r: r.event_date
    )
    if any(r.event_date == yahoo_date for r in future_rows):
        plan.delete = stale
    elif stale:
        plan.move, plan.delete = stale[0], stale[1:]
    return plan


class EconomicEventService:
    """Service for economic event and calendar operations."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.yahoo = YahooFinanceProvider()
        self.equity_service = EquityService(db)

    # -------------------------------------------------------------------------
    # CRUD Operations
    # -------------------------------------------------------------------------

    async def list_events(
        self,
        filters: EventFilters | None = None,
        user_id: uuid.UUID | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[EconomicEventResponse]:
        """List events with optional filtering."""
        stmt = select(EconomicEvent)

        # Apply filters
        if filters:
            if filters.start_date:
                stmt = stmt.where(EconomicEvent.event_date >= filters.start_date)
            if filters.end_date:
                stmt = stmt.where(EconomicEvent.event_date <= filters.end_date)
            if filters.event_types:
                type_values = [t.value for t in filters.event_types]
                stmt = stmt.where(EconomicEvent.event_type.in_(type_values))
            if filters.equity_id:
                stmt = stmt.where(EconomicEvent.equity_id == filters.equity_id)
            if filters.equity_symbol:
                stmt = stmt.where(
                    EconomicEvent.equity_id.in_(
                        select(Equity.id).where(
                            Equity.symbol == filters.equity_symbol.upper()
                        )
                    )
                )
            if filters.importance:
                stmt = stmt.where(EconomicEvent.importance == filters.importance.value)
            if not filters.include_past:
                stmt = stmt.where(EconomicEvent.event_date >= date.today())

            # Filter by watchlist
            if filters.watchlist_id or filters.watchlist_only:
                watchlist_equity_ids = await self._get_watchlist_equity_ids(
                    user_id, filters.watchlist_id
                )
                if watchlist_equity_ids:
                    if filters.watchlist_only:
                        # Only show equity events for watchlist items (no macro)
                        stmt = stmt.where(
                            EconomicEvent.equity_id.in_(watchlist_equity_ids)
                        )
                    else:
                        # Show macro events + equity events for watchlist items
                        stmt = stmt.where(
                            or_(
                                EconomicEvent.equity_id.in_(watchlist_equity_ids),
                                EconomicEvent.equity_id.is_(None),  # Macro events
                            )
                        )
                elif filters.watchlist_only:
                    # No watchlist items, show nothing (no macro, no equities)
                    stmt = stmt.where(
                        EconomicEvent.equity_id == -1
                    )  # Impossible condition

        # Custom events are user-specific
        stmt = stmt.where(
            or_(
                EconomicEvent.user_id.is_(None),  # System/seeded events
                EconomicEvent.user_id == user_id,  # User's custom events
            )
        )

        stmt = stmt.order_by(EconomicEvent.event_date, EconomicEvent.event_time)
        stmt = stmt.limit(limit).offset(offset)

        result = await self.db.execute(stmt)
        events = result.scalars().all()

        return [await self._to_response(e) for e in events]

    async def get_event(
        self, event_id: uuid.UUID, user_id: uuid.UUID | None = None
    ) -> EconomicEventResponse | None:
        """Get a single event by ID."""
        stmt = select(EconomicEvent).where(EconomicEvent.id == event_id)
        result = await self.db.execute(stmt)
        event = result.scalar_one_or_none()

        if event:
            # Check access for custom events
            if event.user_id and event.user_id != user_id:
                return None
            return await self._to_response(event)
        return None

    async def create_event(
        self,
        data: EconomicEventCreate,
        user_id: uuid.UUID,
    ) -> EconomicEventResponse:
        """Create a custom event."""
        # Look up equity if symbol provided
        equity_id = None
        if data.equity_symbol:
            equity = await self._get_or_create_equity(data.equity_symbol)
            if equity:
                equity_id = equity.id

        event = EconomicEvent(
            event_type=data.event_type.value,
            equity_id=equity_id,
            user_id=user_id,
            event_date=data.event_date,
            event_time=data.event_time,
            all_day=data.all_day,
            title=data.title,
            description=data.description,
            actual_value=data.actual_value,
            forecast_value=data.forecast_value,
            previous_value=data.previous_value,
            importance=data.importance.value,
            source=EventSource.MANUAL.value,
            is_confirmed=data.is_confirmed,
        )

        self.db.add(event)
        await self.db.commit()
        await self.db.refresh(event)

        return await self._to_response(event)

    async def update_event(
        self,
        event_id: uuid.UUID,
        data: EconomicEventUpdate,
        user_id: uuid.UUID,
    ) -> EconomicEventResponse | None:
        """Update an event (only custom events can be updated)."""
        stmt = select(EconomicEvent).where(EconomicEvent.id == event_id)
        result = await self.db.execute(stmt)
        event = result.scalar_one_or_none()

        if not event:
            return None

        # Only allow updating user's own custom events
        if event.user_id != user_id:
            return None

        # Update fields
        update_data = data.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            if field == "importance" and value:
                value = value.value
            setattr(event, field, value)

        await self.db.commit()
        await self.db.refresh(event)

        return await self._to_response(event)

    async def delete_event(self, event_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        """Delete a custom event."""
        stmt = select(EconomicEvent).where(
            EconomicEvent.id == event_id,
            EconomicEvent.user_id == user_id,  # Only user's custom events
        )
        result = await self.db.execute(stmt)
        event = result.scalar_one_or_none()

        if not event:
            return False

        await self.db.delete(event)
        await self.db.commit()
        return True

    async def delete_events_for_symbol(self, symbol: str) -> int:
        """Delete all events for a specific equity symbol.

        This removes all auto-fetched events (earnings, dividends, etc.)
        for an equity. Used when a user wants to stop tracking an equity.

        Returns the number of events deleted.
        """
        equity = await self._get_equity_by_symbol(symbol)
        if not equity:
            return 0

        # Only delete system events (source != 'manual'), not user custom events
        stmt = delete(EconomicEvent).where(
            EconomicEvent.equity_id == equity.id,
            EconomicEvent.source != "manual",  # Preserve user's custom events
        )
        result = await self.db.execute(stmt)
        await self.db.commit()

        return result.rowcount

    # -------------------------------------------------------------------------
    # Calendar Views
    # -------------------------------------------------------------------------

    async def get_calendar_month(
        self,
        year: int,
        month: int,
        user_id: uuid.UUID | None = None,
        filters: EventFilters | None = None,
    ) -> CalendarMonth:
        """Get events organized by day for a month."""
        # Calculate date range
        start_date = date(year, month, 1)
        if month == 12:
            end_date = date(year + 1, 1, 1) - timedelta(days=1)
        else:
            end_date = date(year, month + 1, 1) - timedelta(days=1)

        # Get events for the month
        if filters is None:
            filters = EventFilters()
        filters.start_date = start_date
        filters.end_date = end_date
        filters.include_past = True  # Show all days in month

        events = await self.list_events(filters, user_id)

        # Group by day
        events_by_day: dict[date, list[EconomicEventResponse]] = {}
        for event in events:
            if event.event_date not in events_by_day:
                events_by_day[event.event_date] = []
            events_by_day[event.event_date].append(event)

        # Build calendar days
        days = []
        current = start_date
        while current <= end_date:
            day_events = events_by_day.get(current, [])
            has_earnings = any(
                e.event_type == EventTypeSchema.EARNINGS for e in day_events
            )
            has_macro = any(
                e.event_type.value in [t.value for t in MACRO_EVENT_TYPES]
                for e in day_events
            )
            days.append(
                CalendarDay(
                    date=current,
                    events=day_events,
                    has_earnings=has_earnings,
                    has_macro=has_macro,
                    event_count=len(day_events),
                )
            )
            current += timedelta(days=1)

        return CalendarMonth(
            year=year,
            month=month,
            days=days,
            total_events=len(events),
        )

    async def get_upcoming_events(
        self,
        days_ahead: int = 7,
        user_id: uuid.UUID | None = None,
        filters: EventFilters | None = None,
        limit: int = 20,
    ) -> UpcomingEventsResponse:
        """Get upcoming events for the next N days."""
        if filters is None:
            filters = EventFilters()
        filters.start_date = date.today()
        filters.end_date = date.today() + timedelta(days=days_ahead)
        filters.include_past = False

        events = await self.list_events(filters, user_id, limit=limit)

        return UpcomingEventsResponse(
            events=events,
            total=len(events),
            days_ahead=days_ahead,
        )

    async def get_events_for_equity(
        self,
        equity_id: int,
        include_past: bool = False,
        limit: int = 10,
    ) -> list[EconomicEventResponse]:
        """Get events for a specific equity."""
        filters = EventFilters(
            equity_id=equity_id,
            include_past=include_past,
        )
        return await self.list_events(filters, limit=limit)

    async def get_events_for_symbol(
        self,
        symbol: str,
        include_past: bool = False,
        limit: int = 10,
    ) -> list[EconomicEventResponse]:
        """Get events for a specific equity symbol."""
        equity = await self._get_equity_by_symbol(symbol)
        if not equity:
            return []
        return await self.get_events_for_equity(equity.id, include_past, limit)

    async def get_watchlist_events(
        self,
        user_id: uuid.UUID,
        watchlist_id: int | None = None,
        days_ahead: int = 14,
    ) -> list[EconomicEventResponse]:
        """Get upcoming events for watchlist equities."""
        filters = EventFilters(
            watchlist_id=watchlist_id,
            watchlist_only=True,
            start_date=date.today(),
            end_date=date.today() + timedelta(days=days_ahead),
        )
        # Only equity events, no macro
        filters.event_types = EQUITY_EVENT_TYPES
        return await self.list_events(filters, user_id)

    # -------------------------------------------------------------------------
    # Yahoo Finance Integration
    # -------------------------------------------------------------------------

    async def refresh_equity_events(
        self, symbol: str, equity_id: int | None = None
    ) -> list[EconomicEventResponse]:
        """Refresh events for an equity from Yahoo Finance.

        Creates or updates earnings and dividend events.
        """
        # Get equity
        equity = await self._get_equity_by_symbol(symbol)
        if not equity:
            equity = await self._get_or_create_equity(symbol)
        if not equity:
            return []

        # Fetch from Yahoo
        calendar_info = await self.yahoo.get_calendar(symbol)
        if not calendar_info:
            return []

        created_events = []

        # Process earnings
        if calendar_info.earnings and calendar_info.earnings.earnings_date:
            earn = calendar_info.earnings
            description = None
            if earn.earnings_date_end:
                description = (
                    f"Estimated window {earn.earnings_date.isoformat()} to "
                    f"{earn.earnings_date_end.isoformat()} (date not confirmed)"
                )
            if await self._supersede_stale_earnings(
                equity.id, symbol, earn.earnings_date
            ):
                event = await self._upsert_equity_event(
                    equity_id=equity.id,
                    event_type=EventType.EARNINGS.value,
                    event_date=earn.earnings_date,
                    title=f"{symbol} Earnings",
                    importance=EventImportance.HIGH.value,
                    is_confirmed=earn.is_confirmed,
                    description=description,
                )
                if event:
                    created_events.append(await self._to_response(event))

        # Process ex-dividend
        if calendar_info.dividend and calendar_info.dividend.ex_dividend_date:
            # Only add if in the future
            if calendar_info.dividend.ex_dividend_date >= date.today():
                event = await self._upsert_equity_event(
                    equity_id=equity.id,
                    event_type=EventType.EX_DIVIDEND.value,
                    event_date=calendar_info.dividend.ex_dividend_date,
                    title=f"{symbol} Ex-Dividend",
                    importance=EventImportance.MEDIUM.value,
                    actual_value=calendar_info.dividend.dividend_amount,
                )
                if event:
                    created_events.append(await self._to_response(event))

        # Process dividend payment date
        if calendar_info.dividend and calendar_info.dividend.dividend_date:
            if calendar_info.dividend.dividend_date >= date.today():
                event = await self._upsert_equity_event(
                    equity_id=equity.id,
                    event_type=EventType.DIVIDEND_PAY.value,
                    event_date=calendar_info.dividend.dividend_date,
                    title=f"{symbol} Dividend Payment",
                    importance=EventImportance.LOW.value,
                    actual_value=calendar_info.dividend.dividend_amount,
                )
                if event:
                    created_events.append(await self._to_response(event))

        return created_events

    async def refresh_watchlist_events(
        self, user_id: uuid.UUID, watchlist_id: int | None = None
    ) -> int:
        """Refresh events for all equities in user's watchlists.

        Returns the number of events created/updated.
        """
        equity_ids = await self._get_watchlist_equity_ids(user_id, watchlist_id)

        if not equity_ids:
            return 0

        # Get symbols for the equity IDs
        stmt = select(Equity).where(Equity.id.in_(equity_ids))
        result = await self.db.execute(stmt)
        equities = result.scalars().all()

        count = 0
        for equity in equities:
            try:
                events = await self.refresh_equity_events(equity.symbol, equity.id)
                count += len(events)
            except Exception as e:
                logger.warning(f"Failed to refresh events for {equity.symbol}: {e}")

        return count

    # -------------------------------------------------------------------------
    # Macro calendar (FOMC / CPI / NFP / GDP / PCE)
    # -------------------------------------------------------------------------

    async def upsert_macro_event(
        self,
        spec: "MacroEventSpec",
        source: str = EventSource.SEED.value,
    ) -> bool:
        """Upsert a macro event through the recurrence-key dedup path.

        This is the single dedup gate shared by the hand-maintained seed lists
        and the live FRED feed — neither bypasses it. Identity is
        ``recurrence_key`` (partial-unique index on ``economic_events``). When a
        row already exists for the key we UPDATE its mutable fields, so a moved
        release date self-heals in place instead of duplicating or going stale
        (the fix issue 015 asked for). Returns ``True`` if a row was created.

        The caller owns the transaction (commit once after a batch).
        """
        stmt = select(EconomicEvent).where(
            EconomicEvent.recurrence_key == spec.recurrence_key
        )
        result = await self.db.execute(stmt)
        existing = result.scalar_one_or_none()

        if existing:
            existing.event_date = spec.event_date
            existing.event_time = spec.event_time
            existing.all_day = spec.all_day
            existing.title = spec.title
            existing.description = spec.description
            existing.importance = spec.importance
            existing.is_confirmed = spec.is_confirmed
            existing.source = source
            return False

        self.db.add(
            EconomicEvent(
                event_type=spec.event_type,
                event_date=spec.event_date,
                event_time=spec.event_time,
                all_day=spec.all_day,
                title=spec.title,
                description=spec.description,
                importance=spec.importance,
                source=source,
                is_confirmed=spec.is_confirmed,
                recurrence_key=spec.recurrence_key,
            )
        )
        return True

    async def sync_macro_events(
        self,
        specs: "list[MacroEventSpec]",
        source: str = EventSource.SEED.value,
    ) -> dict[str, int]:
        """Upsert a batch of macro specs, committing once.

        Returns ``{"created": n, "updated": m}``.
        """
        created = 0
        for spec in specs:
            if await self.upsert_macro_event(spec, source=source):
                created += 1
        await self.db.commit()
        return {"created": created, "updated": len(specs) - created}

    async def retire_orphaned_macro_events(
        self,
        current_keys: "set[str]",
        event_types: "list[str]",
        source: str = EventSource.SEED.value,
    ) -> int:
        """Delete macro rows whose recurrence_key has fallen out of the
        current spec lists — the scoped alternative to a full wipe.

        When a hand-maintained spec list changes or shrinks (an entry
        removed/corrected, a year retired), the old row used to survive
        forever — ``upsert_macro_event`` only ever creates/updates, it never
        deletes, so the caller's only escape hatch was a full ``--clear``
        wipe of every auto-seeded row. This targets exactly the orphans.

        Scoped defensively on two axes so a shrinking/changed spec can never
        reach data it doesn't own:
          * ``source`` — only rows THIS pipeline itself wrote (default:
            SEED). A FRED-sourced or user-manual row is never a candidate,
            regardless of whether its key happens to be absent from
            ``current_keys``.
          * ``event_types`` — only the event types the caller's spec lists
            actually cover. Guards against sweeping up an unrelated
            SEED-tagged row some other pipeline wrote under a different key
            scheme (e.g. a demo-data seeder that also tags rows
            ``EventSource.SEED``).

        Refuses (raises ``ValueError``) on an empty ``current_keys`` — that
        is almost certainly a caller bug (e.g. an empty year range), and
        running it for real would delete every matching row's entire
        history.

        Refuses (raises ``MacroKeyMigrationPendingError``) when
        ``event_types`` includes GDP and any GDP row still carries a
        pre-migration recurrence key — see that error's docstring and the
        pre-delete guard below. This must run before the DELETE in the same
        session with no intervening commit.

        The caller owns the transaction commit point the same way
        ``sync_macro_events`` does (commit happens here). Returns the number
        of rows deleted.
        """
        if not current_keys:
            raise ValueError(
                "retire_orphaned_macro_events refused: current_keys is empty "
                "(would delete every matching row — pass the real current "
                "spec key set, not an accidental empty one)"
            )

        # Pre-migration guard (data-loss hazard closed here — see PR review
        # https://github.com/smithadifd/investing_companion/pull/223#issuecomment-5054386185):
        # migration 20260723_001_regrain_gdp_recurrence_keys re-keys every
        # already-seeded GDP row from the old ``gdp_<year>_<month>`` format
        # to a new ordinal-suffixed format. If this pass ever runs against a
        # database where that migration hasn't been applied yet (skipped,
        # partially failed, or a fresh/restored/staging DB — the documented
        # deploy convention for this repo is three manual, unenforced steps:
        # restart containers, `alembic upgrade head`, then the seed script —
        # nothing stops the seed script from running first), every
        # old-format GDP row's key is invisible to ``current_keys`` (always
        # computed in the new format by the current code) and gets wrongly
        # deleted as an "orphan" instead of being re-keyed in place. Proved
        # as a passing regression test in
        # test_macro_orphan_retirement.py::TestMigrationOrderingSafety::
        # test_retire_before_rekey_would_wrongly_orphan_the_row.
        #
        # Only checked when this call's event_types actually includes GDP —
        # a GDP migration precondition has no bearing on e.g. a CPI-only
        # retirement pass, which can never reach a GDP row regardless (the
        # DELETE below is itself scoped to event_types).
        #
        # Deliberately NOT scoped by ``source``: the migration's own SQL has
        # no source filter (it re-keys every GDP row, SEED or FRED-sourced —
        # see migrations_sql.py), so a stale-format row of ANY source is
        # equally valid proof the migration hasn't run against this
        # database. This is a database-state precondition check, not a
        # "what would this call delete" check.
        #
        # Runs in this same session, immediately before the DELETE below,
        # with no commit in between — so there's no transactional gap for
        # another process to insert/mutate a legacy row between the check
        # and the delete.
        if EventType.GDP.value in event_types:
            stale_gdp_stmt = select(func.count(EconomicEvent.id)).where(
                EconomicEvent.event_type == EventType.GDP.value,
                EconomicEvent.recurrence_key.op("~")(
                    _LEGACY_GDP_RECURRENCE_KEY_PATTERN
                ),
            )
            stale_gdp_count = (await self.db.execute(stale_gdp_stmt)).scalar() or 0
            if stale_gdp_count:
                raise MacroKeyMigrationPendingError(
                    "refusing to retire orphaned macro events: "
                    f"{stale_gdp_count} GDP row(s) still carry pre-migration "
                    "recurrence keys (format 'gdp_YYYY_MM', no estimate-ordinal "
                    "suffix) — run `alembic upgrade head` first (migration "
                    "20260723_001_regrain_gdp_recurrence_keys must re-key them "
                    "before this retirement pass is safe to run)"
                )

        stmt = delete(EconomicEvent).where(
            EconomicEvent.source == source,
            EconomicEvent.event_type.in_(event_types),
            EconomicEvent.recurrence_key.is_not(None),
            EconomicEvent.recurrence_key.not_in(current_keys),
        )
        result = await self.db.execute(stmt)
        await self.db.commit()
        return result.rowcount

    # -------------------------------------------------------------------------
    # Statistics
    # -------------------------------------------------------------------------

    async def get_stats(self, user_id: uuid.UUID | None = None) -> EventStats:
        """Get event statistics."""
        today = date.today()
        week_end = today + timedelta(days=7)

        # Total events
        total_stmt = select(func.count(EconomicEvent.id))
        total_result = await self.db.execute(total_stmt)
        total = total_result.scalar() or 0

        # Earnings this week
        earnings_stmt = select(func.count(EconomicEvent.id)).where(
            EconomicEvent.event_type == EventType.EARNINGS.value,
            EconomicEvent.event_date >= today,
            EconomicEvent.event_date <= week_end,
        )
        earnings_result = await self.db.execute(earnings_stmt)
        earnings_this_week = earnings_result.scalar() or 0

        # Macro events this week
        macro_types = [t.value for t in MACRO_EVENT_TYPES]
        macro_stmt = select(func.count(EconomicEvent.id)).where(
            EconomicEvent.event_type.in_(macro_types),
            EconomicEvent.event_date >= today,
            EconomicEvent.event_date <= week_end,
        )
        macro_result = await self.db.execute(macro_stmt)
        macro_this_week = macro_result.scalar() or 0

        # Next FOMC
        fomc_stmt = (
            select(EconomicEvent.event_date)
            .where(
                EconomicEvent.event_type == EventType.FOMC.value,
                EconomicEvent.event_date >= today,
            )
            .order_by(EconomicEvent.event_date)
            .limit(1)
        )
        fomc_result = await self.db.execute(fomc_stmt)
        next_fomc = fomc_result.scalar_one_or_none()

        # Watchlist earnings upcoming
        watchlist_earnings = 0
        if user_id:
            equity_ids = await self._get_watchlist_equity_ids(user_id)
            if equity_ids:
                watch_stmt = select(func.count(EconomicEvent.id)).where(
                    EconomicEvent.event_type == EventType.EARNINGS.value,
                    EconomicEvent.equity_id.in_(equity_ids),
                    EconomicEvent.event_date >= today,
                    EconomicEvent.event_date <= week_end,
                )
                watch_result = await self.db.execute(watch_stmt)
                watchlist_earnings = watch_result.scalar() or 0

        return EventStats(
            total_events=total,
            earnings_this_week=earnings_this_week,
            macro_events_this_week=macro_this_week,
            next_fomc_date=next_fomc,
            watchlist_earnings_upcoming=watchlist_earnings,
        )

    # -------------------------------------------------------------------------
    # Private Helpers
    # -------------------------------------------------------------------------

    async def _to_response(self, event: EconomicEvent) -> EconomicEventResponse:
        """Convert model to response with enriched data."""
        equity_brief = None
        if event.equity:
            equity_brief = EquityBrief(
                id=event.equity.id,
                symbol=event.equity.symbol,
                name=event.equity.name,
            )

        return EconomicEventResponse(
            id=event.id,
            event_type=EventTypeSchema(event.event_type),
            equity_id=event.equity_id,
            user_id=event.user_id,
            event_date=event.event_date,
            event_time=event.event_time,
            all_day=event.all_day,
            title=event.title,
            description=event.description,
            actual_value=event.actual_value,
            forecast_value=event.forecast_value,
            previous_value=event.previous_value,
            importance=EventImportance(event.importance),
            source=EventSource(event.source),
            is_confirmed=event.is_confirmed,
            recurrence_key=event.recurrence_key,
            created_at=event.created_at,
            updated_at=event.updated_at,
            equity=equity_brief,
        )

    async def _get_watchlist_equity_ids(
        self, user_id: uuid.UUID | None, watchlist_id: int | None = None
    ) -> list[int]:
        """Get equity IDs from user's watchlist(s)."""
        if not user_id:
            return []

        stmt = (
            select(WatchlistItem.equity_id)
            .join(Watchlist)
            .where(Watchlist.user_id == user_id)
        )
        if watchlist_id:
            stmt = stmt.where(Watchlist.id == watchlist_id)

        result = await self.db.execute(stmt)
        return [row[0] for row in result.all() if row[0] is not None]

    async def _get_equity_by_symbol(self, symbol: str) -> Equity | None:
        """Get equity by symbol."""
        stmt = select(Equity).where(Equity.symbol == symbol.upper())
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def _get_or_create_equity(self, symbol: str) -> Equity | None:
        """Get or create equity by symbol. Delegates to EquityService."""
        return await self.equity_service.get_or_create_equity(symbol)

    async def _supersede_stale_earnings(
        self, equity_id: int, symbol: str, yahoo_date: date
    ) -> bool:
        """Reconcile future earnings rows with Yahoo's current next date.

        Returns True if the caller should go on to upsert Yahoo's row, False
        if a non-Yahoo row blocks it. Rows dated today or later are planned over
        (see ``plan_earnings_supersede``: today's row is never moved or deleted),
        so history is never touched.
        """
        today = date.today()
        if yahoo_date < today:
            return True  # stale Yahoo data; nothing to supersede
        stmt = select(EconomicEvent).where(
            EconomicEvent.equity_id == equity_id,
            EconomicEvent.event_type == EventType.EARNINGS.value,
            EconomicEvent.event_date >= today,
        )
        rows = list((await self.db.execute(stmt)).scalars().all())
        plan = plan_earnings_supersede(rows, yahoo_date, today)

        if plan.blocked_by:
            for row in plan.delete:
                await self.db.delete(row)
            if plan.delete:
                await self.db.flush()
            if plan.manual_mismatch:
                logger.warning(
                    "Earnings date mismatch for %s: %s row on %s disagrees with "
                    "Yahoo (%s); leaving the row untouched and not adding Yahoo's date",
                    symbol,
                    plan.blocked_by[0].source,
                    ", ".join(r.event_date.isoformat() for r in plan.blocked_by),
                    yahoo_date.isoformat(),
                )
            return False

        if plan.move:
            plan.move.event_date = yahoo_date  # in place: keeps the row id
        for row in plan.delete:
            await self.db.delete(row)
        if plan.move or plan.delete:
            await self.db.flush()
            logger.info(
                "Superseded stale earnings for %s -> %s (moved=%s, deleted=%d)",
                symbol,
                yahoo_date.isoformat(),
                bool(plan.move),
                len(plan.delete),
            )
        return True

    async def _upsert_equity_event(
        self,
        equity_id: int,
        event_type: str,
        event_date: date,
        title: str,
        importance: str = "medium",
        is_confirmed: bool = True,
        actual_value: float | None = None,
        description: str | None = None,
    ) -> EconomicEvent | None:
        """Create or update an equity event (upsert by unique constraint)."""
        # Check if exists
        stmt = select(EconomicEvent).where(
            EconomicEvent.equity_id == equity_id,
            EconomicEvent.event_type == event_type,
            EconomicEvent.event_date == event_date,
        )
        result = await self.db.execute(stmt)
        existing = result.scalar_one_or_none()

        if existing:
            # Update if changed
            existing.title = title
            existing.importance = importance
            existing.is_confirmed = is_confirmed
            existing.source = EventSource.YAHOO.value
            if event_type == EventType.EARNINGS.value:
                existing.description = description  # clears a stale window note
            if actual_value is not None:
                existing.actual_value = actual_value
            await self.db.commit()
            await self.db.refresh(existing)
            return existing
        else:
            # Create new
            event = EconomicEvent(
                event_type=event_type,
                equity_id=equity_id,
                event_date=event_date,
                title=title,
                importance=importance,
                source=EventSource.YAHOO.value,
                is_confirmed=is_confirmed,
                actual_value=actual_value,
                description=description,
            )
            self.db.add(event)
            await self.db.commit()
            await self.db.refresh(event)
            return event
