"""Tests for ``users.merge.move_owned_rows``, which keeps an orphan's data through a merge."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

import pytest
from django.contrib.admin.models import ADDITION, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.db.models import Model
from django.utils import timezone
from model_bakery import baker

from events.models import Event
from staffing.models import Assignment, GivenUp, Shift, StaffRole, Station, VolunteerProfile
from talks.models import Room, Talk
from talks.models_pretalx import PendingPretalxChange
from talks.models_qa import Answer, Question, QuestionVote
from talks.models_rating import Rating, SavedTalk
from users.merge import move_owned_rows
from users.models import CustomUser, Ticket


pytestmark = pytest.mark.django_db


@pytest.fixture
def event() -> Event:
    """Return an event for the rows to belong to."""
    return Event.objects.create(slug="merge", name="Merge", year=2099)


@pytest.fixture
def talk(event: Event) -> Talk:
    """Return a talk in *event*."""
    room = baker.make(Room, name="Hall", event=event)
    return baker.make(Talk, title="Talk", room=room, event=event)


@pytest.fixture
def chair_role(event: Event) -> StaffRole:
    """Return the session chair role every new event gets."""
    return StaffRole.objects.get(event=event, name="Session Chair")


@pytest.fixture
def orphan() -> CustomUser:
    """Return the Discord-only account that is merged away."""
    return CustomUser.objects.create_user(email="orphan@example.com")


@pytest.fixture
def target() -> CustomUser:
    """Return the account that keeps the data."""
    return CustomUser.objects.create_user(email="target@example.com")


def test_moves_every_owned_row(
    event: Event,
    talk: Talk,
    chair_role: StaffRole,
    orphan: CustomUser,
    target: CustomUser,
) -> None:
    """Each row type the orphan owns ends up on the target instead of cascading away."""
    question = baker.make(Question, talk=talk, user=orphan)
    rows = [
        baker.make(Ticket, user=orphan, event=event, ticket_id="T-1"),
        baker.make(SavedTalk, user=orphan, talk=talk),
        baker.make(Rating, user=orphan, talk=talk, score=4),
        question,
        baker.make(QuestionVote, user=orphan, question=question),
        baker.make(Answer, user=orphan, question=question),
        baker.make(Assignment, user=orphan, talk=talk, role=chair_role),
        baker.make(GivenUp, user=orphan, talk=talk, role=chair_role),
        baker.make(VolunteerProfile, user=orphan, event=event),
    ]
    talk.session_chair = orphan
    talk.save(update_fields=["session_chair"])

    move_owned_rows(orphan, target)

    for row in rows:
        row.refresh_from_db()
        assert row.user_id == target.pk, type(row).__name__  # type: ignore[attr-defined]
    talk.refresh_from_db()
    assert talk.session_chair_id == target.pk


@dataclass(frozen=True)
class _Scene:
    """The objects a row needs, so one parametrized test can build every model."""

    event: Event
    talk: Talk
    question: Question
    role: StaffRole


#: Builds one row for *user*. *n* separates the two rows where a non-key field must differ.
type _RowMaker = Callable[[CustomUser, _Scene, int], Model]

_CLASHING_ROWS: dict[str, _RowMaker] = {
    "rating": lambda user, s, n: baker.make(Rating, user=user, talk=s.talk, score=3 + n),
    "saved_talk": lambda user, s, _: baker.make(SavedTalk, user=user, talk=s.talk),
    "vote": lambda user, s, _: baker.make(QuestionVote, user=user, question=s.question),
    "assignment": lambda user, s, n: baker.make(
        Assignment, user=user, talk=s.talk, role=s.role, slot_index=n
    ),
    "volunteer_profile": lambda user, s, _: baker.make(VolunteerProfile, user=user, event=s.event),
}


@pytest.mark.parametrize("make_row", _CLASHING_ROWS.values(), ids=_CLASHING_ROWS.keys())
def test_keeps_the_targets_row_when_both_hold_the_same_key(
    make_row: _RowMaker,
    event: Event,
    talk: Talk,
    chair_role: StaffRole,
    orphan: CustomUser,
    target: CustomUser,
) -> None:
    """A row that would break a unique key stays on the orphan, and the target's own row wins."""
    scene = _Scene(
        event=event, talk=talk, question=baker.make(Question, talk=talk), role=chair_role
    )
    kept = make_row(target, scene, 0)
    duplicate = make_row(orphan, scene, 1)

    move_owned_rows(orphan, target)

    kept.refresh_from_db()
    duplicate.refresh_from_db()
    assert kept.user_id == target.pk  # type: ignore[attr-defined]
    assert duplicate.user_id == orphan.pk  # type: ignore[attr-defined]


def test_a_talk_assignment_does_not_block_a_shift_assignment(
    event: Event,
    talk: Talk,
    chair_role: StaffRole,
    orphan: CustomUser,
    target: CustomUser,
) -> None:
    """The talk key and the shift key each match only their own kind of assignment."""
    shift_role = StaffRole.objects.create(event=event, name="Badge", scope=StaffRole.Scope.SHIFTS)
    station = Station.objects.create(event=event, name="Reception")
    start = timezone.now() + timedelta(days=1)
    shift = Shift.objects.create(station=station, start=start, end=start + timedelta(hours=2))
    baker.make(Assignment, user=target, talk=talk, role=chair_role)
    moved = baker.make(Assignment, user=orphan, shift=shift, role=shift_role)

    move_owned_rows(orphan, target)

    moved.refresh_from_db()
    assert moved.user_id == target.pk


def test_keeps_the_orphans_staff_history(
    event: Event, orphan: CustomUser, target: CustomUser
) -> None:
    """Import reviews and admin log entries by a Discord staff account survive the merge."""
    applied = baker.make(PendingPretalxChange, event=event, applied_by=orphan)
    dismissed = baker.make(PendingPretalxChange, event=event, dismissed_by=orphan)
    entry = LogEntry.objects.create(
        user=orphan,
        content_type=ContentType.objects.get_for_model(Event),
        object_id=str(event.pk),
        object_repr=str(event),
        action_flag=ADDITION,
    )

    move_owned_rows(orphan, target)

    applied.refresh_from_db()
    dismissed.refresh_from_db()
    entry.refresh_from_db()
    assert applied.applied_by_id == target.pk
    assert dismissed.dismissed_by_id == target.pk
    assert entry.user_id == target.pk
