#!/bin/bash
# Regression tests for scripts/backup.sh and scripts/restore.sh: both must fail
# closed. A failed or cut-off dump must exit non-zero, keep no new backup and
# delete nothing; a bad backup file must never reach DROP DATABASE. Restore
# failures must preserve live data, and a successful swap must keep the old DB.
#
# Plain bash + assertions, matching scripts/test-deploy-recomputer.sh.
#
# Seam under test: each script's own CLI, run as a subprocess. The only
# injection point is `docker` on PATH: a stub that logs every call, serves
# fixture dumps for `pg_dump`, swallows the restore stream for `psql`, and
# exits 99 on any call it does not recognise. Neither script has a test-only
# switch; the stub picks its behaviour from DOCKER_STUB_MODE, which only the
# stub reads.
#
# Safety: no real database or docker daemon is ever reached. Before running
# anything, the harness refuses to continue unless (a) each script's only PATH
# change appends to PATH (so the stub directory, placed first, keeps
# precedence) and (b) `docker` resolves to the stub. Every run then asserts
# the stub logged the container check, proving the stub served the call.
# Scripts run from a scratch directory, so no .env.production is loaded, and
# with POSTGRES_USER/POSTGRES_DB blank, so the defaults are used.
#
# Usage: ./scripts/test-backup-restore.sh

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKUP_SH="$SCRIPT_DIR/backup.sh"
RESTORE_SH="$SCRIPT_DIR/restore.sh"

WORKDIR="$(mktemp -d)"
# shellcheck disable=SC2329  # invoked by the EXIT trap below
cleanup() {
    if [ -n "$WORKDIR" ] && [ -d "$WORKDIR" ]; then
        rm -r -- "$WORKDIR"
    fi
}
trap cleanup EXIT

STUBDIR="$WORKDIR/stubs"
FIXTURES="$WORKDIR/fixtures"
DOCKER_LOG="$WORKDIR/docker.log"
PSQL_STDIN="$WORKDIR/psql-stdin.sql"
DB_STATE="$WORKDIR/db-state"
mkdir -p "$STUBDIR" "$FIXTURES"

PASS=0
FAIL=0

check() {
    local desc="$1" ok="$2"
    if [ "$ok" -eq 0 ]; then
        echo "  ok - $desc"
        PASS=$((PASS + 1))
    else
        echo "  NOT OK - $desc"
        FAIL=$((FAIL + 1))
    fi
}

show() {
    local line
    while IFS= read -r line; do
        echo "      | $line"
    done <<< "$1"
}

assert_contains() {
    local desc="$1" haystack="$2" needle="$3"
    if [[ "$haystack" == *"$needle"* ]]; then
        check "$desc" 0
    else
        check "$desc" 1
        echo "    expected to find: $needle"
        show "$haystack"
    fi
}

assert_not_contains() {
    local desc="$1" haystack="$2" needle="$3"
    if [[ "$haystack" == *"$needle"* ]]; then
        check "$desc" 1
        echo "    did not expect: $needle"
        show "$haystack"
    else
        check "$desc" 0
    fi
}

assert_eq() {
    local desc="$1" got="$2" want="$3"
    if [ "$got" = "$want" ]; then
        check "$desc" 0
    else
        check "$desc" 1
        echo "    want: $want"
        echo "    got:  $got"
    fi
}

# status_of CMD...: prints 0 if CMD succeeds, 1 otherwise (for check).
status_of() {
    if "$@"; then echo 0; else echo 1; fi
}

refuse() {
    echo "REFUSING TO RUN: $1"
    exit 2
}

# --- Fixtures ----------------------------------------------------------------
# A plain-format dump shaped like pg_dump's output, well above the 1 KiB floor,
# ending with the completion comment (and the trailing \unrestrict line newer
# pg_dump releases print after it).
GOOD_SQL="$FIXTURES/good.sql"
{
    echo "--"
    echo "-- PostgreSQL database dump"
    echo "--"
    echo ""
    echo "SET statement_timeout = 0;"
    echo "SET client_encoding = 'UTF8';"
    echo "CREATE TABLE public.trades (id integer NOT NULL, symbol text, qty numeric);"
    echo "COPY public.trades (id, symbol, qty) FROM stdin;"
    i=1
    while [ "$i" -le 200 ]; do
        printf '%d\tSYM%03d\t%d.%02d\n' "$i" "$i" "$((i * 7))" "$((i % 100))"
        i=$((i + 1))
    done
    echo "\\."
    echo ""
    echo "--"
    echo "-- PostgreSQL database dump complete"
    echo "--"
    echo ""
    echo "\\unrestrict fixturekey"
    echo ""
} > "$GOOD_SQL"

