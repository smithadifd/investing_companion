"""Record every change to a level, an alert or a playbook entry

Adds ``setting_changes`` and the database triggers that write it, and a
``revision`` on ``watchlist_items`` and ``alerts`` that is replaced when a
setting changes. One baseline row per existing object holds its present values.

The four tables are locked first and at once, or a change between the baseline
and the triggers would be missed. Writes wait until the migration is done: the
new columns make the database rewrite two small tables.

The downgrade drops the table with everything recorded in it. Save it first
(``pg_dump -t setting_changes``) and stop everything that writes.

Revision ID: 20261222_001
Revises: 20261221_001
Create Date: 2026-12-22

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.db.setting_changes_sql import (
    BASELINE_SQL,
    CREATE_FUNCTIONS_SQL,
    CREATE_TRIGGERS_SQL,
    DROP_FUNCTIONS_SQL,
    DROP_TRIGGERS_SQL,
    LOCK_TABLES_SQL,
)

# revision identifiers, used by Alembic.
revision: str = '20261222_001'
down_revision: str | None = '20261221_001'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(LOCK_TABLES_SQL)

    op.create_table(
        'setting_changes',
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column('changed_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('object_type', sa.String(length=20), nullable=False),
        sa.Column('object_id', sa.Integer(), nullable=False),
        sa.Column('label', sa.String(length=100), nullable=True),
        sa.Column('symbol', sa.String(length=20), nullable=True),
        sa.Column('action', sa.String(length=20), nullable=False),
        sa.Column('changes', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('revision_before', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('revision_after', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('actor_kind', sa.String(length=20), nullable=False),
        sa.Column('actor_name', sa.String(length=100), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('idx_setting_changes_user', 'setting_changes', ['user_id', 'id'])
    op.create_index(
        'idx_setting_changes_object', 'setting_changes', ['object_type', 'object_id', 'id']
    )

    for statement in CREATE_FUNCTIONS_SQL:
        op.execute(statement)

    for table in ('watchlist_items', 'alerts'):
        op.add_column(
            table,
            sa.Column(
                'revision',
                postgresql.UUID(as_uuid=True),
                server_default=sa.text('gen_random_uuid()'),
                nullable=False,
            ),
        )

    for statement in (*BASELINE_SQL, *CREATE_TRIGGERS_SQL):
        op.execute(statement)


def downgrade() -> None:
    op.execute(LOCK_TABLES_SQL)
    for statement in (*DROP_TRIGGERS_SQL, *DROP_FUNCTIONS_SQL):
        op.execute(statement)
    op.drop_column('alerts', 'revision')
    op.drop_column('watchlist_items', 'revision')
    op.drop_index('idx_setting_changes_object', table_name='setting_changes')
    op.drop_index('idx_setting_changes_user', table_name='setting_changes')
    op.drop_table('setting_changes')
