"""Tests for the chrome-free Happening Now / Up Next room signage kiosk views."""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING

import pytest
import time_machine
from django.urls import reverse
from model_bakery import baker

from events.models import Event
from talks.models import Room, Talk


if TYPE_CHECKING:
    from django.test import Client


@pytest.mark.django_db
class TestKioskViews:
    """Room signage renders live current and next talks without chrome and respects access."""

    @time_machine.travel(datetime(2026, 4, 15, 10, 15, tzinfo=UTC), tick=False)
    def test_kiosk_shows_happening_now_and_up_next_for_public_event(self, client: Client) -> None:
        """Multi-room and single-room kiosk pages render active talk, remaining time, and next."""
        event = Event.objects.create(
            name="Kiosk Conf",
            slug="kiosk-conf",
            is_active=True,
            visibility=Event.Visibility.PUBLIC,
        )
        room = baker.make(Room, name="Main Auditorium", event=event)
        baker.make(
            Talk,
            event=event,
            room=room,
            title="Live Keynote",
            start_time=datetime(2026, 4, 15, 10, 0, tzinfo=UTC),
            duration=timedelta(minutes=45),
        )
        baker.make(
            Talk,
            event=event,
            room=room,
            title="Next Deep Dive",
            start_time=datetime(2026, 4, 15, 11, 0, tzinfo=UTC),
            duration=timedelta(minutes=30),
        )

        resp = client.get(reverse("kiosk"), {"event": event.pk})
        assert resp.status_code == HTTPStatus.OK
        html = resp.content.decode()
        assert "Main Auditorium" in html
        assert "Live Keynote" in html
        assert "30 min left" in html
        assert "Next Deep Dive" in html
        assert "Starts in 45 min" in html
        # Chrome-free: no top navigation bar or footer
        assert "app-nav" not in html
        assert "app-footer" not in html

        # Single-room view
        room.capacity_status = Room.CapacityStatus.FULL
        room.capacity_status_updated_at = datetime(2026, 4, 15, 10, 10, tzinfo=UTC)
        room.save(update_fields=["capacity_status", "capacity_status_updated_at"])
        room_resp = client.get(reverse("kiosk_room", kwargs={"room_id": room.pk}))
        assert room_resp.status_code == HTTPStatus.OK
        room_html = room_resp.content.decode()
        assert "Live Keynote" in room_html
        assert 'data-room-capacity="full"' in room_html

        # HTMX polling returns only the partial fragment without <!DOCTYPE html>
        htmx_resp = client.get(
            reverse("kiosk_room", kwargs={"room_id": room.pk}),
            HTTP_HX_REQUEST="true",
        )
        assert htmx_resp.status_code == HTTPStatus.OK
        htmx_html = htmx_resp.content.decode()
        assert "<!DOCTYPE html>" not in htmx_html
        assert "Live Keynote" in htmx_html

        # Talks with NULL end_time in DB are still surfaced (using start_time + duration)
        Talk.objects.filter(title="Live Keynote").update(end_time=None)
        null_end_resp = client.get(reverse("kiosk_room", kwargs={"room_id": room.pk}))
        assert "Live Keynote" in null_end_resp.content.decode()

    def test_hidden_event_room_is_not_exposed_to_anonymous_kiosk(self, client: Client) -> None:
        """Rooms belonging only to hidden events return 404 to anonymous visitors."""
        hidden = Event.objects.create(
            name="Hidden Conf",
            slug="hidden-conf",
            is_active=True,
            visibility=Event.Visibility.HIDDEN,
        )
        room = baker.make(Room, name="Secret Hall", event=hidden)
        baker.make(
            Talk,
            event=hidden,
            room=room,
            title="Secret Talk",
            start_time=datetime(2026, 4, 15, 10, 0, tzinfo=UTC),
            duration=timedelta(minutes=30),
        )

        resp = client.get(reverse("kiosk_room", kwargs={"room_id": room.pk}))
        assert resp.status_code == HTTPStatus.NOT_FOUND

        overview = client.get(reverse("kiosk"), {"event": "all"})
        assert overview.status_code == HTTPStatus.OK
        assert "Secret Talk" not in overview.content.decode()
