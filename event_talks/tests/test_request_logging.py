"""Tests that log lines written during a request carry the request's context."""

import logging
from typing import TYPE_CHECKING, Any

import pytest
import structlog
from django.contrib.auth.decorators import login_not_required
from django.http import HttpRequest, HttpResponse, HttpResponseNotFound
from django.urls import path


if TYPE_CHECKING:
    from django.test import Client

    from users.models import CustomUser


#: What the view below saw as the log context, one entry per request.
_seen: list[dict[str, Any]] = []


@login_not_required
def _record_log_context(_request: HttpRequest) -> HttpResponse:
    _seen.append(structlog.contextvars.get_contextvars())
    return HttpResponse("ok")


@login_not_required
def _not_found(_request: HttpRequest) -> HttpResponse:
    return HttpResponseNotFound("gone")


urlpatterns = [path("log-context/", _record_log_context), path("gone/", _not_found)]


@pytest.fixture(autouse=True)
def _fresh_record() -> None:
    _seen.clear()


@pytest.mark.urls(__name__)
@pytest.mark.django_db
class TestRequestLogContext:
    """The settings' middleware binds the context; these requests run through all of it."""

    def test_each_request_gets_its_own_request_id(self, client: Client) -> None:
        """Every log line of one request shares an id that no other request has."""
        client.get("/log-context/")
        client.get("/log-context/")

        first, second = (seen["request_id"] for seen in _seen)
        assert first
        assert first != second

    def test_the_user_id_is_bound_but_not_the_ip_address(
        self, client: Client, admin_user: CustomUser
    ) -> None:
        """The user's id helps to follow one person's requests; the IP address is personal data."""
        client.force_login(admin_user)

        client.get("/log-context/", REMOTE_ADDR="203.0.113.7")

        assert _seen[0]["user_id"] == admin_user.pk
        assert "ip" not in _seen[0]

    def test_the_context_is_cleared_after_the_request(self, client: Client) -> None:
        """A later log line outside any request must not carry the last request's id."""
        client.get("/log-context/")

        assert "request_id" not in structlog.contextvars.get_contextvars()

    def test_a_not_found_page_is_not_logged_as_a_warning(
        self, client: Client, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A 404 is an ordinary answer, and a warning for each would drown the real ones."""
        with caplog.at_level(logging.WARNING):
            client.get("/gone/")

        assert not [r for r in caplog.records if r.name.startswith("django_structlog")]
