"""Tests for the staffing models, the default role of a new event, and the session-chair copy."""

from typing import TYPE_CHECKING

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.utils import timezone
from model_bakery import baker

from events.models import Event
from staffing import preferences
from staffing.chair_backfill import copy_session_chairs
from staffing.models import (
    Assignment,
    Level,
    PlacePreference,
    RolePreference,
    Shift,
    ShiftRoleSlots,
    StaffRole,
    TalkRoleSlots,
    Wish,
)
from talks.models import Talk


if TYPE_CHECKING:
    from collections.abc import Callable

    from staffing.models import Station
    from staffing.tests._helpers import ShiftFactory
    from talks.models import Room
    from users.models import CustomUser


@pytest.mark.django_db
class TestDefaultRole:
    """Every new event starts with one "Session Chair" role."""

    def test_new_event_gets_a_chair_role(self, event: Event) -> None:
        """Creating an event creates its chair role, with one slot per talk."""
        role = StaffRole.objects.get(event=event)

        assert role.name == "Session Chair"
        assert role.default_slots == 1
        assert role.combinable is True
        assert str(role) == "Session Chair"

    def test_saving_an_event_again_does_not_bring_a_deleted_role_back(self, event: Event) -> None:
        """An organizer who removes the role keeps it removed."""
        StaffRole.objects.filter(event=event).delete()

        event.name = "Renamed"
        event.save()

        assert not StaffRole.objects.filter(event=event).exists()

    def test_fixture_loading_does_not_add_roles(self, tmp_path: object) -> None:
        """A fixture brings its own rows, so loading an event from one must not add a role."""
        fixture = f"{tmp_path}/event.json"
        Event.objects.create(slug="dumped", name="Dumped")
        with open(fixture, "w", encoding="utf-8") as handle:  # noqa: PTH123
            call_command("dumpdata", "events.Event", stdout=handle)
        Event.objects.all().delete()

        call_command("loaddata", fixture, verbosity=0)

        assert Event.objects.filter(slug="dumped").exists()
        assert not StaffRole.objects.exists()


@pytest.mark.django_db
class TestConstraints:
    """The database itself refuses a double booking of a slot."""

    def test_one_person_per_slot(
        self,
        talk: Talk,
        moderator: CustomUser,
        other_moderator: CustomUser,
        put: Callable[..., Assignment],
    ) -> None:
        """A second person cannot be written into a slot that is already filled."""
        put(moderator, talk)

        with pytest.raises(IntegrityError), transaction.atomic():
            put(other_moderator, talk)

    def test_one_slot_per_person_and_role(
        self,
        talk: Talk,
        moderator: CustomUser,
        put: Callable[..., Assignment],
    ) -> None:
        """The same person cannot fill two slots of the same role in a talk."""
        put(moderator, talk, slot_index=0)

        with pytest.raises(IntegrityError), transaction.atomic():
            put(moderator, talk, slot_index=1)

    def test_role_names_are_unique_per_event(self, event: Event) -> None:
        """Two roles of one event cannot share a name, but two events can each have one."""
        other_event = Event.objects.create(slug="second", name="Second")
        StaffRole.objects.create(event=other_event, name="A/V")
        StaffRole.objects.create(event=event, name="A/V")

        with pytest.raises(IntegrityError), transaction.atomic():
            StaffRole.objects.create(event=event, name="A/V")


@pytest.mark.django_db
class TestModelBehavior:
    """String forms, validation, and which assignments survive a new allocation."""

    def test_assignment_str_and_rerun_rule(
        self,
        talk: Talk,
        moderator: CustomUser,
        put: Callable[..., Assignment],
    ) -> None:
        """
        Claimed and manual assignments are always kept.

        Automatic ones only when locked.
        """
        claimed = put(moderator, talk)
        auto = Assignment(source=Assignment.Source.AUTO)
        locked = Assignment(source=Assignment.Source.AUTO, locked=True)

        assert str(claimed) == f"mod@example.com as Session Chair in talk {talk.pk}"
        assert claimed.is_kept_on_rerun
        assert not auto.is_kept_on_rerun
        assert locked.is_kept_on_rerun

    def test_slot_override_must_match_the_talks_event(
        self, talk: Talk, chair_role: StaffRole
    ) -> None:
        """A role of another event cannot be used to override a talk's slots."""
        foreign_role = StaffRole.objects.get(
            event=Event.objects.create(slug="second", name="Second")
        )
        good = TalkRoleSlots(talk=talk, role=chair_role, slots=2)
        bad = TalkRoleSlots(talk=talk, role=foreign_role, slots=2)

        good.full_clean()
        with pytest.raises(ValidationError, match="different event"):
            bad.full_clean()
        assert str(good) == f"{talk.pk} / Session Chair: 2"


