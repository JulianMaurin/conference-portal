"""
Who may see and do what in the staffing pages.

Volunteers of an event are superusers, users with staff status who are members of the event, and
users who are staff for that particular event. Everything here is scoped per event, so being staff
at one conference shows nothing of the roster of another.
"""

from typing import TYPE_CHECKING, cast

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db.models import Q

from talks.models import Talk, TalkQuerySet

from .models import Shift


if TYPE_CHECKING:
    from django.db.models import QuerySet

    from events.models import Event
    from users.models import CustomUser


def require_volunteer(user: CustomUser) -> None:
    """
    Raise PermissionDenied unless the user moderates at least one event.

    This only opens the door to the staffing pages. Which talks the user then sees and may staff is
    decided per event, by ``staffable_talks``.
    """
    if not getattr(user, "moderates_any_event", False):
        raise PermissionDenied


def is_staffing_admin(user: CustomUser) -> bool:
    """Return True for superusers, who may assign anyone and run the automatic allocation."""
    return bool(getattr(user, "is_superuser", False))


def require_staffing_admin(user: CustomUser) -> None:
    """Raise PermissionDenied unless the user is a superuser."""
    if not is_staffing_admin(user):
        raise PermissionDenied


def is_volunteer_for(user: CustomUser, event: Event) -> bool:
    """
    Return whether *user* may take staff roles in talks of *event*.

    Narrower than moderating its Q&A. Staff status alone is not enough: the user must also be a
    member of the event. Otherwise everyone with staff status, which a Discord role can grant, could
    read the roster of any public event and take spots at a conference they do not attend.
    """
    # A deactivated account cannot log in, so it must not be given duties either.
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return False
    if user.is_superuser or event.pk in user.staff_event_ids:
        return True
    return bool(user.is_staff and user.events.filter(pk=event.pk).exists())


def _volunteer_events(user: CustomUser) -> Q:
    """Return the filter on events for the ones *user* is a volunteer of (not for superusers)."""
    own = Q(pk__in=user.staff_event_ids)
    if user.is_staff:
        own |= Q(pk__in=user.events.values("pk"))
    return own


def staffing_events(user: CustomUser) -> QuerySet[Event]:
    """
    Return the events whose staffing *user* may see: the ones they are a volunteer of.

    A superuser gets every event they can see. A user with staff status gets the events they are a
    member of, and a user who is staff for particular events gets those.
    """
    events = user.visible_events()
    if user.is_superuser:
        return events
    return events.filter(_volunteer_events(user))


def staffable_talks(user: CustomUser) -> TalkQuerySet:
    """Return the talks whose staffing *user* may see and act on, scoped like the events."""
    talks = Talk.objects.accessible_to(user)
    if user.is_superuser:
        return talks
    return talks.filter(event__in=staffing_events(user))


def staffable_shifts(user: CustomUser) -> QuerySet[Shift]:
    """Return the shifts whose staffing *user* may see and act on, scoped like the events."""
    return Shift.objects.filter(station__event__in=staffing_events(user))


def volunteers_of(event_id: int) -> list[CustomUser]:
    """
    Return the users who may take staff roles in one event, ordered by name.

    Superusers are always included (they have implicit access to all events). Users with staff
    status must be members of the event, and users who are staff for particular events must be staff
    for this one. Deactivated accounts are left out, so they are neither offered for a slot nor
    planned by the automatic allocation.
    """
    UserModel = cast("type[CustomUser]", get_user_model())  # noqa: N806  # NOSONAR(S117)
    in_scope = Q(is_staff=True, events__id=event_id) | Q(staff_events__id=event_id)
    qs = UserModel.objects.filter(Q(is_superuser=True) | in_scope, is_active=True)
    return list(qs.order_by("display_name", "email").distinct())


def event_volunteers(viewer: CustomUser, event_id: int | None) -> list[CustomUser]:
    """
    Return the users who may take staff roles in the given event scope, ordered by name.

    With an event, that is ``volunteers_of`` it. When no event is selected, it is the volunteers of
    any event visible to *viewer*.
    """
    if event_id:
        return volunteers_of(event_id)
    UserModel = cast("type[CustomUser]", get_user_model())  # noqa: N806  # NOSONAR(S117)
    accessible = viewer.visible_events()
    in_scope = Q(is_staff=True, events__in=accessible) | Q(staff_events__in=accessible)
    qs = UserModel.objects.filter(Q(is_superuser=True) | in_scope, is_active=True)
    return list(qs.order_by("display_name", "email").distinct())
