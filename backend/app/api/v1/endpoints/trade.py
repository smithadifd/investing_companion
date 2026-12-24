"""Trade API endpoints."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_not_demo
from app.db.models.trade import TradeType
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.cash import NavSummary
from app.schemas.common import (
    DataResponse,
    ListResponse,
    PaginatedMeta,
    ResponseMeta,
)
from app.schemas.trade import (
    PerformanceReport,
    PortfolioSummary,
    PositionSizeRequest,
    PositionSizeResponse,
    PositionSummary,
    TradeCreate,
    TradePairResponse,
    TradeResponse,
    TradeUpdate,
)
from app.services.nav import NavService
from app.services.trade import SyntheticAdoptionConflictError, TradeService

router = APIRouter()


def get_trade_service(db: AsyncSession = Depends(get_db)) -> TradeService:
    """Dependency to get trade service instance."""
    return TradeService(db)


def get_nav_service(db: AsyncSession = Depends(get_db)) -> NavService:
    """Dependency to get the NAV service instance."""
    return NavService(db)


@router.get("", response_model=ListResponse[TradeResponse])
async def list_trades(
    equity_id: int | None = Query(None, description="Filter by equity ID"),
    trade_type: TradeType | None = Query(None, description="Filter by trade type"),
    start_date: datetime | None = Query(
        None, description="Filter trades after this date"
    ),
    end_date: datetime | None = Query(
        None, description="Filter trades before this date"
    ),
    account_id: int | None = Query(None, description="Filter by account ID"),
    unassigned: bool = Query(False, description="Only trades with no account"),
    limit: int = Query(100, ge=1, le=500, description="Max results to return"),
    offset: int = Query(0, ge=0, description="Number of results to skip"),
    current_user: User = Depends(get_current_user),
    service: TradeService = Depends(get_trade_service),
) -> ListResponse[TradeResponse]:
    """
    List trades for the authenticated user.

    Supports filtering by equity, trade type, date range, and account.
    Results are ordered by execution date, newest first.
    """
    trades, total = await service.list_trades(
        user_id=current_user.id,
        equity_id=equity_id,
        trade_type=trade_type,
        start_date=start_date,
        end_date=end_date,
        account_id=account_id,
        unassigned=unassigned,
        limit=limit,
        offset=offset,
    )

    meta = PaginatedMeta(
        total=total,
        page=offset // limit + 1,
        per_page=limit,
        pages=max(1, -(-total // limit)),
    )

    return ListResponse(data=trades, meta=meta)


@router.post(
    "", response_model=DataResponse[TradeResponse], status_code=status.HTTP_201_CREATED
)
async def create_trade(
    data: TradeCreate,
    _demo_guard: None = Depends(require_not_demo),
    current_user: User = Depends(get_current_user),
    service: TradeService = Depends(get_trade_service),
) -> DataResponse[TradeResponse]:
    """
    Create a new trade.

    Provide either `equity_id` or `symbol` to identify the equity.
    P&L pairs are automatically calculated using FIFO matching.
    """
    if not data.equity_id and not data.symbol:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Either equity_id or symbol must be provided",
        )

    trade = await service.create_trade(current_user.id, data)

    if not trade:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not create trade. Equity not found.",
        )

    return DataResponse(data=trade, meta=ResponseMeta.now())


@router.get("/portfolio", response_model=DataResponse[PortfolioSummary])
async def get_portfolio(
    by_account: bool = Query(
        False, description="Split positions per (account, equity) with account context"
    ),
    include_quotes: bool = Query(True, description="Include current prices"),
    current_user: User = Depends(get_current_user),
    service: TradeService = Depends(get_trade_service),
) -> DataResponse[PortfolioSummary]:
    """
    Get portfolio summary with all current positions.

    Includes total invested, current value, unrealized P&L, and realized P&L.
    Current prices are fetched for unrealized P&L calculation. With
    `by_account`, the same ticker in two accounts is two distinct positions.
    `unpriced_count` says how many open positions the totals leave out; when no
    open position has a price, `current_value`, `total_unrealized_pnl` and
    `day_change` are null. With `include_quotes=false` no price is asked for, and
    every field that needs one is null.
    """
    portfolio = await service.get_portfolio_view(
        current_user.id, by_account=by_account, with_quotes=include_quotes
    )
    return DataResponse(data=portfolio, meta=ResponseMeta.now())


@router.get("/nav", response_model=DataResponse[NavSummary])
async def get_nav(
    account_id: int | None = Query(
        None,
        description=(
            "Account to value. Omit for the whole ledger (every account plus "
            "the unassigned trade bucket)"
        ),
    ),
    current_user: User = Depends(get_current_user),
    service: NavService = Depends(get_nav_service),
) -> DataResponse[NavSummary]:
    """
    Get net asset value and total return for one account, or for everything.

    A separate surface from `/portfolio` on purpose: the cash fold and the
    per-position open-lot walks behind this response are work the dashboard's
    hot path must not pay for on every render.

    The headline is `total_return_amount` — absolute dollars, unambiguous.
    `total_return_percent` divides it by net contributions and is NOT a
    time-weighted return; it is null when there are no contributions to divide
    by.

    `is_estimated` is true whenever an input is missing (a failed quote, an
    opening balance from before the cash ledger's coverage begins, or a FIFO
    ledger that disagrees with itself), with one entry in `estimate_reasons`
    per gap. A missing input is never silently read as zero.
    """
    nav = await service.get_nav(current_user.id, account_id)

    if nav is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Account not found",
        )

    return DataResponse(data=nav, meta=ResponseMeta.now())


@router.get("/performance", response_model=DataResponse[PerformanceReport])
async def get_performance(
    start_date: datetime | None = Query(
        None, description="Start of performance period"
    ),
    end_date: datetime | None = Query(None, description="End of performance period"),
    current_user: User = Depends(get_current_user),
    service: TradeService = Depends(get_trade_service),
) -> DataResponse[PerformanceReport]:
    """
    Get trading performance analytics.

    Returns win rate, average gain/loss, profit factor, streaks, and
    performance breakdown by sector and equity.
    """
    report = await service.get_performance(
        user_id=current_user.id,
        start_date=start_date,
        end_date=end_date,
    )
    return DataResponse(data=report, meta=ResponseMeta.now())


@router.get("/pairs", response_model=DataResponse[list[TradePairResponse]])
async def get_trade_pairs(
    equity_id: int | None = Query(None, description="Filter by equity ID"),
    limit: int = Query(100, ge=1, le=500, description="Max results to return"),
    current_user: User = Depends(get_current_user),
    service: TradeService = Depends(get_trade_service),
) -> DataResponse[list[TradePairResponse]]:
    """
    Get trade pairs (matched open/close trades).

    Shows how trades were matched using FIFO method, with realized P&L for each pair.
    """
    pairs = await service.get_trade_pairs(
        user_id=current_user.id,
        equity_id=equity_id,
        limit=limit,
    )
    return DataResponse(data=pairs, meta=ResponseMeta.now())


@router.post("/position-size", response_model=DataResponse[PositionSizeResponse])
async def calculate_position_size(
    request: PositionSizeRequest,
    current_user: User = Depends(get_current_user),
    service: TradeService = Depends(get_trade_service),
) -> DataResponse[PositionSizeResponse]:
    """
    Calculate recommended position size based on risk parameters.

    Uses the fixed risk method: Position Size = (Account × Risk%) / (Entry - Stop)
    """
    result = service.calculate_position_size(request)
    return DataResponse(data=result, meta=ResponseMeta.now())


@router.get("/positions/{equity_id}", response_model=DataResponse[PositionSummary])
async def get_position(
    equity_id: int,
    current_user: User = Depends(get_current_user),
    service: TradeService = Depends(get_trade_service),
) -> DataResponse[PositionSummary]:
    """
    Get current position for a specific equity.

    Returns quantity held, average cost basis, and unrealized P&L.
    """
    position = await service.get_position(current_user.id, equity_id)

    if not position:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No position found for this equity",
        )

    return DataResponse(data=position, meta=ResponseMeta.now())


@router.get("/{trade_id}", response_model=DataResponse[TradeResponse])
async def get_trade(
    trade_id: int,
    current_user: User = Depends(get_current_user),
    service: TradeService = Depends(get_trade_service),
) -> DataResponse[TradeResponse]:
    """Get a single trade by ID."""
    trade = await service.get_trade(trade_id, current_user.id)

    if not trade:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Trade not found",
        )

    return DataResponse(data=trade, meta=ResponseMeta.now())


@router.put("/{trade_id}", response_model=DataResponse[TradeResponse])
async def update_trade(
    trade_id: int,
    data: TradeUpdate,
    _demo_guard: None = Depends(require_not_demo),
    current_user: User = Depends(get_current_user),
    service: TradeService = Depends(get_trade_service),
) -> DataResponse[TradeResponse]:
    """
    Update a trade.

    P&L pairs are automatically recalculated after the update.
    """
    try:
        trade = await service.update_trade(trade_id, current_user.id, data)
    except SyntheticAdoptionConflictError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)
        )

    if not trade:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Trade not found",
        )

    return DataResponse(data=trade, meta=ResponseMeta.now())


@router.post("/{trade_id}/detach", response_model=DataResponse[TradeResponse])
async def detach_trade(
    trade_id: int,
    _demo_guard: None = Depends(require_not_demo),
    current_user: User = Depends(get_current_user),
    service: TradeService = Depends(get_trade_service),
) -> DataResponse[TradeResponse]:
    """Detach a synthetic (adoption) trade into an ordinary manual trade (§2).

    Clears ``is_synthetic``/``source_import_run_id`` so the row can then be
    edited. Idempotent: detaching an already-detached / non-synthetic trade is
    a no-op 200. 404 when the trade isn't the user's.
    """
    trade = await service.detach_trade(trade_id, current_user.id)
    if not trade:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Trade not found",
        )
    return DataResponse(data=trade, meta=ResponseMeta.now())


@router.delete("/{trade_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_trade(
    trade_id: int,
    _demo_guard: None = Depends(require_not_demo),
    current_user: User = Depends(get_current_user),
    service: TradeService = Depends(get_trade_service),
) -> None:
    """
    Delete a trade.

    P&L pairs are automatically recalculated after deletion.
    """
    deleted = await service.delete_trade(trade_id, current_user.id)

    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Trade not found",
        )
