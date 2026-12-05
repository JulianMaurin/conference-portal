"""Project-wide middleware that does not belong to one app."""

from typing import TYPE_CHECKING

from django.utils.cache import patch_vary_headers


if TYPE_CHECKING:
    from collections.abc import Callable

    from django.http import HttpRequest, HttpResponse


class VaryOnHtmxMiddleware:
    """
    Mark every response as depending on the ``HX-Request`` and ``HX-Request-Type`` headers.

    Many views answer the same URL with a full page or with a fragment, depending on these headers
    (see ``talks.utils.wants_htmx_fragment``), and the talk and Q&A lists push those URLs into the
    browser history. Without ``Vary`` the browser may cache the fragment under the page URL and
    later show it alone, for example on a back navigation. Setting it here covers every view,
    including ones written later, instead of relying on each view to remember it.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        """Store the next callable in the middleware chain."""
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        """Add the two HTMX request headers to the response's ``Vary`` header."""
        response = self.get_response(request)
        patch_vary_headers(response, ("HX-Request", "HX-Request-Type"))
        return response
