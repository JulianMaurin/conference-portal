"""Tests for the shared ``?event=`` parser."""

import pytest
from django.test import RequestFactory

from events.session import ALL_EVENTS, event_param


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("7", 7),
        (" 7 ", 7),
        ("all", ALL_EVENTS),
        ("", None),
        ("abc", None),
        ("-1", None),
        ("1.5", None),
        # isdigit() is True for all three: int() refuses "²", no row has id 0, and the database
        # refuses an id past bigint.
        ("²", None),
        ("0", None),
        ("9" * 30, None),
    ],
)
def test_event_param(raw: str, expected: object) -> None:
    """Only an id or "all" is a choice; anything else means the view's default."""
    assert event_param(RequestFactory().get("/", {"event": raw})) == expected


def test_missing_event_param_is_no_choice() -> None:
    """No parameter at all is the same as an empty one."""
    assert event_param(RequestFactory().get("/")) is None
