"""
Pins that no staffing URL is reachable without logging in, even on a fully public event.

The staffing pages show who volunteers where, so none of them is public. Every pattern in
``staffing.urls`` is checked, found by walking the URL list instead of naming each one, so a URL
added later is covered without anyone remembering to list it here.
"""

from http import HTTPStatus
from typing import TYPE_CHECKING

import pytest
from django.urls import reverse
from model_bakery import baker

from events.models import Event
from staffing import urls as staffing_urls
from staffing.models import AllocationRun, Ask, Assignment, StaffRole, VolunteerProfile
from talks.models import Talk
from users.models import CustomUser


if TYPE_CHECKING:
    from django.test import Client


URL_NAMES = sorted(pattern.name for pattern in staffing_urls.urlpatterns if pattern.name)


def _kwargs_for(url_name: str, talk: Talk) -> dict[str, int | str]:
    """Return a value for every parameter the named URL takes, pointing at real rows."""
    pattern = next(p for p in staffing_urls.urlpatterns if p.name == url_name)
    role = StaffRole.objects.get(event=talk.event)
    values = {
        "kind": "talk",
        "duty_id": talk.pk,
        "role_id": role.pk,
        "slot_index": 0,
        "run_id": AllocationRun.objects.create(event=talk.event).pk,
        "ask_id": Ask.objects.create(
            profile=VolunteerProfile.objects.create(
                user=baker.make(CustomUser, email="asker@example.com"),
                event=talk.event,
            ),
            talk=talk,
            role=role,
        ).pk,
        "assignment_id": Assignment.objects.create(
            talk=talk,
            role=role,
            user=baker.make(CustomUser, email="volunteer@example.com"),
            source=Assignment.Source.AUTO,
        ).pk,
    }
    return {name: values[name] for name in pattern.pattern.converters}


@pytest.mark.django_db
@pytest.mark.parametrize("url_name", URL_NAMES)
@pytest.mark.parametrize("method", ["get", "post"])
def test_staffing_url_is_closed_to_anonymous(client: Client, url_name: str, method: str) -> None:
    """Every staffing URL redirects an anonymous visitor to the login page, for GET and POST."""
    event = Event.objects.create(
        name="Public Event",
        slug="public-event",
        visibility=Event.Visibility.PUBLIC,
    )
    talk = baker.make(Talk, event=event, title="A public talk")
    url = reverse(url_name, kwargs=_kwargs_for(url_name, talk))

    response = getattr(client, method)(url)

    assert response.status_code == HTTPStatus.FOUND, f"{url_name} did not redirect"
    assert "/accounts/login/" in response.headers.get("Location", "")
