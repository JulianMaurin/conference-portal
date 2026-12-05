"""Tests for the lock that keeps two imports of one event from running at once."""

import contextlib
from contextlib import contextmanager
from io import StringIO
from typing import TYPE_CHECKING

import pytest
from django.core.management import CommandError, call_command
from django.db import DatabaseError, connection, connections, transaction

from talks.management.commands._pretalx import lock
from talks.management.commands._pretalx.lock import _lock_key, event_import_lock
from talks.models import Talk


if TYPE_CHECKING:
    from collections.abc import Iterator

    from django.db.backends.base.base import BaseDatabaseWrapper


def _run_import() -> None:
    call_command(
        "import_pretalx_talks",
        "--event-slug=locked-evt",
        "--event-name=Locked",
        "--api-token=tok",
        "--skip-images",
        stdout=StringIO(),
        stderr=StringIO(),
    )


@pytest.mark.django_db
def test_an_import_refuses_to_start_while_another_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    """The second run fails at once, before it fetches or writes anything."""

    @contextmanager
    def held_elsewhere(_slug: str) -> Iterator[bool]:
        yield False

    fetched: list[str] = []
    monkeypatch.setattr(
        "talks.management.commands.import_pretalx_talks.event_import_lock", held_elsewhere
    )
    monkeypatch.setattr(
        "talks.management.commands.import_pretalx_talks.fetch_submissions",
        lambda *args, **_kwargs: fetched.append(args[1]) or [],
    )

    with pytest.raises(CommandError, match="Another Pretalx import of event 'locked-evt'"):
        _run_import()

    assert fetched == []
    assert not Talk.objects.exists()


@pytest.mark.skipif(connection.vendor != "postgresql", reason="advisory locks are PostgreSQL's")
@pytest.mark.django_db(transaction=True)
def test_the_lock_is_held_across_connections_and_released_after() -> None:
    """A second connection cannot take the lock until the first one lets it go."""
    other = connections.create_connection("default")
    try:
        with event_import_lock("evt") as first:
            assert first
            assert _try_from(other, "evt") is False
        assert _try_from(other, "evt") is True
    finally:
        other.close()


def _try_from(conn: BaseDatabaseWrapper, slug: str) -> bool:
    """Try the import lock for *slug* on *conn*, releasing it again if it was taken."""
    key = _lock_key(slug)
    with conn.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [key])
        taken = bool(cursor.fetchone()[0])
        if taken:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [key])
    return taken


@pytest.mark.django_db
def test_other_databases_always_get_the_lock() -> None:
    """SQLite runs one writer at a time anyway, so the lock never stands in the way there."""
    if connection.vendor == "postgresql":
        pytest.skip("covered by the PostgreSQL test")
    with event_import_lock("evt") as acquired:
        assert acquired


@pytest.mark.skipif(connection.vendor != "postgresql", reason="advisory locks are PostgreSQL's")
@pytest.mark.django_db(transaction=True)
def test_an_import_error_in_an_aborted_transaction_is_not_hidden() -> None:
    """
    The run's own error comes out, and the lock does not stay with the connection.

    A failed statement aborts the transaction, so the unlock in the ``finally`` fails as well. It
    used to raise, and its InFailedSqlTransaction took the place of the error that mattered.
    """
    other = connections.create_connection("default")
    try:
        with pytest.raises(ZeroDivisionError):
            _import_that_fails_in_an_aborted_transaction()

        assert _try_from(other, "evt") is True
    finally:
        other.close()


def test_a_failed_unlock_closes_the_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    """Closing the connection is what releases a session lock that could not be unlocked."""
    fake = _FailingUnlockConnection()
    monkeypatch.setattr(lock, "connection", fake)

    with pytest.raises(ValueError, match="import failed"):
        _import_that_fails()

    assert fake.closed


def test_a_failed_unlock_ends_a_pooled_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    The underlying connection is closed too, so a pool cannot hand the lock to the next run.

    With ``DJANGO_DB_POOL`` on, closing Django's wrapper only returns the session to the pool, and
    the session lock goes with it.
    """
    fake = _FailingUnlockConnection()
    fake.connection = _RawConnection()
    monkeypatch.setattr(lock, "connection", fake)

    with pytest.raises(ValueError, match="import failed"):
        _import_that_fails()

    assert fake.connection.closed
    assert fake.closed


def _import_that_fails_in_an_aborted_transaction() -> None:
    with transaction.atomic(), event_import_lock("evt"):
        with connection.cursor() as cursor, contextlib.suppress(DatabaseError):
            cursor.execute("SELECT 1 / 0")
        raise ZeroDivisionError


def _import_that_fails() -> None:
    with event_import_lock("evt") as acquired:
        assert acquired
        raise ValueError("import failed")  # noqa: EM101, TRY003  # a test's own error


class _FailingUnlockConnection:
    """A PostgreSQL connection stand-in that grants the lock and then fails to release it."""

    vendor = "postgresql"

    def __init__(self) -> None:
        self.closed = False
        self.connection: _RawConnection | None = None

    @contextmanager
    def cursor(self) -> Iterator[_FailingUnlockConnection]:
        yield self

    def execute(self, sql: str, _params: list[int]) -> None:
        if "unlock" in sql:
            raise DatabaseError("current transaction is aborted")  # noqa: EM101, TRY003

    def fetchone(self) -> tuple[bool]:
        return (True,)

    def close(self) -> None:
        self.closed = True


class _RawConnection:
    """The psycopg connection under Django's wrapper, which only records that it was closed."""

    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True