# Cut off mid-data: large enough to pass the size floor, but no completion line.
TRUNC_SQL="$FIXTURES/truncated.sql"
head -n 120 "$GOOD_SQL" > "$TRUNC_SQL"

# Ends properly but is far below the size floor.
TINY_SQL="$FIXTURES/tiny.sql"
{
    echo "--"
    echo "-- PostgreSQL database dump"
    echo "--"
    echo ""
    echo "--"
    echo "-- PostgreSQL database dump complete"
    echo "--"
} > "$TINY_SQL"

gzip -c "$GOOD_SQL" > "$FIXTURES/good.sql.gz"
gzip -c "$TRUNC_SQL" > "$FIXTURES/truncated.sql.gz"
gzip -c "$TINY_SQL" > "$FIXTURES/tiny.sql.gz"
cp "$GOOD_SQL" "$FIXTURES/not-gzip.sql.gz"
GOOD_GZ_BYTES=$(wc -c < "$FIXTURES/good.sql.gz")
head -c "$((GOOD_GZ_BYTES / 2))" "$FIXTURES/good.sql.gz" > "$FIXTURES/cut-archive.sql.gz"

# --- docker stub -------------------------------------------------------------
cat > "$STUBDIR/docker" <<STUB
#!/bin/bash
printf '%s\n' "\$*" >> "$DOCKER_LOG"
mode="\${DOCKER_STUB_MODE:-}"
if [ "\${1:-}" = "ps" ]; then
    if [ "\$mode" = "no_container" ]; then
        echo "some_other_container"
    else
        echo "investing_db"
    fi
    exit 0
