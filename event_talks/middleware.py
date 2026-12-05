"""Project-wide middleware that does not belong to one app."""

from typing import TYPE_CHECKING

from django.utils.cache import patch_cache_control, patch_vary_headers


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
        """
        Add HTMX headers to ``Vary`` and mark authenticated HTML responses ``private, no-store``.

        Marking authenticated HTML responses ``private, no-store`` prevents the Service Worker (and
        shared proxies) from storing personalized pages containing private notes, superuser
        comments, or hidden-event talks.
        """
        response = self.get_response(request)
        patch_vary_headers(response, ("HX-Request", "HX-Request-Type"))
        user = getattr(request, "user", None)
        if (
            getattr(user, "is_authenticated", False)
            and response.get("Content-Type", "").startswith("text/html")
            and not response.has_header("Cache-Control")
        ):
            patch_cache_control(response, private=True, no_store=True)
        return response
