"""Structlog processors that keep secrets out of the log files."""

import re
from typing import TYPE_CHECKING


if TYPE_CHECKING:
    from structlog.typing import EventDict, WrappedLogger


#: The iCalendar feed URLs, whose last path segment is a bearer token: calendar clients cannot log
#: in, so the token in the path is all that stands between a feed and anyone who reads it.
_FEED_TOKEN = re.compile(r"(/(?:talks/saved/feed|staffing/calendar)/)[^/?#\s\"']+\.ics")
#: Event fields that can carry a request path.
_PATH_FIELDS = ("event", "request", "path")


def mask_feed_tokens(text: str) -> str:
    """Return *text* with the token of every iCalendar feed URL in it replaced by ``<token>``."""
    return _FEED_TOKEN.sub(r"\1<token>.ics", text)


def drop_request_query_string(_logger: WrappedLogger, _method: str, event: EventDict) -> EventDict:
    """
    Cut the query string off the ``request`` field that django-structlog logs.

    The middleware logs ``"GET /path?query"`` for a failed request, and a query string can carry a
    secret: the ``code`` and ``state`` of an OAuth callback, for one. The path is enough to find the
    request; the request_id ties it to the rest of its lines.
    """
    request = event.get("request")
    if isinstance(request, str) and "?" in request:
        event["request"] = request.split("?", 1)[0]
    return event


def drop_feed_tokens(_logger: WrappedLogger, _method: str, event: EventDict) -> EventDict:
    """
    Mask the bearer token of an iCalendar feed URL wherever a log line holds a request path.

    django-structlog logs the path of a failed request, and Django's own ``django.request`` logger
    writes it into the message of a 500 (``Internal Server Error: /talks/saved/feed/...``). Either
    would put a working feed link in the log files.
    """
    for field in _PATH_FIELDS:
        value = event.get(field)
        if isinstance(value, str):
            event[field] = mask_feed_tokens(value)
    return event
