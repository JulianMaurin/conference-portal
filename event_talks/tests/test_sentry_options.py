"""Tests for ``event_talks.sentry_options``, the privacy side of the Sentry setup."""

from typing import TYPE_CHECKING

import pytest
import sentry_sdk

from event_talks.sentry_options import data_collection, drop_feed_tokens


if TYPE_CHECKING:
    from sentry_sdk._types import Event


@pytest.mark.parametrize("send_pii", [False, True])
def test_sentry_accepts_the_options(send_pii: bool) -> None:  # noqa: FBT001
    """The SDK rejects unknown options with a TypeError, which would stop Django from starting."""
    client = sentry_sdk.Client(dsn=None, data_collection=data_collection(send_pii=send_pii))
    resolved = client.options["data_collection"]
    assert resolved["user_info"] is send_pii
    assert (resolved["http_bodies"] == []) is not send_pii


def test_pii_off_sends_no_cookies() -> None:
    """Session cookies identify a user as well as an email does."""
    client = sentry_sdk.Client(dsn=None, data_collection=data_collection(send_pii=False))
    assert client.options["data_collection"]["cookies"] == {"mode": "off"}


def test_feed_tokens_are_masked_everywhere_in_an_event() -> None:
    """A feed token sits in the URL path, where the SDK's own filters never look."""
    url = "https://talks.example.com/staffing/calendar/s3cr3t.ics"
    event: Event = {
        "transaction": "/talks/saved/feed/s3cr3t.ics",
        "request": {"url": url, "method": "GET"},
        "breadcrumbs": {"values": [{"message": "GET /talks/saved/feed/s3cr3t.ics", "count": 1}]},
    }
    assert drop_feed_tokens(event, {}) == {
        "transaction": "/talks/saved/feed/<token>.ics",
        "request": {"url": url.replace("s3cr3t", "<token>"), "method": "GET"},
        "breadcrumbs": {"values": [{"message": "GET /talks/saved/feed/<token>.ics", "count": 1}]},
    }


def test_sentry_accepts_the_feed_token_hooks() -> None:
    """An unknown option name would stop Django from starting."""
    client = sentry_sdk.Client(dsn=None, before_send=drop_feed_tokens)
    assert client.options["before_send"] is drop_feed_tokens
