"""Tests for talk and Q&A SVG QR code endpoints and share controls."""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING

import pytest
from django.urls import reverse
from model_bakery import baker

from events.models import Event
from talks.models import Talk
from users.models import CustomUser


if TYPE_CHECKING:
    from django.test import Client


@pytest.mark.django_db
class TestTalkQrEndpoints:
    """SVG QR code endpoints enforce talk access control and Q&A visibility."""

    def test_public_talk_serves_talk_and_qa_svg_qr_codes(self, client: Client) -> None:
        """Public talks return valid image/svg+xml QR codes for both detail and Q&A URLs."""
        event = Event.objects.create(
            name="QR Conf",
            slug="qr-conf",
            is_active=True,
            visibility=Event.Visibility.PUBLIC,
            qa_mode=Event.QAMode.OPEN,
        )
        talk = baker.make(
            Talk,
            event=event,
            title="QR Talk",
            start_time=datetime(2026, 4, 15, 10, 0, tzinfo=UTC),
            duration=timedelta(minutes=30),
        )

        qr_resp = client.get(reverse("talk_qr", kwargs={"pk": talk.pk}))
        assert qr_resp.status_code == HTTPStatus.OK
        assert qr_resp["Content-Type"] == "image/svg+xml"
        assert qr_resp["X-Content-Type-Options"] == "nosniff"
        assert "<svg" in qr_resp.content.decode()

        qa_qr_resp = client.get(reverse("talk_questions_qr", kwargs={"pk": talk.pk}))
        assert qa_qr_resp.status_code == HTTPStatus.OK
        assert qa_qr_resp["Content-Type"] == "image/svg+xml"
        assert "<svg" in qa_qr_resp.content.decode()

        # Talk detail page embeds Share button and QR code disclosure
        detail = client.get(reverse("talk_detail", kwargs={"pk": talk.pk}))
        html = detail.content.decode()
        assert "data-share-url=" in html
        assert reverse("talk_qr", kwargs={"pk": talk.pk}) in html
        assert reverse("talk_questions_qr", kwargs={"pk": talk.pk}) in html

    def test_qa_qr_returns_404_when_qa_disabled(self, client: Client) -> None:
        """Disabled Q&A must not serve a Q&A QR code."""
        event = Event.objects.create(
            name="No QA Conf",
            slug="no-qa-conf",
            is_active=True,
            visibility=Event.Visibility.PUBLIC,
            qa_mode=Event.QAMode.DISABLED,
        )
        talk = baker.make(Talk, event=event, title="Quiet Talk")

        assert client.get(reverse("talk_qr", kwargs={"pk": talk.pk})).status_code == HTTPStatus.OK
        assert (
            client.get(reverse("talk_questions_qr", kwargs={"pk": talk.pk})).status_code
            == HTTPStatus.NOT_FOUND
        )

    def test_hidden_event_qr_enforces_access_control(self, client: Client) -> None:
        """Anonymous visitors redirect to login and non-members get 404 on hidden-event QR URLs."""
        hidden = Event.objects.create(
            name="Private Conf",
            slug="private-conf",
            is_active=True,
            visibility=Event.Visibility.HIDDEN,
        )
        talk = baker.make(Talk, event=hidden, title="Private Talk")

        anon_resp = client.get(reverse("talk_qr", kwargs={"pk": talk.pk}))
        assert anon_resp.status_code == HTTPStatus.FOUND
        assert "/accounts/login/" in anon_resp.headers["Location"]

        outsider = CustomUser.objects.create_user(email="outsider@example.com")
        client.force_login(outsider)
        assert (
            client.get(reverse("talk_qr", kwargs={"pk": talk.pk})).status_code
            == HTTPStatus.NOT_FOUND
        )