fi
if [ "\${1:-}" = "exec" ]; then
    shift
    interactive=0
    if [ "\${1:-}" = "-i" ]; then interactive=1; shift; fi
    shift   # container name
    tool="\${1:-}"
    on_error_stop=0
    for arg in "\$@"; do
        if [ "\$arg" = "ON_ERROR_STOP=1" ]; then on_error_stop=1; fi
    done
    if [ "\$tool" = "pg_dump" ]; then
        case "\$mode" in
            dump_ok) cat "$GOOD_SQL"; exit 0 ;;
            # Output looks complete, but pg_dump reports failure: the exit
            # status alone must stop the backup.
            dump_fail) cat "$GOOD_SQL"; echo "pg_dump: error: query failed" >&2; exit 1 ;;
            dump_truncated) cat "$TRUNC_SQL"; exit 0 ;;
            dump_tiny) cat "$TINY_SQL"; exit 0 ;;
        esac
    fi
    if [ "\$tool" = "psql" ] && [ "\$interactive" -eq 0 ]; then
        sql="\${!#}"
        case "\$sql" in
            'SELECT EXISTS (SELECT 1 FROM pg_database '*)
                [ "\$mode" != restore_exists_error ] || exit 3
                case "\$mode" in
                    restore_missing_*) echo f ;;
                    *) echo t ;;
                esac
                ;;
            'CREATE DATABASE '*)
                [ "\$mode" != restore_create_error ] || exit 3
                stage="\${sql#*\"}"
                stage="\${stage%%\"*}"
                printf '%s\n' "\$stage" > "$DB_STATE.stage"
                echo staged > "$DB_STATE"
                ;;
            'CREATE EXTENSION IF NOT EXISTS timescaledb;')
                [ "\$mode" != restore_extension_error ] || exit 3
                ;;
            'SELECT timescaledb_pre_restore();')
                [ "\$mode" != restore_pre_error ] || exit 3
                ;;
            'SELECT timescaledb_post_restore();')
                [ "\$mode" != restore_post_error ] || exit 3
                [ "\$mode" != restore_missing_post_error ] || exit 3
                ;;
            'SELECT pg_size_pretty('*)
                [ "\$mode" != restore_size_error ] || exit 3
                echo '42 MB'
                ;;
            'SELECT pg_terminate_backend('*)
                if [[ "\$sql" == *"_restore_"* ]]; then
                    [ "\$mode" != restore_stage_terminate_error ] || exit 3
                else
                    [ "\$mode" != restore_terminate_error ] || exit 3
                fi
                ;;
            'ALTER DATABASE "investing_companion" RENAME TO '*)
                [ "\$mode" != restore_live_rename_error ] || exit 3
                echo renamed > "$DB_STATE"
                ;;
            'ALTER DATABASE '*)
                [ "\$mode" != restore_stage_rename_error ] || exit 3
                [ "\$mode" != restore_catalog_error ] || exit 3
                echo swapped > "$DB_STATE"
                ;;
            'DROP DATABASE IF EXISTS '*)
                [ "\$mode" != restore_cleanup_error ] || exit 3
                echo live > "$DB_STATE"
                ;;
            'SELECT datname FROM pg_database '*)
                [ "\$mode" != restore_catalog_error ] || exit 3
                case "\$sql" in
                    *'WHERE left(datname,'*)
                        echo investing_companion_pre_restore_20260101_000000
                        exit 0
                        ;;
                esac
                stage="\$(cat "$DB_STATE.stage")"
                kept="\${stage/_restore_/_pre_restore_}"
                case "\$(cat "$DB_STATE")" in
                    renamed) printf '%s\n' "\$kept" "\$stage" ;;
                    swapped) printf '%s\n' investing_companion "\$kept" ;;
                    *) printf '%s\n' investing_companion "\$stage" ;;
                esac
                ;;
            *) echo "docker stub: unexpected SQL: \$sql" >&2; exit 99 ;;
        esac
        exit 0
    fi
    if [ "\$tool" = "psql" ] && [ "\$interactive" -eq 1 ]; then
        cat > "$PSQL_STDIN"
        if [ "\$mode" = "restore_sqlerror" ] || [ "\$mode" = "restore_cleanup_error" ]; then
            echo "ERROR:  relation \"public.trades\" already exists" >&2
            # Real psql: exit 3 with ON_ERROR_STOP, otherwise keep going and exit 0.
            if [ "\$on_error_stop" -eq 1 ]; then exit 3; fi
            exit 0
        fi
        exit 0
    fi
fi
echo "docker stub: unexpected call: \$*" >&2
exit 99
STUB
chmod +x "$STUBDIR/docker"

# --- Safety preflight --------------------------------------------------------
# shellcheck disable=SC2016  # the literal line, not an expansion
EXPECTED_PATH_LINE='export PATH="$PATH:/usr/local/bin"'
for script in "$BACKUP_SH" "$RESTORE_SH"; do
    if [ "$(grep -cE '^[[:space:]]*(export[[:space:]]+)?PATH=' "$script")" -ne 1 ] || ! grep -qxF "$EXPECTED_PATH_LINE" "$script"; then
        refuse "$script changes PATH in a way that could put a real docker ahead of the stub"
    fi
done
RESOLVED_DOCKER="$(PATH="$STUBDIR:$PATH" bash -c 'command -v docker')"
if [ "$RESOLVED_DOCKER" != "$STUBDIR/docker" ]; then
    refuse "docker resolves to '$RESOLVED_DOCKER', not the stub"
fi

assert_stub_served() {
    local first
    first="$(head -n 1 "$DOCKER_LOG")"
    assert_eq "docker stub served the container check" "$first" "ps --format {{.Names}}"
}

# --- Runners -----------------------------------------------------------------
OUT=""
EXIT=0

# new_backup_dir NAME: a scratch dir holding one 2020 backup (past retention)
# and one fresh backup.
new_backup_dir() {
    local dir="$WORKDIR/$1"
    mkdir -p "$dir/backups"
    cp "$FIXTURES/good.sql.gz" "$dir/backups/investing_companion_20200101_000000.sql.gz"
    touch -t 202001010000 "$dir/backups/investing_companion_20200101_000000.sql.gz"
    cp "$FIXTURES/good.sql.gz" "$dir/backups/investing_companion_recent.sql.gz"
    echo "$dir"
}

