"""Record every change to a level, an alert or a playbook entry

Adds ``setting_changes`` and the database triggers that write it, and a
``revision`` on ``watchlist_items`` and ``alerts`` that is replaced when a
setting changes. One baseline row per existing object holds its present values.

The four tables are locked first, one after the other in the order named, or a
change between the baseline and the triggers would be missed. Reads and writes
of these tables wait until the migration is done: the new columns make the
database rewrite two small tables. A transaction of the app that holds one of
the tables and waits for an earlier one can end in a deadlock. PostgreSQL then
stops one side. Everything here is in one transaction, so if the migration was
stopped, nothing of it is left and it can simply be run again.

The SQL is written out below as it was at this revision, and nothing is
imported from ``app``: a fresh install runs this file on tables that do not have
the later columns yet. A later change to the functions or triggers belongs in a
new migration, never in this file.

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

# revision identifiers, used by Alembic.
revision: str = "20261222_001"
down_revision: str | None = "20261221_001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LOCK_TABLES_SQL = "LOCK TABLE watchlist_items, alerts, triggers, trigger_alerts IN ACCESS EXCLUSIVE MODE"

CREATE_FUNCTIONS_SQL = (
    """
CREATE OR REPLACE FUNCTION setting_change_diff(p_type text, p_old jsonb, p_new jsonb)
RETURNS jsonb
LANGUAGE plpgsql
IMMUTABLE
AS $body$
DECLARE
    v_fields jsonb := CAST('{"watchlist_item": {"equity_id": "value", "watchlist_id": "value", "target_price": "number", "entry_zones": "zones", "catalyst_tags": "tags", "track_calendar": "value", "notes": "note", "thesis": "note"}, "alert": {"name": "value", "equity_id": "value", "ratio_id": "value", "watchlist_item_id": "value", "condition_type": "value", "threshold_value": "number", "comparison_period": "value", "is_active": "value", "cooldown_minutes": "value", "confirm_checks": "value", "notes": "note"}, "trigger": {"name": "value", "rule": "value", "action": "value", "tier": "value", "status": "value", "execution_note": "note"}}' AS jsonb) -> p_type;
    v_none jsonb := CAST('null' AS jsonb);
    v_result jsonb := CAST('{}' AS jsonb);
    v_field text;
    v_kind text;
    v_sides jsonb[];
