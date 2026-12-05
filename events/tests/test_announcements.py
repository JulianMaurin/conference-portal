"""Tests for event-scoped Announcement banners and cache invalidation."""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING

import pytest
import time_machine
from django.test import override_settings

from events.models import Announcement, Event


if TYPE_CHECKING:
    from django.test import Client
    from pytest_django import DjangoCaptureOnCommitCallbacks


@pytest.mark.django_db
class TestAnnouncementBanner:
    """Active in-window announcements render in base.html and invalidate branding cache on save."""

    @override_settings(DEFAULT_EVENT="live-conf")
    def test_only_active_in_window_announcements_render(self, client: Client) -> None:
        """Scheduled future, expired, and inactive announcements stay hidden."""
        now = datetime(2026, 4, 15, 10, 0, tzinfo=UTC)
        with time_machine.travel(now, tick=False):
            event = Event.objects.create(
                name="Live Conf",
                slug="live-conf",
                is_active=True,
                visibility=Event.Visibility.PUBLIC,
            )
            active = Announcement.objects.create(
                event=event,
                message="Keynote moved to Hall B",
                link_url="https://example.com/map",
                link_label="Venue map",
                level=Announcement.Level.URGENT,
                starts_at=now - timedelta(minutes=10),
                ends_at=now + timedelta(hours=1),
                is_active=True,
            )
            Announcement.objects.create(
                event=event,
                message="Future notice",
                starts_at=now + timedelta(hours=2),
                is_active=True,
            )
            Announcement.objects.create(
                event=event,
                message="Expired notice",
                ends_at=now - timedelta(minutes=1),
                is_active=True,
            )
            Announcement.objects.create(
                event=event,
                message="Disabled notice",
                is_active=False,
            )

            assert str(active).startswith("live-conf: Keynote moved")

            resp = client.get("/")
            assert resp.status_code == HTTPStatus.OK
            html = resp.content.decode()
            assert "Keynote moved to Hall B" in html
            assert "Venue map" in html
            assert f'data-announcement-id="{active.pk}"' in html
            assert "Future notice" not in html
            assert "Expired notice" not in html
            assert "Disabled notice" not in html

    @override_settings(DEFAULT_EVENT="cached-ann")
    def test_saving_announcement_invalidates_branding_cache(
        self,
        client: Client,
        django_capture_on_commit_callbacks: DjangoCaptureOnCommitCallbacks,
    ) -> None:
        """Publishing or editing an announcement shows up on the very next page render."""
        event = Event.objects.create(
            name="Cached Ann",
            slug="cached-ann",
            is_active=True,
            visibility=Event.Visibility.PUBLIC,
        )
        assert "Coffee ready" not in client.get("/").content.decode()

        with django_capture_on_commit_callbacks(execute=True):
            Announcement.objects.create(event=event, message="Coffee ready", is_active=True)

        assert "Coffee ready" in client.get("/").content.decode()

    @override_settings(DEFAULT_EVENT="secret-ann")
    def test_hidden_event_announcements_do_not_leak_to_anonymous_or_outsiders(
        self, client: Client
    ) -> None:
        """Announcements on a HIDDEN default event stay hidden from anonymous and non-members."""
        from users.models import CustomUser  # noqa: PLC0415

        hidden = Event.objects.create(
            name="Secret Conf",
            slug="secret-ann",
            is_active=True,
            visibility=Event.Visibility.HIDDEN,
        )
        Announcement.objects.create(
            event=hidden,
            message="Private room move to VIP Hall",
            is_active=True,
        )

        # Anonymous visitor sees branding name but NOT the hidden announcement
        anon_html = client.get("/").content.decode()
        assert "Private room move to VIP Hall" not in anon_html

        # Logged-in non-member also does not see the hidden announcement
        outsider = CustomUser.objects.create_user(email="outsider-ann@example.com")
        client.force_login(outsider)
        assert "Private room move to VIP Hall" not in client.get("/").content.decode()

        # Member of the hidden event DOES see it
        member = CustomUser.objects.create_user(email="member-ann@example.com")
        member.events.add(hidden)
        client.force_login(member)
        assert "Private room move to VIP Hall" in client.get("/").content.decode()