listing() {
    ls -A "$1"
}

run_backup() {
    local mode="$1" dir="$2"
    : > "$DOCKER_LOG"
    OUT="$(cd "$dir" && POSTGRES_USER='' POSTGRES_DB='' DOCKER_STUB_MODE="$mode" PATH="$STUBDIR:$PATH" bash "$BACKUP_SH" "$dir/backups" 2>&1)"
    EXIT=$?
}

run_restore() {
    local mode="$1" file="$2" db_name="${3:-}" dir
    dir="$WORKDIR/restore-$mode-$(basename "$file")"
    mkdir -p "$dir"
    : > "$DOCKER_LOG"
    echo live > "$DB_STATE"
    rm -f "$PSQL_STDIN"
    OUT="$(cd "$dir" && printf 'RESTORE\n\n' | POSTGRES_USER='' POSTGRES_DB="$db_name" DOCKER_STUB_MODE="$mode" PATH="$STUBDIR:$PATH" bash "$RESTORE_SH" "$file" 2>&1)"
    EXIT=$?
}

# Normalize only the generated suffix, leaving database names and call order
# visible in assertions without making production's clock a test seam.
restore_log() {
    sed -E 's/[0-9]{8}_[0-9]{6}/STAMP/g' "$DOCKER_LOG"
}

restore_output() {
    sed -E 's/[0-9]{8}_[0-9]{6}/STAMP/g' <<< "$OUT"
}

# expect_failed_backup MODE REASON: non-zero exit, no new file, nothing deleted.
expect_failed_backup() {
    local mode="$1" reason="$2" dir before after
    dir="$(new_backup_dir "backup-$mode")"
    before="$(listing "$dir/backups")"
    run_backup "$mode" "$dir"
    assert_stub_served
    check "exit code is non-zero (got $EXIT)" "$(status_of [ "$EXIT" -ne 0 ])"
    after="$(listing "$dir/backups")"
    assert_eq "backup dir unchanged: no new or partial file, old backups kept" "$after" "$before"
    assert_contains "reason printed" "$OUT" "$reason"
    assert_contains "failure line printed" "$OUT" "ERROR: Backup FAILED"
    assert_not_contains "no success line" "$OUT" "Backup completed successfully"
    assert_not_contains "retention did not run" "$OUT" "Cleaning up backups"
}

# Check rejection as well as acceptance, isolating deliberate assertion failures
# with local counters so a broken matcher cannot silently pass the safety tests.
# shellcheck disable=SC2329  # invoked through status_of
matcher_result() {
    local expected_failures="$1" PASS=0 FAIL=0
    shift
    "$@" > "$WORKDIR/matcher-result.log"
    [ "$FAIL" -eq "$expected_failures" ]
}

echo "=== test-backup-restore.sh ==="
echo ""

echo "-- assertions: literal, contiguous multiline substrings --"
MATCH_HAYSTACK=$'prefix\n[database]*\nstaging\nsuffix'
MATCH_NEEDLE=$'[database]*\nstaging'
MATCH_SEPARATED=$'[database]*\ngap\nstaging'
check "contains accepts literal multiline substring" \
    "$(status_of matcher_result 0 assert_contains fixture "$MATCH_HAYSTACK" "$MATCH_NEEDLE")"
check "contains rejects noncontiguous multiline text" \
    "$(status_of matcher_result 1 assert_contains fixture "$MATCH_SEPARATED" "$MATCH_NEEDLE")"
check "contains rejects absent text" \
    "$(status_of matcher_result 1 assert_contains fixture "$MATCH_HAYSTACK" missing)"
check "not-contains rejects literal multiline substring" \
    "$(status_of matcher_result 1 assert_not_contains fixture "$MATCH_HAYSTACK" "$MATCH_NEEDLE")"
check "not-contains accepts noncontiguous multiline text" \
    "$(status_of matcher_result 0 assert_not_contains fixture "$MATCH_SEPARATED" "$MATCH_NEEDLE")"
check "not-contains accepts absent text" \
    "$(status_of matcher_result 0 assert_not_contains fixture "$MATCH_HAYSTACK" missing)"
echo ""

# --- Backup ------------------------------------------------------------------
echo "-- backup: pg_dump exits non-zero --"
expect_failed_backup dump_fail "ERROR: pg_dump failed"
echo ""

