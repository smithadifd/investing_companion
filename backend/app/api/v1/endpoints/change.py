"""The record of changes to levels, alerts and playbook entries (read-only)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.common import ListResponse, PaginatedMeta
from app.schemas.setting_change import (
    SettingChangeAction,
    SettingChangeObject,
    SettingChangeResponse,
)
from app.services.setting_change import PAGE_SIZE, SettingChangeService

router = APIRouter()


@router.get("", response_model=ListResponse[SettingChangeResponse])
async def list_changes(
    symbol: Annotated[
        str | None, Query(description="Stock at the time of the change")
    ] = None,
    object_type: Annotated[SettingChangeObject | None, Query()] = None,
    object_id: Annotated[int | None, Query(ge=1, le=2**31 - 1)] = None,
    action: Annotated[
        list[SettingChangeAction] | None, Query(description="Repeat for several")
    ] = None,
    since: Annotated[
        AwareDatetime | None, Query(description="With a time zone")
    ] = None,
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ListResponse[SettingChangeResponse]:
    """Recorded changes, newest first, in pages of 50.

    Shows the caller's records and those without an owner.
    """
    changes, total = await SettingChangeService(db, current_user.id).list_changes(
        symbol=symbol,
        object_type=object_type,
        object_id=object_id,
        actions=action,
        since=since,
        page=page,
    )
    meta = PaginatedMeta(
        total=total,
        page=page,
        per_page=PAGE_SIZE,
        pages=max(1, -(-total // PAGE_SIZE)),
    )
    return ListResponse(data=changes, meta=meta)
