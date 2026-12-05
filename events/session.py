"""
Helpers for tracking the user-selected event across requests.

Several views and the branding context processor need to know which ``Event`` the current request
should be bound to. They all agree on the same session key and the same fallback order (session
slug, then the ``DEFAULT_EVENT`` setting, then the first active event), so the key and the
resolution helper live in one place rather than being copied at each call site.
"""

import contextlib
from typing import TYPE_CHECKING, Final, Literal, cast

from django.conf import settings
from django.db.models import Q

from events.models import PUBLICLY_LISTED_VISIBILITIES, Event
from utils.params import parse_id


if TYPE_CHECKING:
    from django.contrib.auth.base_user import AbstractBaseUser
    from django.contrib.auth.models import AnonymousUser
    from django.db.models import QuerySet
    from django.http import HttpRequest


SESSION_EVENT_SLUG_KEY = "selected_event_slug"
# The ``?event=`` value that asks for every event at once.
ALL_EVENTS: Final = "all"
# Sentinel for "not yet looked up" so a cached ``None`` (no event found) is distinct from
# "never queried". ``getattr(request, _CACHE_ATTR, _UNSET)`` covers both cases.
_CACHE_ATTR = "_resolved_default_event"
_UNSET: object = object()


def event_param(request: HttpRequest) -> int | Literal["all"] | None:
    """
    Read the ``?event=`` choice: an event id, ``ALL_EVENTS``, or None for "no usable choice".

    The one parser for the parameter. Each view used to read it its own way, so ``?event=abc``
    showed the default event on the talk list but every event on the schedule and the staffing grid.
    An empty or malformed value now means the same everywhere: no choice, so the view uses its
    default. Whether the id names an event the user may see is still the view's question.

    ``?event=0`` and ids too large for the database are malformed too. Zero used to give the talk
    list an empty page but the schedule every event, and a huge id raised DataError on PostgreSQL.
    """
    raw = request.GET.get("event", "").strip()
    if raw == ALL_EVENTS:
        return ALL_EVENTS
    return parse_id(raw)


def selected_event_id(request: HttpRequest) -> int | None:
    """
    Return the id of the event a page is scoped to, or None when it shows every event.

    ``?event=<id>`` picks that event and ``?event=all`` every event; anything else falls back to
    ``resolve_default_event``. With no default event either, the page shows every event. Whether the
    id names an event the user may see is still the view's question.
    """
    choice = event_param(request)
    if isinstance(choice, int):
        return choice
    if choice == ALL_EVENTS:
        return None
    default_event = resolve_default_event(request)
    return default_event.pk if default_event else None


def get_selected_event_slug(request: HttpRequest) -> str:
    """Return the event slug currently saved in the session, or an empty string."""
    slug: str = getattr(request, "session", {}).get(SESSION_EVENT_SLUG_KEY, "")
    return slug


def set_selected_event_slug(request: HttpRequest, slug: str) -> None:
    """Persist the given event slug in the session (no-op if the request has no session)."""
    if hasattr(request, "session"):
        request.session[SESSION_EVENT_SLUG_KEY] = slug
    # Invalidate the per-request resolution cache so subsequent calls see the new slug.
    if hasattr(request, _CACHE_ATTR):
        delattr(request, _CACHE_ATTR)


def events_visible_to(user: AbstractBaseUser | AnonymousUser | None) -> QuerySet[Event]:
    """
    Return the active events this user may browse, for any user including anonymous ones.

    ``CustomUser.visible_events`` covers the authenticated case but does not exist on
    ``AnonymousUser``, so views would otherwise have to branch on ``is_authenticated`` before every
    call. Anonymous visitors get the events that are not hidden, which is the same set
    ``TalkQuerySet.accessible_to`` uses for them.
    """
    visible_events = getattr(user, "visible_events", None)
    if visible_events is not None:
        return cast("QuerySet[Event]", visible_events())
    return Event.objects.filter(
        Q(is_active=True) & Q(visibility__in=PUBLICLY_LISTED_VISIBILITIES),
    ).order_by("name")


def resolve_default_event(request: HttpRequest) -> Event | None:
    """
    Resolve the current event for the requesting visitor.

    The resolution order is:
    1. The active event whose slug matches ``SESSION_EVENT_SLUG_KEY`` in the session.
    2. The active event whose slug matches the ``DEFAULT_EVENT`` setting.
    3. Any active event, as a last-resort fallback.

    Candidates are restricted to the events the visitor may browse. Without that, an anonymous
    visitor would be defaulted onto a hidden event (``DEFAULT_EVENT`` names the current one, which
    is hidden for most of its life) and shown an empty talk list with no hint why.

    This is the version used for list views and other places that treat "the current event" as a
    site-wide default. The ``branding`` context processor has its own user-scoped variant because it
    needs to respect per-user event membership.

    The result is cached on the ``request`` object so multiple callers in the same request (e.g.
    ``_apply_event_filter`` and ``get_context_data``) share one DB hit.
    """
    cached = getattr(request, _CACHE_ATTR, _UNSET)
    if cached is not _UNSET:
        return cast("Event | None", cached)

    session_slug = get_selected_event_slug(request)
    default_slug: str = getattr(settings, "DEFAULT_EVENT", "")
    candidates = events_visible_to(getattr(request, "user", None))

    event: Event | None = None
    for slug in (session_slug, default_slug):
        if slug:
            event = candidates.filter(slug=slug).first()
            if event:
                break
    else:
        event = candidates.first()

    # Some test shims build a frozen request; tolerate either outcome.
    with contextlib.suppress(AttributeError, TypeError):  # pragma: no cover
        setattr(request, _CACHE_ATTR, event)
    return event
