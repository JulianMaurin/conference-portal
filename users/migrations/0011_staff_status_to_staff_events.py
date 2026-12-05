"""
Carry volunteers who relied on staff status over to per-event staff.

Until now, staff status plus a ticket for an event made someone a volunteer of that event, and
staff status alone made them a Q&A moderator of every event. Both now come from ``staff_events``
only. So nobody loses the volunteering they had, each non-superuser with staff status becomes staff
for the events they hold a ticket for. Moderation of events they hold no ticket for is not carried
over: that was the account-wide behavior this change removes.
"""

from django.db import migrations


def forwards(apps, schema_editor):  # type: ignore[no-untyped-def]
    """Add every event a staff-status user is a member of to their ``staff_events``."""
    del schema_editor
    user_model = apps.get_model("users", "CustomUser")
    for user in user_model.objects.filter(is_staff=True, is_superuser=False):
        user.staff_events.add(*user.events.all())


class Migration(migrations.Migration):
    """Data migration only; reversing it leaves ``staff_events`` as it is."""

    dependencies = [
        ("users", "0010_customuser_staff_events"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
