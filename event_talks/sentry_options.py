"""
Sentry options that depend on the project's privacy settings.

Kept out of ``settings.py`` so the mapping can be tested without a DSN.
"""

from typing import TYPE_CHECKING, Any

from utils.log_processors import mask_feed_tokens


if TYPE_CHECKING:
    from sentry_sdk._types import DataCollectionUserOptions, Event, Hint


def _masked(value: Any) -> Any:
    """Return *value* with every feed token in its strings masked, walking dicts and lists."""
    if isinstance(value, str):
        return mask_feed_tokens(value)
    if isinstance(value, dict):
        return {key: _masked(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_masked(item) for item in value]
    return value


def drop_feed_tokens(event: Event, _hint: Hint) -> Event:
    """
    Mask iCalendar feed tokens anywhere in a Sentry event before it leaves the server.

    The token is the last path segment of a feed URL, so the SDK's header and query string filters
    never see it: it would reach Sentry in the request URL, breadcrumbs, and exception messages.
    Transaction names need no hook: the Django integration names them by URL pattern, not path.
    """
    masked: Event = _masked(event)
    return masked


def data_collection(*, send_pii: bool) -> DataCollectionUserOptions:
    """
    Return the ``data_collection`` option for ``sentry_sdk.init``.

    sentry-sdk 3 replaced ``send_default_pii`` with ``data_collection``, which collects user
    identity, cookies, and request bodies unless told not to. Off by default keeps the old meaning:
    no user identity, no cookies, and no bodies, since a login form's body holds an email address.
    Headers and query strings keep the SDK's filter, which removes auth, token, and session values.
    """
    if send_pii:
        return {}
    return {"user_info": False, "cookies": {"mode": "off"}, "http_bodies": []}
