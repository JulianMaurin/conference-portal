---
icon: lucide/activity
---

# Operations

This runbook covers daily production tasks: database backups, health checks, logs, scheduled Pretalx
checks, rollbacks, and volume permissions. For image builds and initial server setup, see
[Production deployment](index.md) and [CI/CD](ci-cd.md).

## Database backups

[`docker/backup_db.sh`](https://github.com/PioneersHub/conference-portal/blob/main/docker/backup_db.sh)
runs `pg_dump` inside the PostgreSQL container and writes one timestamped `.sql` dump per run.

Run a backup on the production host with both required environment variables set:

```bash
POSTGRES_CONTAINER=talks.pycon.de-postgres BKP_DIR=/var/backups/talks ./docker/backup_db.sh
```

- `POSTGRES_CONTAINER`: name of the running PostgreSQL container (`${CONTAINER_PREFIX}-postgres` in
    `compose.yaml`).
- `BKP_DIR`: host directory where `${BKP_DIR}/<YYYY-MM-DD_HH-MM-SS>-postgres-backup.sql` is written.

The script reads `POSTGRES_USER` and `POSTGRES_DB` from inside the container. It writes to a
`.partial` temporary file first and renames the file only after `pg_dump` succeeds. If `pg_dump`
fails, the script removes the temporary file and exits non-zero so cron alerts you.

To prune older backups automatically after each successful run, set `BACKUP_KEEP`:

```bash
POSTGRES_CONTAINER=talks.pycon.de-postgres BKP_DIR=/var/backups/talks BACKUP_KEEP=14 \
    ./docker/backup_db.sh
```

If a dump fails, `backup_db.sh` deletes no older backups. Copy `BKP_DIR` to an off-host backup
target regularly so a disk failure does not destroy your backups.

### Restore a backup

To restore a backup on the host, stop the Django container, recreate the database, pipe the SQL file
into `psql`, and start Django again. See the exact commands in
[Full stack in Docker](../development/docker-local.md#4-optional-restore-a-database-backup) and
[Rollback and migrations](ci-cd.md#rollback-and-migrations).

## Health checks

The public health endpoint `/ht/` uses `django-health-check` and returns HTTP 200 when healthy. Add
`?format=json` to receive JSON output:

```bash
curl -fsS "https://talks.pycon.de/ht/?format=json"
```

`/ht/` runs four side-effect-free checks:

- Cache (Redis 8)
- Database (PostgreSQL 18)
- Disk (`psutil`)
- Memory (`psutil`)

Mail and storage are excluded from public `/ht/`:

- Mail opens an outbound SMTP or Mailgun connection on every hit and can trigger false deploy
    rollbacks during an email-provider outage. Monitor mail delivery separately.
- Storage writes, reads, and deletes a file on every hit. To test storage health, sign in as a staff
    user and open `/ht/storage/` (non-staff users receive HTTP 404).

The container `HEALTHCHECK` probes `/ht/?format=json` with Python's `urllib` and requires HTTP 200.
The `start_period` in `compose.yaml` allows startup migrations to finish before health failures
count. `deploy-event` gates every deploy on this container health status.

## Logs

The app writes structured logs (`structlog` and `django-structlog`) as colored text to container
stdout and as one JSON object per line under `DJANGO_LOGS_DIR`. `SharedTimedRotatingFileHandler`
(`utils/log_rotation.py`) rotates files daily at midnight using a lock file so multiple uvicorn
workers never overwrite rotated archives.

| File         | Contents                                              | Retained       |
| ------------ | ----------------------------------------------------- | -------------- |
| `django.log` | Root, `django`, and app `INFO`+ events                | 30 daily files |
| `error.log`  | `ERROR`+ from requests, security, DB, and app loggers | 90 daily files |
| `auth.log`   | Authentication events from the `auth` logger          | 90 daily files |

Each request log line includes `request_id` and `user_id` so you can trace one request across log
entries. Client IP addresses are omitted from general app logs. `auth.log` is the one exception, on
purpose: each login, logout, and failed login records the client IP, and the file keeps 90 days.
Finding and blocking a credential-stuffing or code-guessing attack needs the IP, which is a
legitimate interest under GDPR Art. 6(1)(f). Name this in the privacy notice. Keep
`LOG_EMAIL_HASH=True` (the default) in production so log files store keyed HMAC hashes rather than
clear-text email addresses.

The iCalendar feed URLs carry a secret token in the path. The app logs write `<token>` in its place,
and so does the nginx access log. uvicorn writes no access log of its own (`--no-access-log`), so
the token does not reach `docker logs` either.

If `DJANGO_LOGS_DIR` is not writable by UID 65532, the container still starts, prints
`WARNING: log files disabled`, and sends all log events to `docker logs`. To restore file logging,
fix ownership on the host logs directory with `ensure_permissions.sh` and restart the container.

Docker's `json-file` driver caps container stdout logs at `10m` per file with 3 rotated files in
`compose.yaml`.

## Schedule the Pretalx detect job

Run `import_pretalx_talks --detect-only` every 10 minutes from cron or a systemd timer to keep the
pending-changes queue current without mutating live talks:

```cron
*/10 * * * * cd /srv/conference-portal && /srv/conference-portal/.venv/bin/python manage.py \
    import_pretalx_talks --detect-only --event-slug=pyconde-pydata-2026 >> logs/detect.log 2>&1
```

Call the virtual environment's `python` binary directly so project dependencies load without a shell
profile. Redirect stdout and stderr to `logs/detect.log`. For the full detect-and-review workflow,
see [Pretalx sync](../reference/pretalx-sync.md#scheduling-periodic-checks).

## Rollback

If a new deploy fails its health check, `deploy-event` rolls back `.env` to the previous git SHA
automatically and confirms that the old container returns healthy. If a healthy deploy has a bug,
push a new tag pointing at the previous good commit. See [CI/CD rollback](ci-cd.md#rollback) for the
full steps and [Rollback and migrations](ci-cd.md#rollback-and-migrations) for restoring a
pre-deploy database dump.

## Fix host volume permissions

The Django container runs as UID 65532 (`nonroot`). If a host was initialized with the old UID 10000
or if volume permissions drift, run `ensure_permissions.sh` as root on the host:

```bash
sudo APP_DOMAIN=<target> DEPLOY_USER=<deploy-user> ./docker/ensure_permissions.sh
```

This command gives UID 65532 write access to media and log directories and gives `<deploy-user>`
write access (with Nginx read access) to the static cache directory. See
[Production deployment](index.md#ensure_permissionssh) for the full directory ownership table.
