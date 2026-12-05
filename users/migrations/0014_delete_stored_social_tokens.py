"""
Delete the OAuth tokens allauth stored while SOCIALACCOUNT_STORE_TOKENS was on.

Nothing reads them: the Discord role check gets its token from the login that is in progress. A
stored token is a live credential for a user's Discord account that only waits to leak in a dump.
"""

from typing import TYPE_CHECKING

from django.db import migrations


if TYPE_CHECKING:
    from django.db.backends.base.schema import BaseDatabaseSchemaEditor
    from django.db.migrations.state import StateApps


def delete_tokens(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Remove every stored social token; allauth no longer writes new ones."""
    del schema_editor
    apps.get_model("socialaccount", "SocialToken").objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ("users", "0013_alter_eventaccessgrant_source"),
        ("socialaccount", "0006_alter_socialaccount_extra_data"),
    ]

    operations = [migrations.RunPython(delete_tokens, migrations.RunPython.noop)]
