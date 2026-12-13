#!/bin/sh
# Entity: Oracle Deployment
# Relationship: Captures and verifies a PostgreSQL 16 cluster with AGE and restores it only into a new directory.
# Run as the PostgreSQL OS user on a private backup host with the matching PG 16 tools.
set -eu
umask 077

fail() { printf '%s\n' "$1" >&2; exit 1; }

check_path() {
    case "$1" in /*) ;; *) fail 'Use an absolute directory path.' ;; esac
    [ "$1" != / ] && [ "$(realpath -m -- "$1")" = "$1" ] || fail 'Use a canonical path without symlinks.'
    parent=$(dirname -- "$1")
    while [ "$parent" != / ]; do
        [ ! -e "$parent/PG_VERSION" ] || fail 'Keep backup and restore targets outside existing clusters.'
        parent=$(dirname -- "$parent")
    done
}

manifest_digest() {
    sha256sum < "$1/backup_manifest" | cut -d ' ' -f 1
}

verify_backup() {
    [ -f "$1/backup_manifest" ] && [ -f "$1/PG_VERSION" ] && [ "$(cat "$1/PG_VERSION")" = 16 ] \
        || fail 'Expected a PostgreSQL 16 base backup.'
    [ "$(manifest_digest "$1")" = "$2" ] || fail 'Backup manifest digest mismatch.'
    [ -z "$(find "$1" -type l -print -quit)" ] || fail 'External links and tablespaces are unsupported.'
    pg_verifybackup --exit-on-error --quiet "$1"
}

[ "$(id -u)" != 0 ] || fail 'Use a non-root PostgreSQL OS user.'
case "$(pg_verifybackup --version)" in *' 16.'*) ;; *) fail 'Use the matching PostgreSQL 16 tools.' ;; esac

case "${1:-}" in
    backup)
        [ "$#" = 2 ] || fail 'Usage: backup NEW_BACKUP_DIRECTORY'
        : "${PGHOST:?Set the source PGHOST}" "${PGUSER:?Set the backup PGUSER}"
        check_path "$2"
        compatible=$(psql -X -w -qAt -v ON_ERROR_STOP=1 -c "
          SELECT current_setting('server_version_num')::int / 10000 = 16
             AND NOT EXISTS (SELECT FROM pg_tablespace WHERE spcname NOT IN ('pg_default','pg_global'))
             AND NOT pg_is_in_recovery()")
        [ "$compatible" = t ] || fail 'Expected a PostgreSQL 16 primary using only built-in tablespaces.'
        mkdir -m 0700 -- "$2" || fail 'Backup directory must be new.'
        pg_basebackup --no-password --format=plain --pgdata="$2" --wal-method=stream \
            --checkpoint=fast --manifest-checksums=SHA256
        digest=$(manifest_digest "$2")
        verify_backup "$2" "$digest"
        printf '%s\n' "$digest"
        ;;
    verify|restore)
        if [ "$1" = verify ]; then
            [ "$#" = 3 ] || fail 'Usage: verify BACKUP_DIRECTORY TRUSTED_MANIFEST_SHA256'
        else
            [ "$#" = 4 ] || fail 'Usage: restore BACKUP_DIRECTORY TRUSTED_MANIFEST_SHA256 NEW_DATA_DIRECTORY'
        fi
        check_path "$2"
        verify_backup "$2" "$3"
        if [ "$1" = restore ]; then
            check_path "$4"
            case "$4/" in "$2/"*) fail 'Restore outside the backup directory.' ;; esac
            mkdir -m 0700 -- "$4" || fail 'Restore directory must be new.'
            cp -a -- "$2/." "$4/"
            verify_backup "$4" "$3"
        fi
        ;;
    *) fail 'Choose backup, verify or restore.' ;;
esac
