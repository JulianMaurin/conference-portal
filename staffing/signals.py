"""Signal handlers that keep staffing data in step with events."""

from typing import Any

from django.db.models.signals import post_save
from django.dispatch import receiver

from events.models import Event

from .models import StaffRole


@receiver(post_save, sender=Event)
def create_default_role(
    sender: type[Event],  # noqa: ARG001
    instance: Event,
    created: bool,  # noqa: FBT001
    raw: bool = False,  # noqa: FBT001, FBT002
    **kwargs: Any,  # noqa: ARG001
) -> None:
    """
    Give every new event one "Session Chair" role, so chairing works with no setup.

    Only on creation: an organizer who later renames or deletes the role must not get it back on the
    next save of the event. Skipped for fixture loading (``raw``), which brings its own rows.
    """
    if created and not raw:
        StaffRole.objects.create_default_for(instance)
