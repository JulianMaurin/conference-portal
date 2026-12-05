"""A per-event lock, so two Pretalx imports of one event cannot run at the same time."""

import hashlib
from contextlib import contextmanager
from typing import TYPE_CHECKING

import structlog
from django.db import DatabaseError, connection


if TYPE_CHECKING:
    from collections.abc import Iterator


logger = structlog.get_logger(__name__)


def _lock_key(event_slug: str) -> int:
    """Return the signed 64-bit advisory-lock key for *event_slug*."""
    digest = hashlib.sha256(f"pretalx-import:{event_slug}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


@contextmanager
def event_import_lock(event_slug: str) -> Iterator[bool]:
    """
    Hold the import lock for *event_slug* and yield True, or yield False when another run holds it.

    Two overlapping runs (a cron job and the admin's "Check Pretalx now" button, say) each saw a
    talk as missing and each created it, which left duplicate rows. This is a PostgreSQL advisory
    lock at session level: it does not depend on the request's transaction. It is released
    explicitly when the run ends, and the database drops it when the session ends, so a crashed run
    cannot block the next one. SQLite, used in
    development and tests, runs one writer at a time anyway, so there it always succeeds.
    """
    if connection.vendor != "postgresql":
        yield True
        return
    key = _lock_key(event_slug)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [key])
        acquired = bool(cursor.fetchone()[0])
    try:
        yield acquired
    finally:
        if acquired:
            _unlock(key)


def _unlock(key: int) -> None:
    """
    Release the lock, or end the database session when that fails.

    The unlock runs in a ``finally``, so it may run after the import failed and left the connection
    in an aborted transaction or broken. Raising from here would hide the error that caused it.
    Ending the session drops every session lock it held, so the lock cannot outlive the run.

    ``connection.close()`` alone does not end the session when ``DJANGO_DB_POOL`` is on: it hands
    the connection back to the pool, lock and all, and the next import of the event is refused until
    the pool drops that connection. So the underlying psycopg connection is closed first, which the
    pool then discards instead of reusing.
    """
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [key])
    except DatabaseError:
        logger.warning("pretalx_import_unlock_failed", exc_info=True)
        raw = connection.connection
        if raw is not None:
            raw.close()
        connection.close()
