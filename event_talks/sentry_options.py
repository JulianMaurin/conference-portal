"""
Sentry options that depend on the project's privacy settings.

Kept out of ``settings.py`` so the mapping can be tested without a DSN.
"""

from typing import TYPE_CHECKING


if TYPE_CHECKING:
    from sentry_sdk._types import DataCollectionUserOptions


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
