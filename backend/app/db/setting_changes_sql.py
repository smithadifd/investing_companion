"""The SQL that records every change to a level, an alert or a playbook entry.

Two functions and fourteen triggers write to ``setting_changes``. They are in
the database so that every writer is covered: the API, a task, a script, direct
SQL, and a row that goes because another one was deleted.

``setting_change_diff`` is the one comparison of old and new settings;
``record_setting_change`` is the function behind every trigger. The ``WHEN``
clauses and the field list inside the comparison are both generated from
``COVERED_FIELDS``. Everything here is composed from constants in this file,
never from input.

Used by the ``after_create`` hook in ``app.db.models.setting_change``, because
the tests build the schema from the models. No migration imports this file:
``20261222_001`` holds its own copy of the text as it was at that revision,
because a fresh install runs it on tables without the later columns. The lock,
the baseline and the DROP statements are here for reference; the app runs none
of them.

A change to the functions or triggers, and so any change to ``COVERED_FIELDS``,
needs a new migration that replaces them and holds its own copy of the new
text. Never edit an old migration for it.
"""

import json

# Object type -> its table.
TABLES: dict[str, str] = {
    "watchlist_item": "watchlist_items",
    "alert": "alerts",
    "trigger": "triggers",
    "trigger_alert": "trigger_alerts",
}

# Covered columns, and how each is compared and stored:
#   value  as it is
#   number a decimal: compared as a number, stored as text ("50.00")
#   zones  entry zones, in one plain form
#   tags   a list of words; no list, JSON null and [] are all "none"
#   note   long text: only "changed" is stored, never the text
# The two columns of a link are not stored by the comparison: a link is
# recorded on its playbook entry.
COVERED_FIELDS: dict[str, dict[str, str]] = {
    "watchlist_item": {
        "equity_id": "value",
        "watchlist_id": "value",
        "target_price": "number",
        "entry_zones": "zones",
        "catalyst_tags": "tags",
        "track_calendar": "value",
        "notes": "note",
        "thesis": "note",
    },
    "alert": {
        "name": "value",
        "equity_id": "value",
        "ratio_id": "value",
        "watchlist_item_id": "value",
        "condition_type": "value",
        "threshold_value": "number",
        "comparison_period": "value",
        "is_active": "value",
        "cooldown_minutes": "value",
        "confirm_checks": "value",
        "notes": "note",
    },
    "trigger": {
        "name": "value",
        "rule": "value",
        "action": "value",
        "tier": "value",
        "status": "value",
        "execution_note": "note",
    },
    "trigger_alert": {
        "trigger_id": "value",
        "alert_id": "value",
    },
}

# Columns that are deliberately not recorded. A test compares both lists with
# the real tables, so a new column has to be placed on one of them.
LEFT_OUT_COLUMNS: dict[str, set[str]] = {
    "watchlist_item": {"id", "added_at", "revision"},
    "alert": {
        "id",
        "user_id",
        "created_at",
        "updated_at",
        "revision",
        # Written by a price check.
        "last_checked_value",
        "last_checked_at",
        "last_triggered_at",
        "was_above_threshold",
        "zone_state",
        "consecutive_met_count",
    },
    "trigger": {
        "id",
        "user_id",
        "created_at",
        "updated_at",
        "display_order",
        # The status shows the same step.
        "executed_at",
    },
    "trigger_alert": set(),
}

LOCK_TABLES_SQL = f"LOCK TABLE {', '.join(TABLES.values())} IN ACCESS EXCLUSIVE MODE"

# Returns {} when nothing covered differs, else one entry per changed column.
# A missing side (created, deleted, baseline) counts as "every setting none".
#
# A zone list is taken apart only after a check that it is a list of objects
# that each name a tier; anything else is compared and stored as it is. A bound
# becomes a number only when it looks like one of a bounded length, so the cast
# cannot fail.
_DIFF_FUNCTION_SQL = """
CREATE OR REPLACE FUNCTION setting_change_diff(p_type text, p_old jsonb, p_new jsonb)
RETURNS jsonb
LANGUAGE plpgsql
IMMUTABLE
AS $body$
DECLARE
    v_fields jsonb := CAST('__FIELDS__' AS jsonb) -> p_type;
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
""".replace(
    "__FIELDS__",
    json.dumps({k: v for k, v in COVERED_FIELDS.items() if k != "trigger_alert"}),
)

