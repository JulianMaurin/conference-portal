"""Shared ``--event-slug`` handling for the commands that write video links onto talks."""

from django.core.management.base import CommandError

from events.models import Event


def resolve_event(event_slug: str | None) -> Event | None:
    """
    Return the event a run is scoped to, or None for a run over every event.

    A slug that does not resolve is an operator error (a typo, or an event that was never imported):
    abort rather than silently widening the run to every event's talks.
    """
    event_slug = (event_slug or "").strip()
    if not event_slug:
        return None

    event = Event.objects.filter(slug=event_slug).first()
    if event is None:
        msg = (
            f"Event '{event_slug}' not found. Pass an existing --event-slug, or an empty "
            "one (--event-slug '') to update talks of every event."
        )
        raise CommandError(msg)
    return event