echo "-- backup: dump cut off (no completion line) --"
expect_failed_backup dump_truncated "ERROR: dump has no completion line"
assert_contains "verification failure printed" "$OUT" "ERROR: Backup failed verification"
echo ""

echo "-- backup: dump below the size floor --"
expect_failed_backup dump_tiny "ERROR: dump is smaller than"
echo ""

echo "-- backup: container not running --"
expect_failed_backup no_container "is not running"
assert_not_contains "pg_dump never called" "$(cat "$DOCKER_LOG")" "pg_dump"
echo ""

echo "-- backup: good dump is kept and retention runs --"
DIR_OK="$(new_backup_dir backup-ok)"
run_backup dump_ok "$DIR_OK"
assert_stub_served
check "exit code is 0 (got $EXIT)" "$(status_of [ "$EXIT" -eq 0 ])"
assert_contains "success line printed" "$OUT" "Backup completed successfully"
check "2020 backup removed by retention" "$(status_of [ ! -e "$DIR_OK/backups/investing_companion_20200101_000000.sql.gz" ])"
check "recent backup kept" "$(status_of [ -e "$DIR_OK/backups/investing_companion_recent.sql.gz" ])"
NEW_FILES="$(cd "$DIR_OK/backups" && find . -name 'investing_companion_2*.sql.gz' ! -name 'investing_companion_20200101_000000.sql.gz' | wc -l)"
assert_eq "exactly one new dated backup" "$((NEW_FILES + 0))" "1"
assert_eq "no partial file left" "$(cd "$DIR_OK/backups" && find . -name '*.partial' | wc -l | tr -d ' ')" "0"
NEW_FILE="$(cd "$DIR_OK/backups" && find . -name 'investing_companion_2*.sql.gz' ! -name 'investing_companion_20200101_000000.sql.gz')"
if [ -n "$NEW_FILE" ] && gunzip -c "$DIR_OK/backups/$NEW_FILE" | cmp -s - "$GOOD_SQL"; then
    check "new backup holds the full dump" 0
else
    check "new backup holds the full dump" 1
fi
echo ""

# --- Restore -----------------------------------------------------------------
expect_refused_restore() {
    local file="$1" reason="$2" log
    run_restore restore_ok "$file"
    log="$(cat "$DOCKER_LOG")"
    assert_stub_served
    check "exit code is non-zero (got $EXIT)" "$(status_of [ "$EXIT" -ne 0 ])"
    assert_contains "reason printed" "$OUT" "$reason"
    assert_contains "refusal printed" "$OUT" "ERROR: refusing to restore"
    assert_contains "says nothing was dropped" "$OUT" "Nothing was dropped"
    assert_not_contains "DROP DATABASE never sent" "$log" "DROP DATABASE"
    assert_not_contains "psql never called" "$log" "psql"
    assert_not_contains "no success line" "$OUT" "Restore completed successfully"
}

echo "-- restore: file is not gzip --"
expect_refused_restore "$FIXTURES/not-gzip.sql.gz" "ERROR: not a valid gzip archive"
echo ""

echo "-- restore: gzip archive cut off --"
expect_refused_restore "$FIXTURES/cut-archive.sql.gz" "ERROR: not a valid gzip archive"
echo ""

echo "-- restore: dump cut off (no completion line) --"
expect_refused_restore "$FIXTURES/truncated.sql.gz" "ERROR: dump has no completion line"
echo ""

echo "-- restore: dump below the size floor --"
expect_refused_restore "$FIXTURES/tiny.sql.gz" "ERROR: dump is smaller than"
echo ""

echo "-- restore: container not running --"
run_restore no_container "$FIXTURES/good.sql.gz"
assert_stub_served
check "exit code is non-zero (got $EXIT)" "$(status_of [ "$EXIT" -ne 0 ])"
assert_contains "reason printed" "$OUT" "is not running"
assert_not_contains "DROP DATABASE never sent" "$(cat "$DOCKER_LOG")" "DROP DATABASE"
echo ""

