"""Tests for the project-wide middleware."""

from typing import TYPE_CHECKING

import pytest
from django.http import HttpRequest, HttpResponse, HttpResponseBase
from django.urls import reverse

from event_talks.middleware import VaryOnHtmxMiddleware


if TYPE_CHECKING:
    from django.test import Client


def _vary(response: HttpResponseBase) -> list[str]:
    return [part.strip() for part in response.get("Vary", "").split(",")]


@pytest.mark.django_db
@pytest.mark.parametrize("headers", [{}, {"HX-Request": "true"}], ids=["page", "fragment"])
def test_talk_list_varies_on_the_htmx_headers(client: Client, headers: dict[str, str]) -> None:
    """
    The full page and the fragment of the talk list both name the HTMX headers in ``Vary``.

    The view answers one URL with either, so a browser cache keyed on the URL alone could show the
    fragment where the page belongs.
    """
    response = client.get(reverse("talk_list"), headers=headers)

    assert {"HX-Request", "HX-Request-Type"} <= set(_vary(response))


def test_existing_vary_header_is_kept() -> None:
    """The middleware adds to a view's own ``Vary`` header instead of replacing it."""

    def view(_request: HttpRequest) -> HttpResponse:
        response = HttpResponse()
        response["Vary"] = "Cookie"
        return response

    response = VaryOnHtmxMiddleware(view)(HttpRequest())

    assert _vary(response) == ["Cookie", "HX-Request", "HX-Request-Type"]
