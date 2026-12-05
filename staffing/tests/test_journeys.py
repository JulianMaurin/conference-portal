"""Multi-actor Django Client acceptance journey for the volunteer staffing lifecycle."""

from datetime import timedelta
from http import HTTPStatus
from unittest import mock

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from icalendar import Calendar
from model_bakery import baker

from events.models import Event
from staffing.models import (
    AllocationRun,
    Assignment,
    StaffRole,
    SwapOffer,
    VolunteerCalendarToken,
)
from staffing.views_ical import sign_calendar_token
from talks.models import Room, Talk
from users.models import CustomUser


@pytest.mark.django_db
def test_volunteer_availability_allocate_grid_ical_swap_and_checkin_journey() -> None:
    """Availability -> ask -> allocate + apply -> grid + iCal -> swap -> organizer check-in."""
    event = Event.objects.create(name="Staff Journey", slug="staff-journey", year=2099)
    role = StaffRole.objects.get(event=event, name="Session Chair")
    room = Room.objects.create(event=event, name="Hall A")

    # Talk starting in 20 minutes so it appears on both the allocator and the next-60-min check-in.
    now = timezone.now()
    start = now + timedelta(minutes=20)
    talk = baker.make(
        Talk,
        event=event,
        room=room,
        title="Staffed Talk",
        start_time=start,
        duration=timedelta(minutes=30),
    )
    local_day = timezone.localtime(start).date().isoformat()

    admin = baker.make(CustomUser, email="admin-sj@example.com", is_superuser=True)
    alice = baker.make(CustomUser, email="alice-sj@example.com")
    bob = baker.make(CustomUser, email="bob-sj@example.com")
    alice.staff_events.add(event)
    bob.staff_events.add(event)

    admin_client, alice_client, bob_client = Client(), Client(), Client()
    admin_client.force_login(admin)
    alice_client.force_login(alice)
    bob_client.force_login(bob)

    # 1. Alice declares availability for the day and submits an ask for the talk.
    avail_resp = alice_client.post(
        f"{reverse('staffing_availability_day')}?event={event.pk}",
        {"date": local_day, "preset": "all"},
        HTTP_HX_REQUEST="true",
    )
    assert avail_resp.status_code == HTTPStatus.OK

    ask_resp = alice_client.post(
        reverse("staffing_ask", kwargs={"kind": "talk", "duty_id": talk.pk, "role_id": role.pk}),
        {"event": str(event.pk), "date": local_day},
        HTTP_HX_REQUEST="true",
    )
    assert ask_resp.status_code == HTTPStatus.OK

    # 2. Admin runs the allocator synchronously and applies the preview.
    with mock.patch("staffing.allocation._now", return_value=now - timedelta(hours=1)):
        run_resp = admin_client.post(
            f"{reverse('staffing_allocation_run')}?event={event.pk}",
            {"effort": "quick"},
        )
    assert run_resp.status_code == HTTPStatus.FOUND
    run = AllocationRun.objects.latest("pk")
    apply_resp = admin_client.post(reverse("staffing_allocation_apply", args=[run.pk]))
    assert apply_resp.status_code == HTTPStatus.FOUND

    assignment = Assignment.objects.get(talk=talk, role=role)
    assert assignment.user_id == alice.pk

    # 3. Alice views her duty on the staffing grid and fetches her private .ics feed.
    grid_html = alice_client.get(
        reverse("staffing_grid"),
        {"event": event.pk, "date": local_day},
    ).content.decode()
    assert "Staffed Talk" in grid_html

    token_obj = VolunteerCalendarToken.objects.create(user=alice)
    feed_resp = Client().get(
        reverse("staffing_calendar_feed", kwargs={"signed_token": sign_calendar_token(token_obj)}),
    )
    assert feed_resp.status_code == HTTPStatus.OK
    summaries = [str(ev["SUMMARY"]) for ev in Calendar.from_ical(feed_resp.content).walk("VEVENT")]
    assert any("Staffed Talk" in s for s in summaries)

    # 4. Alice offers a swap; Bob accepts it.
    offer_resp = alice_client.post(
        reverse("staffing_swap_offer", kwargs={"assignment_id": assignment.pk}),
        {"event": str(event.pk), "date": local_day, "note": "Need to step out"},
    )
    assert offer_resp.status_code == HTTPStatus.FOUND
    swap = SwapOffer.objects.get(assignment=assignment, status=SwapOffer.Status.OPEN)

    accept_resp = bob_client.post(
        reverse("staffing_swap_accept", kwargs={"swap_id": swap.pk}),
        {"event": str(event.pk), "date": local_day},
    )
    assert accept_resp.status_code == HTTPStatus.FOUND
    assignment.refresh_from_db()
    assert assignment.user_id == bob.pk

    # 5. Organizer checks Bob in on the on-site check-in board.
    checkin_resp = admin_client.post(
        reverse("staffing_checkin_toggle", kwargs={"assignment_id": assignment.pk}),
        {"minutes": "60", "checked": "1"},
        HTTP_HX_REQUEST="true",
    )
    assert checkin_resp.status_code == HTTPStatus.OK
    assignment.refresh_from_db()
    assert assignment.checked_in_at is not None
    assert assignment.checked_in_by_id == admin.pk
