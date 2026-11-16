"""
Reusable logic for the session-chair copy (data migration 0002).

Kept out of the migration file so it can be unit-tested; the migration calls it with historical
model classes via ``apps.get_model``. It only touches fields that exist in both the historical and
the current models, so it is safe to run from a migration.
"""

from typing import Any

from .models import DEFAULT_ROLE_DESCRIPTION, DEFAULT_ROLE_NAME


def copy_session_chairs(
    *,
    event_model: Any,
    talk_model: Any,
    role_model: Any,
    assignment_model: Any,
) -> int:
    """
    Give every event a "Session Chair" role and copy each talk's chair onto it.

    Returns how many talks had a chair to copy. Safe to run twice: the role is looked up before it
    is created, and a chair that is already an assignment is skipped by the unique constraints.
    """
    role_by_event = {}
    for event in event_model.objects.all():
        role, _created = role_model.objects.get_or_create(
            event=event,
            name=DEFAULT_ROLE_NAME,
            defaults={"description": DEFAULT_ROLE_DESCRIPTION},
        )
        role_by_event[event.pk] = role

    chaired = list(
        talk_model.objects.filter(session_chair__isnull=False).values_list(
            "pk",
            "event_id",
            "session_chair_id",
        ),
    )
    assignment_model.objects.bulk_create(
        [
            assignment_model(
                talk_id=talk_id,
                role=role_by_event[event_id],
                slot_index=0,
                user_id=user_id,
                source="claimed",
            )
            for talk_id, event_id, user_id in chaired
        ],
        ignore_conflicts=True,
    )
    return len(chaired)
