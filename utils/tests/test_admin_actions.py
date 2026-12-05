"""
The moderation actions that Django 6.1 also offers on a record's change form.

Each case runs the action from the change form of one object, the way an admin does after opening
it, and checks that the action changed that object and that the admin is sent back to it.
"""

from dataclasses import dataclass
from http import HTTPStatus
from typing import TYPE_CHECKING

import pytest
from allauth.account.models import EmailAddress
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.urls import reverse
from model_bakery import baker

from events.models import Event
from talks.models import PendingPretalxChange, Talk
from talks.models_qa import Question
from users.models import CustomUser


if TYPE_CHECKING:
    from collections.abc import Callable

    from django.db.models import Model
    from django.test import Client


pytestmark = pytest.mark.django_db


@dataclass(frozen=True)
class _Case:
    """One action: the object it runs on, its name and label, and how to tell it ran."""

    make: Callable[[], Model]
    action: str
    label: str
    ran: Callable[[Model], bool]


def _pending_change() -> PendingPretalxChange:
    event = Event.objects.create(slug="actions", name="Actions", year=2099)
    return PendingPretalxChange.objects.create(event=event, pretalx_code="ABC123", kind="update")


def _flagged_question() -> Question:
    talk = baker.make(Talk, event=Event.objects.create(slug="qa", name="QA", year=2099))
    return baker.make(Question, talk=talk, status=Question.Status.PENDING, flag_reason="spam")


def _user_with_unverified_email() -> CustomUser:
    user = CustomUser.objects.create_user(email="person@example.com")
    EmailAddress.objects.filter(user=user).delete()
    EmailAddress.objects.create(user=user, email="person@example.com", verified=False)
    return user


_CASES = {
    "dismiss_pretalx_change": _Case(
        _pending_change,
        "dismiss_changes",
        "Dismiss this pending Pretalx change",
        lambda change: change.dismissed_at is not None,  # type: ignore[attr-defined]
    ),
    "approve_question": _Case(
        _flagged_question,
        "approve_questions",
        "Approve this question",
        lambda question: (
            question.status == Question.Status.APPROVED  # type: ignore[attr-defined]
            and question.flag_reason == ""  # type: ignore[attr-defined]
        ),
    ),
    "verify_user_email": _Case(
        _user_with_unverified_email,
        "verify_email",
        "Mark this user&#x27;s emails as verified",
        lambda user: EmailAddress.objects.get(user=user).verified,
    ),
}


@pytest.fixture
def admin_client(client: Client) -> Client:
    """Return a client logged in as a superuser."""
    client.force_login(CustomUser.objects.create_superuser(email="root@example.com", password="x"))
    return client


def _change_url(obj: Model) -> str:
    return reverse(f"admin:{obj._meta.app_label}_{obj._meta.model_name}_change", args=[obj.pk])


@pytest.mark.parametrize("case", _CASES.values(), ids=_CASES.keys())
def test_change_form_offers_the_action_in_the_singular(admin_client: Client, case: _Case) -> None:
    """On one record the label names that record, not "selected" ones."""
    response = admin_client.get(_change_url(case.make()))

    assert response.status_code == HTTPStatus.OK
    assert f'value="{case.action}"' in response.content.decode()
    assert case.label in response.content.decode()


@pytest.mark.parametrize("case", _CASES.values(), ids=_CASES.keys())
def test_action_from_the_change_form_changes_that_record(admin_client: Client, case: _Case) -> None:
    """The action runs on the open record, and the admin returns to it."""
    obj = case.make()
    url = _change_url(obj)

    response = admin_client.post(
        url, {"CHANGE_FORM-action": case.action, ACTION_CHECKBOX_NAME: [str(obj.pk)]}
    )

    assert response.status_code == HTTPStatus.FOUND
    assert response["Location"] == url
    obj.refresh_from_db()
    assert case.ran(obj)
