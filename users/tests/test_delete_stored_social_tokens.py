"""Tests for migration 0014, which deletes the OAuth tokens allauth used to store."""

import importlib

import pytest
from allauth.socialaccount.models import SocialAccount, SocialToken
from django.apps import apps
from model_bakery import baker


migration = importlib.import_module("users.migrations.0014_delete_stored_social_tokens")


@pytest.mark.django_db
def test_the_migration_deletes_stored_tokens_and_keeps_the_accounts() -> None:
    """The token is a credential nothing reads; the account link itself must stay."""
    account = baker.make(SocialAccount, provider="discord", uid="1")
    SocialToken.objects.create(account=account, token="secret")

    migration.delete_tokens(apps, None)  # type: ignore[arg-type]

    assert not SocialToken.objects.exists()
    assert SocialAccount.objects.filter(pk=account.pk).exists()
