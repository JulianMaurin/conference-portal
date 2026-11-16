"""
Give every existing event a "Session Chair" role and copy the chairs onto it.

Before this app, a talk had one optional ``session_chair``. Each of those becomes an assignment to
the event's chair role, marked as claimed because that is how they were made. The logic lives in
staffing/chair_backfill.py.

``Talk.session_chair`` is left in place and untouched, so the previous release still finds its data
if this one has to be rolled back. That is also why the reverse step has nothing to undo. A later
migration drops the column once this release has proven itself.
"""

from typing import TYPE_CHECKING

from django.db import migrations

from staffing.chair_backfill import copy_session_chairs


if TYPE_CHECKING:
    from django.db.backends.base.schema import BaseDatabaseSchemaEditor
    from django.db.migrations.state import StateApps


def forwards(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Create the chair role per event and one assignment per chaired talk."""
    copy_session_chairs(
        event_model=apps.get_model("events", "Event"),
        talk_model=apps.get_model("talks", "Talk"),
        role_model=apps.get_model("staffing", "StaffRole"),
        assignment_model=apps.get_model("staffing", "Assignment"),
    )


class Migration(migrations.Migration):
    dependencies = [
        ("staffing", "0001_initial"),
        ("talks", "0035_alter_streaming_video_link"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