BEGIN
    FOR v_field, v_kind IN SELECT f.key, f.value FROM jsonb_each_text(v_fields) AS f LOOP
        v_sides := ARRAY[
            coalesce(p_old -> v_field, v_none),
            coalesce(p_new -> v_field, v_none)
        ];
        IF v_kind IN ('zones', 'tags') THEN
            FOR i IN 1..2 LOOP
                IF v_sides[i] = CAST('[]' AS jsonb) THEN
                    v_sides[i] := v_none;
                ELSIF v_kind = 'zones' AND jsonb_typeof(v_sides[i]) = 'array' THEN
                    IF NOT EXISTS (
                        SELECT 1 FROM jsonb_array_elements(v_sides[i]) AS z(zone)
                        WHERE jsonb_typeof(z.zone) <> 'object'
                           OR jsonb_typeof(z.zone -> 'tier') IS DISTINCT FROM 'string'
                    ) THEN
                        v_sides[i] := (
                            SELECT jsonb_agg(
                                z.zone || (
                                    SELECT jsonb_object_agg(b.name, CASE
                                        WHEN b.bound IS NULL THEN v_none
                                        WHEN jsonb_typeof(b.bound) IN ('string', 'number')
                                         AND (b.bound #>> CAST('{}' AS text[])) ~
                                             '^[+-]?([0-9]{1,40}([.][0-9]{0,40})?|[.][0-9]{1,40})([eE][+-]?[0-9]{1,2})?$'
                                        THEN to_jsonb(CAST(trim_scale(CAST(
                                            b.bound #>> CAST('{}' AS text[]) AS numeric
                                        )) AS text))
                                        ELSE b.bound
                                    END)
                                    FROM (VALUES
                                        ('low', z.zone -> 'low'),
                                        ('high', z.zone -> 'high')
                                    ) AS b(name, bound)
                                )
                                ORDER BY z.place
                            )
                            FROM jsonb_array_elements(v_sides[i])
                                WITH ORDINALITY AS z(zone, place)
                        );
                    END IF;
                END IF;
            END LOOP;
        END IF;

        IF v_sides[1] <> v_sides[2] THEN
            v_result := v_result || jsonb_build_object(v_field, CASE v_kind
                WHEN 'note' THEN jsonb_build_object('changed', true)
                WHEN 'number' THEN jsonb_build_object(
                    'old', p_old ->> v_field, 'new', p_new ->> v_field
                )
                ELSE jsonb_build_object('old', v_sides[1], 'new', v_sides[2])
            END);
        END IF;
    END LOOP;
    RETURN v_result;
END
$body$
""",
    """
CREATE OR REPLACE FUNCTION record_setting_change()
RETURNS trigger
LANGUAGE plpgsql
SET search_path FROM CURRENT
AS $body$
DECLARE
    v_type text := TG_ARGV[0];
    v_old jsonb;
    v_new jsonb;
    v_row jsonb;
    v_id integer;
    v_changes jsonb;
    v_links jsonb;
    v_user_id uuid;
    v_label text;
    v_symbol text;
    v_last_user_id uuid;
    v_last_label text;
    v_last_symbol text;
    v_actor text := coalesce(current_setting('app.actor', true), '');
    v_actor_kind text := 'unknown';
    v_actor_name text;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        v_old := to_jsonb(OLD);
    END IF;
    IF TG_OP <> 'DELETE' THEN
        v_new := to_jsonb(NEW);
    END IF;

    IF TG_WHEN = 'BEFORE' AND TG_OP = 'UPDATE' THEN
        IF setting_change_diff(v_type, v_old, v_new) = CAST('{}' AS jsonb) THEN
            NEW.revision := OLD.revision;
        ELSE
            NEW.revision := gen_random_uuid();
        END IF;
        RETURN NEW;
    END IF;

    IF v_actor = 'web' THEN
        v_actor_kind := 'web';
    ELSIF starts_with(v_actor, 'token:') AND length(v_actor) > 6 THEN
        v_actor_kind := 'token';
        v_actor_name := left(substr(v_actor, 7), 100);
    END IF;

    IF v_type = 'trigger_alert' THEN
        -- A link whose entry is gone writes nothing: the entry's own record
        -- already lists it.
        INSERT INTO setting_changes (
            user_id, object_type, object_id, label, action, changes,
            actor_kind, actor_name
        )
        SELECT t.user_id, 'trigger', t.id, t.name, 'changed',
               jsonb_build_object('linked_alert', jsonb_build_object(
                   'old', l.old_id, 'new', l.new_id
               )),
               v_actor_kind, v_actor_name
        FROM (VALUES
            (1, CAST(v_old ->> 'trigger_id' AS integer),
                CAST(v_old ->> 'alert_id' AS integer), CAST(NULL AS integer)),
            (2, CAST(v_new ->> 'trigger_id' AS integer),
                CAST(NULL AS integer), CAST(v_new ->> 'alert_id' AS integer))
        ) AS l(step, trigger_id, old_id, new_id)
        JOIN triggers t ON t.id = l.trigger_id
        ORDER BY l.step;
        RETURN NULL;
    END IF;

    v_changes := setting_change_diff(v_type, v_old, v_new);
    IF TG_OP = 'UPDATE' AND v_changes = CAST('{}' AS jsonb) THEN
        RETURN NULL;
    END IF;
    v_row := coalesce(v_new, v_old);
    v_id := CAST(v_row ->> 'id' AS integer);

    SELECT c.user_id, c.label, c.symbol
    INTO v_last_user_id, v_last_label, v_last_symbol
    FROM setting_changes c
    WHERE c.object_type = v_type AND c.object_id = v_id
    ORDER BY c.id DESC
    LIMIT 1;

    IF v_type = 'watchlist_item' THEN
        SELECT w.user_id, w.name INTO v_user_id, v_label
        FROM watchlists w
        WHERE w.id = CAST(v_row ->> 'watchlist_id' AS integer);
        IF NOT FOUND THEN
            v_user_id := v_last_user_id;
            v_label := v_last_label;
        END IF;
    ELSE
        v_user_id := CAST(v_row ->> 'user_id' AS uuid);
        v_label := v_row ->> 'name';
    END IF;

    IF (v_row ->> 'equity_id') IS NOT NULL THEN
        SELECT e.symbol INTO v_symbol
        FROM equities e
        WHERE e.id = CAST(v_row ->> 'equity_id' AS integer);
        IF NOT FOUND THEN
            v_symbol := v_last_symbol;
        END IF;
    END IF;

    IF v_type = 'trigger' AND TG_OP = 'DELETE' THEN
        SELECT jsonb_agg(a.alert_id ORDER BY a.alert_id) INTO v_links
        FROM trigger_alerts a
        WHERE a.trigger_id = v_id;
        IF v_links IS NOT NULL THEN
            v_changes := v_changes || jsonb_build_object(
                'linked_alerts', jsonb_build_object('old', v_links, 'new', NULL)
            );
        END IF;
    END IF;

    INSERT INTO setting_changes (
        user_id, object_type, object_id, label, symbol, action, changes,
        revision_before, revision_after, actor_kind, actor_name
    ) VALUES (
        v_user_id, v_type, v_id, v_label, v_symbol,
        CASE TG_OP
            WHEN 'INSERT' THEN 'created'
            WHEN 'UPDATE' THEN 'changed'
            ELSE 'deleted'
        END,
        v_changes,
        CAST(v_old ->> 'revision' AS uuid),
        CAST(v_new ->> 'revision' AS uuid),
        v_actor_kind, v_actor_name
    );

    IF TG_WHEN = 'BEFORE' THEN
        RETURN OLD;
    END IF;
    RETURN NULL;
END
$body$
""",
)

# One row per existing object, so that every object has a last record.
BASELINE_SQL = (
    """
    INSERT INTO setting_changes (
        user_id, object_type, object_id, label, symbol, action, changes,
        revision_after, actor_kind
    )
    SELECT w.user_id, 'watchlist_item', i.id, w.name, e.symbol, 'baseline',
           setting_change_diff('watchlist_item', NULL, to_jsonb(i)) - ARRAY['notes', 'thesis'], i.revision, 'unknown'
    FROM watchlist_items i
    JOIN watchlists w ON w.id = i.watchlist_id
    JOIN equities e ON e.id = i.equity_id
    ORDER BY i.id
    """,
    """
    INSERT INTO setting_changes (
        user_id, object_type, object_id, label, symbol, action, changes,
        revision_after, actor_kind
    )
    SELECT a.user_id, 'alert', a.id, a.name, e.symbol, 'baseline',
           setting_change_diff('alert', NULL, to_jsonb(a)) - ARRAY['notes'], a.revision, 'unknown'
    FROM alerts a
    LEFT JOIN equities e ON e.id = a.equity_id
    ORDER BY a.id
    """,
    """
    INSERT INTO setting_changes (
        user_id, object_type, object_id, label, action, changes, actor_kind
    )
    SELECT t.user_id, 'trigger', t.id, t.name, 'baseline',
           (setting_change_diff('trigger', NULL, to_jsonb(t)) - ARRAY['execution_note']) || CASE
               WHEN l.alert_ids IS NULL THEN CAST('{}' AS jsonb)
               ELSE jsonb_build_object(
                   'linked_alerts', jsonb_build_object('old', NULL, 'new', l.alert_ids)
               )
           END,
           'unknown'
    FROM triggers t
    LEFT JOIN (
        SELECT trigger_id, jsonb_agg(alert_id ORDER BY alert_id) AS alert_ids
        FROM trigger_alerts
        GROUP BY trigger_id
    ) l ON l.trigger_id = t.id
    ORDER BY t.id
    """,
)

CREATE_TRIGGERS_SQL = (
    (
        "CREATE TRIGGER watchlist_items_setting_revision BEFORE UPDATE ON watchlist_items"
        " FOR EACH ROW WHEN ("
        "OLD.equity_id IS DISTINCT FROM NEW.equity_id OR "
        "OLD.watchlist_id IS DISTINCT FROM NEW.watchlist_id OR "
        "OLD.target_price IS DISTINCT FROM NEW.target_price OR "
        "OLD.entry_zones IS DISTINCT FROM NEW.entry_zones OR "
        "OLD.catalyst_tags IS DISTINCT FROM NEW.catalyst_tags OR "
        "OLD.track_calendar IS DISTINCT FROM NEW.track_calendar OR "
        "OLD.notes IS DISTINCT FROM NEW.notes OR "
        "OLD.thesis IS DISTINCT FROM NEW.thesis"
        ") EXECUTE FUNCTION record_setting_change('watchlist_item')"
    ),
    (
        "CREATE TRIGGER watchlist_items_setting_created AFTER INSERT ON watchlist_items"
        " FOR EACH ROW EXECUTE FUNCTION record_setting_change('watchlist_item')"
    ),
    (
        "CREATE TRIGGER watchlist_items_setting_changed AFTER UPDATE ON watchlist_items"
        " FOR EACH ROW WHEN ("
        "OLD.equity_id IS DISTINCT FROM NEW.equity_id OR "
        "OLD.watchlist_id IS DISTINCT FROM NEW.watchlist_id OR "
        "OLD.target_price IS DISTINCT FROM NEW.target_price OR "
        "OLD.entry_zones IS DISTINCT FROM NEW.entry_zones OR "
        "OLD.catalyst_tags IS DISTINCT FROM NEW.catalyst_tags OR "
        "OLD.track_calendar IS DISTINCT FROM NEW.track_calendar OR "
        "OLD.notes IS DISTINCT FROM NEW.notes OR "
        "OLD.thesis IS DISTINCT FROM NEW.thesis"
        ") EXECUTE FUNCTION record_setting_change('watchlist_item')"
    ),
    (
        "CREATE TRIGGER watchlist_items_setting_deleted AFTER DELETE ON watchlist_items"
        " FOR EACH ROW EXECUTE FUNCTION record_setting_change('watchlist_item')"
    ),
    (
        "CREATE TRIGGER alerts_setting_revision BEFORE UPDATE ON alerts"
        " FOR EACH ROW WHEN ("
        "OLD.name IS DISTINCT FROM NEW.name OR "
        "OLD.equity_id IS DISTINCT FROM NEW.equity_id OR "
        "OLD.ratio_id IS DISTINCT FROM NEW.ratio_id OR "
        "OLD.watchlist_item_id IS DISTINCT FROM NEW.watchlist_item_id OR "
        "OLD.condition_type IS DISTINCT FROM NEW.condition_type OR "
        "OLD.threshold_value IS DISTINCT FROM NEW.threshold_value OR "
        "OLD.comparison_period IS DISTINCT FROM NEW.comparison_period OR "
        "OLD.is_active IS DISTINCT FROM NEW.is_active OR "
        "OLD.cooldown_minutes IS DISTINCT FROM NEW.cooldown_minutes OR "
        "OLD.confirm_checks IS DISTINCT FROM NEW.confirm_checks OR "
        "OLD.notes IS DISTINCT FROM NEW.notes"
        ") EXECUTE FUNCTION record_setting_change('alert')"
    ),
    (
        "CREATE TRIGGER alerts_setting_created AFTER INSERT ON alerts"
        " FOR EACH ROW EXECUTE FUNCTION record_setting_change('alert')"
    ),
    (
        "CREATE TRIGGER alerts_setting_changed AFTER UPDATE ON alerts"
        " FOR EACH ROW WHEN ("
        "OLD.name IS DISTINCT FROM NEW.name OR "
        "OLD.equity_id IS DISTINCT FROM NEW.equity_id OR "
        "OLD.ratio_id IS DISTINCT FROM NEW.ratio_id OR "
        "OLD.watchlist_item_id IS DISTINCT FROM NEW.watchlist_item_id OR "
        "OLD.condition_type IS DISTINCT FROM NEW.condition_type OR "
        "OLD.threshold_value IS DISTINCT FROM NEW.threshold_value OR "
        "OLD.comparison_period IS DISTINCT FROM NEW.comparison_period OR "
        "OLD.is_active IS DISTINCT FROM NEW.is_active OR "
        "OLD.cooldown_minutes IS DISTINCT FROM NEW.cooldown_minutes OR "
        "OLD.confirm_checks IS DISTINCT FROM NEW.confirm_checks OR "
        "OLD.notes IS DISTINCT FROM NEW.notes"
        ") EXECUTE FUNCTION record_setting_change('alert')"
    ),
    (
        "CREATE TRIGGER alerts_setting_deleted AFTER DELETE ON alerts"
        " FOR EACH ROW EXECUTE FUNCTION record_setting_change('alert')"
    ),
    (
        "CREATE TRIGGER triggers_setting_created AFTER INSERT ON triggers"
        " FOR EACH ROW EXECUTE FUNCTION record_setting_change('trigger')"
    ),
    (
        "CREATE TRIGGER triggers_setting_changed AFTER UPDATE ON triggers"
        " FOR EACH ROW WHEN ("
        "OLD.name IS DISTINCT FROM NEW.name OR "
        "OLD.rule IS DISTINCT FROM NEW.rule OR "
        "OLD.action IS DISTINCT FROM NEW.action OR "
        "OLD.tier IS DISTINCT FROM NEW.tier OR "
        "OLD.status IS DISTINCT FROM NEW.status OR "
        "OLD.execution_note IS DISTINCT FROM NEW.execution_note"
        ") EXECUTE FUNCTION record_setting_change('trigger')"
    ),
    (
        "CREATE TRIGGER triggers_setting_deleted BEFORE DELETE ON triggers"
        " FOR EACH ROW EXECUTE FUNCTION record_setting_change('trigger')"
    ),
    (
        "CREATE TRIGGER trigger_alerts_setting_created AFTER INSERT ON trigger_alerts"
        " FOR EACH ROW EXECUTE FUNCTION record_setting_change('trigger_alert')"
    ),
    (
        "CREATE TRIGGER trigger_alerts_setting_changed AFTER UPDATE ON trigger_alerts"
        " FOR EACH ROW WHEN ("
        "OLD.trigger_id IS DISTINCT FROM NEW.trigger_id OR "
        "OLD.alert_id IS DISTINCT FROM NEW.alert_id"
        ") EXECUTE FUNCTION record_setting_change('trigger_alert')"
    ),
    (
        "CREATE TRIGGER trigger_alerts_setting_deleted AFTER DELETE ON trigger_alerts"
        " FOR EACH ROW EXECUTE FUNCTION record_setting_change('trigger_alert')"
    ),
)

DROP_TRIGGERS_SQL = (
    "DROP TRIGGER watchlist_items_setting_revision ON watchlist_items",
    "DROP TRIGGER watchlist_items_setting_created ON watchlist_items",
    "DROP TRIGGER watchlist_items_setting_changed ON watchlist_items",
    "DROP TRIGGER watchlist_items_setting_deleted ON watchlist_items",
    "DROP TRIGGER alerts_setting_revision ON alerts",
    "DROP TRIGGER alerts_setting_created ON alerts",
    "DROP TRIGGER alerts_setting_changed ON alerts",
    "DROP TRIGGER alerts_setting_deleted ON alerts",
    "DROP TRIGGER triggers_setting_created ON triggers",
    "DROP TRIGGER triggers_setting_changed ON triggers",
    "DROP TRIGGER triggers_setting_deleted ON triggers",
    "DROP TRIGGER trigger_alerts_setting_created ON trigger_alerts",
    "DROP TRIGGER trigger_alerts_setting_changed ON trigger_alerts",
    "DROP TRIGGER trigger_alerts_setting_deleted ON trigger_alerts",
)

DROP_FUNCTIONS_SQL = (
    "DROP FUNCTION record_setting_change()",
    "DROP FUNCTION setting_change_diff(text, jsonb, jsonb)",
)


def upgrade() -> None:
    op.execute(LOCK_TABLES_SQL)

    op.create_table(
        "setting_changes",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("object_type", sa.String(length=20), nullable=False),
        sa.Column("object_id", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=True),
        sa.Column("symbol", sa.String(length=20), nullable=True),
        sa.Column("action", sa.String(length=20), nullable=False),
        sa.Column("changes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("revision_before", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("revision_after", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("actor_kind", sa.String(length=20), nullable=False),
        sa.Column("actor_name", sa.String(length=100), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_setting_changes_user", "setting_changes", ["user_id", "id"])
    op.create_index(
        "idx_setting_changes_object",
        "setting_changes",
        ["object_type", "object_id", "id"],
    )

    for statement in CREATE_FUNCTIONS_SQL:
        op.execute(statement)

    for table in ("watchlist_items", "alerts"):
        op.add_column(
            table,
            sa.Column(
                "revision",
                postgresql.UUID(as_uuid=True),
                server_default=sa.text("gen_random_uuid()"),
                nullable=False,
            ),
        )

    for statement in (*BASELINE_SQL, *CREATE_TRIGGERS_SQL):
        op.execute(statement)


def downgrade() -> None:
    op.execute(LOCK_TABLES_SQL)
    for statement in (*DROP_TRIGGERS_SQL, *DROP_FUNCTIONS_SQL):
        op.execute(statement)
    op.drop_column("alerts", "revision")
    op.drop_column("watchlist_items", "revision")
    op.drop_index("idx_setting_changes_object", table_name="setting_changes")
    op.drop_index("idx_setting_changes_user", table_name="setting_changes")
    op.drop_table("setting_changes")
