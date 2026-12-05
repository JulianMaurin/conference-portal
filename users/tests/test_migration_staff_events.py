"""Tests for the data migration that turns staff status into per-event staff."""

from importlib import import_module

import pytest
from django.apps import apps
from model_bakery import baker

from events.models import Event
from users.models import CustomUser


migration = import_module("users.migrations.0011_staff_status_to_staff_events")


@pytest.mark.django_db
def test_staff_status_members_become_staff_of_their_events() -> None:
    """A volunteer keeps their events; attendees and superusers are left alone."""
    mine = Event.objects.create(slug="mine", name="Mine", year=2099)
    other = Event.objects.create(slug="other", name="Other", year=2099)
    volunteer = baker.make(CustomUser, email="v@example.com", is_staff=True)
    volunteer.events.add(mine)
    attendee = baker.make(CustomUser, email="a@example.com")
    attendee.events.add(mine)
    admin = baker.make(CustomUser, email="s@example.com", is_staff=True, is_superuser=True)
    admin.events.add(mine)

    migration.forwards(apps, None)

    assert list(volunteer.staff_events.all()) == [mine]
    assert other not in volunteer.staff_events.all()
    assert not attendee.staff_events.exists()
    assert not admin.staff_events.exists()
