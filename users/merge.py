"""
Move what an orphan account owns onto the account it is merged into.

Used when a signed-in user connects a Discord account that already belongs to another account, one
that only ever signed in through Discord. That account is deleted afterwards, and every row with a
cascading foreign key to it would go with it, so each owned row is moved first.
"""

from typing import TYPE_CHECKING

import structlog
from allauth.account.models import EmailAddress
from django.contrib.admin.models import LogEntry
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.db.models.functions import Lower

from staffing import services
from staffing.models import AllocationRun, Assignment, GivenUp, SwapOffer, VolunteerProfile
from talks.models import Speaker, Talk
from talks.models_open_spaces import OpenSpaceSession
from talks.models_pretalx import PendingPretalxChange
from talks.models_qa import Answer, Question, QuestionVote
from talks.models_rating import Rating, SavedTalk, TalkNote
from users.models import Ticket


if TYPE_CHECKING:
    from django.db.models import Model

    from users.models import CustomUser


logger = structlog.get_logger(__name__)

#: Each row type an account owns, as (model, user field, unique keys). A unique key lists the fields
#: that, together with the user field, may appear only once. A row whose key the kept account
#: already holds stays behind and is deleted with the orphan: the kept account's own row wins.
#: Event access grants and staff roles are not here, because the merge re-grants them as transfers.
_OWNED_ROWS: tuple[tuple[type[Model], str, tuple[tuple[str, ...], ...]], ...] = (
    (Ticket, "user", ()),
    (SavedTalk, "user", (("talk",),)),
    (Rating, "user", (("talk",),)),
    (TalkNote, "user", (("talk",),)),
    (Question, "user", ()),
    (QuestionVote, "user", (("question",),)),
    (Answer, "user", ()),
    (Talk, "session_chair", ()),
    (Speaker, "user", ()),
    (OpenSpaceSession, "proposer", ()),
    # A talk assignment has a null shift and the other way round. SQL never matches a null in a
    # comparison, so each key only ever matches rows of its own kind.
    (Assignment, "user", (("talk", "role"), ("shift", "role"))),
    (GivenUp, "user", ()),
    (SwapOffer, "offered_by", ()),
    (SwapOffer, "target_user", ()),
    (SwapOffer, "accepted_by", ()),
    # The volunteer's preferences hang off the profile, so they move with it.
    (VolunteerProfile, "user", (("event",),)),
    # A Discord role can make the orphan staff, so it may have reviewed imports and edited data in
    # the admin. Keep that history pointing at a real person instead of losing it.
    (PendingPretalxChange, "applied_by", ()),
    (PendingPretalxChange, "dismissed_by", ()),
    (LogEntry, "user", ()),
    # Who set up a staffing assignment, checked someone in, or started an allocation run. These are
    # SET_NULL and hidden from the user's reverse accessors (related_name="+"), so the record lost
    # its author silently.
    (Assignment, "created_by", ()),
    (Assignment, "checked_in_by", ()),
    (AllocationRun, "created_by", ()),
)

_USER_MODEL_LABEL = "users.CustomUser"

#: Relations to the user that the merge handles outside ``_OWNED_ROWS``, as (model label, field).
#: A test walks every relation to the user model and fails on one in neither place, so a new
#: foreign key cannot be added without deciding what a merge does with it.
HANDLED_ELSEWHERE: frozenset[tuple[str, str]] = frozenset(
    {
        # Re-granted as transfers by the social adapter.
        ("users.EventAccessGrant", "user"),
        (_USER_MODEL_LABEL, "events"),
        (_USER_MODEL_LABEL, "staff_events"),
        # The Discord login itself is moved by the social adapter.
        ("socialaccount.SocialAccount", "user"),
        # Below, in this module.
        ("account.EmailAddress", "user"),
        (_USER_MODEL_LABEL, "groups"),
        (_USER_MODEL_LABEL, "user_permissions"),
        # Private calendar-feed credentials bound to the orphan's URLs: let them cascade away with
        # the orphan so old links stop working on merge and the kept account keeps its own tokens.
        ("staffing.VolunteerCalendarToken", "user"),
        ("talks.AttendeeCalendarToken", "user"),
        # M2M interests are copied directly onto the kept account below.
        ("talks.OpenSpaceSession", "interested_users"),
    },
)


