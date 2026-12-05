"""Tests for saved-talk schedule conflict detection."""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from django.urls import reverse
from hypothesis import (
    given,
    strategies as st,
)
from model_bakery import baker

from events.models import Event
from talks.models import FAR_FUTURE, Room, SavedTalk, Talk
from talks.utils import find_conflicting_talk_ids
from users.models import CustomUser


if TYPE_CHECKING:
    from django.test import Client


def _fake_talk(pk: int, start_min: int, duration_min: int) -> SimpleNamespace:
    base = datetime(2026, 4, 15, 9, 0, tzinfo=UTC)
    return SimpleNamespace(
        pk=pk,
        start_time=base + timedelta(minutes=start_min),
        duration=timedelta(minutes=duration_min),
        is_scheduled=True,
    )


class TestFindConflictingTalkIds:
    """Pure interval conflict detection invariants."""

    def test_back_to_back_talks_do_not_conflict(self) -> None:
        """Adjacent half-open slots [10:00, 10:30) and [10:30, 11:00) do not overlap."""
        a = _fake_talk(1, 0, 30)
        b = _fake_talk(2, 30, 30)
        assert find_conflicting_talk_ids([a, b]) == set()  # type: ignore[list-item]

    def test_unscheduled_and_zero_duration_talks_are_ignored(self) -> None:
        """Unscheduled sentinel talks and zero-duration entries never report conflicts."""
        unscheduled = SimpleNamespace(
            pk=1, start_time=FAR_FUTURE, duration=timedelta(minutes=30), is_scheduled=False
        )
        zero = _fake_talk(2, 0, 0)
        real = _fake_talk(3, 0, 30)
        assert find_conflicting_talk_ids([unscheduled, zero, real]) == set()  # type: ignore[list-item]

    @given(
        st.lists(
            st.tuples(
                st.integers(min_value=0, max_value=480),
                st.integers(min_value=1, max_value=120),
            ),
            max_size=20,
        )
    )
    def test_matches_pairwise_overlap_oracle(self, slots: list[tuple[int, int]]) -> None:
        """Sweep-line conflict set always equals the exact O(n^2) pairwise overlap oracle."""
        talks = [_fake_talk(idx, start, dur) for idx, (start, dur) in enumerate(slots, start=1)]
        expected: set[int] = set()
        for i, (s1, d1) in enumerate(slots, start=1):
            e1 = s1 + d1
            for j, (s2, d2) in enumerate(slots, start=1):
                if i == j:
                    continue
                e2 = s2 + d2
                if s1 < e2 and s2 < e1:
                    expected.add(i)
                    expected.add(j)

        assert find_conflicting_talk_ids(talks) == expected  # type: ignore[arg-type]


@pytest.mark.django_db
class TestConflictRendering:
    """Overlapping saved talks display conflict banners and badges in schedule and list views."""

    def test_schedule_and_list_highlight_overlapping_saved_talks(self, client: Client) -> None:
        """Two overlapping saved talks trigger the conflict banner and badges; non-saved do not."""
        event = Event.objects.create(
            name="Conflict Conf",
            slug="conflict-conf",
            year=2026,
            is_active=True,
            visibility=Event.Visibility.PUBLIC,
        )
        user = CustomUser.objects.create_user(email="attendee@example.com")
        user.events.add(event)
        client.force_login(user)

        room_a = baker.make(Room, name="Room A", event=event)
        room_b = baker.make(Room, name="Room B", event=event)
        start = datetime(2026, 4, 15, 10, 0, tzinfo=UTC)
        talk_a = baker.make(
            Talk,
            event=event,
            room=room_a,
            title="Talk A",
            start_time=start,
            duration=timedelta(minutes=45),
        )
        talk_b = baker.make(
            Talk,
            event=event,
            room=room_b,
            title="Talk B",
            start_time=start + timedelta(minutes=15),
            duration=timedelta(minutes=30),
        )
        talk_c = baker.make(
            Talk,
            event=event,
            room=room_a,
            title="Talk C",
            start_time=start + timedelta(minutes=45),
            duration=timedelta(minutes=30),
        )

        # Before saving overlapping talks, no conflict banner appears.
        SavedTalk.objects.create(user=user, talk=talk_a)
        SavedTalk.objects.create(user=user, talk=talk_c)
        resp_ok = client.get(reverse("schedule"), {"event": event.pk, "date": "2026-04-15"})
        assert resp_ok.status_code == HTTPStatus.OK
        assert "data-conflict-banner" not in resp_ok.content.decode()

        # Saving talk_b creates a conflict with talk_a.
        SavedTalk.objects.create(user=user, talk=talk_b)
        sched = client.get(reverse("schedule"), {"event": event.pk, "date": "2026-04-15"})
        assert sched.status_code == HTTPStatus.OK
        assert sched.context["conflicting_talk_ids"] == {talk_a.pk, talk_b.pk}
        assert "data-conflict-banner" in sched.content.decode()

        talk_list = client.get(reverse("talk_list"), {"event": event.pk, "saved": "1"})
        assert talk_list.status_code == HTTPStatus.OK
        assert talk_list.context["conflicting_talk_ids"] == {talk_a.pk, talk_b.pk}
        assert "data-conflict-banner" in talk_list.content.decode()

        # Filtering to a single room must still flag talk_a because it overlaps saved talk_b.
        filtered_list = client.get(
            reverse("talk_list"),
            {"event": event.pk, "room": room_a.pk},
        )
        assert filtered_list.status_code == HTTPStatus.OK
        assert filtered_list.context["conflicting_talk_ids"] == {talk_a.pk}
        assert "data-conflict-banner" in filtered_list.content.decode()
