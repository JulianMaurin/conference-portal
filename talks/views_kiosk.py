"""
Chrome-free "Happening Now / Up Next" room signage and hallway kiosk views.

Designed for TV monitors outside conference rooms and hallway displays: no navigation bar, footer,
or interactive clutter, high-contrast typography, and 30-second HTMX partial polling that pauses
when the display tab is hidden. Access control mirrors the public schedule: every query runs through
``Talk.objects.accessible_to(request.user)`` so hidden events never leak.
"""

from dataclasses import dataclass
from datetime import timedelta
from math import ceil
from typing import TYPE_CHECKING

from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_safe

from events.session import ALL_EVENTS, event_param, events_visible_to, resolve_default_event

from .models import Room, Talk
from .utils import wants_htmx_fragment


if TYPE_CHECKING:
    from datetime import datetime


#: How far ahead the board looks for an "Up Next" talk. Each screen polls every 30 seconds, so
#: loading every future talk of the event on each poll is wasted work; a day still covers the first
#: talk of tomorrow morning on a screen left on overnight.
KIOSK_LOOKAHEAD = timedelta(hours=24)


@dataclass(frozen=True, slots=True)
class RoomSignage:
    """Current and upcoming talk snapshot for a single conference room."""

    room: Room
    current_talk: Talk | None
    remaining_minutes: int | None
    next_talk: Talk | None
    starts_in_minutes: int | None


def _minutes_between(earlier: datetime, later: datetime) -> int:
    """Return whole minutes between *earlier* and *later*, rounded up and floored at 1."""
    seconds = (later - earlier).total_seconds()
    return max(1, ceil(seconds / 60))


def _resolve_event_id(request: HttpRequest) -> int | None:
    """Return the selected event id from ``?event=`` or the default event, or None for all."""
    choice = event_param(request)
    if isinstance(choice, int):
        return choice
    if choice == ALL_EVENTS:
        return None
    default_event = resolve_default_event(request)
    return default_event.pk if default_event else None


def _build_room_signage(room: Room, talks: list[Talk], now: datetime) -> RoomSignage:
    """Compute the happening-now and up-next talks for *room* at *now*."""
    current_talk: Talk | None = None
    remaining_minutes: int | None = None
    next_talk: Talk | None = None
    starts_in_minutes: int | None = None

    for talk in talks:
        end_time = talk.end_time or (talk.start_time + talk.duration)
        if talk.start_time <= now < end_time:
            current_talk = talk
            remaining_minutes = _minutes_between(now, end_time)
        elif talk.start_time >= now and next_talk is None:
            next_talk = talk
            starts_in_minutes = _minutes_between(now, talk.start_time)
            if current_talk is not None:
                break

    return RoomSignage(
        room=room,
        current_talk=current_talk,
        remaining_minutes=remaining_minutes,
        next_talk=next_talk,
        starts_in_minutes=starts_in_minutes,
    )


@require_safe
def kiosk_view(request: HttpRequest, room_id: int | None = None) -> HttpResponse:
    """Render a chrome-free Happening Now / Up Next display for one room or all rooms."""
    now = timezone.now()
    talks_qs = (
        Talk.objects.scheduled()
        .accessible_to(request.user)
        .filter(
            Q(end_time__gt=now) | Q(end_time__isnull=True),
            room__isnull=False,
            start_time__lt=now + KIOSK_LOOKAHEAD,
        )
        .select_related("room", "event")
        .prefetch_related("speakers")
        .defer("description", "abstract")
        .order_by("start_time", "room__name")
    )

    focused_room: Room | None = None
    if room_id is not None:
        # Gate focused rooms on events_visible_to so hidden or inactive events stay 404 even when
        # all talks in the room have already ended for the day.
        focused_room = (
            Room.objects.select_related("event")
            .filter(pk=room_id, event__in=events_visible_to(request.user))
            .first()
        )
        if focused_room is None:
            raise Http404
        talks_qs = talks_qs.filter(room_id=room_id)
    else:
        event_id = _resolve_event_id(request)
        if event_id is not None:
            talks_qs = talks_qs.filter(event_id=event_id)

    talks = list(talks_qs)
    talks_by_room: dict[int, list[Talk]] = {}
    rooms_by_id: dict[int, Room] = {}
    for talk in talks:
        if talk.room is None:
            continue
        rooms_by_id[talk.room.pk] = talk.room
        talks_by_room.setdefault(talk.room.pk, []).append(talk)

    if focused_room is not None and focused_room.pk not in rooms_by_id:
        rooms_by_id[focused_room.pk] = focused_room
        talks_by_room[focused_room.pk] = []

    ordered_rooms = sorted(rooms_by_id.values(), key=lambda r: r.name)
    room_cards = [
        _build_room_signage(room, talks_by_room.get(room.pk, []), now) for room in ordered_rooms
    ]

    context = {
        "focused_room": focused_room,
        "room_cards": room_cards,
        "kiosk_now": timezone.localtime(now),
    }
    template_name = (
        "talks/kiosk.html#kiosk-board" if wants_htmx_fragment(request) else "talks/kiosk.html"
    )
    return render(request, template_name, context)