def move_owned_rows(orphan: CustomUser, target: CustomUser) -> None:
    """
    Reassign every row *orphan* owns to *target*, except rows that would break a unique key.

    Does not resolve staffing clashes: if both accounts hold assignments at the same time in
    different roles, both are kept, and the staffing grid shows the clash for an admin to fix.
    """
    with transaction.atomic():
        _lock_staffing_of(orphan, target)
        _move_rows(orphan, target)


def _lock_staffing_of(orphan: CustomUser, target: CustomUser) -> None:
    """
    Take the staffing locks of every event where either account has staffing rows, then the users.

    Every staffing writer takes the event lock first and the user locks after it, in id order. The
    merge does the same, so it cannot move a duty while an allocation plan or a swap for that event
    is being written, and cannot deadlock with one.
    """
    users = (orphan.pk, target.pk)
    event_ids = (
        set(Assignment.objects.filter(user__in=users).values_list("role__event_id", flat=True))
        | set(GivenUp.objects.filter(user__in=users).values_list("role__event_id", flat=True))
        | set(
            SwapOffer.objects.filter(
                Q(offered_by__in=users) | Q(target_user__in=users) | Q(accepted_by__in=users),
            ).values_list("assignment__role__event_id", flat=True),
        )
        | set(VolunteerProfile.objects.filter(user__in=users).values_list("event_id", flat=True))
    )
    for event_id in sorted(event_ids):
        services.lock_staffing(event_id)
    services.lock_users(users)


def _move_rows(orphan: CustomUser, target: CustomUser) -> None:
    """Do the work of ``move_owned_rows`` once the staffing locks are held."""
    for model, field, unique_keys in _OWNED_ROWS:
        # Documented Django API despite the underscore; ``objects`` is not on every model type.
        manager = model._default_manager  # noqa: SLF001
        rows = manager.filter(**{field: orphan})
        for key in unique_keys:
            clash = manager.filter(**{field: target}, **{name: OuterRef(name) for name in key})
            rows = rows.exclude(Exists(clash))
        moved = rows.update(**{field: target})
        left = manager.filter(**{field: orphan}).count()
        if left:
            # These go with the orphan. Say so: a dropped volunteer profile takes its preferences.
            logger.warning(
                "Merge left rows behind because the kept account has its own",
                model=model._meta.label,  # noqa: SLF001
                field=field,
                moved=moved,
                left_behind=left,
                orphan_pk=orphan.pk,
                target_pk=target.pk,
            )
    _move_verified_emails(orphan, target)
    target.groups.add(*orphan.groups.all())
    interested_session_ids = list(
        OpenSpaceSession.objects.filter(interested_users=orphan).values_list("pk", flat=True),
    )
    if interested_session_ids:
        target.interested_open_spaces.add(*interested_session_ids)
    target.user_permissions.add(*orphan.user_permissions.all())


def _move_verified_emails(orphan: CustomUser, target: CustomUser) -> None:
    """
    Give *target* the orphan's verified addresses, as non-primary ones.

    The person proved they own both accounts by holding the Discord login, so the addresses stay
    theirs. Left on the orphan they cascade away with it, and the person could no longer sign in
    with that address. An address the target already has stays the target's one row, but becomes
    verified when only the orphan had proved it. Unverified ones are dropped: nobody proved them.
    """
    proven = EmailAddress.objects.filter(user=orphan, verified=True).annotate(lower=Lower("email"))
    held = EmailAddress.objects.filter(user=target).annotate(lower=Lower("email"))
    held.filter(verified=False, lower__in=proven.values("lower")).update(verified=True)
    proven.exclude(lower__in=held.values("lower")).update(user=target, primary=False)
