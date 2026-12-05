"""
ICalendar (.ics) export views for single talks and a user's saved agenda.

Single-talk downloads mirror ``TalkDetailView`` access rules (public talks are downloadable without
an account; hidden events send anonymous visitors to log in and return 404 to non-members). The
saved-agenda export always requires a login because saved talks live on the user account.
"""

from typing import TYPE_CHECKING, cast

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.http import Http404, HttpRequest, HttpResponse
from django.urls import reverse
from django.views.decorators.http import require_safe

from utils.ical import CalendarEntry, add_event, ical_response, new_calendar
from utils.params import parse_id

from .models import Talk


if TYPE_CHECKING:
    from icalendar import Calendar

    from users.models import CustomUser


def _add_talk_event(cal: Calendar, talk: Talk, request: HttpRequest) -> None:
    """Append *talk* to *cal* as a single ``VEVENT``."""
    end_time = talk.end_time or (talk.start_time + talk.duration)
    talk_url = request.build_absolute_uri(reverse("talk_detail", kwargs={"pk": talk.pk}))
    lines: list[str] = []
    if talk.speaker_names:
        lines.append(f"Speakers: {talk.speaker_names}")
    if talk.abstract:
        lines.append(talk.abstract.strip())
    elif talk.description:
        lines.append(talk.description.strip())
    lines.append(talk_url)

    host = request.get_host().split(":", 1)[0] or "conference-portal"
    add_event(
        cal,
        CalendarEntry(
            uid=f"talk-{talk.pk}@{host}",
            summary=talk.title,
            start=talk.start_time,
            end=end_time,
            location=talk.room.name if talk.room else "",
            description="\n\n".join(lines),
            url=talk_url,
            categories=(talk.event.name, talk.track),
        ),
    )


@require_safe
def talk_ical_view(request: HttpRequest, pk: int) -> HttpResponse:
    """Download a single scheduled talk as an ``.ics`` file."""
    talk = (
        Talk.objects.select_related("room", "event")
        .prefetch_related("speakers")
        .accessible_to(request.user)
        .filter(pk=pk)
        .first()
    )
    if talk is None:
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), str(settings.LOGIN_URL))
        raise Http404
    if not talk.is_scheduled:
        raise Http404

    cal = new_calendar(talk.event.name)
    _add_talk_event(cal, talk, request)
    return ical_response(cal, filename=f"talk-{talk.pk}.ics")


@login_required
@require_safe
def saved_talks_ical_view(request: HttpRequest) -> HttpResponse:
    """Download the logged-in user's saved scheduled talks as an ``.ics`` file."""
    user = cast("CustomUser", request.user)
    talks = (
        Talk.objects.select_related("room", "event")
        .prefetch_related("speakers")
        .accessible_to(user)
        .scheduled()
        .filter(saved_by__user=user)
        .order_by("start_time")
    )
    event_id = parse_id(request.GET.get("event"))
    if event_id is not None:
        talks = talks.filter(event_id=event_id)

    cal = new_calendar("Saved Talks")
    for talk in talks:
        _add_talk_event(cal, talk, request)
    return ical_response(cal, filename="saved-talks.ics", private_no_cache=True)
