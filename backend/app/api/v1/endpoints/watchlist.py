"""Watchlist API endpoints."""


from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_not_demo
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.common import DataResponse, ResponseMeta
from app.schemas.watchlist import (
    AllWatchlistMovers,
    SymbolWatchlistItem,
    WatchlistCreate,
    WatchlistExport,
    WatchlistImport,
    WatchlistItemCreate,
    WatchlistItemResponse,
    WatchlistItemUpdate,
    WatchlistResponse,
    WatchlistSummary,
    WatchlistUpdate,
)
from app.services.watchlist import WatchlistService

router = APIRouter()


@router.get("", response_model=DataResponse[list[WatchlistSummary]])
async def list_watchlists(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataResponse[list[WatchlistSummary]]:
    """List all watchlists."""
    service = WatchlistService(db, current_user.id)
    watchlists = await service.list_watchlists()
    return DataResponse(data=watchlists, meta=ResponseMeta.now())


@router.get("/movers", response_model=DataResponse[AllWatchlistMovers])
async def get_all_movers(
    limit: int = Query(10, ge=1, le=50, description="Max movers per category"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataResponse[AllWatchlistMovers]:
    """Get top gainers and losers across all watchlists."""
    service = WatchlistService(db, current_user.id)
    movers = await service.get_all_movers(limit)
    return DataResponse(data=movers, meta=ResponseMeta.now())


@router.get(
    "/by-symbol/{symbol}",
    response_model=DataResponse[list[SymbolWatchlistItem]],
)
async def list_items_for_symbol(
    symbol: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataResponse[list[SymbolWatchlistItem]]:
    """Every watchlist item for a symbol across the caller's watchlists.

    Read-only, for the equity page's thesis panel. Session auth only: the route
    is deliberately absent from the API-token allow-list, so a token gets 403.
    Registered before ``/{watchlist_id}`` routes so the literal segment wins.
    """
    service = WatchlistService(db, current_user.id)
    items = await service.items_for_symbol(symbol)
    return DataResponse(data=items, meta=ResponseMeta.now())


@router.post("", response_model=DataResponse[WatchlistResponse], status_code=201)
async def create_watchlist(
    data: WatchlistCreate,
    _demo_guard: None = Depends(require_not_demo),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataResponse[WatchlistResponse]:
    """Create a new watchlist."""
    service = WatchlistService(db, current_user.id)
    watchlist = await service.create_watchlist(data)
    return DataResponse(data=watchlist, meta=ResponseMeta.now())


@router.get("/{watchlist_id}", response_model=DataResponse[WatchlistResponse])
async def get_watchlist(
    watchlist_id: int,
    include_quotes: bool = Query(True, description="Include current quotes for items"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataResponse[WatchlistResponse]:
    """Get a watchlist with all items."""
    service = WatchlistService(db, current_user.id)
    watchlist = await service.get_watchlist(watchlist_id, include_quotes=include_quotes)

    if not watchlist:
        raise HTTPException(status_code=404, detail="Watchlist not found")

    return DataResponse(data=watchlist, meta=ResponseMeta.now())


@router.put("/{watchlist_id}", response_model=DataResponse[WatchlistResponse])
async def update_watchlist(
    watchlist_id: int,
    data: WatchlistUpdate,
    _demo_guard: None = Depends(require_not_demo),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataResponse[WatchlistResponse]:
    """Update a watchlist."""
    service = WatchlistService(db, current_user.id)
    watchlist = await service.update_watchlist(watchlist_id, data)

    if not watchlist:
        raise HTTPException(status_code=404, detail="Watchlist not found")

    return DataResponse(data=watchlist, meta=ResponseMeta.now())


@router.delete("/{watchlist_id}", status_code=204)
async def delete_watchlist(
    watchlist_id: int,
    _demo_guard: None = Depends(require_not_demo),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Delete a watchlist."""
    service = WatchlistService(db, current_user.id)
    deleted = await service.delete_watchlist(watchlist_id)

    if not deleted:
        raise HTTPException(status_code=404, detail="Watchlist not found")

    return Response(status_code=204)


@router.post(
    "/{watchlist_id}/items",
    response_model=DataResponse[WatchlistItemResponse],
    status_code=201,
)
async def add_item(
    watchlist_id: int,
    data: WatchlistItemCreate,
    _demo_guard: None = Depends(require_not_demo),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataResponse[WatchlistItemResponse]:
    """Add an equity to a watchlist."""
    if not data.equity_id and not data.symbol:
        raise HTTPException(
            status_code=400,
            detail="Either equity_id or symbol must be provided",
        )

    service = WatchlistService(db, current_user.id)
    item = await service.add_item(watchlist_id, data)

    if not item:
        raise HTTPException(
            status_code=400,
            detail="Could not add item. Watchlist or equity not found, or item already exists.",
        )

    return DataResponse(data=item, meta=ResponseMeta.now())


@router.put(
    "/{watchlist_id}/items/{item_id}",
    response_model=DataResponse[WatchlistItemResponse],
)
async def update_item(
    watchlist_id: int,
    item_id: int,
    data: WatchlistItemUpdate,
    _demo_guard: None = Depends(require_not_demo),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataResponse[WatchlistItemResponse]:
    """Update a watchlist item's notes, target price, or thesis."""
    service = WatchlistService(db, current_user.id)
    item = await service.update_item(watchlist_id, item_id, data)

    if not item:
        raise HTTPException(status_code=404, detail="Watchlist item not found")

    return DataResponse(data=item, meta=ResponseMeta.now())


@router.delete("/{watchlist_id}/items/{item_id}", status_code=204)
async def remove_item(
    watchlist_id: int,
    item_id: int,
    _demo_guard: None = Depends(require_not_demo),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Remove an item from a watchlist."""
    service = WatchlistService(db, current_user.id)
    removed = await service.remove_item(watchlist_id, item_id)

    if not removed:
        raise HTTPException(status_code=404, detail="Watchlist item not found")

    return Response(status_code=204)


@router.get("/{watchlist_id}/export", response_model=WatchlistExport)
async def export_watchlist(
    watchlist_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WatchlistExport:
    """Export a watchlist to JSON format."""
    service = WatchlistService(db, current_user.id)
    export_data = await service.export_watchlist(watchlist_id)

    if not export_data:
        raise HTTPException(status_code=404, detail="Watchlist not found")

    return export_data


@router.post("/import", response_model=DataResponse[WatchlistResponse], status_code=201)
async def import_watchlist(
    data: WatchlistImport,
    _demo_guard: None = Depends(require_not_demo),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DataResponse[WatchlistResponse]:
    """Import a watchlist from JSON format."""
    service = WatchlistService(db, current_user.id)
    watchlist = await service.import_watchlist(data)
    return DataResponse(data=watchlist, meta=ResponseMeta.now())
