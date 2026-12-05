"""Multi-actor Django Client acceptance journey for account merging across talks and Q&A."""

from http import HTTPStatus

import pytest
from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from django.test import Client
from django.urls import reverse
from model_bakery import baker

from events.models import Event
from talks.models import SavedTalk, Talk
from talks.models_qa import Question
from users.merge import move_owned_rows
from users.models import CustomUser


@pytest.mark.django_db
def test_account_merge_preserves_bookmarks_questions_and_event_access_in_views() -> None:
    """Absorbed Discord account's bookmarks, Q&A, and event access appear on target user's views."""
    event = Event.objects.create(
        name="Merge Conf",
        slug="merge-conf",
        year=2099,
        visibility=Event.Visibility.HIDDEN,
        qa_mode=Event.QAMode.OPEN,
    )
    talk = baker.make(Talk, event=event, title="Merged Talk Visibility")

    # 1. Orphan Discord account saves a talk and posts a Q&A question.
    orphan = baker.make(CustomUser, email="orphan-discord@example.com")
    orphan.events.add(event)
    SocialAccount.objects.create(user=orphan, provider="discord", uid="discord-orphan-999")

    orphan_client = Client()
    orphan_client.force_login(orphan)
    assert (
        orphan_client.post(
            reverse("toggle_save_talk", args=[talk.pk]),
            HTTP_HX_REQUEST="true",
        ).status_code
        == HTTPStatus.OK
    )
    question_text = "Will my merged question remain editable?"
    assert (
        orphan_client.post(
            reverse("question_create", args=[talk.pk]),
            {"content": question_text},
            HTTP_HX_REQUEST="true",
        ).status_code
        == HTTPStatus.OK
    )

    # 2. Target email account absorbs the orphan account (events + owned rows).
    target = baker.make(CustomUser, email="primary-email@example.com")
    EmailAddress.objects.create(user=target, email=target.email, verified=True, primary=True)
    target.events.add(*orphan.events.all())
    move_owned_rows(orphan, target)
    orphan.delete()

    # 3. Target user sees event access, saved talk, and authored Q&A question in views.
    target_client = Client()
    target_client.force_login(target)

    saved_html = target_client.get(reverse("talk_list"), {"saved": "1"}).content.decode()
    assert "Merged Talk Visibility" in saved_html
    assert SavedTalk.objects.filter(user=target, talk=talk).exists()

    qa_html = target_client.get(reverse("talk_questions", args=[talk.pk])).content.decode()
    assert question_text in qa_html
    assert Question.objects.get(talk=talk, content=question_text).user_id == target.pk
