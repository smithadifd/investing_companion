"""Schemas for the record of setting changes."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

SettingChangeObject = Literal["watchlist_item", "alert", "trigger"]
SettingChangeAction = Literal["baseline", "created", "changed", "deleted"]


class SettingChangeResponse(BaseModel):
    """One recorded change. ``label`` and ``symbol`` are those of that time."""

    id: int
    changed_at: datetime
    object_type: str
    object_id: int
    label: str | None = None
    symbol: str | None = None
    action: str
    # {"target_price": {"old": "50.00", "new": "45.00"}}; a long note only says
    # {"thesis": {"changed": true}}.
    changes: dict[str, Any]
    actor_kind: str
    actor_name: str | None = None

    model_config = ConfigDict(from_attributes=True)
