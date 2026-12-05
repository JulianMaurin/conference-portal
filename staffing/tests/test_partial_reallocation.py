"""
Tests for single-day and single-room staffing re-allocation.

Verifies that scoping a run to one day, one room, or both keeps assignments outside that scope
untouched (even unlocked automatic ones in FULL mode) while still counting those fixed assignments
for fairness, daily limits, and overlap avoidance.
"""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse
from django.utils import timezone
from model_bakery import baker

from events.models import Event
from staffing import allocation
from staffing.models import AllocationRun, Assignment, Availability, StaffRole, VolunteerProfile
from talks.models import Room, Talk
from users.models import CustomUser


if TYPE_CHECKING:
    from django.test.client import Client


def _make_volunteer(
    event: Event,
    email: str,
    submitted_at: datetime,
    windows: list[tuple[datetime, datetime]],
) -> CustomUser:
    """Create an active event volunteer with declared availability windows."""
    user = baker.make(CustomUser, email=email, display_name=email.split("@", 1)[0].title())
    user.staff_events.add(event)
    profile = VolunteerProfile.objects.create(
        event=event,
        user=user,
        submitted_at=submitted_at,
    )
    for start, end in windows:
        Availability.objects.create(profile=profile, start=start, end=end)
    return user


@pytest.mark.django_db
class TestPartialReallocation:
    """Scoped runs keep out-of-scope duties fixed and count them for fairness."""

    def test_single_day_run_keeps_other_days_fixed_and_counts_their_load(self) -> None:
        """
        Re-allocating Day 1 keeps Day 2's unlocked AUTO assignment and counts its minutes.

        Alice submitted earlier (wins ties), but already holds a 2-hour assignment on Day 2. When
        Day 1 is re-allocated on its own, Day 2 stays fixed and fairness picks Bob for Day 1.
        """
        event = Event.objects.create(name="PyCon", slug="pycon-day-scope", year=2099)
        role = StaffRole.objects.get(event=event)
        room = Room.objects.create(event=event, name="Hall A")

        day1 = datetime(2099, 5, 10, 10, 0, tzinfo=UTC)
        day2 = datetime(2099, 5, 11, 10, 0, tzinfo=UTC)
        day1_talk = baker.make(
            Talk,
            event=event,
            room=room,
            title="Day 1 Talk",
            start_time=day1,
            duration=timedelta(minutes=60),
        )
        day2_talk = baker.make(
            Talk,
            event=event,
            room=room,
            title="Day 2 Talk",
            start_time=day2,
            duration=timedelta(minutes=120),
        )

        # Alice submitted earlier than Bob, so without Day 2's load she would win Day 1.
        early = timezone.now() - timedelta(hours=2)
        later = timezone.now() - timedelta(hours=1)
        windows = [
            (day1 - timedelta(hours=1), day1 + timedelta(hours=3)),
            (day2 - timedelta(hours=1), day2 + timedelta(hours=3)),
        ]
        alice = _make_volunteer(event, "alice@example.com", early, windows)
        bob = _make_volunteer(event, "bob@example.com", later, windows)

        # Unlocked AUTO assignment on Day 2 must NOT be removed by a Day-1-scoped FULL run.
        day2_assignment = Assignment.objects.create(
            talk=day2_talk,
            role=role,
            user=alice,
            source=Assignment.Source.AUTO,
            locked=False,
        )

        day1_date = timezone.localtime(day1).date()
        scope = allocation.AllocationScope(day=day1_date)
        run = allocation.create_run(event, None, AllocationRun.Mode.FULL, 10, scope=scope)
        allocation.execute_run(run.pk)
        run.refresh_from_db()

        assert run.status == AllocationRun.Status.PREVIEW
        assert run.proposal["remove"] == []
        assert len(run.proposal["add"]) == 1
        assert run.proposal["add"][0]["id"] == day1_talk.pk
        assert run.proposal["add"][0]["user"] == bob.pk

        allocation.apply_run(run, None)
        assert Assignment.objects.filter(pk=day2_assignment.pk, user=alice).exists()
        assert Assignment.objects.filter(talk=day1_talk, role=role, user=bob).exists()

    def test_single_room_run_keeps_other_room_fixed_and_counts_fairness(self) -> None:
        """Re-allocating Room A leaves Room B's unlocked AUTO duties fixed and counts their load."""
        event = Event.objects.create(name="PyCon", slug="pycon-room-scope", year=2099)
        role = StaffRole.objects.get(event=event)
        room_a = Room.objects.create(event=event, name="Room A")
        room_b = Room.objects.create(event=event, name="Room B")

        slot1 = datetime(2099, 5, 10, 10, 0, tzinfo=UTC)
        slot2 = datetime(2099, 5, 10, 13, 0, tzinfo=UTC)
        talk_a = baker.make(
            Talk,
            event=event,
            room=room_a,
            title="Room A Afternoon",
            start_time=slot2,
            duration=timedelta(minutes=60),
        )
        talk_b = baker.make(
            Talk,
            event=event,
            room=room_b,
            title="Room B Morning",
            start_time=slot1,
            duration=timedelta(minutes=90),
        )

        early = timezone.now() - timedelta(hours=2)
        later = timezone.now() - timedelta(hours=1)
        window = [(slot1 - timedelta(hours=1), slot2 + timedelta(hours=3))]
        alice = _make_volunteer(event, "alice-room@example.com", early, window)
        bob = _make_volunteer(event, "bob-room@example.com", later, window)

        # Alice is assigned in Room B (unlocked AUTO).
        room_b_assignment = Assignment.objects.create(
            talk=talk_b,
            role=role,
            user=alice,
            source=Assignment.Source.AUTO,
            locked=False,
        )

        scope = allocation.AllocationScope(room_id=room_a.pk)
        run = allocation.create_run(event, None, AllocationRun.Mode.FULL, 10, scope=scope)
        allocation.execute_run(run.pk)
        run.refresh_from_db()

        assert run.status == AllocationRun.Status.PREVIEW
        assert run.proposal["remove"] == []
        assert len(run.proposal["add"]) == 1
        assert run.proposal["add"][0]["id"] == talk_a.pk
        assert run.proposal["add"][0]["user"] == bob.pk

        allocation.apply_run(run, None)
        assert Assignment.objects.filter(pk=room_b_assignment.pk, user=alice).exists()
        assert Assignment.objects.filter(talk=talk_a, role=role, user=bob).exists()

    def test_view_accepts_scope_and_ignores_cross_event_room(
        self,
        client: Client,
        settings: object,
    ) -> None:
        """Store valid scope fields on AllocationRun and ignore foreign room ids."""
        settings.STAFFING_RUN_IN_BACKGROUND = False  # type: ignore[attr-defined]
        event = Event.objects.create(name="Main Conf", slug="main-conf-scope", year=2099)
        other_event = Event.objects.create(name="Other Conf", slug="other-conf-scope", year=2099)
        room = Room.objects.create(event=event, name="Main Hall")
        foreign_room = Room.objects.create(event=other_event, name="Foreign Hall")
        talk_time = datetime(2099, 6, 1, 10, 0, tzinfo=UTC)
        baker.make(Talk, event=event, room=room, start_time=talk_time)

        admin = baker.make(CustomUser, email="admin-scope@example.com", is_superuser=True)
        admin.staff_events.add(event)
        client.force_login(admin)

        day_str = timezone.localtime(talk_time).date().isoformat()
        resp = client.post(
            f"{reverse('staffing_allocation_run')}?event={event.pk}",
            {
                "mode": AllocationRun.Mode.FULL,
                "effort": "quick",
                "scope_date": day_str,
                "scope_place": f"room:{room.pk}",
            },
        )
        assert resp.status_code == HTTPStatus.FOUND
        run = AllocationRun.objects.get(event=event)
        assert run.scope_date == timezone.localtime(talk_time).date()
        assert run.scope_room_id == room.pk
        assert "Main Hall" in run.scope_label

        detail_html = client.get(
            reverse("staffing_allocation_detail", kwargs={"run_id": run.pk}),
        ).content.decode()
        assert run.scope_label in detail_html

        # Foreign room id is ignored, never saved onto this event's run.
        client.post(
            f"{reverse('staffing_allocation_run')}?event={event.pk}",
            {
                "mode": AllocationRun.Mode.FILL_GAPS,
                "effort": "quick",
                "scope_place": f"room:{foreign_room.pk}",
            },
        )
        latest = AllocationRun.objects.filter(event=event).order_by("-pk").first()
        assert latest is not None
        assert latest.scope_room_id is None

    def test_management_command_supports_date_and_room_flags(self) -> None:
        """allocate_staff accepts --date and --room and rejects invalid values."""
        event = Event.objects.create(name="CLI Conf", slug="cli-conf-scope", year=2099)
        room = Room.objects.create(event=event, name="Room Z")
        talk_time = datetime(2099, 6, 2, 10, 0, tzinfo=UTC)
        baker.make(Talk, event=event, room=room, start_time=talk_time)

        call_command(
            "allocate_staff",
            event=event.slug,
            effort="quick",
            date=timezone.localtime(talk_time).date().isoformat(),
            room="Room Z",
        )
        run = AllocationRun.objects.get(event=event)
        assert run.scope_date == timezone.localtime(talk_time).date()
        assert run.scope_room_id == room.pk

        with pytest.raises(CommandError, match="Invalid --date"):
            call_command("allocate_staff", event=event.slug, date="not-a-date")
        with pytest.raises(CommandError, match="No room named"):
            call_command("allocate_staff", event=event.slug, room="Missing Room")
