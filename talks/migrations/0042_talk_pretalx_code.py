"""Store Talk.pretalx_code, fill it in, and merge duplicates; see talks/pretalx_code_backfill.py."""

from typing import TYPE_CHECKING

from django.db import migrations, models

from talks.pretalx_code_backfill import backfill_pretalx_codes, merge_duplicate_talks


if TYPE_CHECKING:
    from django.db.backends.base.schema import BaseDatabaseSchemaEditor
    from django.db.migrations.state import StateApps


def forwards(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Fill in every talk's code, then merge the talks that share one within an event."""
    talk_model = apps.get_model("talks", "Talk")
    backfill_pretalx_codes(talk_model)
    merge_duplicate_talks(talk_model, log=lambda msg: print(f"[0042_talk_pretalx_code] {msg}"))


def backwards(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """No-op: merged talks cannot be split again, and the column is dropped by the reversal."""


class Migration(migrations.Migration):
    # The merge moves rows of every model that points at a talk, so their latest state must be
    # part of this migration's model state.
    dependencies = [
        ("talks", "0041_widen_image_url_fields"),
        ("staffing", "0004_allocationrun_planned_at"),
        ("users", "0013_alter_eventaccessgrant_source"),
    ]

    operations = [
        migrations.AddField(
            model_name="talk",
            name="pretalx_code",
            field=models.CharField(
                blank=True,
                default="",
                editable=False,
                help_text="Pretalx submission code, taken from the Pretalx link when the talk is saved.",
                max_length=32,
            ),
        ),
        migrations.RunPython(forwards, backwards),
    ]