echo "-- restore: derived database names cannot be truncated --"
run_restore restore_ok "$FIXTURES/good.sql.gz" "database_name_that_would_exceed_the_identifier_limit"
check "long database name exits non-zero" "$(status_of [ "$EXIT" -ne 0 ])"
assert_contains "identifier limit reason printed" "$OUT" "ERROR: database name is too long for staging and retained database names"
assert_not_contains "long database name never reaches SQL" "$(cat "$DOCKER_LOG")" psql
echo ""

echo "-- restore: exact 63-byte and 64-byte kept-name boundaries --"
# _pre_restore_ is 13 bytes; YYYYMMDD_HHMMSS is 15: bases of 35/36 bytes.
DB_35=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
DB_36="${DB_35}a"
run_restore restore_ok "$FIXTURES/good.sql.gz" "$DB_35"
check "63-byte kept name is accepted" "$(status_of [ "$EXIT" -eq 0 ])"
assert_contains "63-byte kept name is retained" "$(restore_output)" "Kept database: ${DB_35}_pre_restore_STAMP (42 MB)"
run_restore restore_ok "$FIXTURES/good.sql.gz" "$DB_36"
check "64-byte kept name is refused" "$(status_of [ "$EXIT" -ne 0 ])"
assert_contains "64-byte boundary explains refusal" "$OUT" "ERROR: database name is too long for staging and retained database names"
assert_not_contains "64-byte boundary never reaches SQL" "$(cat "$DOCKER_LOG")" psql
echo ""

echo "-- restore: missing live database is restored without keeping a phantom --"
run_restore restore_missing_ok "$FIXTURES/good.sql.gz"
LOG_MISSING="$(restore_log)"
check "missing live restores successfully" "$(status_of [ "$EXIT" -eq 0 ])"
assert_contains "missing live reports none kept" "$OUT" "No live database existed, so none was kept."
assert_not_contains "missing live has no unchanged claim" "$OUT" "is unchanged"
assert_not_contains "missing live has no size query" "$LOG_MISSING" pg_database_size
assert_not_contains "missing live has no live termination" "$LOG_MISSING" "WHERE datname = 'investing_companion' AND"
assert_not_contains "missing live is not renamed" "$LOG_MISSING" 'ALTER DATABASE "investing_companion"'
assert_not_contains "missing live success drops nothing" "$LOG_MISSING" 'DROP DATABASE'
assert_contains "missing live promotes staging" "$LOG_MISSING" 'ALTER DATABASE "investing_companion_restore_STAMP" RENAME TO "investing_companion";'
assert_contains "missing live terminates staging after post_restore and before promotion" "$LOG_MISSING" \
"exec investing_db psql -X -v ON_ERROR_STOP=1 -U investing_prod -d investing_companion_restore_STAMP -c SELECT timescaledb_post_restore();
exec investing_db psql -X -v ON_ERROR_STOP=1 -U investing_prod -d postgres -c SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'investing_companion_restore_STAMP' AND pid <> pg_backend_pid();
exec investing_db psql -X -v ON_ERROR_STOP=1 -U investing_prod -d postgres -c ALTER DATABASE \"investing_companion_restore_STAMP\" RENAME TO \"investing_companion\";"
echo ""

echo "-- restore: missing live, staging failure lists earlier kept copies --"
run_restore restore_missing_post_error "$FIXTURES/good.sql.gz"
LOG_MISSING="$(restore_log)"
check "missing live staging failure exits non-zero" "$(status_of [ "$EXIT" -ne 0 ])"
assert_contains "missing live failure is explicit" "$OUT" "No live database named 'investing_companion' exists."
assert_contains "missing live failure lists earlier kept copies" "$OUT" "investing_companion_pre_restore_20260101_000000"
assert_not_contains "missing live failure has no unchanged claim" "$OUT" "is unchanged"
assert_contains "missing live failure drops staging" "$LOG_MISSING" 'DROP DATABASE IF EXISTS "investing_companion_restore_STAMP";'
assert_not_contains "missing live failure never swaps" "$LOG_MISSING" 'ALTER DATABASE'
assert_not_contains "missing live failure has no success line" "$OUT" "Restore completed successfully"
echo ""