# One function for all fourteen triggers; the trigger passes the object type.
#
# The search path is the one of the installation, so a writer with another path
# is recorded too. A name or owner that can no longer be read, because the
# parent row is already gone, comes from the object's last record; the baseline
# gives every object one.
_RECORD_FUNCTION_SQL = """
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
"""

CREATE_FUNCTIONS_SQL: tuple[str, ...] = (_DIFF_FUNCTION_SQL, _RECORD_FUNCTION_SQL)


def _when_changed(object_type: str) -> str:
    """Raw comparison of the covered columns.

    It keeps a price check out of the function. It may let too much through
    (another spelling of the same zones), never too little.
    """
    return " OR ".join(
        f"OLD.{column} IS DISTINCT FROM NEW.{column}"
        for column in COVERED_FIELDS[object_type]
    )


def _trigger(
    object_type: str, name: str, event: str, when: str = ""
) -> tuple[str, str, str]:
    """(trigger name, table, CREATE statement)."""
    table = TABLES[object_type]
    trigger = f"{table}_{name}"
    condition = f" WHEN ({when})" if when else ""
    return (
        trigger,
        table,
        (
            f"CREATE TRIGGER {trigger} {event} ON {table} FOR EACH ROW{condition} "
            f"EXECUTE FUNCTION record_setting_change('{object_type}')"
        ),
    )


def _triggers() -> list[tuple[str, str, str]]:
    triggers = []
    for object_type in TABLES:
        changed = _when_changed(object_type)
        # An entry is recorded before it goes, while its links can still be
        # listed.
        delete = "BEFORE DELETE" if object_type == "trigger" else "AFTER DELETE"
        if object_type in ("watchlist_item", "alert"):
            triggers.append(
                _trigger(object_type, "setting_revision", "BEFORE UPDATE", changed)
            )
        triggers += [
            _trigger(object_type, "setting_created", "AFTER INSERT"),
            _trigger(object_type, "setting_changed", "AFTER UPDATE", changed),
            _trigger(object_type, "setting_deleted", delete),
        ]
    return triggers


CREATE_TRIGGERS_SQL: tuple[str, ...] = tuple(sql for _, _, sql in _triggers())
DROP_TRIGGERS_SQL: tuple[str, ...] = tuple(
    f"DROP TRIGGER {name} ON {table}" for name, table, _ in _triggers()
)
DROP_FUNCTIONS_SQL: tuple[str, ...] = (
    "DROP FUNCTION record_setting_change()",
    "DROP FUNCTION setting_change_diff(text, jsonb, jsonb)",
)


def _present_values(object_type: str, row: str) -> str:
    """The settings an object has now, without a word about its long notes."""
    notes = ", ".join(
        f"'{column}'"
        for column, kind in COVERED_FIELDS[object_type].items()
        if kind == "note"
    )
    return (
        f"setting_change_diff('{object_type}', NULL, to_jsonb({row})) - ARRAY[{notes}]"
    )


# One row per existing object, so that every object has a last record.
BASELINE_SQL: tuple[str, ...] = (
    f"""
    INSERT INTO setting_changes (
        user_id, object_type, object_id, label, symbol, action, changes,
        revision_after, actor_kind
    )
    SELECT w.user_id, 'watchlist_item', i.id, w.name, e.symbol, 'baseline',
           {_present_values("watchlist_item", "i")}, i.revision, 'unknown'
    FROM watchlist_items i
    JOIN watchlists w ON w.id = i.watchlist_id
    JOIN equities e ON e.id = i.equity_id
    ORDER BY i.id
    """,
    f"""
    INSERT INTO setting_changes (
        user_id, object_type, object_id, label, symbol, action, changes,
        revision_after, actor_kind
    )
    SELECT a.user_id, 'alert', a.id, a.name, e.symbol, 'baseline',
           {_present_values("alert", "a")}, a.revision, 'unknown'
    FROM alerts a
    LEFT JOIN equities e ON e.id = a.equity_id
    ORDER BY a.id
    """,
    f"""
    INSERT INTO setting_changes (
        user_id, object_type, object_id, label, action, changes, actor_kind
    )
    SELECT t.user_id, 'trigger', t.id, t.name, 'baseline',
           ({_present_values("trigger", "t")}) || CASE
               WHEN l.alert_ids IS NULL THEN CAST('{{}}' AS jsonb)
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
