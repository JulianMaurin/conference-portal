"""Tests for the error pages Django renders on its own, outside any view."""

from http import HTTPStatus

from django.test import RequestFactory
from django.views.defaults import server_error


def test_server_error_page_renders_without_a_request_context() -> None:
    """
    Render 500.html the way Django's default handler500 does: with an empty context.

    It used to extend base.html, whose bottom_nav tag reads the request. That raised KeyError, and
    the error page itself failed, leaving the visitor with a bare server error.
    """
    response = server_error(RequestFactory().get("/"))

    content = response.content.decode()
    assert response.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
    assert "Server Error" in content
    # No inline script: the empty context has no CSP nonce, so the browser would block it.
    assert "<script>" not in content
    assert "<script nonce" not in content
