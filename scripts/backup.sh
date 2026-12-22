#!/bin/bash
# =============================================================================
# Investing Companion - Database Backup Script
# =============================================================================
# Creates timestamped PostgreSQL backups with automatic rotation.
#
# Usage:
#   ./scripts/backup.sh                    # Manual backup
#   ./scripts/backup.sh /path/to/backups   # Custom backup directory
#
# Cron example (daily at 2 AM):
#   0 2 * * * /path/to/investing_companion/scripts/backup.sh >> /var/log/investing_backup.log 2>&1
#
# For Synology Task Scheduler:
#   - Create a User-defined script task
#   - Run as root or docker user
#   - Schedule as needed (recommended: daily)
#
# Fail-closed: the dump is written to a temporary name and moved into place
# only after it passes every check (pg_dump exit status, gzip integrity, a
# minimum size, and pg_dump's own completion line at the end). Any failure
# removes the partial file, exits non-zero, and skips retention, so a failed
# run never deletes an old backup.
#
# Tests: scripts/test-backup-restore.sh (stub docker, no database).
# =============================================================================

# pipefail matters: without it a failing pg_dump piped into gzip still
# produces a valid (empty or partial) archive and an exit status of 0.
set -euo pipefail

# Synology compatibility: make sure docker can be found. Appended, not
# prepended, so a docker already on PATH keeps precedence.
export PATH="$PATH:/usr/local/bin"

# Configuration
BACKUP_DIR="${1:-./backups}"
CONTAINER_NAME="investing_db"
RETENTION_DAYS=30
DATE=$(date +%Y%m%d_%H%M%S)
BACKUP_FILE="investing_companion_${DATE}.sql.gz"
# Hidden name that the retention pattern (investing_companion_*.sql.gz) can
# never match, so a partial dump is never counted or rotated as a backup.
TMP_FILE=".investing_companion_${DATE}.sql.gz.partial"
# Smallest uncompressed dump accepted. A real dump of this schema is far
# larger; an empty or cut-off dump is not.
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

TMP_PATH=""
BACKUP_SAVED=0

on_exit() {
    local status=$?
    if [ -n "$TMP_PATH" ] && [ -e "$TMP_PATH" ]; then
        rm -f "$TMP_PATH"
        echo "Removed partial file: ${TMP_PATH}"
    fi
    if [ "$status" -ne 0 ]; then
        if [ "$BACKUP_SAVED" -eq 1 ]; then
            echo "ERROR: Backup was saved, but a later step FAILED (exit ${status})"
        else
            echo "ERROR: Backup FAILED (exit ${status}). No backup was kept and no old backups were deleted."
        fi
    fi
}
trap on_exit EXIT

# verify_dump FILE: the gzip is intact, the dump is at least MIN_DUMP_BYTES,
# and it ends with pg_dump's completion line. Prints the reason and returns 1
# on the first failed check.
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
echo "Investing Companion Backup"
echo "Started: $(date)"
echo "========================================"

# Create backup directory if it doesn't exist
mkdir -p "$BACKUP_DIR"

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

# Create backup under the temporary name
TMP_PATH="${BACKUP_DIR}/${TMP_FILE}"
echo "Creating backup: ${BACKUP_FILE}"
if ! docker exec "$CONTAINER_NAME" pg_dump -U "$DB_USER" "$DB_NAME" | gzip > "$TMP_PATH"; then
    echo "ERROR: pg_dump failed; the dump is incomplete"
    exit 1
fi

# Verify backup before it takes the real name
if ! verify_dump "$TMP_PATH"; then
    echo "ERROR: Backup failed verification"
    exit 1
fi
echo "Backup integrity verified"

mv "$TMP_PATH" "${BACKUP_DIR}/${BACKUP_FILE}"
TMP_PATH=""
BACKUP_SAVED=1
BACKUP_SIZE=$(du -h "${BACKUP_DIR}/${BACKUP_FILE}" | cut -f1)
echo "Backup created: ${BACKUP_DIR}/${BACKUP_FILE} (${BACKUP_SIZE})"

# Cleanup old backups (only reached after a verified backup is in place)
echo "Cleaning up backups older than ${RETENTION_DAYS} days..."
DELETED_COUNT=$(find "$BACKUP_DIR" -name "investing_companion_*.sql.gz" -mtime +"$RETENTION_DAYS" -delete -print | wc -l)
echo "Deleted $((DELETED_COUNT + 0)) old backup(s)"

# Show remaining backups
BACKUP_COUNT=$(find "$BACKUP_DIR" -name "investing_companion_*.sql.gz" | wc -l)
TOTAL_SIZE=$(du -sh "$BACKUP_DIR" 2>/dev/null | cut -f1)
echo ""
echo "Backup Summary:"
echo "  - Total backups: $((BACKUP_COUNT + 0))"
echo "  - Total size: ${TOTAL_SIZE}"
echo "  - Latest backup: ${BACKUP_FILE}"

echo ""
echo "Backup completed successfully at $(date)"
echo "========================================"
