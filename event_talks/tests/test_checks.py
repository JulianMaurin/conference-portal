"""Tests for the project-wide system checks in event_talks.checks."""

import pytest
from django.core.checks import run_checks
from django.test import override_settings

from event_talks.checks import check_secret_key


STRONG_KEY = "k" * 20 + "0123456789abcdefghijklmnopqrstuvwxyz"


@pytest.mark.parametrize(
    "key",
    [
        "unsafe-secret-key",
        "XXX_DJ_SECRET_XXX",
        "django-insecure-" + "a1b2c3d4e5" * 6,
        "short-but-random-9f8e7d",
        "a" * 60,
    ],
)
def test_weak_key_is_an_error_in_production(key: str) -> None:
    """A placeholder, development or too simple key stops a production start."""
    with override_settings(DEBUG=False, SECRET_KEY=key):
        assert [message.id for message in check_secret_key()] == ["event_talks.E001"]


def test_strong_key_passes_in_production() -> None:
    """A long, varied key raises nothing."""
    with override_settings(DEBUG=False, SECRET_KEY=STRONG_KEY):
        assert check_secret_key() == []


def test_development_key_is_fine_with_debug() -> None:
    """Local development keeps working with the committed development key."""
    with override_settings(DEBUG=True, SECRET_KEY="unsafe-secret-key"):
        assert check_secret_key() == []


@pytest.mark.django_db
def test_check_is_registered() -> None:
    """The check runs with every ``manage.py`` command that runs checks, ``migrate`` included."""
    with override_settings(DEBUG=False, SECRET_KEY="unsafe-secret-key"):
        assert "event_talks.E001" in {message.id for message in run_checks()}


def test_weak_fallback_key_is_an_error_in_production() -> None:
    """A fallback key still verifies signatures, so a weak one stops a production start too."""
    with override_settings(
        DEBUG=False, SECRET_KEY=STRONG_KEY, SECRET_KEY_FALLBACKS=[STRONG_KEY, "unsafe-secret-key"]
    ):
        assert [message.id for message in check_secret_key()] == ["event_talks.E002"]


def test_strong_fallback_keys_pass_in_production() -> None:
    """Rotating to a new key keeps the old strong one as a fallback without complaint."""
    with override_settings(DEBUG=False, SECRET_KEY=STRONG_KEY, SECRET_KEY_FALLBACKS=[STRONG_KEY]):
        assert check_secret_key() == []


def test_weak_fallback_key_is_fine_with_debug() -> None:
    """Development may keep any fallback key."""
    with override_settings(DEBUG=True, SECRET_KEY_FALLBACKS=["unsafe-secret-key"]):
        assert check_secret_key() == []
