"""Reading the record of setting changes. The database writes it."""

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.setting_change import SettingChange
from app.schemas.setting_change import SettingChangeResponse

PAGE_SIZE = 50


class SettingChangeService:
    def __init__(self, db: AsyncSession, user_id: uuid.UUID) -> None:
        self.db = db
        self.user_id = user_id

    async def list_changes(
        self,
        *,
        symbol: str | None = None,
        object_type: str | None = None,
        object_id: int | None = None,
        actions: Sequence[str] | None = None,
        since: datetime | None = None,
        page: int = 1,
    ) -> tuple[list[SettingChangeResponse], int]:
        """One page, newest first, and the number of matching records.

        The caller sees their own records and those without an owner, the rule
        watchlists and the playbook follow.
        """
        conditions = [
            or_(
                SettingChange.user_id == self.user_id,
                SettingChange.user_id.is_(None),
            )
        ]
        if symbol is not None:
            conditions.append(SettingChange.symbol == symbol.strip().upper())
        if object_type is not None:
            conditions.append(SettingChange.object_type == object_type)
        if object_id is not None:
            conditions.append(SettingChange.object_id == object_id)
        if actions:
            conditions.append(SettingChange.action.in_(actions))
        if since is not None:
            conditions.append(SettingChange.changed_at >= since)

        total = await self.db.scalar(
            select(func.count()).select_from(SettingChange).where(*conditions)
        )
        rows = await self.db.scalars(
            select(SettingChange)
            .where(*conditions)
            .order_by(SettingChange.id.desc())
            .limit(PAGE_SIZE)
            .offset((page - 1) * PAGE_SIZE)
        )
        return [SettingChangeResponse.model_validate(row) for row in rows], total or 0
