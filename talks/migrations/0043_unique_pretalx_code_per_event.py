"""
Refuse a second talk with the same Pretalx code in one event.

Its own migration, so on PostgreSQL the rows 0042 moved are committed and checked before the index
is built.
"""

import django.db.models.functions.text
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("talks", "0042_talk_pretalx_code"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="talk",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Upper("pretalx_code"),
                models.F("event"),
                condition=models.Q(("pretalx_code", ""), _negated=True),
                name="unique_pretalx_code_per_event",
            ),
        ),
    ]
