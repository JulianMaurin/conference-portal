#!/bin/bash
# Dump the Postgres database in $POSTGRES_CONTAINER to a timestamped .sql file in $BKP_DIR.
#
# Set BACKUP_KEEP to a positive number to keep only that many of the newest dumps afterwards. Unset,
# every dump is kept. The same name and rule as the pre-deploy dumps in deploy/deploy-event.sh.
#
# Fails loudly instead of leaving a fake backup: a plain `... > file` truncates the output file
# before pg_dump runs, so a failed dump (DB down, wrong container, auth error) used to leave a
# 0-byte file and still exit 0. Here the required env vars are checked, the dump goes to a temp
# file, and that file is only promoted to the final name once pg_dump actually succeeds.
set -euo pipefail
# The dump holds attendee data, so only the user running the backup may read it.
umask 077

: "${POSTGRES_CONTAINER:?Set POSTGRES_CONTAINER to the running Postgres container name}"
: "${BKP_DIR:?Set BKP_DIR to the directory where backups should be written}"
# Checked before the dump, so a typo fails at once instead of after a dump it then cannot prune.
if [[ -n "${BACKUP_KEEP:-}" && ! "${BACKUP_KEEP}" =~ ^[1-9][0-9]*$ ]]; then
    echo "BACKUP_KEEP must be a positive whole number, got '${BACKUP_KEEP}'." >&2
    exit 1
fi

mkdir -p "${BKP_DIR}"

timestamp="$(date +%Y-%m-%d_%H-%M-%S)"
final="${BKP_DIR}/${timestamp}-postgres-backup.sql"
tmp="${final}.partial"

# POSTGRES_USER / POSTGRES_DB are resolved inside the container, hence the single quotes. No -t:
# a TTY turns line endings into CRLF and mixes pg_dump's stderr into the dump file.
if ! docker exec "${POSTGRES_CONTAINER}" \
    sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > "${tmp}"; then
    rm -f "${tmp}"
    echo "pg_dump failed; no backup written." >&2
    exit 1
fi

mv "${tmp}" "${final}"
echo "Backup written to ${final}"

# Only after a successful dump, so a failing cron job never deletes the backups it cannot replace.
# Names start with a timestamp, so a name sort is a date sort.
if [[ -n "${BACKUP_KEEP:-}" ]]; then
    find "${BKP_DIR}" -maxdepth 1 -name '*-postgres-backup.sql' -print0 | sort -z \
        | head -z -n "-${BACKUP_KEEP}" | xargs -0 -r rm -f --
fi
