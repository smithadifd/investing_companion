"""Watchlist service - business logic for watchlist operations."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models.alert import Alert
from app.db.models.equity import Equity
from app.db.models.watchlist import Watchlist, WatchlistItem
from app.schemas.equity import QuoteResponse
from app.schemas.watchlist import (
    AllWatchlistMovers,
    EntryZone,
    MoverItem,
    SymbolWatchlistItem,
    WatchlistCreate,
    WatchlistExport,
    WatchlistExportItem,
    WatchlistImport,
    WatchlistItemCreate,
    WatchlistItemEquity,
    WatchlistItemResponse,
    WatchlistItemUpdate,
    WatchlistResponse,
    WatchlistSummary,
    WatchlistUpdate,
)
from app.services.entry_zones import build_zone_statuses, parse_zones
from app.services.equity import EquityService
from app.services.price_history import StoredClose, latest_closes


def _zones_to_json(zones: list[EntryZone] | None) -> list | None:
    """Serialize zones for JSONB storage (Decimal bounds become strings)."""
    if not zones:
        return None
    return [z.model_dump(mode="json") for z in zones]


def _changed_tiers(old: list[EntryZone], new: list[EntryZone]) -> set[str]:
    """Tiers whose bounds differ between two zone lists.

    Bounds are compared as numbers (50.0 equals a stored "50"). A tier that is
    in only one of the lists counts as changed, so one that is removed and
    added again does not keep its old state.
    """
    old_bounds = {z.tier: (z.low, z.high) for z in old}
    new_bounds = {z.tier: (z.low, z.high) for z in new}
    return {
        tier
        for tier in old_bounds.keys() | new_bounds.keys()
        if old_bounds.get(tier) != new_bounds.get(tier)
    }


def _item_response(
    item: WatchlistItem,
    equity: Equity,
    quote: QuoteResponse | None,
    closes: dict[int, StoredClose],
) -> WatchlistItemResponse:
    """Build an item response with zone statuses from the quote price.

    ``closes`` must have been read for this equity (``latest_closes``): an
    empty close in the answer means that no price is stored.
    """
    stored = closes.get(equity.id)
    zones = parse_zones(item.entry_zones)
    price = Decimal(str(quote.price)) if quote and quote.price is not None else None
    return WatchlistItemResponse(
        id=item.id,
        watchlist_id=item.watchlist_id,
        equity_id=item.equity_id,
        notes=item.notes,
        target_price=item.target_price,
        thesis=item.thesis,
        track_calendar=item.track_calendar,
        entry_zones=zones,
        zone_statuses=build_zone_statuses(price, zones),
        catalyst_tags=item.catalyst_tags or [],
        added_at=item.added_at,
        equity=WatchlistItemEquity.model_validate(equity),
        quote=quote,
        latest_close=stored.close if stored else None,
        latest_close_at=stored.at if stored else None,
    )


class WatchlistService:
    """Service for watchlist-related operations."""

    def __init__(self, db: AsyncSession, user_id: uuid.UUID | None = None) -> None:
        self.db = db
        self.user_id = user_id
        self.equity_service = EquityService(db)

    def _owned(self):
        """Ownership predicate: the caller's rows plus legacy/global (NULL) rows.

        ``user_id is None`` is a system/background context (e.g. the Celery
        briefings) and applies no per-user restriction. A set ``user_id``
        restricts to that owner's watchlists plus legacy NULL rows created
        before tenant isolation. Returns None when unscoped.
        """
        if self.user_id is None:
            return None
        return or_(Watchlist.user_id == self.user_id, Watchlist.user_id.is_(None))

    def _scope(self, stmt):
        """Apply the ownership predicate to a Watchlist query when scoped."""
        predicate = self._owned()
        return stmt if predicate is None else stmt.where(predicate)

    async def list_watchlists(self) -> list[WatchlistSummary]:
        """List all watchlists with item counts."""
        stmt = (
            select(
                Watchlist,
                func.count(WatchlistItem.id).label("item_count"),
            )
            .outerjoin(WatchlistItem, Watchlist.id == WatchlistItem.watchlist_id)
            .group_by(Watchlist.id)
            .order_by(Watchlist.is_default.desc(), Watchlist.name)
        )
        stmt = self._scope(stmt)
        result = await self.db.execute(stmt)
        rows = result.all()

        return [
            WatchlistSummary(
                id=row.Watchlist.id,
                name=row.Watchlist.name,
                description=row.Watchlist.description,
                is_default=row.Watchlist.is_default,
                item_count=row.item_count,
                created_at=row.Watchlist.created_at,
                updated_at=row.Watchlist.updated_at,
            )
            for row in rows
        ]

    async def get_watchlist(
        self, watchlist_id: int, include_quotes: bool = True
    ) -> WatchlistResponse | None:
        """Get a watchlist with all items and optionally current quotes."""
        stmt = (
            select(Watchlist)
            .options(selectinload(Watchlist.items).selectinload(WatchlistItem.equity))
            .where(Watchlist.id == watchlist_id)
        )
        result = await self.db.execute(self._scope(stmt))
        watchlist = result.scalar_one_or_none()

        if not watchlist:
            return None

        closes = await latest_closes(
            self.db, {item.equity.id for item in watchlist.items}
        )
        items = []
        for item in watchlist.items:
            quote = None
            if include_quotes:
                quote = await self.equity_service.get_quote(item.equity.symbol)

            items.append(_item_response(item, item.equity, quote, closes))

        return WatchlistResponse(
            id=watchlist.id,
            name=watchlist.name,
            description=watchlist.description,
            is_default=watchlist.is_default,
            items=items,
            created_at=watchlist.created_at,
            updated_at=watchlist.updated_at,
        )

    async def items_for_symbol(self, symbol: str) -> list[SymbolWatchlistItem]:
        """Every item for ``symbol`` across the caller's watchlists (read-only).

        One quote is fetched for the symbol and shared by every item, so the
        zone statuses agree across lists. A symbol on no watchlist (or one the
        app has never seen) returns an empty list.
        """
        stmt = (
            select(WatchlistItem, Watchlist.name)
            .join(Watchlist, Watchlist.id == WatchlistItem.watchlist_id)
            .join(Equity, Equity.id == WatchlistItem.equity_id)
            .options(selectinload(WatchlistItem.equity))
            .where(Equity.symbol == symbol.strip().upper())
            .order_by(Watchlist.is_default.desc(), Watchlist.name, WatchlistItem.id)
        )
        rows = (await self.db.execute(self._scope(stmt))).all()
        if not rows:
            return []

        equity = rows[0][0].equity
        quote = await self.equity_service.get_quote(equity.symbol)
        closes = await latest_closes(self.db, {equity.id})
        return [
            SymbolWatchlistItem.model_validate(
                {
                    **_item_response(item, item.equity, quote, closes).model_dump(),
                    "watchlist_name": watchlist_name,
                }
            )
            for item, watchlist_name in rows
        ]

    async def create_watchlist(self, data: WatchlistCreate) -> WatchlistResponse:
        """Create a new watchlist."""
        # If this is marked as default, unset any existing default
        if data.is_default:
            await self._unset_default_watchlist()

        watchlist = Watchlist(
            name=data.name,
            description=data.description,
            is_default=data.is_default,
            user_id=self.user_id,
        )
        self.db.add(watchlist)
        await self.db.commit()
        await self.db.refresh(watchlist)

        return WatchlistResponse(
            id=watchlist.id,
            name=watchlist.name,
            description=watchlist.description,
            is_default=watchlist.is_default,
            items=[],
            created_at=watchlist.created_at,
            updated_at=watchlist.updated_at,
        )

    async def update_watchlist(
        self, watchlist_id: int, data: WatchlistUpdate
    ) -> WatchlistResponse | None:
        """Update a watchlist."""
        stmt = select(Watchlist).where(Watchlist.id == watchlist_id)
        result = await self.db.execute(self._scope(stmt))
        watchlist = result.scalar_one_or_none()

        if not watchlist:
            return None

        if data.name is not None:
            watchlist.name = data.name
        if data.description is not None:
            watchlist.description = data.description
        if data.is_default is not None:
            if data.is_default:
                await self._unset_default_watchlist()
            watchlist.is_default = data.is_default

        await self.db.commit()
        await self.db.refresh(watchlist)

        return await self.get_watchlist(watchlist_id, include_quotes=False)

    async def delete_watchlist(self, watchlist_id: int) -> bool:
        """Delete a watchlist and all its items."""
        stmt = select(Watchlist).where(Watchlist.id == watchlist_id)
        result = await self.db.execute(self._scope(stmt))
        watchlist = result.scalar_one_or_none()

        if not watchlist:
            return False

        await self.db.delete(watchlist)
        await self.db.commit()
        return True

    async def add_item(
        self, watchlist_id: int, data: WatchlistItemCreate
    ) -> WatchlistItemResponse | None:
        """Add an equity to a watchlist."""
        # Verify watchlist exists and is owned by the caller
        stmt = select(Watchlist).where(Watchlist.id == watchlist_id)
        result = await self.db.execute(self._scope(stmt))
        watchlist = result.scalar_one_or_none()
        if not watchlist:
            return None

        # Get or resolve equity
        equity = None
        if data.equity_id:
            stmt = select(Equity).where(Equity.id == data.equity_id)
            result = await self.db.execute(stmt)
            equity = result.scalar_one_or_none()
        elif data.symbol:
            equity = await self.equity_service.get_or_create_equity(data.symbol)

        if not equity:
            return None

        # Create watchlist item
        item = WatchlistItem(
            watchlist_id=watchlist_id,
            equity_id=equity.id,
            notes=data.notes,
            target_price=data.target_price,
            thesis=data.thesis,
            entry_zones=_zones_to_json(data.entry_zones),
            catalyst_tags=data.catalyst_tags or None,
        )

        try:
            self.db.add(item)
            await self.db.commit()
            await self.db.refresh(item)
        except IntegrityError:
            await self.db.rollback()
            # Item already exists - could update it or return error
            return None

        quote = await self.equity_service.get_quote(equity.symbol)
        closes = await latest_closes(self.db, {equity.id})

        return _item_response(item, equity, quote, closes)

    async def update_item(
        self, watchlist_id: int, item_id: int, data: WatchlistItemUpdate
    ) -> WatchlistItemResponse | None:
        """Update a watchlist item's notes, target price, or thesis."""
        # Enforce ownership of the parent watchlist before touching its items
        if not await self.db.scalar(
            self._scope(select(Watchlist.id).where(Watchlist.id == watchlist_id))
        ):
            return None
        stmt = (
            select(WatchlistItem)
            .options(selectinload(WatchlistItem.equity))
            .where(
                WatchlistItem.id == item_id,
                WatchlistItem.watchlist_id == watchlist_id,
            )
        )
        result = await self.db.execute(stmt)
        item = result.scalar_one_or_none()

        if not item:
            return None

        # exclude_unset semantics: explicit null clears, omitted leaves as-is
        if "notes" in data.model_fields_set:
            item.notes = data.notes
        if "target_price" in data.model_fields_set:
            item.target_price = data.target_price
        if "thesis" in data.model_fields_set:
            item.thesis = data.thesis
        if data.track_calendar is not None:
            item.track_calendar = data.track_calendar
        # exclude_unset semantics: an explicit null (or []) clears the zones,
        # an omitted field leaves them unchanged (the tier:null PUT lesson)
        if "entry_zones" in data.model_fields_set:
            await self._drop_tier_state(
                item.id,
                _changed_tiers(parse_zones(item.entry_zones), data.entry_zones or []),
            )
            item.entry_zones = _zones_to_json(data.entry_zones)
        # exclude_unset semantics: explicit null/[] clears, omitted leaves as-is
        if "catalyst_tags" in data.model_fields_set:
            item.catalyst_tags = data.catalyst_tags or None

        await self.db.commit()
        await self.db.refresh(item)

        quote = await self.equity_service.get_quote(item.equity.symbol)
        closes = await latest_closes(self.db, {item.equity.id})

        return _item_response(item, item.equity, quote, closes)

    async def _drop_tier_state(self, item_id: int, tiers: set[str]) -> None:
        """Drop the stored state of ``tiers`` in every alert on the item.

        That state describes bounds the tier no longer has, so the next check
        must see the tier as new. Inactive alerts are included. The caller
        commits, together with the change to the item.
        """
        if not tiers:
            return
        alerts = await self.db.scalars(
            select(Alert).where(
                Alert.watchlist_item_id == item_id,
                Alert.condition_type == "entry_zone",
            )
        )
        for alert in alerts:
            if alert.zone_state and not tiers.isdisjoint(alert.zone_state):
                # A new dict: an edit in place of plain JSONB is not saved.
                alert.zone_state = {
                    tier: state
                    for tier, state in alert.zone_state.items()
                    if tier not in tiers
                }

    async def remove_item(self, watchlist_id: int, item_id: int) -> bool:
        """Remove an item from a watchlist."""
        # Enforce ownership of the parent watchlist before touching its items
        if not await self.db.scalar(
            self._scope(select(Watchlist.id).where(Watchlist.id == watchlist_id))
        ):
            return False
        stmt = select(WatchlistItem).where(
            WatchlistItem.id == item_id,
            WatchlistItem.watchlist_id == watchlist_id,
        )
        result = await self.db.execute(stmt)
        item = result.scalar_one_or_none()

        if not item:
            return False

        await self.db.delete(item)
        await self.db.commit()
        return True

    async def export_watchlist(self, watchlist_id: int) -> WatchlistExport | None:
        """Export a watchlist to a portable format."""
        stmt = (
            select(Watchlist)
            .options(selectinload(Watchlist.items).selectinload(WatchlistItem.equity))
            .where(Watchlist.id == watchlist_id)
        )
        result = await self.db.execute(self._scope(stmt))
        watchlist = result.scalar_one_or_none()

        if not watchlist:
            return None

        items = [
            WatchlistExportItem(
                symbol=item.equity.symbol,
                name=item.equity.name,
                notes=item.notes,
                target_price=item.target_price,
                thesis=item.thesis,
                entry_zones=parse_zones(item.entry_zones) or None,
                catalyst_tags=item.catalyst_tags,
                track_calendar=item.track_calendar,
                added_at=item.added_at,
            )
            for item in watchlist.items
        ]

        return WatchlistExport(
            name=watchlist.name,
            description=watchlist.description,
            exported_at=datetime.now(timezone.utc),
            items=items,
        )

    async def import_watchlist(self, data: WatchlistImport) -> WatchlistResponse:
        """Import a watchlist from an external format."""
        # Create the watchlist
        watchlist = Watchlist(
            name=data.name,
            description=data.description,
            is_default=False,
            user_id=self.user_id,
        )
        self.db.add(watchlist)
        await self.db.commit()
        await self.db.refresh(watchlist)

        # Add items
        for item_data in data.items:
            equity = await self.equity_service.get_or_create_equity(item_data.symbol)
            if equity:
                item = WatchlistItem(
                    watchlist_id=watchlist.id,
                    equity_id=equity.id,
                    notes=item_data.notes,
                    target_price=item_data.target_price,
                    thesis=item_data.thesis,
                    entry_zones=_zones_to_json(item_data.entry_zones),
                    catalyst_tags=item_data.catalyst_tags or None,
                    track_calendar=(
                        item_data.track_calendar
                        if item_data.track_calendar is not None
                        else True
                    ),
                )
                self.db.add(item)

        await self.db.commit()

        # watchlist.items was already loaded (empty, via selectin) by the
        # db.refresh() above, before any items existed. With
        # expire_on_commit=False the commit above doesn't invalidate that
        # cached collection, and get_watchlist() below resolves the same
        # identity-mapped instance - so without this, it would rebuild the
        # response from the stale, empty items list. Expire just the
        # relationship so get_watchlist()'s selectinload re-fetches it.
        self.db.expire(watchlist, ["items"])

        return await self.get_watchlist(watchlist.id, include_quotes=False)

    async def _unset_default_watchlist(self) -> None:
        """Remove default flag from the caller's existing default watchlist."""
        stmt = select(Watchlist).where(Watchlist.is_default == True)  # noqa: E712
        result = await self.db.execute(self._scope(stmt))
        for watchlist in result.scalars():
            watchlist.is_default = False
        await self.db.commit()

    async def get_all_movers(self, limit: int = 10) -> AllWatchlistMovers:
        """Get top gainers and losers across all watchlists."""
        from decimal import Decimal

        # Get all watchlists with their items
        stmt = select(Watchlist).options(
            selectinload(Watchlist.items).selectinload(WatchlistItem.equity)
        )
        result = await self.db.execute(self._scope(stmt))
        watchlists = result.scalars().all()

        if not watchlists:
            return AllWatchlistMovers()

        # Collect all unique symbols and their watchlist info
        # Use dict to deduplicate by symbol (keep first occurrence)
        symbol_to_info: dict[
            str, tuple[str, int, str]
        ] = {}  # symbol -> (name, watchlist_id, watchlist_name)
        for watchlist in watchlists:
            for item in watchlist.items:
                if item.equity.symbol not in symbol_to_info:
                    symbol_to_info[item.equity.symbol] = (
                        item.equity.name,
                        watchlist.id,
                        watchlist.name,
                    )

        # Fetch quotes for all unique symbols
        movers_data = []
        for symbol, (name, wl_id, wl_name) in symbol_to_info.items():
            quote = await self.equity_service.get_quote(symbol)
            if quote and quote.change_percent is not None:
                movers_data.append(
                    MoverItem(
                        symbol=symbol,
                        name=name,
                        price=Decimal(str(quote.price))
                        if quote.price
                        else Decimal("0"),
                        change=Decimal(str(quote.change))
                        if quote.change
                        else Decimal("0"),
                        change_percent=Decimal(str(quote.change_percent)),
                        watchlist_id=wl_id,
                        watchlist_name=wl_name,
                    )
                )

        # Sort by change percent
        sorted_by_change = sorted(
            movers_data,
            key=lambda x: float(x.change_percent),
            reverse=True,
        )

        # Get top gainers and losers
        gainers = [m for m in sorted_by_change if m.change_percent > 0][:limit]
        losers = [m for m in reversed(sorted_by_change) if m.change_percent < 0][:limit]

        return AllWatchlistMovers(
            gainers=gainers,
            losers=losers,
            total_items=len(symbol_to_info),
            watchlist_count=len(watchlists),
        )
