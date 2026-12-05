"""Tests for talks.utils."""

from typing import cast

import pytest
from django.test import RequestFactory
from django_htmx.middleware import HtmxDetails
from model_bakery import baker

from events.models import Event
from talks.models import Talk
from talks.utils import (
    HtmxHttpRequest,
    get_talk_by_id_or_pretalx,
    htmx_target_id,
    pretalx_code_q,
    wants_htmx_fragment,
)
from users.models import CustomUser


def _htmx_request(headers: dict[str, str]) -> HtmxHttpRequest:
    """Return a GET request with *headers*, parsed the way ``HtmxMiddleware`` parses them."""
    request = cast("HtmxHttpRequest", RequestFactory().get("/", headers=headers))
    request.htmx = HtmxDetails(request)
    return request


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({}, False),
        ({"HX-Request": "true", "HX-Request-Type": "partial"}, True),
        # A history restore or an hx-select control: htmx 4 needs the whole page.
        ({"HX-Request": "true", "HX-Request-Type": "full"}, False),
        # htmx 2 sends no request type, and always swaps into part of the page.
        ({"HX-Request": "true"}, True),
    ],
    ids=["plain", "partial", "full", "no-type"],
)
def test_wants_htmx_fragment(headers: dict[str, str], *, expected: bool) -> None:
    """Only an HTMX request that swaps into part of the page gets a fragment."""
    assert wants_htmx_fragment(_htmx_request(headers)) is expected


@pytest.mark.parametrize(
    ("target", "expected"),
    [("span#sched-save-12", "sched-save-12"), ("div", ""), (None, "")],
    ids=["tag-and-id", "no-id", "no-header"],
)
def test_htmx_target_id(target: str | None, expected: str) -> None:
    """Htmx 4 names the target as ``tag#id``; only the id is useful to a view."""
    headers = {"HX-Request": "true"} | ({"HX-Target": target} if target else {})
    assert htmx_target_id(_htmx_request(headers)) == expected


def _superuser() -> CustomUser:
    """
    Return a superuser, for tests about lookup rather than about access.

    ``get_talk_by_id_or_pretalx`` always scopes to what the viewer may see, and talks default to a
    hidden event, so a viewer that sees everything keeps these tests focused on whether the pk /
    pretalx-link resolution works.
    """
    return CustomUser.objects.create_superuser(
        email="lookup-admin@example.com",
        password="password",
    )


@pytest.mark.django_db
class TestGetTalkByIdOrPretalx:
    """Tests for get_talk_by_id_or_pretalx."""

    def test_find_by_pk(self) -> None:
        """Find a talk by its numeric primary key."""
        talk = baker.make(Talk)
        result = get_talk_by_id_or_pretalx(str(talk.pk), user=_superuser())
        assert result == talk

    def test_find_by_pretalx_id(self) -> None:
        """Find a talk by the Pretalx code at the end of its pretalx_link."""
        talk = baker.make(Talk, pretalx_link="https://pretalx.com/event/talk/DEMO3")
        result = get_talk_by_id_or_pretalx("DEMO3", user=_superuser())
        assert result == talk

    def test_pretalx_code_must_match_exactly(self) -> None:
        """A code that is only the start of another talk's code finds nothing."""
        baker.make(Talk, pretalx_link="https://pretalx.com/event/talk/DEMO3X")
        assert get_talk_by_id_or_pretalx("DEMO3", user=_superuser()) is None

    def test_pretalx_code_ignores_case(self) -> None:
        """The lookup ignores case on every database, not only on SQLite."""
        talk = baker.make(Talk, pretalx_link="https://pretalx.com/event/talk/DEMO3/")
        assert get_talk_by_id_or_pretalx("demo3", user=_superuser()) == talk

    def test_without_a_user_nothing_hidden_is_reachable(self) -> None:
        """
        Omitting *user* scopes to the anonymous view rather than to everything.

        The helper used to fall back to ``Talk.objects.all()``, which would now hand a talk on a
        hidden event to a caller that simply forgot to pass the viewer.
        """
        talk = baker.make(Talk)
        assert get_talk_by_id_or_pretalx(str(talk.pk)) is None

        talk.event.visibility = Event.Visibility.PUBLIC
        talk.event.save(update_fields=["visibility"])
        assert get_talk_by_id_or_pretalx(str(talk.pk)) == talk

    def test_not_found(self) -> None:
        """Return None when no talk matches the given identifier."""
        result = get_talk_by_id_or_pretalx("NONEXISTENT")
        assert result is None

    def test_pk_not_found_falls_back_to_pretalx(self) -> None:
        """Fall back to pretalx_link search when the numeric PK does not match."""
        result = get_talk_by_id_or_pretalx("999999")
        assert result is None

    def test_non_numeric_id(self) -> None:
        """Skip the PK lookup for non-numeric strings and search pretalx_link directly."""
        talk = baker.make(Talk, pretalx_link="https://pretalx.com/event/talk/ABC")
        result = get_talk_by_id_or_pretalx("ABC", user=_superuser())
        assert result == talk


@pytest.mark.django_db
class TestPretalxCodeQ:
    """Tests for pretalx_code_q."""

    @pytest.mark.parametrize(
        "link", ["https://p.com/e/talk/XYZ789", "https://p.com/e/talk/XYZ789/"]
    )
    @pytest.mark.parametrize("code", ["XYZ789", "xyz789"])
    def test_matches_whole_code(self, link: str, code: str) -> None:
        """Match the whole code case-insensitively, with or without a trailing slash."""
        talk = baker.make(Talk, pretalx_link=link)
        assert list(Talk.objects.filter(pretalx_code_q(code))) == [talk]

    @pytest.mark.parametrize("term", ["https", "p.com", "talk", "e/talk", "XYZ", "789", "YZ78"])
    def test_ignores_the_rest_of_the_url(self, term: str) -> None:
        """Never match on the host, the path, or a fragment of the code."""
        baker.make(Talk, pretalx_link="https://p.com/e/talk/XYZ789/")
        assert not Talk.objects.filter(pretalx_code_q(term)).exists()

    @pytest.mark.parametrize(
        "link",
        [
            "https://p.com/e/talk/XYZ789?lang=en",
            "https://p.com/e/talk/XYZ789/?lang=en",
            "https://p.com/e/talk/XYZ789#speakers",
            "https://p.com/e/talk/XYZ789/#speakers",
        ],
    )
    def test_matches_a_link_with_query_or_fragment(self, link: str) -> None:
        """Agree with ``Talk.pretalx_code``, which ignores the query string and the fragment."""
        talk = baker.make(Talk, pretalx_link=link)
        assert talk.pretalx_code == "XYZ789"
        assert list(Talk.objects.filter(pretalx_code_q("xyz789"))) == [talk]
        assert not Talk.objects.filter(pretalx_code_q("XYZ78")).exists()

    def test_empty_code_matches_nothing(self) -> None:
        """An empty code must not widen the queryset it is OR'd into."""
        baker.make(Talk, pretalx_link="https://p.com/e/talk/XYZ789/")
        assert not Talk.objects.filter(pretalx_code_q("")).exists()

    def test_talk_without_a_link_never_matches(self) -> None:
        """A talk with no pretalx link stays out of every code search."""
        baker.make(Talk, pretalx_link="")
        assert not Talk.objects.filter(pretalx_code_q("XYZ789")).exists()
