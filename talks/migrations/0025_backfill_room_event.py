"""Backfill Room.event from each room's talks (see talks/room_backfill.py)."""

from typing import TYPE_CHECKING

from django.conf import settings
from django.db import migrations

from talks.room_backfill import FALLBACK_EVENT_SLUG, backfill_room_events, ensure_an_event


if TYPE_CHECKING:
    from django.db.backends.base.schema import BaseDatabaseSchemaEditor
    from django.db.migrations.state import StateApps


def forwards(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Assign Room.event to every room that has none, creating an event first if none exists."""
    room_model = apps.get_model("talks", "Room")
    event_model = apps.get_model("events", "Event")
    talk_model = apps.get_model("talks", "Talk")

    def log(msg: str) -> None:
        print(f"[0025_backfill_room_event] {msg}")

    ensure_an_event(
        event_model=event_model,
        needed=room_model.objects.filter(event__isnull=True).exists()
        or talk_model.objects.filter(event__isnull=True).exists(),
        slug=getattr(settings, "DEFAULT_EVENT", "") or FALLBACK_EVENT_SLUG,
        log=log,
    )
    backfill_room_events(
        room_model=room_model, event_model=event_model, talk_model=talk_model, log=log
    )


def backwards(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """
    Best-effort reverse: clear the event on every room.

    We cannot reconstruct which rooms were NULL before, so this nulls them all.
    pretalx_id is left untouched (it is not set by this migration).
    """
    apps.get_model("talks", "Room").objects.update(event=None)


class Migration(migrations.Migration):
    dependencies = [
        ("talks", "0024_room_event_pretalx_id"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
