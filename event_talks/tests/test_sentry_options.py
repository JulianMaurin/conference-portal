"""Tests for ``event_talks.sentry_options``, the privacy side of the Sentry setup."""

import pytest
import sentry_sdk

from event_talks.sentry_options import data_collection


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
