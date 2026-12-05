"""
Shared iCalendar (RFC 5545) helpers for talk exports and volunteer duty feeds.

Keeps calendar headers, UTC conversion, and HTTP response headers in one place so every ``.ics``
endpoint emits valid calendars that Apple Calendar, Google Calendar, and Thunderbird accept.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from django.http import HttpResponse
from django.utils import timezone
from icalendar import (
    Calendar,
    Event as ICalEvent,
)


_PRODID = "-//PyCon DE & PyData//Conference Portal//EN"


@dataclass(frozen=True)
class CalendarEntry:
    """Fields for one ``VEVENT`` component inside an iCalendar file."""

    uid: str
    summary: str
    start: datetime
    end: datetime
    location: str = ""
    description: str = ""
    url: str = ""
    categories: tuple[str, ...] = ()


def new_calendar(name: str, *, publish: bool = True) -> Calendar:
    """Return an empty ``Calendar`` with standard RFC 5545 metadata."""
    cal = Calendar()
    cal.add("prodid", _PRODID)
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")
    cal.add("x-wr-calname", name)
    if publish:
        cal.add("method", "PUBLISH")
    return cal


def add_event(cal: Calendar, entry: CalendarEntry) -> None:
    """Append *entry* to *cal* as a ``VEVENT`` using UTC timestamps."""
    event = ICalEvent()
    event.add("uid", entry.uid)
    event.add("dtstamp", timezone.now().astimezone(UTC))
    event.add("dtstart", entry.start.astimezone(UTC))
    event.add("dtend", entry.end.astimezone(UTC))
    event.add("summary", entry.summary)
    if entry.location:
        event.add("location", entry.location)
    if entry.description:
        event.add("description", entry.description)
    if entry.url:
        event.add("url", entry.url)
    clean_categories = [c for c in entry.categories if c]
    if clean_categories:
        event.add("categories", clean_categories)
    cal.add_component(event)


def ical_response(
    cal: Calendar,
    *,
    filename: str,
    inline: bool = False,
    private_no_cache: bool = False,
) -> HttpResponse:
    """Serialize *cal* into an ``HttpResponse`` with calendar headers."""
    disposition = "inline" if inline else "attachment"
    response = HttpResponse(cal.to_ical(), content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = f'{disposition}; filename="{filename}"'
    if private_no_cache:
        response["Cache-Control"] = "private, no-cache"
    return response
