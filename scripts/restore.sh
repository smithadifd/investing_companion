#!/bin/bash
# =============================================================================
# Investing Companion - Database Restore Script
# =============================================================================
# Restores a PostgreSQL backup through a fresh TimescaleDB staging database.
#
# Usage:
#   ./scripts/restore.sh /path/to/backup.sql.gz
#
# WARNINGS:
#   - This replaces the live database, keeping the previous database for recovery
#   - Make sure the application is stopped or in maintenance mode
#   - Always create a fresh backup before restoring
#
# Fail-closed: the backup file is checked (gzip integrity, a minimum size,
# and pg_dump's completion line at the end) before creating staging. TimescaleDB
# pre/post-restore hooks surround the transactional load. Live is renamed only
# after staging succeeds; the previous database is kept for the operator to drop.
# Any error exits non-zero without printing success.
#
# Tests: scripts/test-backup-restore.sh (stub docker, no database).
# =============================================================================

set -euo pipefail

# Synology compatibility: make sure docker can be found. Appended, not
# prepended, so a docker already on PATH keeps precedence.
export PATH="$PATH:/usr/local/bin"

# Configuration
CONTAINER_NAME="investing_db"
BACKUP_FILE="${1:-}"
# Smallest uncompressed dump accepted (same floor as scripts/backup.sh).
MIN_DUMP_BYTES=1024
DUMP_COMPLETE_LINE="-- PostgreSQL database dump complete"

# Load environment from .env.production if it exists
if [ -f .env.production ]; then
    # shellcheck disable=SC2046  # word splitting is intended: KEY=VALUE pairs
    export $(grep -v '^#' .env.production | xargs)
fi

# Use environment variables or defaults
DB_USER="${POSTGRES_USER:-investing_prod}"
DB_NAME="${POSTGRES_DB:-investing_companion}"

STAGING_DB=""
KEPT_DB=""
STAGING_CREATED=0
LIVE_RENAMED=0
LIVE_EXISTS=unknown

sql_identifier() {
    printf '"%s"' "${1//\"/\"\"}"
}

sql_literal() {
    printf "'%s'" "${1//\'/\'\'}"
}

admin_sql() {
    docker exec "$CONTAINER_NAME" psql -X -v ON_ERROR_STOP=1 -U "$DB_USER" -d postgres "$@"
}

on_exit() {
    local status=$?
    if [ "$status" -ne 0 ]; then
        echo ""
        echo "ERROR: Restore FAILED (exit ${status})."
        if [ "$LIVE_RENAMED" -eq 0 ]; then
            if [ "$STAGING_CREATED" -eq 1 ]; then
                if ! admin_sql -c "DROP DATABASE IF EXISTS $(sql_identifier "$STAGING_DB");"; then
                    echo "Could not drop staging database '${STAGING_DB}'; the operator must remove it."
                fi
            fi
            case "$LIVE_EXISTS" in
                t)
                    echo "Nothing was dropped from live; the live database '${DB_NAME}' is unchanged."
                    ;;
                f)
                    echo "No live database named '${DB_NAME}' exists."
                    echo "Earlier kept databases (${DB_NAME}_pre_restore_*):"
                    if ! admin_sql -At -c "SELECT datname FROM pg_database WHERE left(datname, length($(sql_literal "${DB_NAME}_pre_restore_"))) = $(sql_literal "${DB_NAME}_pre_restore_") ORDER BY datname;"; then
                        echo "Could not query earlier kept databases; inspect pg_database before taking recovery action."
                    fi
                    ;;
                *)
                    echo "Nothing was dropped from live; live database existence was not established."
                    ;;
            esac
        else
            echo "Database names now present:"
            if ! admin_sql -At -c "SELECT datname FROM pg_database WHERE datname IN ($(sql_literal "$DB_NAME"), $(sql_literal "$STAGING_DB"), $(sql_literal "$KEPT_DB")) ORDER BY datname;"; then
                echo "Could not query database names; inspect pg_database before taking recovery action."
            fi
            echo "The swap did not complete. Keep application services stopped."
            echo "To put live back, connect to database postgres and run:"
            echo "ALTER DATABASE $(sql_identifier "$KEPT_DB") RENAME TO $(sql_identifier "$DB_NAME");"
            echo "The staging database '${STAGING_DB}' is also kept; do not drop either database until recovery is verified."
        fi
    fi
    exit "$status"
}
trap on_exit EXIT

# verify_dump FILE: the gzip is intact, the dump is at least MIN_DUMP_BYTES,
# and it ends with pg_dump's completion line. Prints the reason and returns 1
# on the first failed check. Same checks as scripts/backup.sh.
verify_dump() {
    local file="$1" bytes tail_text
    if ! gunzip -t "$file" 2>/dev/null; then
        echo "ERROR: not a valid gzip archive: ${file}"
        return 1
    fi
    if ! bytes=$(gunzip -c "$file" | wc -c); then
        echo "ERROR: could not read dump: ${file}"
        return 1
    fi
    bytes=$((bytes + 0))
    if [ "$bytes" -lt "$MIN_DUMP_BYTES" ]; then
        echo "ERROR: dump is smaller than ${MIN_DUMP_BYTES} bytes (${bytes}): ${file}"
        return 1
    fi
    if ! tail_text=$(gunzip -c "$file" | tail -n 10); then
        echo "ERROR: could not read dump: ${file}"
        return 1
    fi
    case "$tail_text" in
        *"$DUMP_COMPLETE_LINE"*) ;;
        *)
            echo "ERROR: dump has no completion line (truncated?): ${file}"
            return 1
            ;;
    esac
    return 0
}

