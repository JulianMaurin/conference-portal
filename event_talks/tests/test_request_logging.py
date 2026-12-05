"""Tests that log lines written during a request carry the request's context."""

import logging
from typing import TYPE_CHECKING, Any

import pytest
import structlog
from django.contrib.auth.decorators import login_not_required
from django.http import HttpRequest, HttpResponse, HttpResponseNotFound
from django.urls import path

from utils.log_processors import drop_request_query_string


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

    def test_a_request_id_sent_by_the_client_is_ignored(self, client: Client) -> None:
        """A client could otherwise mix its lines into another request's trail, or forge lines."""
        client.get("/log-context/", HTTP_X_REQUEST_ID="forged\nid")

        assert _seen[0]["request_id"] != "forged\nid"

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


def test_the_query_string_is_cut_from_a_logged_request() -> None:
    """An OAuth callback's code and state must not reach the log files."""
    logged = {"event": "request_failed", "request": "GET /accounts/cb/?code=secret&state=x"}

    event = drop_request_query_string(None, "error", logged)

    assert event["request"] == "GET /accounts/cb/"


def test_a_request_without_a_query_string_is_left_alone() -> None:
    """Only the query string goes; the method and the path stay."""
    event = drop_request_query_string(None, "info", {"request": "GET /talks/"})

    assert event["request"] == "GET /talks/"


def test_the_settings_run_the_query_string_processor() -> None:
    """The processor only helps if the structlog chain in settings actually runs it."""
    assert drop_request_query_string in structlog.get_config()["processors"]