echo "-- restore: existence query errors are not treated as missing --"
run_restore restore_exists_error "$FIXTURES/good.sql.gz"
LOG_FAIL="$(restore_log)"
check "existence query failure exits non-zero" "$(status_of [ "$EXIT" -ne 0 ])"
assert_contains "existence query failure printed" "$OUT" "ERROR: Restore FAILED"
assert_not_contains "existence query failure never creates staging" "$LOG_FAIL" 'CREATE DATABASE'
assert_not_contains "existence query failure never swaps" "$LOG_FAIL" 'ALTER DATABASE'
assert_not_contains "existence query failure does not assert missing" "$OUT" "No live database"
assert_not_contains "existence query failure does not assert unchanged" "$OUT" "is unchanged"
assert_not_contains "existence query failure has no success line" "$OUT" "Restore completed successfully"
echo ""

echo "-- restore: staging failures never touch live --"
for MODE in restore_create_error restore_extension_error restore_pre_error restore_sqlerror restore_post_error restore_size_error; do
    run_restore "$MODE" "$FIXTURES/good.sql.gz"
    LOG_FAIL="$(restore_log)"
    assert_stub_served
    check "$MODE: exit code is non-zero (got $EXIT)" "$(status_of [ "$EXIT" -ne 0 ])"
    assert_contains "$MODE: failure line printed" "$OUT" "ERROR: Restore FAILED"
    assert_contains "$MODE: live unchanged" "$OUT" "live database 'investing_companion' is unchanged"
    assert_not_contains "$MODE: live never dropped" "$LOG_FAIL" 'DROP DATABASE IF EXISTS "investing_companion";'
    assert_not_contains "$MODE: live never renamed" "$LOG_FAIL" 'ALTER DATABASE "investing_companion"'
    assert_not_contains "$MODE: live connections never ended" "$LOG_FAIL" 'pg_terminate_backend'
    assert_not_contains "$MODE: no success line" "$OUT" "Restore completed successfully"
    if [ "$MODE" = restore_create_error ]; then
        assert_not_contains "failed CREATE must not drop a possibly pre-existing database" "$LOG_FAIL" 'DROP DATABASE'
    else
        assert_contains "$MODE: staging dropped" "$LOG_FAIL" 'DROP DATABASE IF EXISTS "investing_companion_restore_STAMP";'
    fi
done
echo ""

echo "-- restore: staging cleanup failure is reported --"
run_restore restore_cleanup_error "$FIXTURES/good.sql.gz"
check "cleanup failure exits non-zero" "$(status_of [ "$EXIT" -ne 0 ])"
assert_contains "cleanup failure names staging database" "$(restore_output)" "Could not drop staging database 'investing_companion_restore_STAMP'"
assert_contains "cleanup failure preserves live" "$OUT" "live database 'investing_companion' is unchanged"
assert_not_contains "cleanup failure prints no success" "$OUT" "Restore completed successfully"
echo ""

echo "-- restore: swap cannot begin --"
for MODE in restore_terminate_error restore_stage_terminate_error restore_live_rename_error; do
    run_restore "$MODE" "$FIXTURES/good.sql.gz"
    LOG_FAIL="$(restore_log)"
    check "$MODE: exit code is non-zero" "$(status_of [ "$EXIT" -ne 0 ])"
    assert_contains "$MODE: live name unchanged" "$OUT" "live database 'investing_companion' is unchanged"
    assert_contains "$MODE: staging dropped" "$LOG_FAIL" 'DROP DATABASE IF EXISTS "investing_companion_restore_STAMP";'
    assert_not_contains "$MODE: staging not promoted" "$LOG_FAIL" 'ALTER DATABASE "investing_companion_restore_STAMP"'
    assert_not_contains "$MODE: no success line" "$OUT" "Restore completed successfully"
done
echo ""

echo "-- restore: second rename fails, old live is retained with recovery instructions --"
run_restore restore_stage_rename_error "$FIXTURES/good.sql.gz"
LOG_FAIL="$(restore_log)"
OUT_FAIL="$(restore_output)"
check "second rename failure exits non-zero" "$(status_of [ "$EXIT" -ne 0 ])"
assert_contains "reports actual database names" "$OUT_FAIL" $'Database names now present:\ninvesting_companion_pre_restore_STAMP\ninvesting_companion_restore_STAMP'
assert_contains "prints exact recovery SQL" "$OUT_FAIL" 'ALTER DATABASE "investing_companion_pre_restore_STAMP" RENAME TO "investing_companion";'
assert_not_contains "nothing dropped after partial swap" "$LOG_FAIL" 'DROP DATABASE'
assert_not_contains "does not falsely claim live is unchanged" "$OUT_FAIL" "live database 'investing_companion' is unchanged"
assert_not_contains "second rename failure prints no success" "$OUT" "Restore completed successfully"
echo ""