echo "========================================"
echo "Investing Companion Restore"
echo "Started: $(date)"
echo "========================================"

# Validate input
if [ -z "$BACKUP_FILE" ]; then
    echo "ERROR: Please provide a backup file path"
    echo "Usage: $0 /path/to/backup.sql.gz"
    exit 1
fi

if [ ! -f "$BACKUP_FILE" ]; then
    echo "ERROR: Backup file not found: ${BACKUP_FILE}"
    exit 1
fi

# Check if container is running (captured and matched in the shell: under
# pipefail, piping docker into an early-exiting grep -q could misreport it)
RUNNING=$(docker ps --format '{{.Names}}')
case $'\n'"$RUNNING"$'\n' in
    *$'\n'"$CONTAINER_NAME"$'\n'*) ;;
    *)
        echo "ERROR: Container ${CONTAINER_NAME} is not running"
        exit 1
        ;;
esac

# Verify the backup before creating staging or touching live
echo "Verifying backup integrity..."
if ! verify_dump "$BACKUP_FILE"; then
    echo "ERROR: refusing to restore from this file"
    exit 1
fi
echo "Backup file verified"

# Confirm restore
echo ""
echo "WARNING: This will restore the database from:"
echo "  ${BACKUP_FILE}"
echo ""
echo "This will replace database '${DB_NAME}' after a staging restore succeeds."
echo "The previous database will be kept; the operator is responsible for dropping it."
echo ""
read -r -p "Type 'RESTORE' to confirm: " CONFIRM

if [ "$CONFIRM" != "RESTORE" ]; then
    echo "Restore cancelled"
    exit 0
fi

# Stop dependent services
echo ""
echo "Recommendation: Stop the API and Celery services before restoring:"
echo "  docker compose -f docker-compose.prod.yml stop api celery_worker celery_beat"
echo ""
read -r -p "Press Enter to continue with restore..."

# Fresh staging and retained database names must fit PostgreSQL's identifier
# limit; truncating either name could collide with an existing database.
STAMP=$(date +%Y%m%d_%H%M%S)
STAGING_DB="${DB_NAME}_restore_${STAMP}"
KEPT_DB="${DB_NAME}_pre_restore_${STAMP}"
if [ "$(printf '%s' "$KEPT_DB" | wc -c)" -gt 63 ]; then
    echo "ERROR: database name is too long for staging and retained database names"
    exit 1
fi

# Check once before staging, so failure reporting also knows when live is absent.
# A catalog error must abort, not be interpreted as a missing database.
LIVE_EXISTS=$(admin_sql -At -c "SELECT EXISTS (SELECT 1 FROM pg_database WHERE datname = $(sql_literal "$DB_NAME"));")

echo "Restoring backup into staging database '${STAGING_DB}'..."
admin_sql -c "CREATE DATABASE $(sql_identifier "$STAGING_DB") TEMPLATE template0;"
STAGING_CREATED=1
docker exec "$CONTAINER_NAME" psql -X -v ON_ERROR_STOP=1 -U "$DB_USER" -d "$STAGING_DB" -c "CREATE EXTENSION IF NOT EXISTS timescaledb;"
docker exec "$CONTAINER_NAME" psql -X -v ON_ERROR_STOP=1 -U "$DB_USER" -d "$STAGING_DB" -c "SELECT timescaledb_pre_restore();"

# Stop at the first SQL error; never swap an unsuccessful staging load.
if ! gunzip -c "$BACKUP_FILE" | docker exec -i "$CONTAINER_NAME" psql -X -v ON_ERROR_STOP=1 --single-transaction -U "$DB_USER" -d "$STAGING_DB"; then
    echo "ERROR: psql reported an error while loading the dump"
    exit 1
fi
docker exec "$CONTAINER_NAME" psql -X -v ON_ERROR_STOP=1 -U "$DB_USER" -d "$STAGING_DB" -c "SELECT timescaledb_post_restore();"

# Read the old database's size before the swap, so a failed query cannot leave
# live renamed. App services must remain stopped throughout the restore.
if [ "$LIVE_EXISTS" = t ]; then
    KEPT_SIZE=$(admin_sql -At -c "SELECT pg_size_pretty(pg_database_size($(sql_literal "$DB_NAME")));")
    admin_sql -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = $(sql_literal "$DB_NAME") AND pid <> pg_backend_pid();"
fi
# post_restore may restart TimescaleDB workers connected to staging.
admin_sql -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = $(sql_literal "$STAGING_DB") AND pid <> pg_backend_pid();"
if [ "$LIVE_EXISTS" = t ]; then
    admin_sql -c "ALTER DATABASE $(sql_identifier "$DB_NAME") RENAME TO $(sql_identifier "$KEPT_DB");"
    LIVE_RENAMED=1
fi
admin_sql -c "ALTER DATABASE $(sql_identifier "$STAGING_DB") RENAME TO $(sql_identifier "$DB_NAME");"

echo ""
echo "========================================"
echo "Restore completed successfully at $(date)"
echo "========================================"
if [ "$LIVE_EXISTS" = t ]; then
    echo "Kept database: ${KEPT_DB} (${KEPT_SIZE})"
    echo "It is kept; the operator must drop it explicitly when no longer needed."
else
    echo "No live database existed, so none was kept."
fi
echo ""
echo "Next steps:"
echo "  1. Restart the application services"
echo "  2. Verify the data is correct"
echo "  3. Check the application health endpoint"
