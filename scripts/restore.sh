#!/bin/bash
# =============================================================================
# Investing Companion - Database Restore Script
# =============================================================================
# Restores a PostgreSQL backup to the database.
#
# Usage:
#   ./scripts/restore.sh /path/to/backup.sql.gz
#
# WARNINGS:
#   - This will DROP all existing data in the database!
#   - Make sure the application is stopped or in maintenance mode
#   - Always create a fresh backup before restoring
#
# Fail-closed: the backup file is checked (gzip integrity, a minimum size,
# and pg_dump's completion line at the end) before anything is dropped. The
# dump is then loaded with ON_ERROR_STOP in a single transaction, so the first
# SQL error stops the load, rolls it back, and the script exits non-zero
# without printing success.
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

DROPPED=0

on_exit() {
    local status=$?
    if [ "$status" -ne 0 ]; then
        echo ""
        echo "ERROR: Restore FAILED (exit ${status})."
        if [ "$DROPPED" -eq 1 ]; then
            echo "The database '${DB_NAME}' may have been dropped and may now be empty or incomplete."
            echo "Restore again from a known-good backup before starting the application."
        else
            echo "Nothing was dropped; the database is unchanged."
        fi
    fi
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

# Verify the backup before anything is dropped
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
echo "This will DROP all existing data in database '${DB_NAME}'!"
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

# Perform restore
echo "Restoring database from backup..."

# Drop and recreate database
DROPPED=1
docker exec "$CONTAINER_NAME" psql -v ON_ERROR_STOP=1 -U "$DB_USER" -d postgres -c "DROP DATABASE IF EXISTS ${DB_NAME};"
docker exec "$CONTAINER_NAME" psql -v ON_ERROR_STOP=1 -U "$DB_USER" -d postgres -c "CREATE DATABASE ${DB_NAME};"

# Restore data: stop at the first SQL error and roll the load back
if ! gunzip -c "$BACKUP_FILE" | docker exec -i "$CONTAINER_NAME" psql -v ON_ERROR_STOP=1 --single-transaction -U "$DB_USER" -d "$DB_NAME"; then
    echo "ERROR: psql reported an error while loading the dump"
    exit 1
fi

echo ""
echo "========================================"
echo "Restore completed successfully at $(date)"
echo "========================================"
echo ""
echo "Next steps:"
echo "  1. Restart the application services"
echo "  2. Verify the data is correct"
echo "  3. Check the application health endpoint"