echo "-- restore: catalog query failure does not invent database names --"
run_restore restore_catalog_error "$FIXTURES/good.sql.gz"
# This mode fails the second rename too, then the catalog query.
check "catalog query failure exits non-zero" "$(status_of [ "$EXIT" -ne 0 ])"
assert_contains "catalog query failure is explicit" "$OUT" "Could not query database names; inspect pg_database before taking recovery action."
assert_not_contains "catalog query failure prints no success" "$OUT" "Restore completed successfully"
echo ""

echo "-- restore: good file stages TimescaleDB, swaps, and keeps old live --"
run_restore restore_ok "$FIXTURES/good.sql.gz"
LOG_OK="$(restore_log)"
OUT_OK="$(restore_output)"
assert_stub_served
check "exit code is 0 (got $EXIT)" "$(status_of [ "$EXIT" -eq 0 ])"
assert_contains "success line printed" "$OUT" "Restore completed successfully"
assert_contains "kept database and size printed" "$OUT_OK" "Kept database: investing_companion_pre_restore_STAMP (42 MB)"
assert_contains "operator owns dropping kept database" "$OUT" "It is kept; the operator must drop it explicitly when no longer needed."
assert_not_contains "success never drops any database" "$LOG_OK" 'DROP DATABASE'
assert_eq "docker calls: stage, Timescale pre/load/post, size, terminate, rename live then staging" "$LOG_OK" \
"ps --format {{.Names}}
exec investing_db psql -X -v ON_ERROR_STOP=1 -U investing_prod -d postgres -At -c SELECT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'investing_companion');
exec investing_db psql -X -v ON_ERROR_STOP=1 -U investing_prod -d postgres -c CREATE DATABASE \"investing_companion_restore_STAMP\" TEMPLATE template0;
exec investing_db psql -X -v ON_ERROR_STOP=1 -U investing_prod -d investing_companion_restore_STAMP -c CREATE EXTENSION IF NOT EXISTS timescaledb;
exec investing_db psql -X -v ON_ERROR_STOP=1 -U investing_prod -d investing_companion_restore_STAMP -c SELECT timescaledb_pre_restore();
exec -i investing_db psql -X -v ON_ERROR_STOP=1 --single-transaction -U investing_prod -d investing_companion_restore_STAMP
exec investing_db psql -X -v ON_ERROR_STOP=1 -U investing_prod -d investing_companion_restore_STAMP -c SELECT timescaledb_post_restore();
exec investing_db psql -X -v ON_ERROR_STOP=1 -U investing_prod -d postgres -At -c SELECT pg_size_pretty(pg_database_size('investing_companion'));
exec investing_db psql -X -v ON_ERROR_STOP=1 -U investing_prod -d postgres -c SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'investing_companion' AND pid <> pg_backend_pid();
exec investing_db psql -X -v ON_ERROR_STOP=1 -U investing_prod -d postgres -c SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'investing_companion_restore_STAMP' AND pid <> pg_backend_pid();
exec investing_db psql -X -v ON_ERROR_STOP=1 -U investing_prod -d postgres -c ALTER DATABASE \"investing_companion\" RENAME TO \"investing_companion_pre_restore_STAMP\";
exec investing_db psql -X -v ON_ERROR_STOP=1 -U investing_prod -d postgres -c ALTER DATABASE \"investing_companion_restore_STAMP\" RENAME TO \"investing_companion\";"
if [ -f "$PSQL_STDIN" ] && cmp -s "$PSQL_STDIN" "$GOOD_SQL"; then
    check "psql received the full dump" 0
else
    check "psql received the full dump" 1
fi
echo ""

echo "========================================="
echo "PASS: $PASS  FAIL: $FAIL"
echo "========================================="

if [ "$FAIL" -ne 0 ]; then
    exit 1
fi
exit 0
