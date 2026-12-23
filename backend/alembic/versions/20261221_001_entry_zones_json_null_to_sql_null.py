"""Store absent watchlist entry zones as SQL NULL, not JSON null

``watchlist_items.entry_zones`` is JSONB. Until now the model wrote a Python
``None`` as the JSON value ``null``, so an item added with no zones held JSON
null, and SQL ``IS NOT NULL`` treats that as a value. The model now sets
``none_as_null=True``; this backfills the rows written before it, so every
item with no zones reads the same in SQL.

Data only: no schema change.

Revision ID: 20261221_001
Revises: 20260930_001
Create Date: 2026-12-21

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261221_001"
down_revision: str | None = "20260930_001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE watchlist_items SET entry_zones = NULL "
        "WHERE jsonb_typeof(entry_zones) = 'null'"
    )


def downgrade() -> None:
    # Nothing to undo. After the model change the application reads SQL NULL
    # and JSON null the same (both mean "no zones"), and the pack filter
    # treats both as absent, so restoring JSON null would change nothing a
    # reader can see.
    pass
