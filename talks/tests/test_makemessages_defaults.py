"""Tests for the project's ``makemessages`` override."""

from typing import Any
from unittest import mock

from django.core.management import call_command
from django.core.management.commands import makemessages as django_makemessages

from talks.management.commands.makemessages import DEFAULT_IGNORE_PATTERNS


def _options_of(**kwargs: Any) -> dict[str, Any]:
    """Run the command with Django's extraction stubbed out and return the options it got."""
    with mock.patch.object(django_makemessages.Command, "handle") as handle:
        call_command("makemessages", locale=["de"], **kwargs)
    return dict(handle.call_args.kwargs)


def test_locations_default_to_the_file_name_only() -> None:
    """Line numbers in the catalogs churned thousands of lines per run."""
    assert _options_of()["add_location"] == "file"


def test_an_explicit_location_choice_wins() -> None:
    """Somebody who asks for full locations to debug a string still gets them."""
    assert _options_of(add_location="full")["add_location"] == "full"


def test_the_project_ignore_list_is_added_to_the_callers() -> None:
    """Nobody has to remember to leave .venv and the docs out any more."""
    patterns = _options_of(ignore_patterns=["extra/*"])["ignore_patterns"]
    assert patterns[0] == "extra/*"
    assert set(DEFAULT_IGNORE_PATTERNS) <= set(patterns)
