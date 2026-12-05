"""
System checks for settings that must never reach production with a development value.

``migrate`` runs every registered check, and the container entrypoint runs ``migrate`` before it
starts the server, so an error here stops a misconfigured container from serving traffic. The image
build only runs ``collectstatic``, which skips these checks, so a build with no real key still
works.
"""

from typing import Any

from django.conf import settings
from django.core.checks import CheckMessage, Error, register


#: Values a key takes in this repository before anyone configures it.
_PLACEHOLDER_SECRET_KEYS = frozenset({"unsafe-secret-key"})
_PLACEHOLDER_MARKER = "XXX_"
#: Django's own ``startproject`` prefix, used by the committed development key.
_INSECURE_PREFIX = "django-insecure-"
#: The same length and variety floor as Django's ``security.W009`` deploy check.
_MIN_SECRET_KEY_LENGTH = 50
_MIN_SECRET_KEY_UNIQUE_CHARACTERS = 5
_NEW_KEY_HINT = (
    "Set {name} to a long random value, for example the output of "
    "'python -c \"import secrets; print(secrets.token_urlsafe(64))\"'."
)


def _is_weak_secret_key(key: str) -> bool:
    """Return True when *key* is a known placeholder, a development key, or too simple."""
    return (
        key in _PLACEHOLDER_SECRET_KEYS
        or _PLACEHOLDER_MARKER in key
        or key.startswith(_INSECURE_PREFIX)
        or len(key) < _MIN_SECRET_KEY_LENGTH
        or len(set(key)) < _MIN_SECRET_KEY_UNIQUE_CHARACTERS
    )


@register()
def check_secret_key(app_configs: Any = None, **kwargs: Any) -> list[CheckMessage]:
    """
    Refuse a production start with a placeholder or development ``SECRET_KEY``.

    Django only warns about a weak key under ``check --deploy``, which nothing in the deploy runs. A
    production server left on the settings default or the ``docker/.env`` placeholder would sign
    sessions and login codes with a key anyone can read in this repository. Each key in
    ``SECRET_KEY_FALLBACKS`` still verifies sessions, login codes and feed links, so a weak fallback
    is refused the same way.
    """
    del app_configs, kwargs
    if settings.DEBUG:
        return []
    messages: list[CheckMessage] = []
    if _is_weak_secret_key(settings.SECRET_KEY):
        messages.append(
            Error(
                "DJANGO_SECRET_KEY is a placeholder, a development key, or too short.",
                hint=_NEW_KEY_HINT.format(name="DJANGO_SECRET_KEY"),
                id="event_talks.E001",
            )
        )
    if any(_is_weak_secret_key(key) for key in settings.SECRET_KEY_FALLBACKS):
        messages.append(
            Error(
                "DJANGO_SECRET_KEY_FALLBACKS holds a placeholder, a development key, or a key that "
                "is too short.",
                hint="Remove that key from DJANGO_SECRET_KEY_FALLBACKS: anyone can sign with it.",
                id="event_talks.E002",
            )
        )
    return messages
