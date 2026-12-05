"""The login-code mail carries the branding of the event picked on the login page."""

from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest
from django.core import mail
from django.urls import reverse

from events.models import Event
from users.adapters import AccountAdapter
from users.models import CustomUser


if TYPE_CHECKING:
    from django.test import Client


@pytest.fixture
def public_event() -> Event:
    """Return a public event, where any address may sign in and no ticket API is needed."""
    return Event.objects.create(
        name="PyCon DE 2099",
        slug="pyconde-2099",
        year=2099,
        is_active=True,
        visibility=Event.Visibility.PUBLIC,
    )


def _mail_text() -> str:
    """Return the subject and body of the one mail that was sent."""
    assert len(mail.outbox) == 1
    return f"{mail.outbox[0].subject}\n{mail.outbox[0].body}"


@pytest.mark.django_db
class TestLoginCodeBranding:
    """Posting the real login form reaches ``AccountAdapter.send_mail`` on a fresh adapter."""

    def test_new_user_mail_names_the_event(self, client: Client, public_event: Event) -> None:
        """Allauth builds a second adapter to send the mail, which must still know the event."""
        client.post(
            reverse("account_request_login_code"),
            {"email": "new@example.com", "event": public_event.slug},
        )

        assert public_event.name in _mail_text()

    def test_existing_user_mail_names_the_event(self, client: Client, public_event: Event) -> None:
        """The existing-account path goes through ``super().form_valid`` and had the same gap."""
        CustomUser.objects.create_user(email="old@example.com")
        client.post(
            reverse("account_request_login_code"),
            {"email": "old@example.com", "event": public_event.slug},
        )

        assert public_event.name in _mail_text()

    def test_no_event_picked_ignores_an_older_session_event(
        self, client: Client, public_event: Event
    ) -> None:
        """An event slug left in the session by an earlier login must not brand this mail."""
        session = client.session
        session["selected_event_slug"] = public_event.slug
        session.save()
        # A superuser may sign in without picking an event, so this mail does go out.
        CustomUser.objects.create_superuser(email="root@example.com", password="x-unused-x")

        client.post(reverse("account_request_login_code"), {"email": "root@example.com"})

        assert public_event.name not in _mail_text()

    def test_missing_year_does_not_print_none(self, public_event: Event) -> None:
        """An event without a year gives an empty year, not the text ``None``."""
        public_event.year = None
        adapter = AccountAdapter()
        adapter.set_selected_event(public_event)
        captured: dict[str, Any] = {}

        def fake_send(_self: object, _prefix: str, _email: str, context: dict[str, Any]) -> None:
            captured.update(context)

        with mock.patch("allauth.account.adapter.DefaultAccountAdapter.send_mail", fake_send):
            adapter.send_mail("account/email/login_code", "a@example.com", {})

        assert captured["brand_event_year"] == ""