@pytest.mark.django_db
class TestCopySessionChairs:
    """The data migration turns each ``Talk.session_chair`` into a chair assignment."""

    @staticmethod
    def _run() -> int:
        return copy_session_chairs(
            event_model=Event,
            talk_model=Talk,
            role_model=StaffRole,
            assignment_model=Assignment,
        )

    def test_copies_each_chair_once(self, event: Event, moderator: CustomUser) -> None:
        """A chaired talk becomes one claimed assignment, and a second run adds nothing."""
        chaired = baker.make(Talk, event=event, session_chair=moderator)
        baker.make(Talk, event=event)

        assert self._run() == 1
        assert self._run() == 1

        assignment = Assignment.objects.get()
        assert (assignment.talk, assignment.user, assignment.slot_index) == (chaired, moderator, 0)
        assert assignment.role.name == "Session Chair"
        assert assignment.source == Assignment.Source.CLAIMED

    def test_creates_the_role_for_events_that_lack_it(self, event: Event) -> None:
        """Events that existed before this app have no role yet, and each gets one."""
        StaffRole.objects.all().delete()

        self._run()

        assert StaffRole.objects.get(event=event).name == "Session Chair"


@pytest.mark.django_db
class TestStationsAndShifts:
    """Stations and shifts describe the duties that are not talks."""

    def test_strings(
        self,
        station: Station,
        make_shift: ShiftFactory,
        moderator: CustomUser,
        room: Room,
        chair_role: StaffRole,
    ) -> None:
        """Each model names itself in a way an organizer recognizes in the admin."""
        shift = make_shift()
        slots = ShiftRoleSlots.objects.get()
        profile = preferences.get_or_create_profile(moderator, station.event)
        place = PlacePreference.objects.create(profile=profile, room=room, level=Level.NEVER)
        role = RolePreference.objects.create(profile=profile, role=chair_role)
        assignment = Assignment.objects.create(shift=shift, role=slots.role, user=moderator)

        assert str(station) == "Reception"
        assert str(shift).startswith("Reception ")
        assert str(slots) == f"{shift.pk} / Badge check: 1"
        assert str(place) == f"mod@example.com: room {room.pk} Never"
        assert str(role) == "mod@example.com: Session Chair Happy to"
        assert str(assignment) == f"mod@example.com as Badge check in shift {shift.pk}"

    def test_shift_slots_need_a_shift_role_of_the_same_event(
        self,
        make_shift: ShiftFactory,
        chair_role: StaffRole,
    ) -> None:
        """A talk role, or a role of another event, cannot be needed in a shift."""
        shift = make_shift()
        other = Event.objects.create(slug="other", name="Other")
        foreign = StaffRole.objects.create(event=other, name="Desk", scope=StaffRole.Scope.SHIFTS)

        talk_role_slots = ShiftRoleSlots(shift=shift, role=chair_role, slots=1)
        foreign_role_slots = ShiftRoleSlots(shift=shift, role=foreign, slots=1)

        with pytest.raises(ValidationError, match="Only shift roles"):
            talk_role_slots.full_clean()
        with pytest.raises(ValidationError, match="different event"):
            foreign_role_slots.full_clean()

    def test_an_assignment_is_for_exactly_one_duty(
        self,
        talk: Talk,
        make_shift: ShiftFactory,
        moderator: CustomUser,
        chair_role: StaffRole,
    ) -> None:
        """The database refuses an assignment for both a talk and a shift, or for neither."""
        shift = make_shift()

        with pytest.raises(IntegrityError), transaction.atomic():
            Assignment.objects.create(talk=talk, shift=shift, role=chair_role, user=moderator)
        with pytest.raises(IntegrityError), transaction.atomic():
            Assignment.objects.create(role=chair_role, user=moderator)

    def test_only_a_talk_can_be_attended(
        self,
        make_shift: ShiftFactory,
        moderator: CustomUser,
        event: Event,
    ) -> None:
        """Sitting in the audience is about talks; a shift has none."""
        profile = preferences.get_or_create_profile(moderator, event)
        shift = make_shift()

        with pytest.raises(IntegrityError), transaction.atomic():
            Wish.objects.create(profile=profile, shift=shift, kind=Wish.Kind.ATTEND)

    def test_a_shift_ends_after_it_starts(self, station: Station) -> None:
        """The database refuses a shift of no length."""
        now = timezone.now()

        with pytest.raises(IntegrityError), transaction.atomic():
            Shift.objects.create(station=station, start=now, end=now)
