"""
Move what an orphan account owns onto the account it is merged into.

Used when a signed-in user connects a Discord account that already belongs to another account, one
that only ever signed in through Discord. That account is deleted afterwards, and every row with a
cascading foreign key to it would go with it, so each owned row is moved first.
"""

from typing import TYPE_CHECKING

from django.contrib.admin.models import LogEntry
from django.db.models import Exists, OuterRef

from staffing.models import Assignment, GivenUp, VolunteerProfile
from talks.models import Talk
from talks.models_pretalx import PendingPretalxChange
from talks.models_qa import Answer, Question, QuestionVote
from talks.models_rating import Rating, SavedTalk
from users.models import Ticket


if TYPE_CHECKING:
    from django.db.models import Model

    from users.models import CustomUser


#: Each row type an account owns, as (model, user field, unique keys). A unique key lists the fields
#: that, together with the user field, may appear only once. A row whose key the kept account
#: already holds stays behind and is deleted with the orphan: the kept account's own row wins.
#: Event access grants and staff roles are not here, because the merge re-grants them as transfers.
_OWNED_ROWS: tuple[tuple[type[Model], str, tuple[tuple[str, ...], ...]], ...] = (
    (Ticket, "user", ()),
    (SavedTalk, "user", (("talk",),)),
    (Rating, "user", (("talk",),)),
    (Question, "user", ()),
    (QuestionVote, "user", (("question",),)),
    (Answer, "user", ()),
    (Talk, "session_chair", ()),
    # A talk assignment has a null shift and the other way round. SQL never matches a null in a
    # comparison, so each key only ever matches rows of its own kind.
    (Assignment, "user", (("talk", "role"), ("shift", "role"))),
    (GivenUp, "user", ()),
    # The volunteer's preferences hang off the profile, so they move with it.
    (VolunteerProfile, "user", (("event",),)),
    # A Discord role can make the orphan staff, so it may have reviewed imports and edited data in
    # the admin. Keep that history pointing at a real person instead of losing it.
    (PendingPretalxChange, "applied_by", ()),
    (PendingPretalxChange, "dismissed_by", ()),
    (LogEntry, "user", ()),
)


def move_owned_rows(orphan: CustomUser, target: CustomUser) -> None:
    """
    Reassign every row *orphan* owns to *target*, except rows that would break a unique key.

    Does not resolve staffing clashes: if both accounts hold assignments at the same time in
    different roles, both are kept, and the staffing grid shows the clash for an admin to fix.
    """
    for model, field, unique_keys in _OWNED_ROWS:
        # Documented Django API despite the underscore; ``objects`` is not on every model type.
        manager = model._default_manager  # noqa: SLF001
        rows = manager.filter(**{field: orphan})
        for key in unique_keys:
            clash = manager.filter(**{field: target}, **{name: OuterRef(name) for name in key})
            rows = rows.exclude(Exists(clash))
        rows.update(**{field: target})
