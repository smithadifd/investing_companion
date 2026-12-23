"""The record of changes to levels, alerts and playbook entries.

Rows are written by database triggers (``app.db.setting_changes_sql``), in the
transaction of the change itself. The application only reads them; nothing
updates or removes a row.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Index, Integer, String, event, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.setting_changes_sql import CREATE_FUNCTIONS_SQL, CREATE_TRIGGERS_SQL


class SettingChange(Base):
    """One change of one object, with the changed fields and the writer."""

    __tablename__ = "setting_changes"

    # The order of the changes. ``changed_at`` is the start of the transaction.
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # No foreign key on the owner or the object: the record outlives both, and
    # a key could refuse the record of a deletion. NULL for an old watchlist or
    # playbook entry without an owner.
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    object_type: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # watchlist_item, alert, trigger
    object_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # The name (an item: its watchlist) and the stock at that time. When the
    # parent was already gone, those of the object's last record.
    label: Mapped[str | None] = mapped_column(String(100))
    symbol: Mapped[str | None] = mapped_column(String(20))
    action: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # baseline, created, changed, deleted
    # {"target_price": {"old": "50.00", "new": "45.00"}}; for a long note only
    # {"thesis": {"changed": true}}.
    changes: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # Watchlist items and alerts only.
    revision_before: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    revision_after: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    actor_kind: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # web, token, unknown
    actor_name: Mapped[str | None] = mapped_column(String(100))

    __table_args__ = (
        Index("idx_setting_changes_user", "user_id", "id"),
        Index("idx_setting_changes_object", "object_type", "object_id", "id"),
    )

    def __repr__(self) -> str:
        return (
            f"<SettingChange(id={self.id}, {self.action} "
            f"{self.object_type}={self.object_id})>"
        )


@event.listens_for(Base.metadata, "after_create")
def _create_functions_and_triggers(
    target: Any, connection: Connection, tables: Any = None, **kw: Any
) -> None:
    """Give a schema built with ``create_all`` what the migration gives it."""
    if SettingChange.__table__ not in (tables or ()):
        return
    for statement in (*CREATE_FUNCTIONS_SQL, *CREATE_TRIGGERS_SQL):
        connection.exec_driver_sql(statement)
