"""Tests for live room capacity status updates and stale auto-expiration."""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING

import pytest
import time_machine
from django.urls import reverse
from model_bakery import baker

from events.models import Event
from talks.models import ROOM_CAPACITY_STATUS_TTL, Room, Talk
from users.models import CustomUser


if TYPE_CHECKING:
    from django.test import Client


@pytest.mark.django_db
class TestRoomCapacityStatus:
    """Volunteers toggle room occupancy via HTMX; attendees see live badges until TTL expires."""

    def test_volunteer_updates_capacity_and_attendees_see_live_badge(
        self,
        client: Client,
        event: Event,
        room: Room,
        talk: Talk,
        moderator: CustomUser,
        regular_user: CustomUser,
    ) -> None:
        """Setting a room to Full surfaces the badge on talk detail, list, and schedule."""
        client.force_login(moderator)
        url = reverse("staffing_room_capacity", kwargs={"room_id": room.pk})

        # HTMX toggle to Full (returns controls + out-of-band capacity badge for talk detail)
        resp = client.post(url, {"status": Room.CapacityStatus.FULL}, HTTP_HX_REQUEST="true")
        assert resp.status_code == HTTPStatus.OK
        resp_html = resp.content.decode()
        assert f'id="room-capacity-{room.pk}"' in resp_html
        assert f'id="room-capacity-badge-{room.pk}"' in resp_html
        assert 'hx-swap-oob="outerHTML"' in resp_html
        assert 'data-room-capacity="full"' in resp_html
        room.refresh_from_db()
        assert room.live_capacity_status == Room.CapacityStatus.FULL
        assert room.live_capacity_label == "Full"

        # Non-HTMX toggle honors a safe same-host next URL and rejects external ones
        talk_url = reverse("talk_detail", kwargs={"pk": talk.pk})
        resp_next = client.post(
            url,
            {"status": Room.CapacityStatus.FILLING, "next": talk_url},
        )
        assert resp_next.status_code == HTTPStatus.FOUND
        assert resp_next["Location"] == talk_url
        resp_evil = client.post(
            url,
            {"status": Room.CapacityStatus.FILLING, "next": "https://evil.example/phish"},
        )
        assert resp_evil.status_code == HTTPStatus.FOUND
        assert resp_evil["Location"] == reverse("staffing_grid")
        room.refresh_from_db()
        assert room.live_capacity_status == Room.CapacityStatus.FILLING

        # Attendee sees badge on talk detail and schedule, but not the volunteer controls
        client.force_login(regular_user)
        detail = client.get(reverse("talk_detail", kwargs={"pk": talk.pk}))
        detail_html = detail.content.decode()
        assert 'data-room-capacity="filling"' in detail_html
        assert f'id="room-capacity-{room.pk}"' not in detail_html

        # Invalid status is rejected with 400
        client.force_login(moderator)
        bad = client.post(url, {"status": "overflowing"})
        assert bad.status_code == HTTPStatus.BAD_REQUEST

    def test_non_volunteer_and_other_event_volunteer_are_denied(
        self,
        client: Client,
        room: Room,
        regular_user: CustomUser,
    ) -> None:
        """Regular attendees get 403 and volunteers from another event get 404."""
        url = reverse("staffing_room_capacity", kwargs={"room_id": room.pk})

        client.force_login(regular_user)
        assert client.post(url, {"status": "full"}).status_code == HTTPStatus.FORBIDDEN

        other_event = Event.objects.create(name="Other", slug="other-cap")
        other_vol = baker.make(CustomUser, email="other-vol@example.com")
        other_vol.staff_events.add(other_event)
        client.force_login(other_vol)
        assert client.post(url, {"status": "full"}).status_code == HTTPStatus.NOT_FOUND

    def test_inactive_event_room_returns_404(
        self,
        client: Client,
        event: Event,
        room: Room,
        moderator: CustomUser,
    ) -> None:
        """Volunteers cannot toggle room capacity on an inactive event."""
        active_other = Event.objects.create(name="Active Other", slug="active-other-cap")
        moderator.staff_events.add(active_other)
        event.is_active = False
        event.save(update_fields=["is_active"])
        client.force_login(moderator)
        url = reverse("staffing_room_capacity", kwargs={"room_id": room.pk})
        assert client.post(url, {"status": "full"}).status_code == HTTPStatus.NOT_FOUND

    def test_stale_capacity_status_auto_expires_to_open(self, room: Room) -> None:
        """A room marked Full reverts to Open automatically once ROOM_CAPACITY_STATUS_TTL passes."""
        t0 = datetime(2026, 4, 15, 10, 0, tzinfo=UTC)
        with time_machine.travel(t0, tick=False):
            room.capacity_status = Room.CapacityStatus.FULL
            room.capacity_status_updated_at = t0
            room.save(update_fields=["capacity_status", "capacity_status_updated_at"])
            assert room.live_capacity_status == Room.CapacityStatus.FULL

        with time_machine.travel(t0 + ROOM_CAPACITY_STATUS_TTL + timedelta(seconds=1), tick=False):
            assert room.live_capacity_status == Room.CapacityStatus.OPEN
            assert room.live_capacity_label == ""
