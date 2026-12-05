"""Structlog processors that keep secrets out of the log files."""

from typing import TYPE_CHECKING


if TYPE_CHECKING:
    from structlog.typing import EventDict, WrappedLogger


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
